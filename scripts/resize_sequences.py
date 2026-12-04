#!/usr/bin/env python3
"""
resize_sequences.py — change the frame size of every sequence in a bin and
rescale the clips so they cover the frame exactly as before.

For each sequence whose frame size differs from --width x --height:
  factor = new width / old width   (the aspect ratio must match, else refuse)
  * VideoTrackGroup/FrameRect, every VideoClipTrackItem/FrameRect and the
    MZ.Sequence.PreviewFrameSize* properties are set to the new size;
  * every video clip's Motion > Scale is multiplied by factor
    (50 % in 1920x1080 -> 100 % in 3840x2160). Scale Width follows when
    Uniform Scale is off. Position / Anchor Point are stored normalised
    (0.5:0.5 = centre), so they need no change;
  * a clip with default Motion (no Motion component = 100 %) gets a Motion
    component at 100 * factor, cloned from a default Motion in the project,
    the way Premiere materialises one when you touch the Scale value.
Keyframed Scale is refused (none expected); anything else on the clips
(Lumetri, opacity, crop, transitions) is left alone.

Works on the closed .prproj, never overwrites the input.

  python3 resize_sequences.py PROJECT.prproj --bin "03_Sequences/Some Bin" --width 3840 --height 2160 [--dry-run] [--out FILE]
"""
import argparse, copy, os, sys
import xml.etree.ElementTree as ET
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from multicam_to_standard import Proj, find_bin, sequence_of  # noqa: E402

MOTION = "AE.ADBE Motion"


def fmt(v):
    """Premiere writes floats as '50.' / '0.129593119025'."""
    s = f"{v:.12f}".rstrip("0")
    return s


def motion_of(proj, ti):
    chain = proj.get(ti.find("ClipTrackItem/ComponentOwner/Components"))
    for c in chain.findall("ComponentChain/Components/Component"):
        comp = proj.get(c)
        if comp is not None and comp.findtext("MatchName") == MOTION:
            return chain, comp
    return chain, None


def params(proj, comp):
    return {proj.get(pr).findtext("Name"): proj.get(pr) for pr in comp.findall("Component/Params/Param")}


def value(param):
    return param.findtext("StartKeyframe").split(",")[1]


def set_value(param, v):
    sk = param.find("StartKeyframe")
    parts = sk.text.split(",")
    parts[1] = fmt(v)
    sk.text = ",".join(parts)
    cv = param.find("CurrentValue")
    if cv is not None:
        cv.text = f"{v:g}"


DEFAULTS = {"Position": "0.5:0.5", "Scale": "100.", "Scale Width": "100.", " ": "true",
            "Rotation": "0.", "Anchor Point": "0.5:0.5", "Anti-flicker Filter": "0.",
            "Crop Left": "0.", "Crop Top": "0.", "Crop Right": "0.", "Crop Bottom": "0."}


def is_default_motion(proj, comp):
    ps = params(proj, comp)
    return all(n in ps for n in DEFAULTS) and all(
        ps[n].findtext("IsTimeVarying") != "true" and (n == "Scale" or value(ps[n]) == v)
        for n, v in DEFAULTS.items())


