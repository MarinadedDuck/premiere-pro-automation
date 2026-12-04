# DaVinci Resolve round trips

Swapping offline or raw picture in a Premiere sequence for Resolve colour
renders, by editing the `.prproj`. Verified on Premiere Pro 26.5.x unless
marked **Unverified**.

## Before the edit

- Premiere can't import media through the file. Import the graded folder in
  Premiere first (File › Import), save, quit. The imported master clips are
  then found by path (`prproj.Proj.media_index()`), restricted to that folder.
- **Interpret Footage is not inherited.** If the originals were interpreted
  (slow motion conformed to 24 fps), the renders need the same Interpret
  Footage in Premiere before the swap, or every piece plays at native speed on
  the wrong frames. Refuse the swap until stream durations and overrides match.
- Render settings in Resolve: for "individual clips" renders use
  Deliver › Advanced › **"Disable sizing and blanking output"**. Otherwise
  Resolve bakes its edit sizing (zoom, pan, keyframed zoom, rotation) into a
  source-resolution frame, which crops the picture, and Premiere's Motion on
  top doubles the punch-in. Check: register a render frame against the
  reference; baked renders match the reference at plain "fit".

## Per clip instance

- Replace With Clip by hand (SubClip MasterClip / Name, VideoClip Source +
  Markers).
- Shift InPoint / OutPoint and **every keyframe time** by the render's start
  offset. Keyframe times are absolute media ticks.
- Take the offset from the render's start timecode against the original's
  start timecode, not from the handle length: Resolve adds a dissolve's
  half-length to the handle.
- **Scale** when the offline media was the camera frame fitted into HD:
  new = old × min(1920 / w, 1080 / h) × (seqW / 1920). Bezier tangent values of
  Scale keys scale too (fields 4 and 6). Position / Anchor are normalised and
  stay.
- **Crop** percentages refer to the letterboxed or pillarboxed transcode: remap
  to the full frame and slide clamped keys to the crossing time.
- Temporary Lumetri: remove the component (drop the chain's ref, re-index,
  delete the component and its params).

## When Resolve renders a string-out in parts

- Resolve can split a long string-out into several renders and leave out the
  gaps between them. Each part carries the string-out's own timecode, so part
  start frame = timecode, and new in = old in − part start. Picture is
  frame-exact.
- **Resolve's rendered audio sat 2 112 samples (about 44 ms) late** against the
  original in every part in one job. Leave audio on the original files; linked
  video and audio items pointing at different master clips are fine.
- Resolve writes 59.94 timecode as drop-frame (`;`) where the camera original
  had non-drop: harmless, since In / Out are relative to the file.
- A piece that starts a couple of frames before a part (black frames in the
  original) can be trimmed at the head.

## Verification

- 0 original picture left on the sequence, every item's timing unchanged.
- Frame check: decode a frame from each unique piece of the old and new
  sequence and compare structure (correlation ≥ 0.965 across 115 pieces in one
  job).
- Resizing the sequence to UHD at the same time = `VideoTrackGroup/FrameRect` +
  each `VideoClipTrackItem/FrameRect` + `MZ.Sequence.PreviewFrameSize*`.
  Premiere 26 loaded it and showed 3840x2160 in Sequence Settings.
- One swap of this kind was verified from the saved file only: **Unverified in
  Premiere** for the multi-part string-out case.

## Conform checks in Resolve (from XML)

- Drone clips with timecode 0 can mislink; check each by frame.
- Some raw formats come in with a pan / scale factor applied (×1.163 seen on
  one raw codec). Compare against a reference export.
- Crop keyframes can be lost in an XML conform. Compare stills from the
  reference export against Resolve with a normalised cross-correlation.
