#!/usr/bin/env python3
"""
transcribe.py - transcribe media with a local speech engine and write
transcripts Premiere can import onto the clips.

For every media file it: extracts the audio (ffmpeg, 16 kHz mono), runs the
engine, and writes
  <out>/clips/<name>.json   Adobe transcript JSON (the format Premiere's
                            Transcript.importFromJSON takes). Times are seconds
                            from the file's first audio sample, so the words
                            stay right on any timeline the clip is used on.
  <out>/text/<name>.txt     the same words as readable, timecoded text
  <out>/import_jobs.json    the list the "Transcript Import" panel reads

What to transcribe (give one):
  FILE [FILE ...]                      media files
  --project P.prproj --sequence NAME   every media file used on that sequence
  --project P.prproj                   every media file used on any sequence

Engines (--engine):
  whisper    whisper.cpp large-v3 (default). Best spelling and punctuation.
  parakeet   Parakeet TDT 0.6B v2 through parakeet-mlx (Apple silicon,
             English). Best word times; keeps "um".
  both       Whisper's words with Parakeet's times where the two agree.
             Words only Whisper heard keep Whisper's time and are marked
             low confidence.

Setup is in references/transcription-setup.md. Nothing here touches a
Premiere project: --project only reads it.

  python3 transcribe.py interview.mov --out-dir transcripts
  python3 transcribe.py --project Film.prproj --sequence "Interviews" --out-dir transcripts \\
      --prompt "An interview with Jane Doe, founder of Acme Robotics."
  python3 transcribe.py --check transcripts/clips/interview.json
"""
import argparse, difflib, hashlib, json, os, re, shlex, shutil, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SPEAKER = "00000000-0000-4000-8000-000000000000"   # no diarisation: one placeholder speaker (UUID v4 shape)
LOCALES = {"en": "en-us", "fr": "fr-fr", "es": "es-es", "de": "de-de", "it": "it-it", "pt": "pt-br", "nl": "nl-nl",
           "ja": "ja-jp", "ko": "ko-kr", "zh": "zh-cn", "sv": "sv-se", "da": "da-dk", "no": "nb-no"}
WHISPER_MODELS = ["ggml-large-v3.bin", "ggml-large-v3-q5_0.bin", "ggml-large-v3-turbo.bin"]
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3.bin"


def die(msg):
    raise SystemExit("transcribe.py: " + msg)


def need(tool, hint):
    if not shutil.which(tool):
        die(f"'{tool}' not found. {hint} (see references/transcription-setup.md)")


# ------------------------------------------------------------------ audio
def audio_streams(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index,channels",
                        "-of", "json", path], capture_output=True, text=True)
    try:
        return json.loads(r.stdout or "{}").get("streams", [])
    except ValueError:
        return []


def extract_audio(path, wav, stream):
    """16 kHz mono 16-bit WAV of one audio stream (all its channels mixed), from the file's first sample."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-map", f"0:a:{stream}", "-vn", "-ac", "1", "-ar", "16000",
                    "-c:a", "pcm_s16le", wav], check=True)


def digital_silences(wav, min_len=2.0, floor_db=-70):
    """[(start, end)] stretches with no recorded audio. Whisper invents text over these."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", wav, "-af", f"silencedetect=noise={floor_db}dB:d={min_len}",
                        "-f", "null", "-"], capture_output=True, text=True)
    out, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end: (-?[\d.]+)", line)
        if m and start is not None:
            out.append((start, float(m.group(1))))
            start = None
    if start is not None:
        out.append((start, 1e12))
    return out


