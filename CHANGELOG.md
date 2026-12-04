# Changelog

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
