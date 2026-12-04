# Changelog

## 1.1.1 (2026-12-04)

- Transcript Import panel: Check and Import verified in Premiere 2026 (4 clips,
  all words read back with identical times). Backup-before-replace and Restore
  remain unverified. Panel text raised from 10px to 11px.

## 1.1.0 (2026-12-04)

Adds the transcription step.

- `scripts/transcribe.py`: transcribes media files, or every file used on a
  sequence, with a local engine (whisper.cpp, parakeet-mlx, or both merged) and
  writes Adobe transcript JSON, readable text and an import list. Drops words
  invented over digital silence and engine loops; checks every file against
  Premiere's transcript format.
- `panels/transcript-import/`: UXP panel that imports the transcripts onto the
  clips in the open project, with a dry-run check, project snapshot, backup of
  existing transcripts and restore. Generic build of a panel verified in
  Premiere 26.5; this build itself is not yet run in Premiere (Unverified).
- `references/transcription-setup.md`: engine installation and the workflow.
- Added an MIT licence.

## 1.0.0 (2026-12-04)

First release. Made by Kevin Luttman.

- `SKILL.md` with route selection, safety rules and a job checklist.
- Reference notes: project file format, safe writing and verification,
  sequence editing, captions and text, audio, UXP API, transcripts and sync,
  Resolve round trips, driving the UI.
- Scripts: `prproj.py` (reader / writer with round-trip self-test),
  `multicam_to_standard.py`, `split_sequence.py`, `copy_fx.py`,
  `resize_sequences.py`, `caption_font.py`, `join_through_edits.py`,
  `gfx_text.py`, `relink_project.py`.
- Templates: default Motion component, stereo clip-volume chain (Premiere 26.5).
- Optional setup for generated music and sound effects: ElevenLabs API or
  Higgsfield MCP.
- Verified on Premiere Pro 26.5.x, UXP 9.3, macOS. Items not yet confirmed in
  Premiere are marked "Unverified" in the notes.
