---
name: premiere-pro-automation
description: Automate Adobe Premiere Pro from outside the UI by editing the saved .prproj file (gzipped XML) with Python, by scripting Premiere through a UXP panel, or both. Use when asked to batch-edit, duplicate, split, resize, relink, audit or build Premiere sequences; swap clips or graphics across many timelines; rewrite captions or caption fonts; copy effects or transitions; join through edits; transcribe clips or sequences with a local speech engine and put the transcripts on the clips in Premiere; cut selects or a paper edit into sequences; add stills, B-roll or music beds to timelines; or read anything out of a .prproj without opening Premiere. Includes optional setup for generated music and sound effects (ElevenLabs API or Higgsfield MCP).
metadata:
  version: "1.1.1"
  author: Kevin Luttman
---

# Premiere Pro automation

Version 1.1.1 · Made by Kevin Luttman · kevin@casestudycreative.ca

Field-tested knowledge and tools for automating Adobe Premiere Pro 2026
(verified on 26.5.x, UXP 9.3, macOS). Everything stated as fact here was checked
against a real project. Anything marked **Unverified** was built or read from
Adobe's documentation but has not been confirmed inside Premiere: treat it as a
lead and test it before relying on it.

## Pick a route

| Route | Use it for | It cannot |
|---|---|---|
| **Edit the `.prproj`** (Python on the gzipped XML, project closed) | Content changes Premiere's API can't make: swap a clip's media like *Replace With Clip*, rewrite caption text, copy effects, clone or split sequences, resize, relink, audit | Import new media (import in Premiere first, then edit the file) |
| **UXP panel** (JavaScript inside Premiere, loaded with UXP Developer Tool) | Structural, undoable work: import files, create bins and sequences, place clips, markers, metadata, transcripts | Replace one timeline clip keeping its effects; read or set caption text; solo a track; change a clip's channel mapping |
| **Drive the UI** (computer use) | One-off steps: loading a panel, a file dialog, a visual spot check | Anything repetitive: too slow and too fragile |

The pattern that works: UXP for structure, Python for content, the UI only to
load a panel and look at the result.

## Rules that are never skipped

1. **Work on a copy.** Never overwrite the user's project. Every bundled script
   refuses to overwrite its input. Write the result next to the original under a
   new name (`…_V02.prproj`, `…_Split.prproj`).
2. **Premiere must be closed** (or the project closed) while a script edits the
   file, and the project must be saved first.
3. **Round-trip first.** Before the first edit of any project run
   `python3 scripts/prproj.py PROJECT.prproj --roundtrip`. If it does not say
   `byte-identical`, stop: that project needs the writer looked at before any
   edit.
4. **Dry run, then write.** Use `--dry-run` where a script has it and show the
   user what will change.
5. **Verify the written file** before handing it over: no dangling references,
   only intended objects differ, nothing you created is hidden or disabled by
   accident. See `references/writing-safely.md`.
6. **Say what is and is not confirmed.** "Checked from the saved file" and
   "opened in Premiere and looked at" are different claims. Report which one
   applies, and ask the user to open the result when you have not.
7. **Never touch what the user hid, muted or disabled on purpose**, and never
   press Undo-sensitive buttons for them (metadata actions can break undo).
8. **New media goes through Premiere.** A file that was never imported has no
   project item; import it in Premiere (or with a UXP panel), save, then edit.

## Bundled scripts

All in `scripts/`, Python 3.9+, standard library only (`transcribe.py` also calls ffmpeg and a speech engine). Run any of them with
`--help` for full usage.

| Script | What it does |
|---|---|
| `prproj.py` | Shared reader and Premiere-compatible writer (`Proj`). `--roundtrip` self-test, `--info` lists sequences. Every other script imports it. |
| `multicam_to_standard.py` | Duplicates a bin's sequences into a new sibling bin as standard (non multi-camera) sequences. Its `Graph` class is the ownership-graph sequence clone the other tools reuse. |
| `split_sequence.py` | Splits a string-out into one sequence per title graphic on a label track. Two steps: write a plan, edit names, apply. |
| `copy_fx.py` | Copies V1 effects and transitions from a template sequence to sibling sequences matched by regex. |
| `resize_sequences.py` | Changes the frame size of every sequence in a bin and rescales clips so the picture is unchanged. |
| `caption_font.py` | Changes the font of every caption and caption track style. |
| `join_through_edits.py` (+ `te_lib.py`) | Joins through edits on sequences matching a regex; can also apply one Essential Sound Dialogue preset. |
| `gfx_text.py` | Reads the text of text graphics, including deduplicated ones. |
| `relink_project.py` | Writes a copy of the project pointed at media on another drive or folder, optionally with different extensions. |
| `transcribe.py` | Transcribes media files, or every file used on a sequence, with a local engine (Whisper, Parakeet or both) and writes Adobe transcript JSON plus an import list. Needs ffmpeg and an engine: see `references/transcription-setup.md`. |

