#!/usr/bin/env python3
"""
multicam_to_standard.py — duplicate the sequences in one bin into a new sibling
bin as *standard* (non multi-camera) sequences. Same tracks, same clips, same
media; only the copy's multi-camera flag is removed, so double-clicking it
opens the timeline instead of the multi-camera Source Monitor view.

Works on the closed, saved .prproj (gzipped XML) and never overwrites the
input: it writes <name>_Standard-Timelines.prproj next to it (or --out).

How the copy is made
  Every top-level object reachable from the project is a graph node. The
  objects that belong to one sequence are exactly the ones that become
  unreachable when its ClipProjectItem is removed (ClipProjectItem, MasterClip,
  Sequence, track groups, tracks, track items, clip instances, effect chains,
  links ...). Footage master clips, media sources and Media are reachable from
  elsewhere, so they stay shared, the way Premiere's own Duplicate shares them.
  Each owned object is deep-copied with a new ObjectID / ObjectUID, refs inside
  the copy are rewired, and GUID values that exist only inside the owned set
  (ClipID, track ids, track item ids ...) are regenerated consistently.

Multi-camera flag: MasterClip/Node/Properties/Source.Monitor.Multicam.* and
Sequence/Node/Properties/Source.Monitor.Multicam.* are dropped from the copy;
a sequence without them is what Premiere writes for an ordinary sequence.

Usage
  python3 multicam_to_standard.py PROJECT.prproj --bin "03_Sequences/Interview Timelines" \
      --new-bin "Interview Timelines - Standard" [--dry-run] [--out FILE]
"""
import argparse, copy, os, re, sys, uuid
from collections import Counter, deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prproj import Proj  # noqa: E402  (shared reader + Premiere-compatible writer)

GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
MULTICAM_PREFIX = "Source.Monitor.Multicam."


# ------------------------------------------------------------------ graph
def key(el):
    return ("id", el.get("ObjectID")) if el.get("ObjectID") else ("uid", el.get("ObjectUID"))


def iter_own(el):
    """Descendants of a top-level object, skipping nested objects (they carry
    their own ObjectID scope, e.g. ProjectViewState.List inside Project)."""
    stack = list(el)
    while stack:
        c = stack.pop()
        if c.get("ObjectID") or c.get("ObjectUID"):
            continue
        yield c
        stack.extend(c)


def refs(el):
    for c in iter_own(el):
        if c.get("ObjectRef"):
            yield ("id", c.get("ObjectRef"))
        if c.get("ObjectURef"):
            yield ("uid", c.get("ObjectURef"))


class Graph:
    def __init__(self, proj):
        self.objs = {key(e): e for e in proj.root if e.get("ObjectID") or e.get("ObjectUID")}
        self.adj = {k: [r for r in refs(e) if r in self.objs] for k, e in self.objs.items()}
        self.start = [k for k, e in self.objs.items() if e.tag == "Project"]
        self.full = self.reach(self.start)

    def reach(self, starts, blocked=frozenset()):
        seen = {s for s in starts if s not in blocked}
        dq = deque(seen)
        while dq:
            for r in self.adj.get(dq.popleft(), ()):
                if r not in seen and r not in blocked:
                    seen.add(r)
                    dq.append(r)
        return seen

    def owned_by(self, k):
        return self.full - self.reach(self.start, blocked={k})


# --------------------------------------------------------------- project
def find_bin(proj, path):
    root = next(e for e in proj.root if e.tag == "RootProjectItem")
    cur = root
    for part in [x for x in path.split("/") if x.strip()]:
        nxt = None
        for it in cur.findall("ProjectItemContainer/Items/Item"):
            c = proj.get(it)
            if c is not None and c.tag == "BinProjectItem" and (c.findtext("ProjectItem/Name") or "").strip() == part.strip():
                nxt = c
                break
        if nxt is None:
            raise SystemExit(f"bin not found: {part!r} in {path!r}")
        parent, cur = cur, nxt
    return parent, cur


