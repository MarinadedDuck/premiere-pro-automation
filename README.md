# Premiere Pro Automation: a skill for Claude

**Version 1.1.1** · Made by Kevin Luttman · kevin@casestudycreative.ca

A skill that teaches Claude how to automate Adobe Premiere Pro: batch edits
across many sequences, splitting and duplicating timelines, swapping graphics,
rewriting captions, copying effects, relinking media, transcribing footage, and
building cuts from transcripts, by editing the saved project file and by scripting Premiere.

Verified on Premiere Pro 2026 (26.5.x) on macOS.

## What you need

- Claude Code or the Claude desktop app (a plan that supports skills).
- Python 3.9 or later (already on a Mac with the Xcode command line tools).
  The bundled scripts use only the standard library.
- Adobe Premiere Pro 2026.
- For transcription: ffmpeg and whisper.cpp (free, local). See
  `references/transcription-setup.md`.
- Optional: an ElevenLabs API key or the Higgsfield connector, for generated
  music and sound effects. See `references/optional-music-and-sfx.md`.

## Install

### Claude Code

Clone this repository into your skills folder:

```bash
git clone https://github.com/MarinadedDuck/premiere-pro-automation.git ~/.claude/skills/premiere-pro-automation
```

Start a new session. To update later:

```bash
git -C ~/.claude/skills/premiere-pro-automation pull
```

### Claude desktop app or claude.ai

Download this repository as a ZIP, then in Claude go to Settings ›
Capabilities › Skills and upload the ZIP. To update, upload the new ZIP.

## Use

Ask in plain language, and give the project's path. For example:

- "Split the All Interviews sequence in this project into one sequence per
  title graphic."
- "Make 4K copies of every sequence in the Finals bin."
- "Copy the blur and dissolve from the 16x9 master to all the other ratios."
- "This project needs to open from the new drive. Relink it."
- "Change every caption to this font."
- "Transcribe everything on the Interviews sequence and put the transcripts
  on the clips."

Claude will work on a copy, show you what it plans to change, write a new
project file next to yours, and tell you what it checked.

## Ground rules the skill follows

- Your original project is never overwritten.
- Premiere must be closed while a project file is being edited.
- New media has to be imported in Premiere before a script can use it.
- Results are reported as "verified from the file" or "verified in Premiere";
  open the result and check it before you delete anything.

## What's inside

```
SKILL.md        entry point Claude reads first
references/     topic notes (file format, safe writing, sequence editing,
                captions, audio, UXP API, transcription setup, transcripts and
                sync, Resolve round trips, driving the UI, optional music and sound effects)
scripts/        Python tools (run any with --help)
panels/         UXP panel that imports transcripts onto clips in Premiere
templates/      Premiere-written XML snippets used as templates
CHANGELOG.md    version history
```

## Support

Questions, problems, or a job this doesn't cover: kevin@casestudycreative.ca.
Include your Premiere version and, if you can, a copy of the project file
(without media).

© 2026 Kevin Luttman. Released under the MIT licence (see `LICENSE`).
