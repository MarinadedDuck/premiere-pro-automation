# Editing sequences in the `.prproj`

Verified on Premiere Pro 26.5.x unless marked **Unverified**.

## Cloning a sequence (ownership graph)

Tool: `scripts/multicam_to_standard.py` (`Graph`), reused by `split_sequence.py`.

- Build a graph of top-level objects from `Project`. The objects a sequence
  **owns** are those that become unreachable when its `ClipProjectItem` is
  blocked: ClipProjectItem, MasterClip, Sequence, track groups, tracks, track
  items, clip instances, effect chains, links. Footage `MasterClip`, media
  sources and `Media` are reachable from elsewhere and stay shared, the way
  Premiere's own Duplicate shares them.
- Copy the owned set with fresh ObjectIDs / UIDs, rewire refs, regenerate GUID
  text values that occur only inside the owned set.
- If the sequence is also used as a nest or multicam clip in another edit, it
  is not owned by its project item and the tool refuses (a clone would share
  it).
- Verified: 15 sequences cloned (3 771 new objects, 0 dangling refs, originals
  byte-identical), opened and played in Premiere.
- The same owned-set idea works per track item: `Graph.owned_by(item)`.
  Video = `VideoClipTrackItem, SubClip, VideoClip, VideoComponentChain` (+ its
  components). Audio = `AudioClipTrackItem, SubClip, AudioClip,
  AudioComponentChain, AudioFilterComponent` (Internal Volume) + 2
  `AudioComponentParam`, `SecondaryContent`. The clip's `MarkerOwner/Markers`,
  MasterClip and media stay shared.

## Replace With Clip, by hand

On the instance set `SubClip/MasterClip` URef, `SubClip/Name`, and
`VideoClip/Clip/Source` ObjectRef (and `MarkerOwner/Markers` Ref) to the new
master clip's values. Effects, transitions, in/out and timing stay.
`prproj.Proj.media_index()` maps a file path to those values. The new file must
already be imported.

Check the clip's out point against the new media's `OriginalDuration` and warn
when it runs past the end.

## Effects and transitions

Tool: `scripts/copy_fx.py` (template sequence → regex of targets, copies missing
V1 effects by MatchName at the same chain position and V1 transitions by
MatchName + time, refuses on timing mismatch, `--dry-run`).

- Effect chain: `VideoClipTrackItem/ClipTrackItem/ComponentOwner/Components`
  (Ref) → `VideoComponentChain/ComponentChain/Components/Component[Index]`
  (Refs) → `VideoFilterComponent` { `Component/Params/Param[Index]` (Refs) →
  `VideoComponentParam` | `PointComponentParam` | `ArbVideoComponentParam`,
  `Component/ID` (unique within the chain), `Component/Intrinsic`,
  `Component/DisplayName`, `MatchName` }.
- Match names: Motion `AE.ADBE Motion`, Opacity `AE.ADBE Opacity`, Gaussian
  Blur `AE.Impact_Blur_FX`, Cross Dissolve `AE.AE_Impact_Dissolve`, Lumetri
  `AE.ADBE Lumetri`, text graphic `AE.ADBE Text`.
- Transitions:
  `VideoClipTrack/ClipTrack/TransitionItems/TrackItems/TrackItem` (Refs, in
  time order) → `VideoTransitionTrackItem` { `TransitionTrackItem` (Start/End,
  HasOutgoingClip, HasIncomingClip, DisplayName, MatchName, Alignment),
  `VideoFilterComponent` Ref → its own component + params }. The two clips link
  back: `ClipTrackItem/TailTransition` on the outgoing clip,
  `ClipTrackItem/HeadTransition` on the incoming one (after `SubClip`). A track
  with no transitions has `TransitionItems` without a `TrackItems` child.
- **Removing an effect** (for example a temporary Lumetri): drop the chain's
  Component ref, re-index, delete the component and its params.
- Verified: 14 blurs and 7 dissolves copied across 14 sequences (546 new
  objects); Effect Controls showed the keyframes and dissolve with identical
  settings.

## Resizing sequences

Tool: `scripts/resize_sequences.py` (bin → size; scales existing Motion,
materialises Motion for default clips by cloning a default Motion component,
refuses keyframed Scale or aspect changes). Field details are in
`prproj-format.md`. **Unverified:** the bundled tool's output was checked from
the file side; a separate sequence resize to UHD made the same way loaded in
Premiere 26 and showed the new size in Sequence Settings.

## Splitting a string-out into one sequence per section

Tool: `scripts/split_sequence.py`.

- The label track is auto-detected: the video track whose clips are all
  `AE.ADBE Text` graphics. Each clip on every track is assigned to the graphic
  it overlaps most; the tool refuses if a clip overlaps none.
- Two steps: `--plan-out plan.json` (edit the `name`s), then
  `--plan plan.json --new-bin NAME`.
