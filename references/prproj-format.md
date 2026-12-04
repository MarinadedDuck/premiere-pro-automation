# The `.prproj` file

Verified on Premiere Pro 26.5.x unless marked **Unverified**.

## Container

- Gzipped XML. `gunzip -c file.prproj > proj.xml` to read it. A 700 KB project
  is about 12 MB of XML with about 47 000 top-level objects.
- Every object is a direct child of `<PremiereData>` and carries either
  `ObjectID` (integer) or `ObjectUID` (guid). References are attributes:
  `ObjectRef="123"` points at an ObjectID, `ObjectURef="guid"` at an ObjectUID.
  Build two dicts and a `get(el)` helper and you can walk anything
  (`prproj.Proj` does this).
- **Nested ObjectID scopes.** `Project` contains nested objects with their own
  id numbering (`ProjectViewState.List`, about 1 000 objects, ids restart at 1).
  When collecting references, skip the subtree of any nested element that
  carries `ObjectID` / `ObjectUID`, or you get false edges (`iter_own` in
  `multicam_to_standard.py`).
- Times are **ticks: 254 016 000 000 per second**. `Start` is omitted when 0.
  One frame at 23.976 fps = 10 594 584 000 ticks; at 24 fps = 10 584 000 000.

## Bins and project items

- `RootProjectItem` → `ProjectItemContainer/Items/Item` (URefs) →
  `BinProjectItem` (name at `ProjectItem/Name`) or `ClipProjectItem`.
- A sequence's `ClipProjectItem` name can be **stale**. The real name is on the
  `Sequence` object and its `MasterClip`.
- Project items hold no pointer to their parent bin. Moving one = moving its
  `Item` ref between two `ProjectItemContainer/Items` lists and re-indexing
  both.
- **An empty bin has `ProjectItemContainer` but no `Items` child.** Create
  `<Items Version="1">` before adding the first item.
- A sequence project item reaches its Sequence through
  `MasterClip → Clips/Clip → Clip/Source (VideoSequenceSource) → SequenceSource/Sequence`.
- **A sequence that is in no bin is unreachable from `Project`.** A reachability
  graph sees none of its objects. Put a new sequence in its bin before building
  a graph for any edit inside it.

### Name fields on a sequence

Rename all that exist: ClipProjectItem `ProjectItem/Name`, `MasterClip/Name`,
`Sequence/Name`, and `ClipLoggingInfo/ClipName` (set it only where it already
exists: sequences built through UXP have an empty `ClipLoggingInfo`).
Premiere 26.5 accepts `'`, `(`, `)`, `,`, `:` in names as XML text.

### Hidden bins and items

- The Project panel's **Hide** is one property on the bin or clip:
  `ProjectItem/Node/Properties/Column.PropertyBool.Hide` = `true`. The item
  stays in its parent's `Items` and loads normally.
- A parser walks straight past it and will report a bin the user cannot see.
  When a user says "I don't see X", check this flag before suspecting a load
  failure.
- **Copying a bin copies its Hide flag.** A tool that builds a new bin by
  deep-copying a sibling can produce an invisible bin that Premiere loads and
  re-saves without complaint.
- Rules:
  1. Any tool that copies a bin or project item as a template strips
     `Column.PropertyBool.Hide`, the `list.view.expanded.state.*` keys,
     `ProjectViewState.ID`, and `ProjectItem/Node/ID` (unique per item; a copy
     duplicates it).
  2. Verification of a written project includes "no Hide flag on anything we
     created".
  3. Never touch the Hide flag on the user's own items. Hidden bins are
     deliberate (backups).
  4. In an inventory for the user, mark hidden items as hidden so the listing
     matches what they see.

## Sequences, tracks, items

- `Sequence` → `TrackGroups/TrackGroup[Index 0=video, 1=audio, 2=data]/Second`
  → `VideoTrackGroup` → `TrackGroup/Tracks/Track` (URef) → `VideoClipTrack` →
  `ClipTrack/ClipItems/TrackItems/TrackItem` (Ref) → `VideoClipTrackItem`.
- Caption tracks: `CaptionDataClipTrack` → `DataClipTrack/ClipTrack/ClipItems/…`
  → `CaptionDataClipTrackItem`.
- Timeline range of an item: `ClipTrackItem/TrackItem/Start`, `End`.
- **Moving an item to another track** = moving its `TrackItem` ref between the
  two tracks' `ClipItems/TrackItems` lists (re-index both). The item has no
  track field.
- A/V links: `Sequence/PersistentGroupContainer/LinkContainer/Links`, one
  `Link` per linked group. A link group can hold more than two items. Linked
  video and audio items may point at different master clips.
- Frame rate: `VideoTrackGroup/TrackGroup/FrameRate` (ticks per frame).

### Clip instance chain (one per timeline clip)

`VideoClipTrackItem/ClipTrackItem/SubClip` → `SubClip` { `Clip` → `VideoClip`
(`Clip/InPoint`, `Clip/OutPoint`, `Clip/Source` → shared `VideoMediaSource` →
`Media` with `ActualMediaFilePath`), `MasterClip` URef, `Name` }.

