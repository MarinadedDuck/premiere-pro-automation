# Transcripts, cutting on words, and audio sync

Measured on an Apple-silicon laptop (M4 Max). Speeds will differ elsewhere.

To just get transcripts onto clips, start with `transcription-setup.md` and
`scripts/transcribe.py`. This file is the background: how the engines behave
and what to do with the words afterwards.

## Local speech-to-text engines

- **parakeet-mlx** (Python ≥ 3.10): `mlx-community/parakeet-tdt-0.6b-v2`
  (English), beam + fp32, about 45× real time. JSON with sentences → tokens
  (start / end / confidence; a word = tokens joined at leading spaces). Best on
  clean English. **Loops on hard, accented or crosstalk audio** ("The The
  The…"). v3 (multilingual) is slower and a bit worse on clean English.
  - With `--chunk-duration 120 --overlap-duration 15` it occasionally re-emits
    a word or two at a chunk seam and a lone "." as a word. Drop words that
    start more than 0.3 s before the previous one.
- **whisper.cpp** (`brew install whisper-cpp`, `whisper-cli`), large-v3:
  17–30× real time with the quantised q5_0 model.
  - Use `-mc 0`. With context carry-over, large-v3 looped one line for minutes
    on 3 of 9 clips.
  - It **invents text over digital silence** ("Subtitles by …", "Thank you."
    every 30 s). Drop words far from any recorded audio.
  - `--vad -vm ggml-silero-v5.1.2.bin` makes it fast and stops inventions over
    silence, but drops quiet off-mic speech (interviewer questions), and
    **returns times on the audio with the silences cut out**: every later word
    is early by the silence so far. Text is fine; re-time through matches with
    another engine, or don't use its times.
  - A comma-list prompt pushes it towards run-on text; a sentence-style prompt
    reads better. Beam search (`-bs 8`) on just the moment a name is spoken
    fixed names that greedy decoding garbled.
  - `-dtw large.v3` left `t_dtw` = −1 with the quantised model.
  - Non-English: interviewees may give their name surname-first and Whisper
    mangles it; match against on-screen graphics. English questions relayed by
    an interpreter come out translated.
- **Canary-Qwen 2.5B** (NeMo `SALM.from_pretrained("nvidia/canary-qwen-2.5b")`,
  runs on MPS, needs `peft` besides `nemo_toolkit[asr]`): ≤ 40 s per piece,
  batches of 8, about 30× real time, text only, little punctuation. Cut pieces
  at the audio's own quiet points, not at another engine's sentences.

### Merging engines

Full run, 53.6 h of timeline over 77 timelines: each engine took 1.1–1.8 h,
0 failures. Merged by family vote:

- One engine alone confirms nothing.
- Parakeet v2 + Whisper: 73 % of words confirmed. + Whisper without VAD: 88 %.
  + Canary: 92.3 % (interviews 96–97 %). A second model of the same family adds
  votes, not confirmations. Canary is the best second family on hard audio.
- Parakeet on the **camera mic** as an extra hypothesis hears the off-lav
  interviewer that the lav misses. Worth doing whenever there is external
  audio.
- Normalise before comparing: joined without spaces (anti-x / anti x, U.S. /
  us), gonna / going to, wanna, kinda, mm-hmm as a filler, one-word glossary
  spellings. Real loops are long (a word 6+ times); 3–5 repeats are usually
  speech. Engines that drop quiet speech must not be allowed to delete words by
  a majority of "nothing".
- Word timings from several engines can share a start time: sort by start
  **only** (stable), or a phrase match fails.
- Build a glossary of names and product terms from the client's own documents
  for spelling.

### Speaker identification without a voice model

Per sentence, each mic's level relative to its own 90th percentile; a
2-component GMM per timeline on lav 1 − lav 2 (who) and on lav − camera (on a
lav or off-mic). Absolute thresholds fail when recorders peak very low; test a
mic as live by its p90 − p10 range (> 15 dB).

## Cutting on transcript word times

- The engines often start the next word at exactly the previous word's end, so
  rounding the out point *up* to a frame pulls in the next word's first frame.
  Cap the out frame at `floor(next word start × fps)`. Losing ≤ 1 frame of the
  last word's tail is inaudible.
- Pads that worked: ≤ 0.25 s before the first word, ≤ 0.40 s after the last,
  never into a neighbour.
- Check by reading each new sequence's text back and printing the words either
  side of every cut.

### When word times are not good enough

Word times are accurate to about ±0.1–0.2 s. A fixed pad let in stray words
("um which", "…and"); an energy valley alone clipped soft onsets. What worked
for ad-length cuts:

1. Transcribe each candidate piece on its own and check its first and last
   word.
2. Search candidate frames ±10 per edge with 2.5 s clips; keep the quietest
   accepted frame.
3. Edges where a short clip and the whole piece disagree get a whole-piece
   search.
4. Scan for a burst (silence ≥ 2 frames, then a sound before the out): it found
   one-frame onsets the engine didn't report. Most flags are ordinary pauses,
   so check each against the word it falls on.

## Paper edits

- **Timecode ranges in a paper edit are loose** (a 21 s range for 8 s of quoted
  words). The quote text is the spec.
- Split each quote at "…", align every fragment to the words near the given
  timecode (difflib), lift the gaps between fragments, snap to words, and keep
  everything else inside a fragment. List stumbles for the editor's review
  instead of cutting them.
- A placeholder such as "[Presenter]" means extend back to the sentence start.
- Put the paper edit's end-card text on a duration marker at the end of each
  cut.

## Tightening an interview

- Engines drop most "um"s, so judge pauses on the speaker's own mic: 20 ms RMS
  in the gap (word edges ± 80 ms) against the select's p90 speech level.
  - Sound ≥ 0.25 s within 10 dB of speech = an untranscribed "um" → cut to
    0.30 s.
  - Silent ≥ 1.0 s → tighten to 0.50 s.
  - Repeated words (not across `,.?!`, so "very, very" stays) and tagged
    fillers are cut from the frame *before* the word.
- A looser threshold (0.18 s / 18 dB) flagged breaths and room tone as "um"
  everywhere.
- Typical result: 3–10 cuts and 11–17 shots per 2–3.5 minute film.

## Audio sync

- A single 30 s waveform refine with a low normalised cross-correlation
  (< 0.15) can lock onto the wrong peak. Re-measure every offset in 2–3
  separate windows and use the median only where they agree (in 446 pairs this
  found 2 wrong offsets, one by 0.57 s).
- Clock drift between cameras and recorders is a few ppm (0.4–2 ppm measured).
  Place each clip at its mid-take offset and camera takes stay within about a
  frame at their ends. Place picture against the external audio at its own
  moment: a long recorder file drifts against the cameras.
- Unjammed time-of-day timecode on two camera bodies can be tens of seconds
  apart. Sync by audio.
- **Wind on a camera mic** hides a clip from a loudness-envelope matcher, but
  not from a band-passed **waveform** correlation above 1 kHz (1–4 / 2–7 /
  4–7.5 kHz at 16 kHz). Accept only a lag that repeats across windows; a
  repeating sound (machinery) can give a second candidate lag.
- In a lip-sync check by eye, errors of 11–29 frames went unnoticed in shots
  with no talking face. Measure those instead of trusting the look.
- A **video-call cloud recording** has two valid alignments to the room: its
  audio holds both voices with the call's round trip between them (158 ms
  measured). Line it up on the remote side's voice and use the room audio for
  the local speaker.
- A camera recorded upside down needs Motion › Rotation 180 on its timeline
  items. Check a mid-clip frame of every camera before building.
- For multi-camera sync timelines, "fill" scaling (no black, no lower track
  showing) is usually what editors want.
