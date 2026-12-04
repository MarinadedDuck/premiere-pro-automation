#!/usr/bin/env python3
"""
split_sequence.py — split one long sequence into one new sequence per section,
where the sections are marked by the graphic (text) clips on a label track.

Typical case: an "all interviews synced" string-out with a title graphic over
each interview on V3. Every clip on every track is assigned to the graphic it
overlaps most; each group becomes its own sequence (same tracks, same clips,
same effects), shifted to start at 0, in a new bin next to the source sequence.
The original sequence is untouched.

Works on the closed, saved .prproj and never overwrites the input.

Two steps:
  1. plan   python3 split_sequence.py PROJECT.prproj --sequence NAME --plan-out plan.json
            writes the groups (times, graphic text, clips, lav audio) and a default
            name per group; edit the "name" fields if needed.
  2. write  python3 split_sequence.py PROJECT.prproj --sequence NAME --plan plan.json \
                --new-bin "Interviews - Split" [--dry-run] [--out FILE]

The copy reuses the ownership-graph clone from multicam_to_standard.py; clips
outside the group are dropped from the copy together with every object only
they used (links, effect chains, clip instances).
"""
import argparse, base64, copy, json, os, re, sys, uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prproj import Proj, TICK  # noqa: E402
from multicam_to_standard import GUID, Graph, iter_own, key, sequence_of  # noqa: E402

FONT_NAMES = re.compile(r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)?(MT|PS|Pro)?$")


def tc(t):
    s = t / TICK
    return f"{int(s // 3600):02d}:{int(s % 3600 // 60):02d}:{s % 60:06.3f}"


# ----------------------------------------------------------------- reading
def find_sequence(proj, name):
    hits = []
    for e in proj.root:
        if e.tag == "ClipProjectItem":
            mc, seq = sequence_of(proj, e)
            if seq is not None and seq.findtext("Name") == name:
                hits.append((e, mc, seq))
    if len(hits) != 1:
        raise SystemExit(f"expected one sequence named {name!r}, found {len(hits)}")
    return hits[0]


def bin_of(proj, item):
    root = next(e for e in proj.root if e.tag == "RootProjectItem")
    stack = [root]
    while stack:
        b = stack.pop()
        for it in b.findall("ProjectItemContainer/Items/Item"):
            c = proj.get(it)
            if c is item:
                return b
            if c is not None and c.tag == "BinProjectItem":
                stack.append(c)
    raise SystemExit("sequence is not in any bin")


def tracks(proj, seq):
    """[(label, track_element)] for video (V1..) and audio (A1..) tracks."""
    out = []
    for idx, prefix in (("0", "V"), ("1", "A")):
        grp = proj.get(seq.find(f'TrackGroups/TrackGroup[@Index="{idx}"]/Second'))
        for n, tr in enumerate(grp.findall("TrackGroup/Tracks/Track") if grp is not None else []):
            out.append((f"{prefix}{n + 1}", proj.get(tr)))
    return out


def clip_items_el(track):
    return track.find("ClipTrack/ClipItems/TrackItems")


def times(item):
    ti = item.find("ClipTrackItem/TrackItem")
    return int(ti.findtext("Start") or 0), int(ti.findtext("End") or 0)


def clip_info(proj, item):
    sub = proj.get(item.find("ClipTrackItem/SubClip"))
    name, path, inpt = "?", None, 0
    if sub is not None:
        name = sub.findtext("Name") or "?"
        clip = proj.get(sub.find("Clip"))
        if clip is not None:
            inpt = int(clip.findtext("Clip/InPoint") or 0)
            src = proj.get(clip.find("Clip/Source"))
            if src is not None:
                path = proj.media_path_of_source(src)
    return name, path, inpt


def graphic_text(proj, item):
    """Text strings of an Essential Graphics text clip (AE.ADBE Text / Source Text)."""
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
            v = par.findtext("StartKeyframeValue") or par.findtext("CurrentValue") or ""
            try:
                raw = base64.b64decode(v)
            except Exception:
                continue
            runs = [r.decode("utf-8", "ignore") for r in re.findall(rb"(?:[\x20-\x7e]|[\xc2-\xf4][\x80-\xbf]+){4,}", raw)]
            return [r.strip() for r in runs if (" " in r or "|" in r or "[" in r) and not FONT_NAMES.match(r)]
    return []


