#!/usr/bin/env python3
"""
caption_font.py — change the font of every caption in a Premiere .prproj.

Premiere stores the font's PostScript name inside each caption's binary
style blob (Block/FormattedTextData) and inside each caption track's
template style (CaptionDataClipTrack/CaptionDataTemplateStyle). The name is
a length-prefixed, NUL-terminated string padded to 4 bytes. This tool swaps
it in place, which is only possible when old and new names pad to the same
block size (checked; otherwise it refuses). Identical blobs are shared by
BinaryHash, so every element carrying an affected hash is updated together.

Run with the project CLOSED in Premiere. Never overwrites the input unless
--in-place is given (and then a backup path is required).

  python3 caption_font.py PROJECT.prproj --from OldFont-Bold --to NewFont-Bold --dry-run
  python3 caption_font.py PROJECT.prproj --from ... --to ... --out NEW.prproj
  python3 caption_font.py PROJECT.prproj --from ... --to ... --in-place --backup /path/backup.prproj
"""
import argparse, base64, hashlib, os, shutil, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prproj import Proj, blob_hash  # same reader/writer that round-trips byte-identically


def padded_block(s):
    n = 4 + len(s) + 1
    return n + (-n) % 4


def swap_font(raw, old, new):
    """Return the blob with the font string replaced, or None if `old` is absent."""
    needle = struct.pack("<I", len(old)) + old + b"\0"
    i = raw.find(needle)
    if i < 0:
        return None
    bo, bn = padded_block(old), padded_block(new)
    if bo != bn:
        raise SystemExit(f"cannot swap in place: '{old.decode()}' pads to {bo} bytes, '{new.decode()}' to {bn}")
    seg = struct.pack("<I", len(new)) + new + b"\0"
    seg += b"\0" * (bn - len(seg))
    if any(raw[i + 4 + len(old) + 1:i + bo]):
        raise SystemExit("unexpected non-zero padding after the font string")
    return raw[:i] + seg + raw[i + bo:]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--from", dest="old", required=True, help="current PostScript font name, e.g. OldFont-Bold")
    ap.add_argument("--to", dest="new", required=True, help="new PostScript font name, e.g. NewFont-Bold")
    ap.add_argument("--out")
    ap.add_argument("--in-place", action="store_true")
    ap.add_argument("--backup", help="required with --in-place: where to copy the original first")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    old, new = a.old.encode(), a.new.encode()
    if a.in_place and not a.backup and not a.dry_run:
        ap.error("--in-place needs --backup")

    proj = Proj(a.project)
    log = lambda m: print(m, flush=True)

    # 1. every data-bearing element, keyed by hash (captions + track template styles)
    targets = []  # (element, kind)
    for e in proj.root:
        if e.tag == "Block":
            f = e.find("FormattedTextData")
            if f is not None: targets.append((f, "caption"))
        elif e.tag == "CaptionDataClipTrack":
            f = e.find("CaptionDataTemplateStyle")
            if f is not None: targets.append((f, "track style"))
    data_by_hash = {}
    for f, kind in targets:
        t = (f.text or "").strip()
        if t: data_by_hash[f.get("BinaryHash")] = base64.b64decode("".join(t.split()))

    # 2. convert each distinct blob once
    converted = {}   # old hash -> (new raw, new hash)
    untouched = 0
    for h, raw in data_by_hash.items():
        nr = swap_font(raw, old, new)
        if nr is None:
            untouched += 1
            continue
        converted[h] = (nr, blob_hash(nr))

    # 3. apply to every element carrying an affected hash (data-bearing or hash-only)
    counts = {"caption": 0, "track style": 0}
    already = 0
    for f, kind in targets:
        h = f.get("BinaryHash")
        if h in converted:
            nr, nh = converted[h]
            if not a.dry_run:
                if (f.text or "").strip():
                    f.text = base64.b64encode(nr).decode("ascii")
                f.set("BinaryHash", nh)
            counts[kind] += 1
        elif h in data_by_hash and new in data_by_hash[h]:
            already += 1
    log(f"{a.old} -> {a.new}")
    log(f"distinct blobs converted: {len(converted)}  (already using new font or other font: {untouched})")
    log(f"caption items updated: {counts['caption']}  (already on new font: {already})")
    log(f"caption track styles updated: {counts['track style']}")
    if a.dry_run:
        log("dry run: nothing written"); return
    if not converted:
        log("nothing to do"); return

    if a.in_place:
        # copyfile, not copy2: the shared drive's file flags can't be copied
        # onto a local disk (chflags: Operation not permitted) and that must
        # not abort the run. Verify the bytes instead.
        shutil.copyfile(a.project, a.backup)
        if open(a.backup, "rb").read() != open(a.project, "rb").read():
            raise SystemExit("backup does not match the original; aborting")
        log(f"backup verified: {a.backup}")
        tmp = a.project + ".tmp"
        proj.write(tmp)
        os.replace(tmp, a.project)
        out = a.project
    else:
        out = a.out or a.project.replace(".prproj", "") + "_font.prproj"
        proj.write(out)
    log(f"wrote {out}")
    # self-check
    check = Proj(out)
    left = sum(1 for e in check.root if e.tag == "Block" and (lambda f: f is not None and old in base64.b64decode("".join(((f.text or "").strip()).split())))(e.find("FormattedTextData")))
    log(f"post-write: caption blobs still on {a.old}: {left}")


if __name__ == "__main__":
    main()