def sequence_of(proj, cpi):
    mc = proj.get(cpi.find("MasterClip"))
    if mc is None:
        return None, None
    for cref in mc.findall("Clips/Clip"):
        clip = proj.get(cref)
        src = proj.get(clip.find("Clip/Source")) if clip is not None else None
        seq_ref = src.find("SequenceSource/Sequence") if src is not None else None
        if seq_ref is not None:
            return mc, proj.get(seq_ref)
    return mc, None


def track_items(proj, seq):
    """Every track and clip/transition item under a sequence (for checks)."""
    out = []
    for tg in seq.findall("TrackGroups/TrackGroup/Second"):
        grp = proj.get(tg)
        if grp is None:
            continue
        for tr in grp.findall("TrackGroup/Tracks/Track"):
            t = proj.get(tr)
            out.append(t)
            for it in t.iter():
                if it.tag == "TrackItem" and (it.get("ObjectRef") or it.get("ObjectURef")):
                    ti = proj.get(it)
                    if ti is not None:
                        out.append(ti)
    return out


def summary(proj, seq):
    counts = []
    for idx in ("0", "1"):
        grp = proj.get(seq.find(f'TrackGroups/TrackGroup[@Index="{idx}"]/Second'))
        row = []
        for tr in grp.findall("TrackGroup/Tracks/Track") if grp is not None else []:
            t = proj.get(tr)
            items = next((x for x in t.iter() if x.tag == "ClipItems"), None)
            ti = items.find("TrackItems") if items is not None else None
            row.append(len(list(ti)) if ti is not None else 0)
        counts.append(row)
    return counts


