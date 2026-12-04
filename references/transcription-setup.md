# The transcription step

Local speech-to-text for footage, with the transcripts put onto the clips in
Premiere so they show in the Text panel of any sequence that uses those clips.
Nothing is uploaded: the engines run on this machine.

Two parts:

1. `scripts/transcribe.py` (outside Premiere): audio → words → Adobe
   transcript JSON, one file per media file.
2. `panels/transcript-import/` (inside Premiere): imports those files onto the
   clips. This part has to run in Premiere; the project file alone can't take a
   transcript.

Premiere has its own Speech to Text. Use this step instead when you want it
unattended over many clips, want names and terms spelled from a prompt, want a
second engine's opinion, or need the words as files for cutting.

## One-time setup

### Required: ffmpeg and whisper.cpp

```bash
brew install ffmpeg whisper-cpp
```

Download a Whisper model (about 3 GB, once):

```bash
mkdir -p ~/whisper-models && curl -L -o ~/whisper-models/ggml-large-v3.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3.bin
```

`transcribe.py` looks in `~/whisper-models/` for `ggml-large-v3.bin`, then
`ggml-large-v3-q5_0.bin` (a smaller quantised model, roughly a third of the
size, a little less accurate). Any other location: pass `--model PATH` or set
`WHISPER_MODEL`. A file download needs the user's go-ahead: say what it is and
how big before fetching it.

### Optional: Parakeet (Apple silicon, English)

More precise word times than Whisper, and it keeps "um"s. Needs Python 3.10+.

```bash
pipx install parakeet-mlx
```

The model downloads itself on first use. If `parakeet-mlx` isn't on the PATH
(for example it lives in a virtual environment), pass the full command with
`--parakeet-cmd`.

### Optional: UXP Developer Tool

Needed to load the import panel. Install "UXP Developer Tools" from the
Creative Cloud app (under Apps), and in Premiere enable Settings › Plugins ›
"Enable developer mode" if the tool asks for it.

## Running it

Transcribe files, or let it read the media list from a saved project (read
only):

```bash
python3 scripts/transcribe.py --project Film.prproj --sequence "Interviews" --out-dir transcripts
```

Useful options:

- `--prompt "An interview with Jane Doe, founder of Acme Robotics, about the
  Model 7."` One or two plain sentences naming people, companies and terms.
  A sentence reads better than a comma list.
- `--engine whisper` (default), `parakeet`, or `both`. `both` keeps Whisper's
  words and takes Parakeet's times wherever the two agree; words only Whisper
  heard are marked low confidence (0.5 or less), so they are easy to find for
  review.
- `--language fr --locale fr-ca` for other languages (Whisper only, or
  Parakeet with `--parakeet-model mlx-community/parakeet-tdt-0.6b-v3`).
- `--audio-stream 1` when the wanted sound is on the file's second audio
  stream. All channels of the chosen stream are mixed to mono.
- `--force` redoes files already done. Without it a rerun picks up where it
  stopped.

What it writes in `--out-dir`:

| Path | What |
|---|---|
| `clips/<name>.json` | Adobe transcript JSON, times in seconds from the file's first audio sample |
| `text/<name>.txt` | The same words as timecoded text, for reading |
| `import_jobs.json` | The list the panel reads: media path, name, file, word count |

What it does to protect quality:

- Whisper runs with `-mc 0` (no context carry-over, which otherwise loops) and
  **without** VAD, because VAD returns times with the silences cut out.
- Words over digital silence (2 s or more with no recorded audio) are dropped:
  Whisper invents text there.
- A word repeated 6 or more times in a row is treated as an engine loop and
  collapsed.
- Every transcript is checked against Premiere's format before it is written
  (`--check FILE` runs the same check on any file).

Speed on an M4 Max: Whisper large-v3 about 17–30× real time on long files,
Parakeet about 45×. Short files run slower because of model load time.

## Importing into Premiere

1. Open the project in Premiere. Only one custom panel loaded per Premiere
   session.
2. In UXP Developer Tool: Add Plugin → choose
   `panels/transcript-import/manifest.json` → Load. The panel opens as a
   floating window.
3. Paste the full path of the transcripts folder (the `--out-dir`) and press
   **Load import list**.
4. **Check (no changes)**: reports clips not in the project and clips that
   already carry a transcript.
5. **Import**. It saves the project, keeps a copy in
   `project_snapshots/`, backs up any existing transcript to `backup/`,
   imports, reads each one back and compares word counts and times, then saves.
   A report lands in `reports/`.
6. Open a sequence and look at the Text panel. Don't press Undo during or
   after the run (transcript and metadata actions can break undo).

**Restore backups** puts the previous transcripts back.

Clips are matched by full media path, so the project must point at the same
files that were transcribed. After relinking to another drive, rerun
`transcribe.py` with `--project` on the relinked project or edit the paths in
`import_jobs.json`.

## Limits and status

- Verified here: `transcribe.py` with Whisper, Parakeet and both, on files and
  on a project's sequence, with the output passing the format check.
- Verified in Premiere 2026: the panel's Load, Check and Import. Four clips
  with no transcript were found by path, the project was saved and snapshotted,
  and every word read back with identical times (0 ms difference), then the
  project saved.
- **Unverified:** backing up an existing transcript before replacing it, and
  Restore backups. The test clips had no earlier transcript, so those paths did
  not run. They are unchanged from a panel that did this in Premiere 26.5. Run
  Check and a two-clip test first on a real project.
- One speaker label ("Speaker") for everything: no speaker identification.
  See `transcripts-and-sync.md` for a mic-level method.
- A clip holds one transcript. Importing replaces what was there (after the
  backup).
- Multi-engine voting beyond two engines, review pages and filler tagging are
  described in `transcripts-and-sync.md` and not bundled.
