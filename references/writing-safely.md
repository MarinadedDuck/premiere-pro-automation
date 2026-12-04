# Writing a `.prproj` safely

## The writer

`ElementTree` parse → modify → write produces a file Premiere calls
**"damaged"** unless the output is normalised. `prproj.Proj.write` does all of
this and round-trips an untouched project byte-identically:

1. `tostring()` writes `<x />`; Premiere writes `<x/>`. Replace `b" />"` with
   `b"/>"`.
2. Premiere stores control characters in some text fields as `&#10;`-style
   references; ElementTree turns them into literal characters. Re-encode them,
   but only in elements whose text had them in the input (never touch
   formatting whitespace).
3. End the payload with `\n\n` like the original.
4. Gzip with no filename and mtime 0, and keep the input's OS byte in the gzip
   header (0x13 on macOS-written projects).
5. Keep the XML declaration exactly `<?xml version="1.0" encoding="UTF-8" ?>`.

## Test discipline

- Run `python3 scripts/prproj.py PROJECT.prproj --roundtrip` before the first
  edit of any project.
- Diff the decompressed input and output and demand that only intended lines
  differ. Plain `diff` misaligns around inserted objects: compare object by
  object (by ObjectID / UID) and tally changed lines per tag.
- On a new kind of edit, open a pure round-trip copy in Premiere before opening
  the edited one, so a failure can be blamed on the right step.
- Work on a copy in a scratch folder, never on the shared-drive file.
- An "only additions" check is strong evidence for clone-type tools: every
  original line present, in order.

## Creating objects

- New ObjectIDs start at max ObjectID + 1. Insert a cloned object right after
  the object it was copied from.
- Deep-copied subtrees with fresh ids and rewired refs load fine in 26.5 and
  behave like hand-made originals.
- Regenerate GUID text values that occur only inside the copied set (`ClipID`,
  `AudioTrack/ID`, `AudioClipTrackItem/ID`, `AudioTrackGroup/ID` …). Leave
  shared values alone: track `ID`s (small integers), `MediaType`, preset GUIDs.
- **Copy from a real example.** When a structure has never existed in the
  project (a still on a timeline, a sixth audio track, a keyframe), find one
  Premiere wrote, in this project or another, and copy it. Do not compose it
  from a description.
- **Reset per-instance state on a shell.** When a new item is built from a copy
  of an existing timeline item, strip state it should not inherit: `IsMuted`
  (disabled), `HeadTransition` / `TailTransition` refs (the transition objects
  are not in the item's owned set, so a copy would share them), the Hide flag
  on bins.
- When adding a missing `Start` to a `TrackItem` by copying `End` as a
  template, rename the tag (`st.tag = "Start"`). Forgetting leaves two `<End>`
  elements and the first is read as the end.
- Deduplicated blobs: identical binary values are stored once and other
  elements carry only the `BinaryHash`. Resolve by hash when reading; when
  writing a clone into a project, make sure one element in file order holds the
  text.

## After removing things

When items are removed (a join, a trim, a replaced piece), delete every object
that became unreachable from `Project` (graph reach before minus after), and
assert that the orphans are only the kinds you expected: `SubClip`,
`*ClipTrackItem`, `*Clip`, component chains, `SecondaryContent`, `Link`.
Remove `Link`s whose items are all gone; refuse if a link mixes kept and
removed items.

## What a Premiere save does to a file we edited

- **Premiere renumbers every ObjectID when it saves.** An object-by-id diff
  between a file we wrote and the user's next save shows tens of thousands of
  "changed" objects. Compare across a Premiere save **semantically**: per
  sequence, track items by clip name + start / end / in, Motion values, Solo
  flags, bins by path. A by-id diff is right only between our own input and
  output.
- It **drops a Motion component that is all defaults at Scale 100** and goes
  back to the chain's `DefaultMotion`. Same picture.
- It **rounds Scale to 4 decimals** (`61.538461538462` → `61.5385`). Compare
  Scale with a tolerance (0.001 %).
- 26.5 writes only set fields on audio tracks; version 25 wrote every field,
  zeros included. Both load.

## Verification checklist for a written project

1. Loads with `Proj`, and every `ObjectRef` / `ObjectURef` resolves (0 dangling).
2. Only intended objects differ from the input; the user's originals are
   byte-identical.
3. Every new sequence: starts at 0, expected item count per track, no
   unintended gaps on V1, all audio under picture, in/out on the planned frame.
4. Nothing created is hidden, and nothing on a new overlay or music track is
   disabled. A verifier must check every property the build can change, not
   only the ones it sets on purpose.
5. Links intact: every linked group still has all its items.
6. Media paths exist on disk.
7. Then Premiere: no "damaged" prompt, the sequence opens, picture and sound
   play, effects show in Effect Controls. `lsof -p <premiere pid>` is the
   quickest proof of which media files a project really reads.

Report which of these were done. "Verified from the saved file" is not
"verified in Premiere".

## Mistakes that have happened (and their rules)

- **An invisible new bin.** A bin built by copying a hidden sibling inherited
  its Hide flag. Rule: strip Hide on anything copied; verify nothing created is
  hidden.
- **Every photo came out disabled.** Overlay items were built from a copy of a
  disabled timeline item and kept `IsMuted`. Rule: reset state on shells; verify
  enable state on every new track.
- **Edits landed in a scratch copy.** A scratch project left as Premiere's most
  recent one was reopened by the user, who then imported and saved into it.
  Rule: after any scratch session, quit Premiere and delete the scratch project
  (or reopen the real one before handing back); name scratch copies so they
  can't be mistaken for deliverables; before a follow-up pass, check the
  deliverable's modification time is later than your own write.
- **A still misread from a contact sheet.** Picking stills at thumbnail size
  chose the wrong photo. Rule: view each placed still full size or in the
  Program monitor before calling a story edit done.
- **Fitted photos let the picture below show through at the sides.** Cut or
  disable the tracks underneath for the photo's span, or add a fill layer.
- **A render placed over everything hid a design that sat on a matte.** Check
  what is under an overlay before moving it above a full-frame layer.
