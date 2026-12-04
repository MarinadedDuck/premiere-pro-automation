#!/usr/bin/env python3
"""
gfx_text.py - read the text of Premiere text graphics (Essential Graphics /
"AE.ADBE Text") straight from a .prproj.

The text lives in the graphic's `Source Text` param as a base64 blob
(`StartKeyframeValue`). Premiere stores identical blobs once: a repeated
graphic carries only a `BinaryHash` with an empty element, so the text has to
be looked up by hash. `text_of` does that.

  python3 gfx_text.py PROJECT.prproj --sequence "Sequence Name"
      lists every text graphic on the sequence's video tracks with its time.
"""
import argparse, base64, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prproj import Proj, TICK, video_track_items  # noqa: E402

FONT_NAME = re.compile(r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)?(MT|PS|Pro)?$")


def hash_map(proj):
    """BinaryHash -> base64 text, for every Source Text blob stored in full."""
    cached = getattr(proj, "_gfx_hash", None)
    if cached is None:
        cached = {}
        for e in proj.root.iter("StartKeyframeValue"):
            if e.get("BinaryHash") and (e.text or "").strip():
                cached[e.get("BinaryHash")] = e.text.strip()
        proj._gfx_hash = cached
    return cached


def text_of(proj, item):
    """Text runs of a video track item's text graphic, or None if it has none."""
    chain = proj.get(item.find("ClipTrackItem/ComponentOwner/Components"))
    if chain is None:
        return None
    for c in chain.findall("ComponentChain/Components/Component"):
        comp = proj.get(c)
        if comp is None or comp.findtext("MatchName") != "AE.ADBE Text":
            continue
        for pr in comp.findall("Component/Params/Param"):
            par = proj.get(pr)
            if par is None or par.findtext("Name") != "Source Text":
                continue
            el = par.find("StartKeyframeValue")
            v = (el.text or "").strip() if el is not None else ""
            if not v and el is not None:
                v = hash_map(proj).get(el.get("BinaryHash"), "")
            raw = base64.b64decode(v) if v else b""
            runs = [r.decode("utf-8", "ignore") for r in re.findall(rb"(?:[\x20-\x7e]|[\xc2-\xf4][\x80-\xbf]+){6,}", raw)]
            # font PostScript names sit next to the text; drop the obvious ones
            return [r for r in runs if not (FONT_NAME.match(r) and r.endswith(("MT", "PS", "Pro")))]
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--sequence", required=True)
    a = ap.parse_args()
    proj = Proj(a.project)
    seqs = [s for s in proj.sequences() if s.findtext("Name") == a.sequence]
    if len(seqs) != 1:
        raise SystemExit(f"{len(seqs)} sequences named {a.sequence!r} (need exactly 1)")
    for tidx, ti in video_track_items(proj, seqs[0]):
        t = text_of(proj, ti)
        if t is not None:
            st = int(ti.findtext("ClipTrackItem/TrackItem/Start") or 0)
            print(f"V{tidx + 1}  {st / TICK:9.2f}s  {t}")


if __name__ == "__main__":
    main()