`panels/transcript-import/` is a UXP panel that imports those transcripts onto
the clips in the open project (check, import with backup, restore).

`templates/` holds two Premiere-written XML snippets (a default Motion component
and a stereo clip-volume chain) for projects that contain no example to copy.

When a job needs something no script covers, write a new script on top of
`prproj.Proj` and `multicam_to_standard.Graph`, following the reference notes.
Copy structures from a real Premiere-written example in the same project
wherever one exists, rather than composing XML from memory.

## Reference notes

Read the one that matches the job before writing code.

| File | Covers |
|---|---|
| `references/prproj-format.md` | File layout, objects and references, bins, sequences, tracks, clip instances, ticks, frame size, Motion, labels, markers, metadata columns, hidden items |
| `references/writing-safely.md` | The writer's normalisation rules, test discipline, what a Premiere save changes, verification checklist, mistakes that have happened |
| `references/sequence-editing.md` | Sequence cloning, Replace With Clip by hand, effects and transitions, splitting, join through edits, cutting selects, stills and B-roll, new tracks, enable/disable, relinking |
| `references/captions-and-text.md` | Caption text blobs, deduplication, hashes, fonts, text graphics |
| `references/audio.md` | Clip volume, track mute, solo, Essential Sound, channel mapping, volume keyframes |
| `references/uxp-api.md` | Verified UXP calls, transactions, import, metadata, building sequences, transcripts, the dev loop, known crashes |
| `references/transcription-setup.md` | **The transcription step.** Installing the engines, running `transcribe.py`, loading the import panel, what to check |
| `references/transcripts-and-sync.md` | Engine behaviour in depth, merging engines, cutting on word times, paper edits, tightening, audio sync |
| `references/resolve-round-trip.md` | Relinking a sequence to DaVinci Resolve renders, sizing, offsets, interpreted footage |
| `references/driving-the-ui.md` | Computer-use gotchas in Premiere and UXP Developer Tool |
| `references/optional-music-and-sfx.md` | **Optional.** Setting up ElevenLabs (API) or Higgsfield (MCP) for music beds and sound effects, and how generated audio gets onto a timeline |

## A typical job

1. Ask for the project path and what "done" looks like. Copy the project to a
   scratch folder; run the round-trip test.
2. Inventory: sequences, bins (mark hidden ones as hidden), media paths, what is
   on each track. Show the user the plan in their terms (sequence and clip
   names, timecodes), not object ids.
3. If new media is involved, have it imported in Premiere and saved first.
4. Dry run, then write to a new file name.
5. Verify from the saved file (see the checklist in
   `references/writing-safely.md`).
6. Ask the user to open it in Premiere, or open it yourself if you have UI
   control, and check one sequence of each kind. Report exactly what was
   checked.
7. Delete scratch copies of the project so Premiere can't reopen one by mistake.

## Optional integrations

The skill works fully without either of these. Set one up only if the user
wants generated music or sound effects.

- **ElevenLabs API**: music beds and sound effects through a REST call with an
  API key.
- **Higgsfield MCP**: music, sound effects and other generated media through a
  connector, no key handling.

Setup steps, prompts that worked and loudness targets are in
`references/optional-music-and-sfx.md`. If neither is configured and the user
asks for music, say so and point them to that file instead of failing silently.

## Scope and limits

- Verified on Premiere Pro 2026 (26.5.x) on macOS. The file format changes
  between major versions: on any other version, the round-trip test and a small
  trial edit come before real work. Open a project with the same Premiere
  version that made it.
- The caption `BinaryHash` algorithm is unknown; regenerated hashes in the same
  shape are accepted by 26.5. If a future build rejects them, fall back to
  importing an SRT per sequence.
- The larger build tools described in the notes (selects to story sequences,
  overlays, UXP ingest and sync panels) are described as techniques, not
  bundled, in this version.
- The transcript import panel's Check and Import were verified in Premiere
  2026 (words and times read back identical). Its backup-before-replace and
  Restore paths have not been exercised in this build: **Unverified**. Use the
  Check button and a two-clip test before a full run.