def video_items(proj, seq):
    grp = proj.get(seq.find('TrackGroups/TrackGroup[@Index="0"]/Second'))
    for i, tr in enumerate(grp.findall("TrackGroup/Tracks/Track")):
        t = proj.get(tr)
        items = t.find("ClipTrack/ClipItems/TrackItems")
        for it in (items if items is not None else []):
            ti = proj.get(it)
            if ti is not None and ti.tag == "VideoClipTrackItem":
                yield i + 1, ti


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--bin", required=True)
    ap.add_argument("--width", type=int, required=True)
    ap.add_argument("--height", type=int, required=True)
    ap.add_argument("--out")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    proj = Proj(a.project)
    _, bin_ = find_bin(proj, a.bin)
    new_rect = f"0,0,{a.width},{a.height}"
    next_id = max(int(e.get("ObjectID")) for e in proj.root if e.get("ObjectID")) + 1
    children = list(proj.root)
    position = {id(e): i for i, e in enumerate(children)}
    inserts = []

    # template for materialising a default Motion: any Motion whose params are all default
    template = next((e for e in proj.root if e.tag == "VideoFilterComponent" and e.findtext("MatchName") == MOTION
                     and is_default_motion(proj, e)), None)

    problems, log = [], []
    for it in bin_.findall("ProjectItemContainer/Items/Item"):
        cpi = proj.get(it)
        mc, seq = sequence_of(proj, cpi) if cpi is not None and cpi.tag == "ClipProjectItem" else (None, None)
        if seq is None:
            continue
        name = f"{cpi.findtext('ProjectItem/Name')}  [{seq.findtext('Name')}]"
        vtg = proj.get(seq.find('TrackGroups/TrackGroup[@Index="0"]/Second'))
        _, _, ow, oh = map(int, vtg.findtext("FrameRect").split(","))
        if (ow, oh) == (a.width, a.height):
            log.append(f"  unchanged  {name}: already {ow}x{oh}")
            continue
        if Fraction(a.width, ow) != Fraction(a.height, oh):
            problems.append(f"{name}: {ow}x{oh} -> {a.width}x{a.height} changes the aspect ratio")
            continue
        factor = a.width / ow
        log.append(f"  RESIZE     {name}: {ow}x{oh} -> {a.width}x{a.height} (scale x{factor:g})")
        vtg.find("FrameRect").text = new_rect
        props = seq.find("Node/Properties")
        for tag, v in (("MZ.Sequence.PreviewFrameSizeWidth", a.width), ("MZ.Sequence.PreviewFrameSizeHeight", a.height)):
            el = props.find(tag) if props is not None else None
            if el is not None:
                el.text = str(v)
        for track, ti in video_items(proj, seq):
            clip = proj.get(ti.find("ClipTrackItem/SubClip")).findtext("Name")
            fr = ti.find("FrameRect")
            if fr is not None:
                fr.text = new_rect
            chain, motion = motion_of(proj, ti)
            if motion is not None:
                ps = params(proj, motion)
                sc = ps["Scale"]
                if sc.findtext("IsTimeVarying") == "true":
                    problems.append(f"{name} V{track} {clip}: Scale is keyframed")
                    continue
                old = float(value(sc))
                set_value(sc, old * factor)
                extra = ""
                if value(ps[" "]) == "false":          # Uniform Scale off -> width is separate
                    sw = ps["Scale Width"]
                    set_value(sw, float(value(sw)) * factor)
                    extra = " (+ Scale Width)"
                log.append(f"      V{track} {clip}: scale {old:g}% -> {old * factor:g}%{extra}")
            else:
                if template is None:
                    problems.append("no default Motion component in the project to clone")
                    continue
                new_comp = copy.deepcopy(template)
                new_comp.tail = template.tail
                new_comp.set("ObjectID", str(next_id)); next_id += 1
                inserts.append((position[id(chain)], new_comp))
                for pr in new_comp.findall("Component/Params/Param"):
                    src = proj.byid[pr.get("ObjectRef")]
                    np_ = copy.deepcopy(src)
                    np_.tail = src.tail
                    np_.set("ObjectID", str(next_id)); next_id += 1
                    pr.set("ObjectRef", np_.get("ObjectID"))
                    if np_.findtext("Name") == "Scale":
                        set_value(np_, 100 * factor)
                    inserts.append((position[id(chain)], np_))
                # chain: drop the "default Motion" marker, put Motion first like Premiere does
                for tag in ("DefaultMotion", "DefaultMotionComponentID"):
                    el = chain.find(tag)
                    if el is not None:
                        chain.remove(el)
                cc = chain.find("ComponentChain")
                comps = cc.find("Components")
                ref = ET.Element("Component", {"Index": "0", "ObjectRef": new_comp.get("ObjectID")})
                if comps is None:                  # chain had no components at all
                    node = cc.find("Node")
                    comps = ET.SubElement(cc, "Components", {"Version": "1"})
                    comps.text, ref.tail, comps.tail = "\n\t\t\t\t", "\n\t\t\t", node.tail
                    node.tail = "\n\t\t\t"
                    comps.append(ref)
                else:
                    ref.tail = comps.text
                    comps.insert(0, ref)
                    for i, c in enumerate(comps):
                        c.set("Index", str(i))
                log.append(f"      V{track} {clip}: default 100% -> Motion added at {100 * factor:g}%")

    print("\n".join(log))
    if problems:
        print("REFUSING:\n  " + "\n  ".join(problems))
        sys.exit(1)
    if a.dry_run:
        print("dry run: nothing written")
        return
    # new objects go right after their chain (reverse order keeps indices valid; stable within a chain)
    for _, (idx, new) in sorted(enumerate(inserts), key=lambda x: (x[1][0], x[0]), reverse=True):
        proj.root.insert(idx + 1, new)
    out = a.out or os.path.splitext(a.project)[0] + f"_{a.width}x{a.height}.prproj"
    if os.path.abspath(out) == os.path.abspath(a.project):
        raise SystemExit("refusing to overwrite the input")
    proj.write(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
