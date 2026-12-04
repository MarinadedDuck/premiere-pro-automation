# Optional: generated music and sound effects

The skill works without this. Set up one of the two options below only if you
want Claude to generate music beds or sound effects for a timeline. You can set
up both; they don't conflict.

| | ElevenLabs API | Higgsfield MCP |
|---|---|---|
| How Claude reaches it | A REST call with your API key | A connector added to Claude |
| Setup | Create a key, store it in an environment variable | Add the connector, sign in |
| Good for | Music beds to an exact length, sound effects | Music, sound effects and other generated media from one account |
| Status in this skill | Music beds verified end to end. Sound effects from ElevenLabs' documentation, **unverified here** | Setup documented; the audio workflow is **unverified here** |

Whichever you use, the last step is the same: **generated audio must be
imported in Premiere and the project saved before a script can place it on a
timeline** (see "Getting it onto a timeline" below).

---

## Option A: ElevenLabs API

### Setup

1. Create an account at elevenlabs.io on a plan that includes API access for
   music.
2. In your ElevenLabs profile, create an API key.
3. Store the key where Claude can read it without it being pasted into the
   chat. Either:
   - an environment variable in your shell profile:

     ```bash
     export ELEVENLABS_API_KEY="your-key-here"
     ```

   - or a `.env.local` file in the folder you run Claude from, containing
     `ELEVENLABS_API_KEY=your-key-here`. Keep that file out of version control.
4. Tell Claude which of the two you used. Claude must never print the key, put
   it in a file it hands over, or commit it.

### Music beds (verified)

```
POST https://api.elevenlabs.io/v1/music?output_format=mp3_48000_320
Header: xi-api-key: <key>
JSON:   {"prompt": "...", "music_length_ms": 210000, "model_id": "music_v2_5", "force_instrumental": true}
```

The MP3 comes back in the response body. `music_length_ms` accepts 3 000 to
600 000. Four beds of about 3.5 minutes took about 1.5 minutes in total.

What was learned:

- **One request at a time.** Three in parallel returned HTTP 429 after two. Run
  them in sequence with a back-off.
- **Length is not always honoured.** 4 of 10 beds came back 10–20 s short.
  Regenerate with a little more length and "the piece must run the full N
  seconds" in the prompt (all 4 then came back at length). Always measure the
  returned file.
- Output is a full mix, between −12.7 and −18 LUFS integrated, peaks near
  −0.1 dBFS. **Set each bed's gain to a loudness target, not one flat dB.**
  About −34 LUFS under dialogue worked (roughly 20 dB of ducking).
- Convert to 48 kHz 24-bit WAV for Premiere.
- Let a bed end on its own ending: if it is longer than the film plus about
  8 s, start that much into the bed so the ending lands about 8 s after the
  last word.
- Keep the prompts next to the files (`prompts.json`) so a bed can be
  regenerated.

### Sound effects (from ElevenLabs' documentation; unverified here)

```
POST https://api.elevenlabs.io/v1/sound-generation
Header: xi-api-key: <key>
JSON:   {"text": "short description of the sound", "duration_seconds": 3, "prompt_influence": 0.3}
```

Check the current ElevenLabs API reference before relying on this; endpoints
and model ids change.

---

## Option B: Higgsfield MCP

### Setup

1. Create a Higgsfield account with credits.
2. Add the Higgsfield connector to Claude by following the steps at
   https://higgsfield.ai/mcp?tab=claude (in Claude: Settings › Connectors, add
   the Higgsfield connector, then sign in when asked). In Claude Code, the
   connector shows up under `/mcp` once added; authorise it there.
3. Start a new conversation so the tools load.

No key is handled by you or by Claude; the connector signs in through your
browser.

### Using it

- Ask Claude to check the credit balance and list the available audio models
  first. Model names and costs change, so Claude should read them from the
  connector rather than assume.
- Ask for music or a sound effect with the length and mood you want. For a
  music bed, give the film's length and say it must be instrumental and run the
  full duration.
- Download the result into your project's audio folder as WAV (convert to
  48 kHz 24-bit if it arrives as MP3).
- The loudness and placement advice under Option A applies to any generated
  bed: measure the length, set gain by loudness target, let it end on its own
  ending.

The exact tool names and audio options depend on the connector version.
Claude should inspect the connector's tools at the start of the job. This path
has not been run end to end with this skill: **unverified**.

---

## Getting it onto a timeline

1. Save the audio files in the project's media folder.
2. Import them in Premiere (File › Import, or a UXP `project.importFiles`
   call), save the project and close it.
3. Claude then adds the bed by editing the saved project: a new "Music" audio
   track, the clip placed and trimmed, its gain set from the loudness target.
   See `audio.md` ("Adding an audio track", "Clip volume") and
   `sequence-editing.md`.
4. If a bed is not in the project yet, the build should skip it and say so, not
   fail.

Music fades by keyframed clip volume have not been built; beds play to their
own endings.
