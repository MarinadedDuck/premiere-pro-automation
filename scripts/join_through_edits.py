#!/usr/bin/env python3
"""
join_through_edits.py - join through edits in the saved .prproj (Premiere CLOSED).

A through edit = adjacent items on one track with the same media source that
are record-contiguous (End == next Start), source-contiguous (OutPoint == next
InPoint) and not retimed. Each run is joined into its first item; the dropped
items, their links and every object only they used are removed.

Refuses if pieces of a run differ in effects, have transitions, or if a link
spans kept and removed pieces. Checks that the per-track record->source map is
identical before and after. Never overwrites the input.

  python3 join_through_edits.py IN.prproj OUT.prproj --match "REGEX" [--dry-run] [--dialogue-preset]

  --match REGEX        act on sequences whose name matches (required), e.g. "^INT - "
  --dialogue-preset    also copy the Essential Sound "Dialogue" settings found on
                       the matched sequences' audio clips onto their untagged audio
                       clips (refuses unless exactly one preset is in use)
"""
import argparse, copy, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import te_lib
from te_lib import *
from multicam_to_standard import Graph
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("src"); ap.add_argument("dst")
ap.add_argument("--match", required=True)
ap.add_argument("--dry-run", action="store_true")
ap.add_argument("--dialogue-preset", action="store_true")
_a = ap.parse_args()
src, dst, dry = _a.src, _a.dst, _a.dry_run
if os.path.abspath(src) == os.path.abspath(dst) or os.path.exists(dst):
    raise SystemExit("refusing to overwrite")
te_lib.MATCH[0] = re.compile(_a.match)
p = Proj(src)
def props_sig(it):
    n = it.find("ClipTrackItem/TrackItem/Node/Properties")
    return tuple((c.tag, c.text) for c in n) if n is not None else ()
def canon(p, seq):
    """per track: merged (rec_s, rec_e, src, rec_s - in) intervals -> must be identical before/after"""
    out = {}
    for lab, t in tracks(p, seq):
        el = clip_items_el(t) if t is not None else None
        ps = sorted([piece(p, x) for x in (el if el is not None else [])], key=lambda d: d["s"])
        m = []
        for d in ps:
            k = (d["src_key"], d["s"] - d["inp"])
            if m and m[-1][2] == k and m[-1][1] == d["s"]: m[-1][1] = d["e"]
            else: m.append([d["s"], d["e"], k])
        out[lab] = [tuple(x) for x in m]
    return out
before = {s.findtext("Name"): canon(p, s) for _, s in int_sequences(p)}
g0 = Graph(p); full_before = g0.full
removed_refs, report = set(), {}
for cpi, seq in int_sequences(p):
    rs = runs_of(p, seq); nm = seq.findtext("Name")
    for lab, t, r in rs:
        if len({comp_sig(p, d["it"]) for d in r}) > 1: raise SystemExit(f"{nm} {lab}: effects differ in run")
        if any(d["head"] or d["tail"] for d in r): raise SystemExit(f"{nm} {lab}: transition in run")
    gone = {d["x"].get("ObjectRef") for _, _, r in rs for d in r[1:]}
    links = seq.find("PersistentGroupContainer/LinkContainer/Links")
    drop_links = []
    if links is not None:
        for lx in links:
            lk = p.get(lx); ids = {x.get("ObjectRef") for x in lk.findall("TrackItemGroup/TrackItems/TrackItem")}
            if ids <= gone: drop_links.append(lx)
            elif ids & gone: raise SystemExit(f"{nm}: link {lk.get('ObjectID')} spans kept and removed pieces")
    report[nm] = (len(rs), len(gone), len(drop_links))
    if dry: continue
    for lab, t, r in rs:
        first, last = r[0], r[-1]
        first["it"].find("ClipTrackItem/TrackItem/End").text = str(last["e"])
        first["clip"].find("Clip/OutPoint").text = str(last["outp"])
        items = clip_items_el(t)
        for d in r[1:]: items.remove(d["x"])
    for t_lab, t in tracks(p, seq):
        items = clip_items_el(t) if t is not None else None
        if items is None or not len(items): continue
        sep = items[0].tail
        for i, x in enumerate(items): x.set("Index", str(i))
    if links is not None and drop_links:
        tail = links[-1].tail; sep = links[0].tail
        for lx in drop_links: links.remove(lx)
        for i, lx in enumerate(links): lx.set("Index", str(i)); lx.tail = sep
        if len(links): links[-1].tail = tail
    removed_refs |= gone
for k, v in report.items(): print(f"{k:28s} runs {v[0]:3d}  pieces removed {v[1]:3d}  links removed {v[2]:3d}")
if dry: sys.exit()
# Essential Sound (optional): one Dialogue preset on every audio clip of the matched sequences
if _a.dialogue_preset:
    tmpl = None
    for _, seq in int_sequences(p):
        for lab, t in tracks(p, seq):
            el = clip_items_el(t) if (lab.startswith("A") and t is not None) else None
            for x in (el if el is not None else []):
                n = p.get(x).find("ClipTrackItem/TrackItem/Node")
                if n is not None and n.findtext("Properties/ESP.Tag") == "dialog": tmpl = tmpl if tmpl is not None else n
    sigs = set()
    for _, seq in int_sequences(p):
        for lab, t in tracks(p, seq):
            el = clip_items_el(t) if (lab.startswith("A") and t is not None) else None
            for x in (el if el is not None else []):
                n = p.get(x).find("ClipTrackItem/TrackItem/Node")
                if n is not None: sigs.add(tuple((c.tag, c.text) for c in n.find("Properties")))
    if len(sigs) != 1 or tmpl is None: raise SystemExit(f"--dialogue-preset: expected exactly one Essential Sound preset in use, found {len(sigs)}")
    stamped = 0
    for _, seq in int_sequences(p):
        for lab, t in tracks(p, seq):
            el = clip_items_el(t) if (lab.startswith("A") and t is not None) else None
            for x in (el if el is not None else []):
                ti = p.get(x).find("ClipTrackItem/TrackItem")
                if ti.find("Node") is None:
                    ti.insert(0, copy.deepcopy(tmpl)); stamped += 1
    print("Dialogue preset added to", stamped, "audio clips")
# prune objects that became unreachable
g1 = Graph(p); orphan = full_before - g1.full
kinds = collections.Counter(g0.objs[k].tag for k in orphan)
print("orphaned objects removed:", len(orphan), dict(kinds.most_common(12)))
for k in orphan: p.root.remove(g0.objs[k])
after = {s.findtext("Name"): canon(p, s) for _, s in int_sequences(p)}
assert before == after, "timeline content changed!"
left = sum(len(runs_of(p, s)) for _, s in int_sequences(p)); assert left == 0, left
p.write(dst); print("content identical (per-track rec->src map); through edits left: 0; wrote", dst)