- `Clip/PlaybackSpeed` absent = speed 1.
- To find a file's master clip: `ClipProjectItem` → `MasterClip` → `Clips/Clip`
  → `VideoClip` → `Source`.
- `ClipID` is unique project-wide. `Seq.ExportID` is not.
- Effects live on the track item: `ComponentOwner/Components` → chain →
  `VideoFilterComponent` (for example `AE.ADBE Motion`) → params with keyframes.

### Enable / disable, mute

- **Disabled clip** (Clip › Enable off) = `<IsMuted>true</IsMuted>` as the last
  child of `ClipTrackItem` (after `SubClip`), for video and audio items alike.
  Premiere's Enable also toggles the linked items, so disable the A/V partner
  too.
- Video track mute: `ClipTrack/Track/IsMuted` = true. Audio track mute is
  different: see `audio.md`.

## Frame size and Motion

- Frame size lives in `VideoTrackGroup/FrameRect` (`0,0,W,H`), repeated on every
  `VideoClipTrackItem/FrameRect`, plus `MZ.Sequence.PreviewFrameSize*` on the
  `Sequence`. Nothing else in the sequence holds it (the `ExportSettings.*`
  blobs are just the last export preset). `VideoClipTrackItem/FrameRect` is the
  sequence's frame, not the clip's.
- A clip at default Motion has **no Motion component**: its
  `VideoComponentChain` has `<DefaultMotion>true</DefaultMotion>` +
  `<DefaultMotionComponentID>1`. Once Motion is touched, those two go and a
  `VideoFilterComponent` `AE.ADBE Motion` (Component/ID 1, Intrinsic) is first
  in `ComponentChain/Components`. The chain keeps `DefaultOpacity` +
  `DefaultOpacityComponentID` when opacity is untouched.
- Scale param: `StartKeyframe` `-91445760000000000,50.,0,0,…` **and**
  `CurrentValue` 50. Set both.
- Position and Anchor are normalised (`0.5:0.5` = centre), so resizing a
  sequence needs only Scale × (new width / old width), and they stay centred
  across an aspect change.
- A clip's own size is on its `Media → VideoStream/FrameRect`
  (`OriginalImageOrientationType` 3 = rotated 180°, sizes unchanged).
  Fill = 100 × max(seqW / clipW, seqH / clipH). Fit ("scale to frame size")
  = 100 × min(…).
- A project whose clips were never touched has no `AE.ADBE Motion` component to
  clone. Use `templates/default_motion_26.5.xml` (component + 11 params). Its
  `PremiereFilterPrivateData` is a **deduplicated blob**: put the text on the
  first clone in file order and leave the rest hash-only, as Premiere does, or
  the target has no copy of the blob.
- Rotation −90 and 180 are accepted as plain values on the Motion component.

### Keyframes

- `<IsTimeVarying>true</IsTimeVarying>` +
  `<Keyframes>time,value,…;time,value,…;</Keyframes>`, and no `CurrentValue`.
  `StartKeyframe` keeps the value before the first key.