- The copy is the ownership-graph clone. Out-of-group track item refs are
  dropped from each track's `ClipItems/TrackItems` (Index renumbered), and so
  are sequence `Link`s whose items are gone. Only clones reachable from the new
  ClipProjectItem are kept. Times shift by the group start. `OriginalDuration`
  on the Video/AudioSequenceSource, `MZ.EditLine`, `MZ.WorkIn/OutPoint` and
  `Monitor.ProgramZoomIn/Out` are reset for the new sequence.
- Verified in Premiere: 9 sequences from one string-out, 2 946 new objects.
- **When most clips overlap no graphic** (a whole-day string-out with only the
  interviews labelled) the tool refuses. Write a job-specific wrapper around
  `split_sequence.clone_group`: select V1 clips overlapping the person's
  graphic by ≥ 1 s, minus files that are B-roll elsewhere, plus every audio
  item inside that span (assert none straddles). Graphics can be left out of
  the clone. **Unverified in Premiere** for the wrapper variant.
- **Closing gaps in a clone**: apply a per-item extra shift to the cloned
  items' Start/End after `clone_group`, and set the group end to the compacted
  length so duration and work-area properties come out right.

## Joining through edits

Tool: `scripts/join_through_edits.py IN OUT --match REGEX [--dry-run] [--dialogue-preset]`.

- A run = adjacent items on one track with the same media source,
  record-contiguous (`End == next Start`), source-contiguous
  (`OutPoint == next InPoint`) and no retime.
- Join = first item's `TrackItem/End` and its clip's `Clip/OutPoint` extended;
  later items dropped from `ClipItems` (Index renumbered); `Link`s whose items
  are all dropped removed (refuse if a link mixes kept and dropped); then
  everything unreachable deleted.
- Safety checks: per-track record → source map identical before and after,
  0 runs left, 0 dangling refs, refuse on differing effect chains or head/tail
  transitions.
- Run on a real job: 59 runs, 398 cut points, 2 002 orphaned objects removed.
  **Unverified in Premiere.**

## Cutting selects into new sequences

Technique (builder not bundled in this version):

1. Clone the whole source sequence (`split_sequence.clone_group`, keep every
   item, offset 0) and put it in its bin.
2. Per track item and per overlapping select, deep-copy the item's owned set
   with fresh ids. New Start/End = the select's position; InPoint/OutPoint
   moved by the same amount (assert speed 1). Copy each A/V `Link` per select
   onto that select's pieces.
3. Delete what became unreachable, asserting it is only the replaced items'
   own objects and old Links.

Verified in Premiere: four 3-minute films, 91 pieces, no "damaged" prompt,
camera rotation kept, markers on the ruler, and the Text panel showed each
cut's own words straight away (transcripts live on the clips).

Conventions that worked for two-camera interviews:

- **Both cameras always on the timeline**, A on V1, B on V2, the camera chosen
  by **disabling** the unused piece (and its linked audio), so any shot can be
  switched back. Same under photos: split V1/V2 at the photo and disable those
  pieces rather than removing them.
- No shot under 2.5 s; a shot over 20 s gets a camera change at the sentence
  end nearest its middle. Cuts under 0.4 s are not worth a camera change.
- Replaced versions move to an `OLD/V1`, `OLD/V2` bin rather than being
  deleted.

## Stills, B-roll and overlays on an upper track

- **Stills:** shell = a video item that already has a Motion component → copy
  its owned set, point `SubClip/MasterClip` + `Name` at the photo, and use a
  copy of the **photo master clip's own `VideoClip`** (new `ClipID`, `InUse`
  dropped, `InPoint 0`, `OutPoint` = shot length) instead of the shell's. Size
  from `VideoStream/FrameRect` → fit = 100 × min(seqW / w, seqH / h). Reset the
  shell's enable state.
- **B-roll:** copies of items from a B-roll string-out, trimmed. For
  interpreted (slow-motion) clips In/Out are in interpreted ticks at speed 1.
- **A full-frame render under the graphics:** copy an existing render item's
  owned set, point it at the render's master clip with a fresh instance of the
  master `VideoClip` (In/Out = sequence frames when the render starts at the
  sequence's 0), and drop the copy's head/tail transition refs.
- Picking moments: make contact sheets of each clip at known times and label
  them (PIL works when the ffmpeg build has no `drawtext`). For interpreted
  clips, the frame at real time t × 24 / native rate.
- Verified in Premiere: photos with Scale keyframes, B-roll and a music track
  added to four sequences; Effect Controls showed the keyframes.

## Relinking a project to another drive

Tool: `scripts/relink_project.py IN OUT --src OLD --dst NEW [--ext .mov]`.

- Put the copy where the `RelativePath`s resolve (for example
  `<drive>/01.Project`).
- Check re-encoded media first with ffprobe: same frame size, rate, **frame
  count**, timecode, and audio **channel count** (a stereo-mixdown encode
  breaks clips whose channel mapping picks channels 3/4 of 8).
- Verified in Premiere: 154 media (camera MXF → H.265 MOV, WAV, PNG) opened
  with no Link Media prompt, and `lsof` showed files open only on the new
  drive.
