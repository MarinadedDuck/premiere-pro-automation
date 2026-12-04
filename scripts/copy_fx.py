#!/usr/bin/env python3
"""
copy_fx.py — copy effects and transitions from a template sequence's V1 track
to sibling sequences, in the saved .prproj (Premiere must be CLOSED).

What it copies, per job (template -> targets):
  * every non-intrinsic effect (e.g. Gaussian Blur with its keyframes) on the
    template's V1 clip N that the target's V1 clip N lacks (matched by
    MatchName); the component is cloned with fresh ObjectIDs and inserted at
    the same position in the target's effect chain;
  * every transition on the template's V1 track (e.g. Cross Dissolve between
    clips 1 and 2) that the target's V1 track lacks (matched by MatchName +
    Start/End); cloned with fresh ObjectIDs, listed in the track's
    TransitionItems in time order, and linked from the adjacent clips
    (TailTransition / HeadTransition).

Safety: it refuses to copy when the target clip's timeline Start/End or
source In/Out differ from the template's (keyframes are stored in source
time). The input is never overwritten; output goes to --out.

Usage:
  python3 copy_fx.py project.prproj --job "TEMPLATE_NAME" "TARGET_REGEX" [--job ...] [--dry-run] --out out.prproj
"""
import argparse, copy, re, sys, os
import xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prproj import Proj, TICK

INTRINSIC_ALWAYS = {"AE.ADBE Motion", "AE.ADBE Opacity"}


def tc(t):
    return f"{int(t or 0) / TICK:.3f}s"


class Cloner:
    def __init__(self, proj):
        self.p = proj
        self.next_id = max(int(e.get("ObjectID")) for e in proj.root if e.get("ObjectID")) + 1
        self.added = 0

    def clone(self, el, after):
        """Deep-copy a top-level object (and, recursively, every object it
        references by ObjectRef) with fresh ObjectIDs. Returns the new element.
        ObjectURef references (shared master clips, media) are kept as is."""
        new = copy.deepcopy(el)
        new.set("ObjectID", str(self.next_id)); self.next_id += 1
        self._insert_after(new, after)
        for ref in new.iter():
            if ref is new or not ref.get("ObjectRef"):
                continue
            target = self.p.byid.get(ref.get("ObjectRef"))
            if target is None:
                raise RuntimeError(f"dangling ObjectRef {ref.get('ObjectRef')}")
            child = self.clone(target, after=new)
            ref.set("ObjectRef", child.get("ObjectID"))
        return new

    def _insert_after(self, new, after):
        root = self.p.root
        idx = list(root).index(after) + 1
        new.tail = after.tail
        root.insert(idx, new)
        self.p.byid[new.get("ObjectID")] = new
        self.added += 1


def v1_track(proj, seq):
    tg = proj.get(seq.find('TrackGroups/TrackGroup[@Index="0"]/Second'))
    for tr in tg.find("TrackGroup/Tracks"):
        t = proj.get(tr)
        if t.findtext("ClipTrack/Track/Index") == "0":
            return t
    raise RuntimeError("no V1")


def clip_items(proj, track):
    return [proj.get(it) for it in track.find("ClipTrack/ClipItems/TrackItems") or []]


def clip_info(proj, ti):
    cti = ti.find("ClipTrackItem")
    sub = proj.get(cti.find("SubClip")); vc = proj.get(sub.find("Clip"))
    return dict(name=sub.findtext("Name"),
                start=cti.findtext("TrackItem/Start") or "0", end=cti.findtext("TrackItem/End") or "0",
                inp=vc.findtext("Clip/InPoint") or "0", outp=vc.findtext("Clip/OutPoint") or "0")


def chain_of(proj, ti):
    return proj.get(ti.find("ClipTrackItem/ComponentOwner/Components"))


def comp_key(c):
    return c.findtext("MatchName") or c.findtext("Component/DisplayName")


def transitions(proj, track):
    return [proj.get(it) for it in track.find("ClipTrack/TransitionItems/TrackItems") or []]


def trans_key(t):
    tti = t.find("TransitionTrackItem")
    return (tti.findtext("MatchName"), tti.findtext("TrackItem/Start") or "0", tti.findtext("TrackItem/End") or "0")


def copy_effects(proj, cl, tmpl_ti, tgt_ti, log, dry):
    ti_t, ti_g = clip_info(proj, tmpl_ti), clip_info(proj, tgt_ti)
    mismatch = [k for k in ("start", "end", "inp", "outp") if ti_t[k] != ti_g[k]]
    tchain, gchain = chain_of(proj, tmpl_ti), chain_of(proj, tgt_ti)
    tcomps = [proj.get(r) for r in tchain.find("ComponentChain/Components")]
    gcomps_el = gchain.find("ComponentChain/Components")
    gkeys = [comp_key(proj.get(r)) for r in gcomps_el]
    used_ids = {int(proj.get(r).findtext("Component/ID") or 0) for r in gcomps_el}
    n = 0
    for pos, c in enumerate(tcomps):
        key = comp_key(c)
        if key in INTRINSIC_ALWAYS or c.findtext("Component/Intrinsic") == "true" or key in gkeys:
            continue
        if mismatch:
            raise RuntimeError(f"timing mismatch on {mismatch}: template {ti_t} target {ti_g}")
        log(f"      + effect {c.findtext('Component/DisplayName')} ({key}) at chain position {pos}")
        n += 1
        if dry:
            continue
        new = cl.clone(c, after=c)
        new.find("Component/ID").text = str(max(used_ids) + 1); used_ids.add(max(used_ids) + 1)
        ref = ET.Element("Component"); ref.set("Index", "0"); ref.set("ObjectRef", new.get("ObjectID"))
        pos = min(pos, len(gcomps_el))
        # copy formatting from a sibling
        sib = gcomps_el[0]; ref.tail = sib.tail
        gcomps_el.insert(pos, ref)
        for i, r in enumerate(gcomps_el):
            r.set("Index", str(i))
        gkeys.insert(pos, key)
    return n