- Time is in **source** ticks (relative to the clip's media, not the timeline),
  so two clips with the same in/out can share keyframe strings verbatim. A still
  runs from 0 to its length.
- Common pair: `t,v,0,0,0,0.16666666666666666,0,0.16666666666666666` (flat
  tangents). A `5` in field 3 appears on some eased first keys. For Scale,
  Bezier tangent values (fields 4 and 6) scale with the value.

## Stills

Photo master clips: `InPoint 0`, `OutPoint` about 5 s (the still default),
`VideoStream/IsStill true`, `FrameRate` 29.97 (the still preference),
`Duration` about 12 h.

## Interpreted footage

Interpret Footage is on the media's `VideoStream`: `IsFrameRateOverridden true`
+ `OveriddenFrameRate` (sic; 10584000000 = 24 fps). The media sources'
`OriginalDuration` is the conformed length (420 frames of 59.94 → 17.5 s at 24).
A timeline item's In/Out are in interpreted time. The stream still reports the
media's native rate and length elsewhere, so a checker must take rate and length
from the plan for interpreted clips. `InputLUTSpecified true` with no LUT path
means the Interpret dialog was opened and nothing was applied.

## Timecode and variable frame rate

- A clip's `Media/Start` is its timecode start. Some cameras use
  `AlternateStart` with `UseAlternateStart` true.
- **Variable-frame-rate clips** (phones, livestreams, call recordings):
  Premiere's length is its frame count (`Media/VideoStream/Duration`), a few
  frames under the container length ffprobe reports, and a sequence made from
  one gets the rate Premiere reads (for example 30.0047 fps), not a round
  number. Check lengths and rates against the project, not ffprobe.

## Media identity (for relinking)

A `Media` object's file identity is only: `ActualMediaFilePath`, `FilePath`,
two `RelativePath`s (relative to the project's folder; Premiere falls back to
them when the absolute path is gone), `Title` (file name) and `CCFileModTime`
(mtime × 1e6). `ImplementationID` is the same generic GUID for MXF, WAV and PNG,
so a container change is just the path fields. The project's own location is in
`project.settings.lastknowngoodprojectpath` and
`…lastknownparentdirectorypathaboveprojectpath` on the `Project` object.

Media imported while the project sat in another folder can store a useless
`RelativePath` (climbing to `/`, with `&` double-escaped). Rewrite them.

Drive names drift (`/Volumes/Drive 1` vs `/Volumes/Drive`). Any tool that reads
`ActualMediaFilePath` needs a prefix remap and an existence check.

## Clip labels

- A timeline clip's label is on the clip instance, not the track item: on the
  `VideoClip` / `AudioClip` reached through `…ClipTrackItem/SubClip` →
  `SubClip/Clip`: `Node/Properties/asl.clip.label.name` =
  `BE.Prefs.LabelColors.<n>` plus `asl.clip.label.color` (integer). Each
  timeline instance has its own clip object, so relabelling one doesn't affect
  other uses of the media.
- Project items in bins use `ProjectItem/Node/Properties/Column.PropertyText.Label`
  (same values).
- **Match on the index name, not the colour integer.** The integer can be stale.
- Index → name comes from the user's preferences, not the project:
  `~/Documents/Adobe/Premiere Pro/<version>/Profile-<user>/Adobe Premiere Pro Prefs`,
  keys `BE.Prefs.LabelNames.<n>`. Defaults: 0 Violet, 1 Iris, 2 Caribbean,
  3 Lavender, 4 Cerulean, 5 Forest, 6 Rose, 7 Mango, 8 Purple, 9 Blue, 10 Teal,
  11 Magenta, 12 Tan, 13 Green, 14 Brown, 15 Yellow. Read the prefs file rather
  than hard-coding.
- Linked A/V clips are labelled together. Their source in-points can differ
  (dual-system sound), so take each audio clip's own `Clip/InPoint`.

## Sequence markers

- The Sequence gets `<MarkerOwner Version="1"><Markers ObjectRef="N"/></MarkerOwner>`
  right after `Node`. A sequence with no markers has no `MarkerOwner` at all.
- `Markers` object: `Markers/Marker[Index]` with `First` = the marker's GUID and
  `Second ObjectRef` → a `Marker` object, plus `ByGUID`, `LastMetadataState`,
  `LastContentState`.
- `Marker` object = one `<DVAMarker>` JSON:
  `{"DVAMarker":{"mCuePointList":[{"mKey":"marker_guid","mValue":<guid>},{"mKey":"keywordExtDVAv1_35a8fdff-d3cf-40c1-810e-0820615778a4","mValue":"{\"color\":4294967295}"}],"mMarkerID":<guid>,"mName":…,"mStartTime":{"ticks":…},"mType":"Comment"}}`.
  4294967295 = white; other colours not tried. A point marker needs no duration
  key.
- Template: copy a sequence marker Premiere wrote in the same project.
- After cloning a sequence, set `mMarkerID` inside the JSON to the regenerated
  `First` GUID (and a fresh `marker_guid`).

## Project metadata columns

- The Project Metadata **schema is stored per project**:
  `Project/Node/Properties/Project.Metadata.Schema`, an escaped
  `xmp_definitions` document with one
  `<xmp_property category="external" name="…" type="text" label="…" />` per
  custom field. It is a copy of the app's current schema, so it can carry
  unrelated fields. Custom columns travel with the file.
- **Values** sit on the clip:
  `ClipProjectItem/ProjectItem/Node/Properties/<name>`, with every character
  outside `[A-Za-z0-9.]` written as `_<code>_` (`My_Field` → `<My_95_Field>`).
  Empty values are not stored.
- The built-in **Description** column is stored on the master clip's
  `ClipLoggingInfo/Description`, not under its column id.
- **Visible columns** are the view's `ColumnList` in the Project object (nested
  ObjectID scope). A shown custom field is an `XMPColumn` (`Column.Class` 6)
  whose `Column.ID` is the namespace + field name
  (`http://ns.adobe.com/premierePrivateProjectMetaData/1.0/<name>`). Adding the
  schema field does not add a column; ticking it in Metadata Display does.
- Shown custom columns have been seen to vanish after a reopen and save while
  values and schema stayed. Likely cause (**Unverified**): Premiere writes that
  view state from the live Project panel at each save. Don't rely on shown
  columns surviving; *Metadata Display → Save Settings* should make them stick
  (**Unverified**).

## Multi-camera source sequences

A multi-camera source sequence is an ordinary `Sequence` (cameras stacked on
video tracks). What makes it multicam is its `MasterClip`:
`Node/Properties/Source.Monitor.Multicam.Enabled=true` (+ `CameraNamesOption`,
sometimes `TrackIndex`), and `Source.Monitor.Multicam.SwitchOnMulticamName` on
the `Sequence`. A normal sequence has none of these. `<IsMulticam>` appears only
on the `VideoSequenceSource` of multicam clips inside edits.