# ------------------------------------------------------------------ plan
def build_plan(proj, seq, label_track=None):
    trs = tracks(proj, seq)
    if label_track is None:  # the video track whose clips are all text graphics
        for lab, t in trs:
            items = [proj.get(x) for x in (clip_items_el(t) or [])]
            if lab.startswith("V") and items and all(graphic_text(proj, i) for i in items):
                label_track = lab
    if label_track is None:
        raise SystemExit("no label track found (a video track with only text graphics); pass --label-track")
    ltrack = dict(trs)[label_track]
    labels = []
    for x in clip_items_el(ltrack):
        it = proj.get(x)
        s, e = times(it)
        labels.append({"start": s, "end": e, "text": graphic_text(proj, it)})

    groups = [{"label": l, "items": []} for l in labels]
    unassigned = []
    for lab, t in trs:
        for x in (clip_items_el(t) or []):
            it = proj.get(x)
            s, e = times(it)
            ov = [max(0, min(e, l["end"]) - max(s, l["start"])) for l in labels]
            best = max(range(len(labels)), key=lambda i: ov[i])
            name, path, inpt = clip_info(proj, it)
            rec = {"track": lab, "start": s, "end": e, "name": name, "path": path, "in": inpt, "ref": x.get("ObjectRef") or x.get("ObjectURef")}
            if ov[best] == 0:
                unassigned.append(rec)
            else:
                groups[best]["items"].append(rec)
    if unassigned:
        raise SystemExit("clips that overlap no graphic:\n  " + "\n  ".join(f"{r['track']} {tc(r['start'])} {r['name']}" for r in unassigned))

    plan = []
    for n, g in enumerate(groups, 1):
        s = min(r["start"] for r in g["items"])
        e = max(r["end"] for r in g["items"])
        text = g["label"]["text"]
        person = next((t for t in text if t.startswith("[")), text[0] if text else "").strip("[]")
        place = next((t for t in text if "|" in t), "")
        plan.append({
            "index": n,
            "name": f"INT{n:02d} - {person} - {place.replace(' | ', ' ')}".strip(" -"),
            "graphic": text,
            "start": s, "end": e, "start_tc": tc(s), "end_tc": tc(e), "duration_tc": tc(e - s),
            "items": sorted(g["items"], key=lambda r: (r["start"], r["track"])),
        })
    return label_track, plan


# ------------------------------------------------------------------ write
SEQ_TIME_PROPS = {"MZ.EditLine": "zero", "MZ.WorkInPoint": "zero", "MZ.WorkOutPoint": "dur",
                  "Monitor.ProgramZoomIn": "zero", "Monitor.ProgramZoomOut": "dur", "TL.SQVisibleBaseTime": "zero"}


