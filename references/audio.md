# Audio in the `.prproj`

Verified on Premiere Pro 26.5.x unless marked **Unverified**.

## Clip volume

- `Level` is linear gain with **0 dB = 0.17782794 (= 10^(−15/20)), +15 dB = 1.0**.
  dB = 20·log10(v / 0.1778).
- A mono clip has one `AudioFilterComponent` "Internal Volume Mono" (Mute,
  Level).
- A stereo clip at default has an empty chain with `DefaultVol` /
  `DefaultVolumeComponentID 1` / `DefaultChannelVolumeComponentID 2`. Once set,
  those three go and the chain gets "Internal Volume Stereo" (ID 1: Mute,
  Level) + a channel-volume component (ID 2: Bypass, Left, Right + 28 more
  Levels). Template: `templates/stereo_volume_26.5.xml`.
- **Volume keyframes are in source-media time** (ticks since the media's first
  frame), and a razored clip keeps the *whole* curve of the original. One 10 s
  clip can carry hundreds of keyframes spanning minutes of source. To get the
  level over a clip, interpolate the curve at its source range. Don't assume
  keyframes fall inside `InPoint..OutPoint`.
- A clip's `StartKeyframe` level can be meaningless when keyframes exist (a
  −120 dB start value on a clip that sits at +6 dB). Always evaluate the curve.
- Writing keyframed Level (music fades) has not been attempted: **Unverified**.

## Track mute and solo

- **Audio track mute is not `IsMuted`.** It is the `Mute` param on the track's
  own `AudioFader` (`StartKeyframe …,true,…` + `CurrentValue true`). Copy an
  unmuted track as a template.
- **Solo is stored per audio track:** soloed tracks get `<Solo>1</Solo>` and
  *every other* audio track of that sequence, empty ones included, gets
  `<MutedBySolo>1</MutedBySolo>`, both as the last child of
  `AudioClipTrack/AudioTrack` (after `NextPannerID` / `ChannelType` /
  `FrameRate`). Nothing at sequence level (`AMM.CurrentSolo` stays `[]`).
  Matches what Premiere writes when soloed by hand. UXP has no solo call, so
  this is a file edit.

## Adding an audio track

A new track = a copy of an existing track's *track-only* objects:
`Graph.owned_by(track)` minus the `owned_by` of each of its items →
`AudioClipTrack`, its `AudioComponentChain` (`AudioFader`, `AudioMeter` +
params) and `StereoToStereoPanProcessor`. A track is referenced from exactly
two places: `AudioTrackGroup/TrackGroup/Tracks` and the sequence's
`AudioTrackInlet/Sources` (the mixer, owned by `AudioMixTrack`). For the new
one: `Track/ID` = the group's `NextTrackID` (then +1), `Track/Index` =
`ClipItems/Index` = `TransitionItems/Index` = position, name in
`Track/Node/Properties/MZ.TrackName`, `AudioTrack/ID` GUID regenerated.

Verified in Premiere: a sixth "Music" track added to four sequences.

## Essential Sound

- Settings live as properties on the audio **track item**, not in the effect
  chain: `ClipTrackItem/TrackItem/Node/Properties`: `ESP.Tag` = `dialog` /
  `music`, `ESP.PresetGuid`, `ESP.RestorationSection.*`,
  `ESP.ClaritySection.*` … while the `AudioComponentChain` can stay empty.
- The effects it inserts are `AudioFilterComponent`s whose `FilterMatchName` is
  a GUID, not a readable name.
- Pieces of one clip can differ (a tag applied to some pieces only). To apply
  one preset everywhere, deep-copy a tagged item's `Node` into untagged items
  (inserted before Start/End). `join_through_edits.py --dialogue-preset` does
  this.
- Essential Sound processing is not reproducible outside Premiere.

## Channels

- **Audio clip → media channel:** `AudioClip/SecondaryContents/SecondaryContentItem`
  → `SecondaryContent` { `Content` → the AudioMediaSource, `ChannelIndex` }.
  Indices are absolute across all of the file's audio streams (with two stereo
  streams, channel 2 is the second stream's left).
- Channel mapping of imports follows the user's preferences
  (`BE.Prefs.DefaultChannelMapID_*`). With "Use File": a camera clip imports as
  one stereo clip channel; a multitrack field-recorder polywav as one mono
  channel per track; a broadcast-camera MXF with 8 channels as **8 mono audio
  clips**.
- Placing an 8-mono clip on a timeline puts each channel on its own track from
  the target track down, and spills onto other tracks wherever they have a gap.
  Fix before building: Clip › Modify › Audio Channels on the clips: Clip
  Channel Format **Stereo**, Number of Audio Clips **1**, L/R = the wanted
  channels. No UXP call exists for this. Modify › Audio Channels works on a
  whole multi-selection in the Project panel.
- Screen recordings can carry two identical stereo streams, edited as separate
  mono clips.

## Audio on the frame grid

An audio item's start is rounded to the nearest frame of the sequence, and an
in point marked on the project clip is rounded down to a frame on the track
item. Plan audio starts and in points in whole frames, or the file lands up to
a frame off.

## Checking a rebuilt mix without opening Premiere

If an export of the sequence exists, decode it at the segment's timeline range
and compare 50 ms RMS envelopes with the mix rebuilt from the project. On 33
segments: lag 0 ms everywhere, correlation 0.75–0.97, level within ±4.6 dB (the
difference is Essential Sound processing).