def strip_multicam(el):
    props = el.find("Node/Properties")
    removed = []
    if props is not None:
        for c in list(props):
            if c.tag.startswith(MULTICAM_PREFIX):
                removed.append(f"{c.tag}={c.text}")
                props.remove(c)
    return removed


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--bin", required=True, help="source bin path, e.g. '03_Sequences/Interview Timelines'")
    ap.add_argument("--new-bin", required=True, help="name of the new sibling bin")
    ap.add_argument("--out")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    proj = Proj(a.project)
    g = Graph(proj)
    parent, src_bin = find_bin(proj, a.bin)
    for it in parent.findall("ProjectItemContainer/Items/Item"):
        c = proj.get(it)
        if c is not None and c.tag == "BinProjectItem" and (c.findtext("ProjectItem/Name") or "").strip() == a.new_bin.strip():
            raise SystemExit(f"a bin named {a.new_bin!r} already exists next to the source bin; refusing")

    # ---- plan: owned set per sequence item
    plan, claimed, problems = [], set(), []
    for it in src_bin.findall("ProjectItemContainer/Items/Item"):
        cpi = proj.get(it)
        if cpi is None or cpi.tag != "ClipProjectItem":
            continue
        name = cpi.findtext("ProjectItem/Name")
        mc, seq = sequence_of(proj, cpi)
        if seq is None:
            print(f"  skip (not a sequence): {name}")
            continue
        owned = g.owned_by(key(cpi))
        need = [mc, seq] + track_items(proj, seq)
        missing = [e.tag for e in need if key(e) not in owned]
        if missing:
            problems.append(f"{name}: sequence is shared with something else ({Counter(missing)}) -- cannot copy safely")
            continue
        if owned & claimed:
            problems.append(f"{name}: objects overlap with another sequence in the bin")
            continue
        claimed |= owned
        plan.append((name, cpi, mc, seq, owned))
    if problems:
        print("REFUSING:\n  " + "\n  ".join(problems))
        sys.exit(1)

    # GUID values present anywhere in the file, and where
    guid_home = {}
    for k, e in g.objs.items():
        for c in iter_own(e):
            t = (c.text or "").strip()
            if GUID.fullmatch(t):
                guid_home.setdefault(t, set()).add(k)

    next_id = max(int(e.get("ObjectID")) for e in proj.root if e.get("ObjectID")) + 1
    children = list(proj.root)
    position = {id(e): i for i, e in enumerate(children)}
    inserts = []          # (index of original, new element)
    new_cpis, report = [], []

    for name, cpi, mc, seq, owned in plan:
        idmap, uidmap = {}, {}
        for k in owned:
            if k[0] == "id":
                idmap[k[1]] = str(next_id)
                next_id += 1
            else:
                uidmap[k[1]] = str(uuid.uuid4())
        gmap = {gv: str(uuid.uuid4()) for gv, homes in guid_home.items() if homes <= owned}
        gmap.update(uidmap)  # a UID quoted as text inside the copy follows the copy

        clones = {}
        for k in sorted(owned, key=lambda k: position[id(g.objs[k])]):
            orig = g.objs[k]
            new = copy.deepcopy(orig)
            new.tail = orig.tail
            if k[0] == "id":
                new.set("ObjectID", idmap[k[1]])
            else:
                new.set("ObjectUID", uidmap[k[1]])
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
            clones[k] = new
            inserts.append((position[id(orig)], new))

        new_mc, new_seq, new_cpi = clones[key(mc)], clones[key(seq)], clones[key(cpi)]
        removed = strip_multicam(new_mc) + strip_multicam(new_seq)
        new_cpis.append(new_cpi)
        report.append((name, len(owned), len(gmap) - len(uidmap), removed, summary(proj, seq)))

    # ---- new bin next to the source bin
    new_bin = copy.deepcopy(src_bin)
    new_bin.set("ObjectUID", str(uuid.uuid4()))
    props = new_bin.find("ProjectItem/Node/Properties")
    for c in list(props):
        if c.tag.startswith("list.view.expanded.state.") or c.tag in ("ProjectViewState.ID", "Column.PropertyBool.Hide"):
            props.remove(c)
    new_bin.find("ProjectItem/Name").text = a.new_bin
    items_el = new_bin.find("ProjectItemContainer/Items")
    template, last_tail = items_el[0], items_el[-1].tail
    for c in list(items_el):
        items_el.remove(c)
    for i, cpi in enumerate(new_cpis):
        e = copy.deepcopy(template)
        e.set("Index", str(i))
        e.set("ObjectURef", cpi.get("ObjectUID"))
        items_el.append(e)
    if len(items_el):
        items_el[-1].tail = last_tail
    inserts.append((position[id(src_bin)], new_bin))

    pitems = parent.find("ProjectItemContainer/Items")
    src_ref = next(x for x in pitems if x.get("ObjectURef") == src_bin.get("ObjectUID"))
    ref = copy.deepcopy(src_ref)
    ref.set("ObjectURef", new_bin.get("ObjectUID"))
    ref.set("Index", str(len(pitems)))
    sep = pitems[0].tail if len(pitems) > 1 else src_ref.tail  # whitespace between items
    ref.tail, pitems[-1].tail = pitems[-1].tail, sep
    pitems.append(ref)

    # ---- report
    print(f"source bin : {a.bin}  ({len(plan)} sequences)")
    print(f"new bin    : {a.new_bin}  (inside {parent.findtext('ProjectItem/Name')})")
    total = 0
    for name, n, ng, removed, counts in report:
        total += n
        flag = "multicam flag removed" if removed else "already standard"
        print(f"  {name:45s} {n:4d} objects, {ng:3d} ids regenerated, V{counts[0]} A{counts[1]}  [{flag}]")
    print(f"total new objects: {total + 1}")
    if a.dry_run:
        print("dry run: nothing written")
        return

    # insert clones right after their originals (highest index first keeps positions valid)
    for idx, new in sorted(inserts, key=lambda x: x[0], reverse=True):
        proj.root.insert(idx + 1, new)
    out = a.out or os.path.splitext(a.project)[0] + "_Standard-Timelines.prproj"
    if os.path.abspath(out) == os.path.abspath(a.project):
        raise SystemExit("refusing to overwrite the input")
    proj.write(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