def clone_group(proj, g, owned, cpi, seq, grp, next_id, guid_home, old_name):
    """Deep-copy the owned set, keep only the group's clips, shift to 0.
    Returns (new objects in file order with their original positions, new cpi, next_id)."""
    keep = {r["ref"] for r in grp["items"]}
    offset, dur = grp["start"], grp["end"] - grp["start"]
    idmap, uidmap = {}, {}
    for k in owned:
        if k[0] == "id":
            idmap[k[1]] = str(next_id)
            next_id += 1
        else:
            uidmap[k[1]] = str(uuid.uuid4())
    gmap = {gv: str(uuid.uuid4()) for gv, homes in guid_home.items() if homes <= owned}
    gmap.update(uidmap)

    clones = {}
    for k in owned:
        orig = g.objs[k]
        new = copy.deepcopy(orig)
        new.tail = orig.tail
        if k[0] == "id":
            new.set("ObjectID", idmap[k[1]])
        else:
            new.set("ObjectUID", uidmap[k[1]])
        clones[k] = (orig, new)

    # drop clips outside the group (before rewiring, refs still hold original ids)
    for lab, t in tracks(proj, seq):
        new_t = clones[key(t)][1]
        items = clip_items_el(new_t)
        if items is None:
            continue
        kept = [x for x in items if (x.get("ObjectRef") or x.get("ObjectURef")) in keep]
        tail = items[-1].tail if len(items) else None
        sep = items[0].tail if len(items) > 1 else tail
        for x in list(items):
            items.remove(x)
        for i, x in enumerate(kept):
            x.set("Index", str(i))
            x.tail = sep
            items.append(x)
        if kept:
            kept[-1].tail = tail
    # links: keep those whose items are all kept
    links = clones[key(seq)][1].find("PersistentGroupContainer/LinkContainer/Links")
    if links is not None:
        tail = links[-1].tail if len(links) else None
        sep = links[0].tail if len(links) > 1 else tail
        kept = []
        for x in list(links):
            link = proj.get(x)
            refs = {r.get("ObjectRef") for r in link.findall("TrackItemGroup/TrackItems/TrackItem")}
            if refs <= keep:
                kept.append(x)
            elif refs & keep:
                raise SystemExit(f"group {grp['index']}: a link spans the group boundary; refusing")
            links.remove(x)
        for i, x in enumerate(kept):
            x.set("Index", str(i))
            x.tail = sep
            links.append(x)
        if kept:
            kept[-1].tail = tail

    # rewire refs and ids inside every clone
    for orig, new in clones.values():
        for c in iter_own(new):
            r = c.get("ObjectRef")
            if r and r in idmap:
                c.set("ObjectRef", idmap[r])
            u = c.get("ObjectURef")
            if u and u in uidmap:
                c.set("ObjectURef", uidmap[u])
            t = (c.text or "").strip()
            if t and t in gmap:
                c.text = c.text.replace(t, gmap[t])

    # prune: keep only clones reachable from the new project item
    by_new = {key(new): (orig, new) for orig, new in clones.values()}
    start = key(clones[key(cpi)][1])
    seen, stack = {start}, [start]
    while stack:
        orig, new = by_new[stack.pop()]
        for c in iter_own(new):
            for k in (("id", c.get("ObjectRef")), ("uid", c.get("ObjectURef"))):
                if k[1] and k in by_new and k not in seen:
                    seen.add(k)
                    stack.append(k)
    out = [(orig, new) for orig, new in clones.values() if key(new) in seen]

    # shift clip times, rename, sequence-level times
    new_name = grp["name"]
    for orig, new in out:
        if new.tag in ("VideoClipTrackItem", "AudioClipTrackItem"):
            ti = new.find("ClipTrackItem/TrackItem")
            s = int(ti.findtext("Start") or 0) - offset
            e = int(ti.findtext("End")) - offset
            assert s >= 0 and e > s, (grp["index"], s, e)
            st = ti.find("Start")
            if s == 0:
                if st is not None:
                    ti.remove(st)
            else:
                if st is None:  # Premiere writes Start before End and omits it at 0
                    st = copy.deepcopy(ti.find("End"))
                    st.tag = "Start"
                    ti.insert(list(ti).index(ti.find("End")), st)
                st.text = str(s)
            ti.find("End").text = str(e)
        elif new.tag in ("VideoSequenceSource", "AudioSequenceSource"):
            d = new.find("OriginalDuration")
            if d is not None:
                d.text = str(dur)
        for c in iter_own(new):
            if (c.text or "").strip() == old_name and c.tag in ("Name", "ClipName"):
                c.text = new_name
    new_cpi = clones[key(cpi)][1]
    new_cpi.find("ProjectItem/Name").text = new_name
    props = clones[key(seq)][1].find("Node/Properties")
    for c in props:
        if c.tag in SEQ_TIME_PROPS:
            c.text = "0" if SEQ_TIME_PROPS[c.tag] == "zero" else str(dur)
    return out, new_cpi, next_id


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--sequence", required=True)
    ap.add_argument("--label-track", help="e.g. V3 (default: auto-detect the text-graphics track)")
    ap.add_argument("--plan-out", help="write the plan JSON and stop")
    ap.add_argument("--plan", help="plan JSON (names may be edited)")
    ap.add_argument("--new-bin", help="new bin, created next to the source sequence")
    ap.add_argument("--out")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    proj = Proj(a.project)
    cpi, mc, seq = find_sequence(proj, a.sequence)
    label_track, plan = build_plan(proj, seq, a.label_track)
    print(f"sequence: {a.sequence}   label track: {label_track}   groups: {len(plan)}")
    if a.plan:
        edited = json.load(open(a.plan))
        if [(p["start"], p["end"], len(p["items"])) for p in edited] != [(p["start"], p["end"], len(p["items"])) for p in plan]:
            raise SystemExit("plan no longer matches the sequence; regenerate it with --plan-out")
        for p, e in zip(plan, edited):
            p["name"] = e["name"]
    for p in plan:
        print(f"  {p['index']:2d}  {p['start_tc']} - {p['end_tc']}  ({p['duration_tc']})  {len(p['items']):3d} clips  {p['name']}")
    if a.plan_out:
        json.dump(plan, open(a.plan_out, "w"), indent=1, ensure_ascii=False)
        print(f"wrote {a.plan_out}")
        return
    if not a.new_bin:
        raise SystemExit("--new-bin is required to write")
    names = [p["name"] for p in plan]
    if len(set(names)) != len(names):
        raise SystemExit("sequence names must be unique")

    g = Graph(proj)
    owned = g.owned_by(key(cpi))
    missing = [e.tag for e in [mc, seq] if key(e) not in owned]
    if missing:
        raise SystemExit(f"sequence is shared with something else ({missing}); cannot copy safely")
    parent = bin_of(proj, cpi)
    for it in parent.findall("ProjectItemContainer/Items/Item"):
        c = proj.get(it)
        if c is not None and c.tag == "BinProjectItem" and (c.findtext("ProjectItem/Name") or "").strip() == a.new_bin.strip():
            raise SystemExit(f"a bin named {a.new_bin!r} already exists there; refusing")

    guid_home = {}
    for k, e in g.objs.items():
        for c in iter_own(e):
            t = (c.text or "").strip()
            if GUID.fullmatch(t):
                guid_home.setdefault(t, set()).add(k)
    next_id = max(int(e.get("ObjectID")) for e in proj.root if e.get("ObjectID")) + 1
    position = {id(e): i for i, e in enumerate(proj.root)}
    inserts, new_cpis = [], []
    for grp in plan:
        out, new_cpi, next_id = clone_group(proj, g, owned, cpi, seq, grp, next_id, guid_home, a.sequence)
        inserts += [(position[id(o)], n) for o, n in out]
        new_cpis.append(new_cpi)
        print(f"     -> {grp['name']}: {len(out)} objects")

    # new bin inside the source sequence's bin, modelled on an existing bin
    template_bin = None
    for it in parent.findall("ProjectItemContainer/Items/Item"):
        c = proj.get(it)
        if c is not None and c.tag == "BinProjectItem":
            template_bin = c
            break
    template_bin = template_bin if template_bin is not None else parent
    new_bin = copy.deepcopy(template_bin)
    new_bin.set("ObjectUID", str(uuid.uuid4()))
    props = new_bin.find("ProjectItem/Node/Properties")
    if props is not None:
        for c in list(props):
            if c.tag.startswith("list.view.expanded.state.") or c.tag in ("ProjectViewState.ID", "Column.PropertyBool.Hide"):
                props.remove(c)
    new_bin.find("ProjectItem/Name").text = a.new_bin
    pitems = parent.find("ProjectItemContainer/Items")
    items_el = new_bin.find("ProjectItemContainer/Items")
    ref_template = copy.deepcopy(pitems[0])
    last_tail = items_el[-1].tail if len(items_el) else pitems[-1].tail
    sep = pitems[0].tail if len(pitems) > 1 else last_tail
    for c in list(items_el):
        items_el.remove(c)
    for i, c in enumerate(new_cpis):
        e = copy.deepcopy(ref_template)
        e.set("Index", str(i))
        e.set("ObjectURef", c.get("ObjectUID"))
        e.tail = sep
        items_el.append(e)
    items_el[-1].tail = last_tail
    inserts.append((position[id(template_bin)], new_bin))

    ref = copy.deepcopy(ref_template)
    ref.set("ObjectURef", new_bin.get("ObjectUID"))
    ref.set("Index", str(len(pitems)))
    ref.tail, pitems[-1].tail = pitems[-1].tail, sep
    pitems.append(ref)

    print(f"new bin: {a.new_bin} (inside {parent.findtext('ProjectItem/Name')})   new objects: {len(inserts)}")
    if a.dry_run:
        print("dry run: nothing written")
        return
    for idx, new in sorted(inserts, key=lambda x: x[0], reverse=True):
        proj.root.insert(idx + 1, new)
    out = a.out or os.path.splitext(a.project)[0] + "_Split.prproj"
    if os.path.abspath(out) == os.path.abspath(a.project):
        raise SystemExit("refusing to overwrite the input")
    proj.write(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
