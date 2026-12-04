# UXP (`require("premierepro")`): verified facts

Verified on Premiere Pro 26.5.x / UXP 9.3 unless marked **Unverified**.

Docs: developer.adobe.com/premiere-pro/uxp/ppro_reference/ (25.6+). Official
samples: `AdobeDocs/uxp-premiere-pro-samples` (`sample-panels/premiere-api/src/`).
Adobe's `types.d.ts` is wrong about sync / async: treat everything as async
except `sequence.name` / `guid` and `projectItem.name` / `getParentBin()`.

## Basics

- `Project.getActiveProject()`, `project.getSequences()`,
  `project.getRootItem()`. `Project.name` / `Project.path` are plain properties
  (name includes `.prproj`). `project.save()` returns true.
- **Mutations:**
  `project.lockedAccess(() => project.executeTransaction((compound) => { compound.addAction(...) }, "Undo label"))`.
  The callbacks are synchronous. **Create the Action inside the transaction
  callback.** Created outside it, `createCloneAction()` threw *"The script
  object is no longer valid"*. `executeTransaction` returns a boolean: check it.
- `Sequence.createCloneAction()` clones into the **same bin**, named
  `<name> Copy`. Detect the clone by diffing `guid`s before and after.
- `sequence.getProjectItem()` → `ProjectItem.createSetNameAction(name)` renames
  the sequence.
- `FolderItem.createBinAction(name, makeUnique)`; find the new bin by
  re-listing `getItems()`. `parentBin.createMoveItemAction(item, targetFolder)`
  moves it.
- `FolderItem.cast(item)` succeeds on non-folders. The reliable bin test is
  "does `getItems()` resolve". `item.type` is 2 for bins.
- 36 clone + rename + move triples ran in well under a minute.
- `lfs.getEntryWithUrl("file:" + path)` works with
  `"localFileSystem": "fullAccess"` in the manifest, so a panel can read its
  input and write reports by path without pickers.
- `TickTime.createWithTicks(string) / createWithSeconds / createWithFrameAndFrameRate`,
  `TIME_ZERO`, `TIME_ONE_SECOND`. Ticks beyond 2^53 (about 9.85 h) lose
  precision as doubles: keep ticks as strings and do frame maths in BigInt.
- `Constants.MediaType` values are objects (GUIDs). `TrackItemType` is
  `EMPTY 0, CLIP 1, TRANSITION 2, PREVIEW 3, FEEDBACK 4`.

## Missing from the API

- Replace a single track item's clip keeping effects.
- Read or set caption text (`CaptionTrack.getTrackItems()` exists; items have
  no text accessor).
- Solo a track; delete a track; change a clip's audio channel mapping; show a
  metadata column.

## Import and project metadata

- `project.importFiles(paths, true, folderItem, false)` with the `FolderItem`
  from `FolderItem.cast` as the target: files land in that bin. Still re-list
  the bin (and poll a few times) before calling a file failed, and move strays
  from the root bin. 978 files into 117 new bins took 97 s.
- Media identity = full path via
  `ClipProjectItem.cast(item).getMediaFilePath()` (camera file names repeat
  across cards).
- `Metadata.addPropertyToProjectMetadataSchema(name, label, Constants.MetadataType.TEXT)`
  (TEXT = 2) returns true and adds the field to the project's schema.
- `Metadata.createSetProjectMetadataAction(projectItem, packet, updatedFields)`
  works with the **packet from `getProjectMetadata` with your fields spliced
  in** (`<premierePrivateProjectMetaData:MyField>…`). A minimal packet holding
  only the new fields read back empty. Built-in fields go in the same packet
  (`Column.PropertyText.Description`).
- ⚠️ **A transaction with several metadata actions is applied after
  `executeTransaction` returns.** Reading straight back, 977 of 978 clips looked
  untouched; the saved project had all 978 right. Poll the read-back (0 / 0.5 /
  1.5 / 3 s) or audit the saved file. A single-action transaction read back at
  once.
- Known Adobe bug: metadata actions add their own "Set Property" undo entries
  and can break undo / redo for the session. Tell the user not to press Undo
  during or after such a run.
- `Metadata.getProjectPanelMetadata()` returns an `<md.paths>` list of every
  field that *can* be shown, with no visibility flag.

## Building sequences

- `project.createSequenceFromMedia(name, clipProjectItems[], targetBin?)` →
  Sequence with the clip's frame size and rate (like "New Sequence From Clip"),
  in that bin, **3 video + 3 audio tracks**, the clip at 0 on V1/A1.
  `createSequenceWithPresetPath(name, path)` (26.3+) is the preset route.
  `project.deleteSequence(seq)` works (rebuilds), `closeSequence(seq)` (26.2+),
  `openSequence`, `setActiveSequence`.
- `SequenceEditor.getEditor(seq)`:
  - `createOverwriteItemAction(projectItem, TickTime, videoTrackIndex, audioTrackIndex)`:
    a clip's channels land on consecutive tracks from the audio index. Linked
    A/V for camera clips.
  - `createInsertProjectItemAction(projectItem, TickTime, v, a, limitShift)`:
    an audio index at or past the last track creates the missing tracks.
  - `createRemoveItemsAction(TrackItemSelection, ripple, Constants.MediaType, shiftOverlapping)`.
  - `createCloneTrackItemAction(item, timeOffset, vOffset, aOffset, alignToVideo, isInsert)`.
  - `createAddItemAction` / `createAddItemsAction` exist but are not in the
    reference page (**Unverified**).
  - **Track indices are 0-based.**