def duration_of(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


# ------------------------------------------------------------------ words
def word(text, start, end, conf=1.0):
    return {"confidence": round(max(0.0, min(1.0, conf)), 3), "duration": round(max(0.0, end - start), 3),
            "eos": bool(re.search(r"[.?!][\"')\]]?$", text)), "start": round(max(0.0, start), 3), "tags": [],
            "text": text, "type": "word"}


def segments_of(words, locale, max_gap=1.5, max_words=60):
    """Group a flat word list into segments: a new one after a sentence end, a long pause, or max_words."""
    segs, cur = [], []
    for w in words:
        if cur and (cur[-1]["eos"] or w["start"] - (cur[-1]["start"] + cur[-1]["duration"]) > max_gap or len(cur) >= max_words):
            segs.append(cur)
            cur = []
        cur.append(w)
    if cur:
        segs.append(cur)
    return [{"duration": round(s[-1]["start"] + s[-1]["duration"] - s[0]["start"], 3), "language": locale,
             "speaker": SPEAKER, "start": s[0]["start"], "words": s} for s in segs]


def document(words, locale):
    return {"language": locale, "segments": segments_of(words, locale), "speakers": [{"id": SPEAKER, "name": "Speaker"}]}


def norm(t):
    return re.sub(r"[^a-z0-9']+", "", t.lower().replace("’", "'"))


def drop_over_silence(words, silences):
    if not silences:
        return words, 0
    keep = []
    for w in words:
        mid = w["start"] + w["duration"] / 2
        if not any(a + 0.2 <= mid <= b - 0.2 for a, b in silences):
            keep.append(w)
    return keep, len(words) - len(keep)


def drop_loops(words, run=6):
    """A word repeated 6+ times in a row is an engine loop, not speech: keep the first."""
    out, dropped, i = [], 0, 0
    while i < len(words):
        j = i
        while j + 1 < len(words) and norm(words[j + 1]["text"]) == norm(words[i]["text"]) and norm(words[i]["text"]):
            j += 1
        if j - i + 1 >= run:
            out.append(words[i]); dropped += j - i
        else:
            out.extend(words[i:j + 1])
        i = j + 1
    return out, dropped


# ---------------------------------------------------------------- whisper
def find_model(arg):
    cands = [arg] if arg else []
    if os.environ.get("WHISPER_MODEL"):
        cands.append(os.environ["WHISPER_MODEL"])
    for d in ("~/whisper-models", "~/.cache/whisper.cpp", "/opt/homebrew/share/whisper-cpp", "/usr/local/share/whisper-cpp"):
        cands += [os.path.join(os.path.expanduser(d), m) for m in WHISPER_MODELS]
    for c in cands:
        if c and os.path.isfile(os.path.expanduser(c)):
            return os.path.expanduser(c)
    die("no Whisper model found. Download one, for example:\n"
        f"  mkdir -p ~/whisper-models && curl -L -o ~/whisper-models/ggml-large-v3.bin {MODEL_URL}\n"
        "or pass --model PATH (or set WHISPER_MODEL).")


def whisper_words(raw):
    """whisper.cpp -ojf JSON -> flat word list. Words = tokens joined at leading spaces; times from token offsets."""
    words = []
    for s in raw.get("transcription", []):
        cur = None
        for tok in s.get("tokens", []):
            t = tok.get("text", "")
            if t.startswith("[_") or t.startswith("<|") or not t.strip():
                continue
            t0, t1 = tok["offsets"]["from"] / 1000, tok["offsets"]["to"] / 1000
            p = float(tok.get("p", 1.0))
            starts_word = t.startswith(" ") or (cur is not None and cur["text"] and
                                                not re.search(r"[\w']$", cur["text"]) and re.match(r"\w", t))
            if cur is None or starts_word:
                cur = {"text": t.strip(), "start": t0, "end": t1, "p": [p]}
                words.append(cur)
            else:
                cur["text"] += t
                cur["end"] = max(cur["end"], t1)
                if re.search(r"\w", t):
                    cur["p"].append(p)                    # punctuation tokens don't count towards confidence
    return [word(w["text"], w["start"], w["end"], min(w["p"])) for w in words if w["text"]]


def run_whisper(wav, a, tmp):
    need("whisper-cli", "Install whisper.cpp: brew install whisper-cpp")
    base = os.path.join(tmp, "whisper")
    cmd = ["whisper-cli", "-m", a.model_path, "-l", a.language, "-t", str(a.threads), "-np", "-ojf", "-of", base, "-f", wav,
           "-mc", "0", "-bs", "5", "-bo", "5"]            # -mc 0: with context carry-over large-v3 loops
    if a.prompt:
        cmd += ["--prompt", a.prompt]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0 or not os.path.exists(base + ".json"):
        die("whisper-cli failed:\n" + (r.stderr or "")[-1500:])
    with open(base + ".json", encoding="utf-8", errors="replace") as f:
        return whisper_words(json.load(f))


# --------------------------------------------------------------- parakeet
def run_parakeet(wav, a, tmp):
    cmd = shlex.split(a.parakeet_cmd)
    need(cmd[0], "Install parakeet-mlx: pipx install parakeet-mlx")
    out = os.path.join(tmp, "parakeet")
    os.makedirs(out, exist_ok=True)
    r = subprocess.run(cmd + [wav, "--model", a.parakeet_model, "--decoding", "beam", "--fp32", "--chunk-duration", "120",
                              "--overlap-duration", "15", "--output-format", "json", "--output-dir", out],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    files = [f for f in os.listdir(out) if f.endswith(".json")]
    if r.returncode != 0 or not files:
        die("parakeet-mlx failed:\n" + (r.stderr or "")[-1500:])
    with open(os.path.join(out, files[0]), encoding="utf-8") as f:
        raw = json.load(f)
    words = []
    for s in raw.get("sentences", []):
        cur = None
        for tok in s.get("tokens", []):
            t = tok["text"]
            if cur is None or t.startswith(" "):
                cur = {"text": t.strip(), "start": tok["start"], "end": tok["end"], "c": [tok.get("confidence", 1.0)]}
                words.append(cur)
            else:
                cur["text"] += t
                cur["end"] = tok["end"]
                cur["c"].append(tok.get("confidence", 1.0))
    out_words, last = [], -1.0
    for w in words:
        if not w["text"] or w["text"] == ".":             # a lone "." appears at chunk seams
            continue
        if w["start"] < last - 0.3:                       # a word re-emitted at a chunk seam
            continue
        out_words.append(word(w["text"], w["start"], w["end"], min(w["c"])))
        last = w["start"]
    return out_words


# ------------------------------------------------------------------ merge
def merge(whisper, parakeet):
    """Whisper's text, Parakeet's times where both heard the same word. Returns (words, agreed)."""
    a = [norm(w["text"]) for w in whisper]
    b = [norm(w["text"]) for w in parakeet]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out, agreed = [dict(w) for w in whisper], 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                pw = parakeet[j1 + k]
                out[i1 + k]["start"], out[i1 + k]["duration"] = pw["start"], pw["duration"]
                out[i1 + k]["confidence"] = round(max(out[i1 + k]["confidence"], 0.9), 3)
                agreed += 1
        else:
            for k in range(i1, i2):
                out[k]["confidence"] = round(min(out[k]["confidence"], 0.5), 3)
    # times must not run backwards after mixing two clocks
    for k in range(1, len(out)):
        if out[k]["start"] < out[k - 1]["start"]:
            out[k]["start"] = out[k - 1]["start"]
    return out, agreed


# ------------------------------------------------------------------ check
WORD_KEYS = {"confidence", "duration", "eos", "start", "tags", "text", "type"}
SEG_KEYS = {"duration", "language", "speaker", "start", "words"}


def check_document(doc):
    """Problems that make Premiere refuse a transcript (Adobe's spec allows no extra keys at any level)."""
    bad = []
    if set(doc) != {"language", "segments", "speakers"}:
        bad.append(f"top-level keys must be language/segments/speakers, found {sorted(doc)}")
    ids = set()
    for sp in doc.get("speakers", []):
        if set(sp) != {"id", "name"}:
            bad.append(f"speaker keys {sorted(sp)}")
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", str(sp.get("id", ""))):
            bad.append(f"speaker id is not a UUID v4: {sp.get('id')}")
        ids.add(sp.get("id"))
    last = -1.0
    for i, s in enumerate(doc.get("segments", [])):
        if set(s) != SEG_KEYS:
            bad.append(f"segment {i} keys {sorted(s)}")
        if s.get("speaker") not in ids:
            bad.append(f"segment {i} speaker not in speakers")
        for w in s.get("words", []):
            if set(w) != WORD_KEYS:
                bad.append(f"segment {i} word keys {sorted(w)}"); break
            if w["type"] not in ("word", "punctuation"):
                bad.append(f"segment {i} word type {w['type']}"); break
            if w["start"] < last - 1e-6:
                bad.append(f"segment {i}: word '{w['text']}' at {w['start']} starts before the previous word"); break
            last = w["start"]
    return bad


# ---------------------------------------------------------------- project
def media_from_project(path, sequence):
    from prproj import Proj
    proj = Proj(path)
    seqs = [s for s in proj.sequences() if sequence is None or s.findtext("Name") == sequence]
    if sequence is not None and len(seqs) != 1:
        die(f"{len(seqs)} sequences named {sequence!r} in the project (need exactly 1)")
    paths = []
    for seq in seqs:
        for tg in seq.findall("TrackGroups/TrackGroup/Second"):
            grp = proj.get(tg)
            if grp is None:
                continue
            for tr in grp.findall("TrackGroup/Tracks/Track"):
                t = proj.get(tr)
                items = t.find("ClipTrack/ClipItems/TrackItems") if t is not None else None
                for it in (items if items is not None else []):
                    ti = proj.get(it)
                    cti = ti.find("ClipTrackItem") if ti is not None else None
                    sub = proj.get(cti.find("SubClip")) if cti is not None else None
                    clip = proj.get(sub.find("Clip")) if sub is not None else None
                    src = proj.get(clip.find("Clip/Source")) if clip is not None else None
                    p = proj.media_path_of_source(src) if src is not None else None
                    if p and os.path.isabs(p) and p not in paths:   # synthetic media (bars, graphics) has no file path
                        paths.append(p)
    return paths


# ------------------------------------------------------------------- main
def tc(t):
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{t % 60:06.3f}"


def safe_name(path, taken):
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.splitext(os.path.basename(path))[0]).strip("_") or "clip"
    name = base
    if name in taken:                                     # camera file names repeat across cards
        name = f"{base}_{hashlib.md5(path.encode()).hexdigest()[:6]}"
    taken.add(name)
    return name


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("media", nargs="*", help="media files to transcribe")
    ap.add_argument("--project", help="read the media list from this .prproj (read-only)")
    ap.add_argument("--sequence", help="with --project: only media used on this sequence")
    ap.add_argument("--out-dir", help="folder for the transcripts (required unless --check)")
    ap.add_argument("--engine", choices=["whisper", "parakeet", "both"], default="whisper")
    ap.add_argument("--language", default="en", help="spoken language, ISO 639-1 (default en)")
    ap.add_argument("--locale", help="language tag written into the transcript, e.g. en-us, fr-ca (default: from --language)")
    ap.add_argument("--prompt", help="one or two plain sentences naming the people, companies and terms (improves spelling)")
    ap.add_argument("--model", help="Whisper ggml model file (default: ~/whisper-models/ggml-large-v3.bin, or $WHISPER_MODEL)")
    ap.add_argument("--parakeet-cmd", default="parakeet-mlx", help="how to run parakeet-mlx (default: parakeet-mlx on PATH)")
    ap.add_argument("--parakeet-model", default="mlx-community/parakeet-tdt-0.6b-v2")
    ap.add_argument("--audio-stream", type=int, default=0, help="which audio stream of each file to use (default 0, the first)")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--force", action="store_true", help="redo files that already have a transcript in --out-dir")
    ap.add_argument("--check", metavar="JSON", help="only check a transcript file against Premiere's format and exit")
    a = ap.parse_args()

    if a.check:
        with open(a.check, encoding="utf-8") as f:
            bad = check_document(json.load(f))
        print("\n".join(bad) if bad else "ok: valid for Premiere's transcript import")
        sys.exit(1 if bad else 0)

    if not a.out_dir:
        die("--out-dir is required")
    if a.engine != "whisper" and a.language != "en" and a.parakeet_model.endswith("-v2"):
        die("Parakeet v2 is English only. Use --engine whisper, or --parakeet-model mlx-community/parakeet-tdt-0.6b-v3.")
    need("ffmpeg", "Install ffmpeg: brew install ffmpeg")
    need("ffprobe", "Install ffmpeg: brew install ffmpeg")
    if a.engine in ("whisper", "both"):
        need("whisper-cli", "Install whisper.cpp: brew install whisper-cpp")
        a.model_path = find_model(a.model)
    if a.engine in ("parakeet", "both"):
        need(shlex.split(a.parakeet_cmd)[0], "Install parakeet-mlx: pipx install parakeet-mlx")
    locale = a.locale or LOCALES.get(a.language, a.language)

    paths = [os.path.abspath(p) for p in a.media]
    if a.project:
        paths += media_from_project(a.project, a.sequence)
    elif a.sequence:
        die("--sequence needs --project")
    if not paths:
        die("nothing to transcribe: give media files or --project")

    clips_dir, text_dir = os.path.join(a.out_dir, "clips"), os.path.join(a.out_dir, "text")
    os.makedirs(clips_dir, exist_ok=True)
    os.makedirs(text_dir, exist_ok=True)
    jobs_path = os.path.join(a.out_dir, "import_jobs.json")
    jobs = {}
    if os.path.exists(jobs_path):
        with open(jobs_path, encoding="utf-8") as f:
            jobs = {c["path"]: c for c in json.load(f).get("clips", [])}
    taken = {os.path.splitext(c["file"])[0] for c in jobs.values()}

    done = skipped = failed = 0
    for n, path in enumerate(dict.fromkeys(paths), 1):
        label = f"[{n}/{len(set(paths))}] {os.path.basename(path)}"
        if path in jobs and not a.force and os.path.exists(os.path.join(clips_dir, jobs[path]["file"])):
            print(f"{label}: already transcribed, skipped (--force redoes it)", flush=True); skipped += 1; continue
        if not os.path.isfile(path):
            print(f"{label}: file not found, skipped: {path}", flush=True); failed += 1; continue
        streams = audio_streams(path)
        if len(streams) <= a.audio_stream:
            print(f"{label}: no audio stream {a.audio_stream}, skipped", flush=True); skipped += 1; continue
        t0 = time.time()
        tmp = tempfile.mkdtemp(prefix="transcribe_")
        try:
            wav = os.path.join(tmp, "audio.wav")
            extract_audio(path, wav, a.audio_stream)
            dur = duration_of(wav)
            notes = []
            if a.engine == "whisper":
                words = run_whisper(wav, a, tmp)
            elif a.engine == "parakeet":
                words = run_parakeet(wav, a, tmp)
            else:
                ww, pw = run_whisper(wav, a, tmp), run_parakeet(wav, a, tmp)
                words, agreed = merge(ww, pw)
                notes.append(f"{agreed}/{len(ww)} words confirmed by both engines")
            words, n_sil = drop_over_silence(words, digital_silences(wav))
            words, n_loop = drop_loops(words)
            if n_sil:
                notes.append(f"{n_sil} words over digital silence dropped")
            if n_loop:
                notes.append(f"{n_loop} looped repeats dropped")
            words = [w for w in words if w["start"] <= dur + 0.5]
            doc = document(words, locale)
            bad = check_document(doc)
            if bad:
                raise RuntimeError("built an invalid transcript: " + "; ".join(bad[:3]))
            name = jobs[path]["file"][:-5] if path in jobs else safe_name(path, taken)
            with open(os.path.join(clips_dir, name + ".json"), "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False)
            with open(os.path.join(text_dir, name + ".txt"), "w", encoding="utf-8") as f:
                f.write(f"{os.path.basename(path)}\n{path}\n\n")
                for s in doc["segments"]:
                    f.write(f"[{tc(s['start'])}]  " + " ".join(w["text"] for w in s["words"]) + "\n")
            jobs[path] = {"path": path, "name": os.path.basename(path), "file": name + ".json", "words": len(words),
                          "dur_s": round(dur, 2), "engine": a.engine}
            done += 1
            speed = dur / max(0.1, time.time() - t0)
            print(f"{label}: {len(words)} words, {dur / 60:.1f} min of audio at {speed:.0f}x real time"
                  + (" (" + "; ".join(notes) + ")" if notes else ""), flush=True)
        except Exception as e:                            # one bad file must not stop a long run
            failed += 1
            print(f"{label}: FAILED {e}", flush=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        with open(jobs_path, "w", encoding="utf-8") as f:
            json.dump({"written": time.strftime("%Y-%m-%dT%H:%M:%S"), "project": os.path.basename(a.project) if a.project else None,
                       "clips": list(jobs.values())}, f, ensure_ascii=False, indent=1)
    print(f"{done} transcribed, {skipped} skipped, {failed} failed. Import list: {jobs_path}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
