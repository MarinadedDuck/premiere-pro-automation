#!/usr/bin/env python3
"""
relink_project.py - copy a closed .prproj and point the media it uses at
another folder or drive. Never touches the input.

Every media file under --src is mapped to the same relative path under --dst.
With --ext, a file that is missing at the target is also looked for under the
given extensions (e.g. camera originals .mxf relinked to .mov encodes).

Per Media object it rewrites: ActualMediaFilePath, FilePath, both RelativePath
(relative to the new project's folder), Title (the file name) and
CCFileModTime (the new file's). Clip names in the project stay as they are.
The project's "last known location" settings follow the copy. Refuses if a
target file is missing or if any old-root path is left in the file.

Before relinking to re-encoded media, check the encodes match the originals
(ffprobe): frame size, frame rate, frame count, start timecode and audio
channel count. A container change alone (MXF -> MOV) needs only the paths.

  python3 relink_project.py IN.prproj OUT.prproj --src /Volumes/OldDrive/Job --dst /Volumes/NewDrive/Job \\
      [--ext .mov --ext .mp4] [--dry-run]
"""
import argparse, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prproj import Proj  # noqa: E402


def target(path, src, dst, exts):
    new = os.path.join(dst, os.path.relpath(path, src))
    if os.path.exists(new):
        return new
    stem = os.path.splitext(new)[0]
    for e in exts:
        for cand in (stem + e, stem + e.upper(), stem + e.lower()):
            if os.path.exists(cand):
                return cand
    return new


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inp"); ap.add_argument("out")
    ap.add_argument("--src", required=True, help="old media root")
    ap.add_argument("--dst", required=True, help="new media root")
    ap.add_argument("--ext", action="append", default=[], help="alternative extension to try at the target (repeatable)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if os.path.abspath(a.inp) == os.path.abspath(a.out) or os.path.exists(a.out):
        raise SystemExit("refusing to overwrite")
    src, dst = a.src.rstrip("/"), a.dst.rstrip("/")
    exts = [e if e.startswith(".") else "." + e for e in a.ext]
    proj = Proj(a.inp)
    out_dir = os.path.dirname(os.path.abspath(a.out))
    changed, missing, kinds = 0, [], {}
    for m in proj.root:
        if m.tag != "Media":
            continue
        path = m.findtext("ActualMediaFilePath") or m.findtext("FilePath") or ""
        if not path.startswith(src + "/"):
            continue                                    # transcripts, graphics: no file
        new = target(path, src, dst, exts)
        if not os.path.exists(new):
            missing.append(new)
            continue
        for tag in ("ActualMediaFilePath", "FilePath"):
            if m.find(tag) is not None:
                m.find(tag).text = new
        for rp in m.findall("RelativePath"):
            rp.text = os.path.relpath(new, out_dir)
        if m.find("Title") is not None:
            m.find("Title").text = os.path.basename(new)
        if m.find("CCFileModTime") is not None:
            m.find("CCFileModTime").text = str(int(os.path.getmtime(new)) * 1000000)
        k = os.path.splitext(path)[1].lower() + " -> " + os.path.splitext(new)[1].lower()
        kinds[k] = kinds.get(k, 0) + 1
        changed += 1
    if missing:
        raise SystemExit(f"{len(missing)} missing under the new root:\n  " + "\n  ".join(missing))
    print(f"{changed} media to relink ({kinds})")
    if a.dry_run:
        print("dry run: nothing written")
        return
    for c in (c for e in proj.root if e.tag == "Project" for c in e.iter()):
        if c.tag == "project.settings.lastknowngoodprojectpath":
            c.text = os.path.abspath(a.out)
        elif c.tag == "project.settings.lastknownparentdirectorypathaboveprojectpath":
            c.text = os.path.dirname(out_dir)
    left = [e.tag for e in proj.root.iter() if src in (e.text or "") or src.replace("&", "&amp;") in (e.text or "")]
    if left:
        raise SystemExit(f"paths under the old root left in: {sorted(set(left))}")
    os.makedirs(out_dir, exist_ok=True)
    proj.write(a.out)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