- Selection: `await seq.getSelection()` → `sel.addItem(trackItem, skipDuplicateCheck)`
  for every item → pass `sel` to the remove action (this empties a timeline).
  `TrackItemSelection.createEmptySelection(cb)` hands the selection to a
  synchronous callback that it must not leave.
- Tracks: `seq.getVideoTrackCount() / getAudioTrackCount() / getVideoTrack(i) / getAudioTrack(i)`;
  `track.getTrackItems(Constants.TrackItemType.CLIP, false)`;
  `track.createSetNameAction(name)` (26.3+); `track.name`.
- Track items: `getStartTime / getEndTime / getInPoint / getOutPoint / getDuration / getProjectItem / getTrackIndex / getName`;
  `createSetInPointAction / createSetOutPointAction` (relative to the media
  start), `createSetStartAction / createSetEndAction`, `createMoveAction`,
  `createSetDisabledAction`, `createSetNameAction`.
- Clip marks: `ClipProjectItem.createSetInOutPointsAction(in, out)` /
  `createClearInOutPointsAction()`, `getInPoint(MediaType) / getOutPoint(MediaType)`.
  Marks are relative to the file, not its timecode.
  - A clip with no marks returns `-101606400000000000` (a sentinel). Treat
    non-digit or negative as "no marks".
  - Double-clicking a timeline clip opens it in the Source Monitor with its
    used range marked, and those marks are saved on the project clip: a later
    insert / overwrite places only the marked part. Set existing marks aside
    for a placement and put them back.
- Settings: `seq.getSettings()` → `getVideoFrameRect / getVideoFrameRate / getAudioChannelType …`,
  changed through `seq.createSetSettingsAction(settings)`; `seq.getTimebase()`
  = ticks per frame as a string; `createSetZeroPointAction(tick)`.
- Markers: `Markers.createAddMarkerAction` (used for 5 s duration markers).
- Available, not yet used: `ClipProjectItem.changeMediaFilePath` (project-wide
  *Replace Footage*, affects every sequence). **Unverified.**
- ⚠️ A track item getter can throw once ("Chaining cycle detected for promise")
  and work on the next call. Retry getters, and never let one read-back failure
  abort a build.
- Speed: 77 timelines with 1 203 track items built in 22 s (0.2–0.3 s each).
- After Modify › Interpret Footage on clips, `createSequenceFromMedia` makes a
  sequence at the interpreted rate and every overwrite places frames in
  interpreted time. Plan lengths as exact ticks, never rounded seconds.

## Transcripts

- `ppro.Transcript.hasTranscript(clip)` (sync);
  `transcribeClipProjectItem(clip, options?)` → Promise<boolean> (Speech to
  Text on a clip; **not for sequences**); `exportToJSON(clip)` → Adobe's
  transcript JSON.
- Import, inside `lockedAccess` + `executeTransaction`:
  `compound.addAction(ppro.Transcript.createImportTextSegmentsAction(ppro.Transcript.importFromJSON(jsonString), clipProjectItem))`.
- Format (Adobe's `transcript_format_spec.json`, `additionalProperties: false`
  at every level):
  `{language, segments:[{start, duration, language, speaker(uuid v4), words:[{start, duration, text, type word|punctuation, confidence, eos, tags}]}], speakers:[{id, name}]}`.
  Times are seconds from the clip's first audio sample. Word text carries its
  punctuation. Tags: `profanity` | `filler`.
- Transcripts attach to **clips**. A sequence's Text panel shows the words of
  the clips on it, and they survive any later edit of the timeline (they are in
  clip time). An import replaces the clip's transcript, so a clip used on
  several timelines needs all its words in one file.
- Guard: a clip carrying imported text must be skipped by any later "Speech to
  Text + export" step, or your text comes back as Premiere's. Keep a list.
- A text export of an edited timeline must read the saved sequence, not the
  original transcript.

## Dev loop

- Premiere open → UXP Developer Tool (UDT) → the plugin row → Load (or Load &
  Watch) → the panel appears as a **floating** window in Premiere. `Reload`
  after editing.
- Adding a plugin = an entry in
  `~/Library/Application Support/Adobe/Adobe UXP Developer Tool/plugins_workspace.json`
  (manifestPath + hostParam `premierepro`). Editing that file before launching
  UDT skips the Add Plugin dialog.
- House rules that paid off: plain JS, no bundler, Spectrum components, log
  every error in the panel, dump any new API surface to an `Outputs/` folder
  before building on it, unit-test the pure modules in Node, write a trace line
  to a file before each Premiere call so a crash names its step.
- ⚠️ **Premiere 26.5.2 crashed** (`EXC_BAD_ACCESS` in the scripting layer) on a
  panel's first build while a second custom panel was still loaded in the same
  session. A fresh Premiere with only one panel loaded ran the same plan
  cleanly. Rule: **one custom panel loaded per Premiere session**; restart
  Premiere between panels.