def copy_transitions(proj, cl, tmpl_track, tgt_track, log, dry):
    have = {trans_key(t) for t in transitions(proj, tgt_track)}
    tclips, gclips = clip_items(proj, tmpl_track), clip_items(proj, tgt_track)
    n = 0
    for t in transitions(proj, tmpl_track):
        key = trans_key(t)
        tti = t.find("TransitionTrackItem")
        if key in have:
            continue
        # which clips does it touch in the template?
        out_i = next((i for i, c in enumerate(tclips) if c.find("ClipTrackItem/TailTransition") is not None
                      and c.find("ClipTrackItem/TailTransition").get("ObjectRef") == t.get("ObjectID")), None)
        in_i = next((i for i, c in enumerate(tclips) if c.find("ClipTrackItem/HeadTransition") is not None
                     and c.find("ClipTrackItem/HeadTransition").get("ObjectRef") == t.get("ObjectID")), None)
        desc = f"{tti.findtext('DisplayName')} {tc(key[1])}-{tc(key[2])} outgoing=clip{out_i} incoming=clip{in_i}"
        for i in (out_i, in_i):
            if i is None:
                continue
            a, b = clip_info(proj, tclips[i]), clip_info(proj, gclips[i])
            if a != b:
                raise RuntimeError(f"clip {i} differs between template and target: {a} vs {b}")
            side = "TailTransition" if i == out_i else "HeadTransition"
            if gclips[i].find(f"ClipTrackItem/{side}") is not None:
                raise RuntimeError(f"target clip {i} already has a {side}")
        log(f"      + transition {desc}")
        n += 1
        if dry:
            continue
        new = cl.clone(t, after=t)
        # link from the clips
        for i, side in ((out_i, "TailTransition"), (in_i, "HeadTransition")):
            if i is None:
                continue
            cti = gclips[i].find("ClipTrackItem")
            sub = cti.find("SubClip")
            link = ET.Element(side); link.set("ObjectRef", new.get("ObjectID"))
            link.tail = sub.tail
            cti.insert(list(cti).index(sub) + 1, link)
        # list on the track, in time order
        titems = tgt_track.find("ClipTrack/TransitionItems")
        lst = titems.find("TrackItems")
        if lst is None:
            lst = ET.Element("TrackItems"); lst.set("Version", "1")
            mt = titems.find("MediaType")
            lst.text = mt.tail + "\t"; lst.tail = mt.tail
            titems.insert(list(titems).index(mt), lst)
            tmpl_lst = tmpl_track.find("ClipTrack/TransitionItems/TrackItems")
            lst.text = tmpl_lst.text
        ref = ET.Element("TrackItem"); ref.set("Index", "0"); ref.set("ObjectRef", new.get("ObjectID"))
        entries = [(int(proj.get(r).findtext("TransitionTrackItem/TrackItem/Start") or 0), r) for r in lst]
        entries.append((int(key[1]), ref))
        entries.sort(key=lambda e: e[0])
        tmpl_ref = tmpl_track.find("ClipTrack/TransitionItems/TrackItems")[0]
        for r in list(lst):
            lst.remove(r)
        for i, (_, r) in enumerate(entries):
            r.set("Index", str(i)); r.tail = tmpl_ref.tail
            lst.append(r)
        lst[-1].tail = tmpl_track.find("ClipTrack/TransitionItems/TrackItems")[-1].tail
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--job", nargs=2, action="append", metavar=("TEMPLATE", "TARGET_REGEX"), required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if not a.dry_run and not a.out:
        ap.error("--out required unless --dry-run")
    log = lambda s: print(s)
    p = Proj(a.project)
    cl = Cloner(p)
    seqs = {s.findtext("Name"): s for s in p.sequences()}
    total_fx = total_tr = 0
    for tname, rx in a.job:
        tmpl = seqs.get(tname)
        if tmpl is None:
            sys.exit(f"template sequence not found: {tname}")
        targets = [n for n in sorted(seqs) if re.search(rx, n) and n != tname]
        log(f"TEMPLATE {tname}\n   targets ({len(targets)}): " + ", ".join(targets))
        ttrack = v1_track(p, tmpl)
        tclips = clip_items(p, ttrack)
        for n in targets:
            log(f"   -> {n}")
            gtrack = v1_track(p, seqs[n]); gclips = clip_items(p, gtrack)
            if len(gclips) != len(tclips):
                raise RuntimeError(f"{n}: V1 has {len(gclips)} clips, template {len(tclips)}")
            for i in range(len(tclips)):
                total_fx += copy_effects(p, cl, tclips[i], gclips[i], log, a.dry_run)
            total_tr += copy_transitions(p, cl, ttrack, gtrack, log, a.dry_run)
    log(f"\nSUMMARY: effects copied={total_fx} transitions copied={total_tr} new objects={cl.added} next ObjectID={cl.next_id}")
    if a.dry_run:
        log("dry run: nothing written")
        return
    p.write(a.out)
    log(f"wrote {a.out}")


if __name__ == "__main__":
    main()
