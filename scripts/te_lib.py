"""te_lib.py - helpers for join_through_edits.py (pieces, effect signatures, through-edit runs)."""
import sys, os, re, collections, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prproj import Proj
from multicam_to_standard import sequence_of, key, iter_own, refs
from split_sequence import tracks, clip_items_el, times, clip_info, tc

def piece(p, x):
    it = p.get(x)
    cti = it.find("ClipTrackItem")
    s, e = times(it)
    sub = p.get(cti.find("SubClip")); clip = p.get(sub.find("Clip"))
    inner = clip.find("Clip")
    ip = int(inner.findtext("InPoint") or 0); op = int(inner.findtext("OutPoint") or 0)
    src = p.get(inner.find("Source"))
    return dict(x=x, it=it, s=s, e=e, sub=sub, clip=clip, inp=ip, outp=op, src=src,
                src_key=key(src) if src is not None else None, name=sub.findtext("Name"),
                head=cti.find("HeadTransition") is not None, tail=cti.find("TailTransition") is not None)

def comp_sig(p, it):
    """signature of the item's effect chain (match names + param values), ignoring object ids"""
    chain = p.get(it.find("ClipTrackItem/ComponentOwner/Components"))
    if chain is None: return ()
    out = []
    for tagname in ("DefaultMotion","DefaultMotionComponentID"):
        v = chain.findtext(tagname); out.append((tagname, v))
    for c in chain.findall("ComponentChain/Components/Component"):
        comp = p.get(c)
        if comp is None: continue
        params = []
        for pr in comp.findall("Component/Params/Param"):
            par = p.get(pr)
            if par is None: continue
            params.append((par.findtext("Name"), par.findtext("StartKeyframe"), par.findtext("CurrentValue"), par.findtext("Keyframes"), par.findtext("IsTimeVarying")))
        out.append((comp.tag, comp.findtext("MatchName"), tuple(params)))
    return tuple(out)

MATCH = [re.compile(".*")]   # set by the caller: which sequence names to act on

def int_sequences(p):
    """(ClipProjectItem, Sequence) for every sequence whose name matches MATCH[0]."""
    for e in p.root:
        if e.tag == "ClipProjectItem":
            mc, seq = sequence_of(p, e)
            if seq is not None and MATCH[0].search(seq.findtext("Name") or ""):
                yield e, seq

def runs_of(p, seq):
    """[(track_label, track_el, [pieces...]), ...] runs of >=2 through-edited pieces"""
    out = []
    for lab, t in tracks(p, seq):
        el = clip_items_el(t) if t is not None else None
        if el is None: continue
        ps = sorted([piece(p, x) for x in el], key=lambda d: d["s"])
        run = [ps[0]] if ps else []
        for a, b in zip(ps, ps[1:]):
            ok = (a["src_key"] == b["src_key"] and a["e"] == b["s"] and a["outp"] == b["inp"]
                  and (a["outp"]-a["inp"]) == (a["e"]-a["s"]) and (b["outp"]-b["inp"]) == (b["e"]-b["s"]))
            if ok: run.append(b)
            else:
                if len(run) > 1: out.append((lab, t, run))
                run = [b]
        if len(run) > 1: out.append((lab, t, run))
    return out
