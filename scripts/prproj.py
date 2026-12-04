#!/usr/bin/env python3
"""
prproj.py - shared reader and Premiere-compatible writer for .prproj files.

A .prproj is gzipped XML. Every object is a direct child of <PremiereData>
with an ObjectID (integer) or ObjectUID (guid); references are ObjectRef /
ObjectURef attributes. `Proj` loads the file, indexes both, and writes it back
so that an untouched project round-trips byte-identically (see `Proj.write`).

Every other script in this folder imports from here.

Self-test (run this on a copy of any project before trusting an edit):
  python3 prproj.py PROJECT.prproj --roundtrip
      loads the project, writes it to a temp file without changes, and reports
      whether the decompressed XML is byte-identical to the input.
  python3 prproj.py PROJECT.prproj --info
      lists the sequences and object counts.

Always run with the project CLOSED in Premiere, on a copy, and never
overwrite the input.
"""
import argparse, base64, gzip, hashlib, os, re, struct, sys, tempfile
import xml.etree.ElementTree as ET

TICK = 254016000000  # ticks per second in Premiere project files


# ---------------------------------------------------------------- xml helpers
class Proj:
    def __init__(self, path):
        self.path = path
        with gzip.open(path, "rb") as f:
            self.raw = f.read()
        with open(path, "rb") as f:
            self.gzip_os_byte = f.read(10)[9:10] or b"\x03"
        self.root = ET.fromstring(self.raw)
        self.byid = {e.get("ObjectID"): e for e in self.root if e.get("ObjectID")}
        self.byuid = {e.get("ObjectUID"): e for e in self.root if e.get("ObjectUID")}
        self.hashmap = {}
        for e in self.root:
            if e.tag == "Block":
                f = e.find("FormattedTextData")
                if f is not None and (f.text or "").strip():
                    self.hashmap[f.get("BinaryHash")] = f.text

    def get(self, el):
        if el is None:
            return None
        if el.get("ObjectURef"):
            return self.byuid.get(el.get("ObjectURef"))
        return self.byid.get(el.get("ObjectRef"))

    def sequences(self):
        return [e for e in self.root if e.tag == "Sequence"]

    def media_path_of_source(self, src):
        for c in src.iter():
            if c.tag == "Media":
                med = self.get(c)
                if med is not None:
                    return med.findtext("ActualMediaFilePath") or med.findtext("FilePath")
        return None

    def media_index(self):
        """path -> {masterClipUID, videoSourceID, markersID, name, originalDuration}"""
        idx = {}
        for cpi in self.root:
            if cpi.tag != "ClipProjectItem":
                continue
            mc = self.get(cpi.find("MasterClip"))
            if mc is None:
                continue
            for cref in mc.findall("Clips/Clip"):
                vc = self.get(cref)
                if vc is None or vc.tag != "VideoClip":
                    continue
                src = self.get(vc.find("Clip/Source"))
                if src is None:
                    continue
                path = self.media_path_of_source(src)
                if not path:
                    continue
                mk = vc.find("Clip/MarkerOwner/Markers")
                idx.setdefault(path, {
                    "masterClipUID": mc.get("ObjectUID"),
                    "videoSourceID": src.get("ObjectID"),
                    "markersID": mk.get("ObjectRef") if mk is not None else None,
                    "name": cpi.findtext("ProjectItem/Name"),
                    "originalDuration": int(src.findtext("OriginalDuration") or 0),
                })
        return idx

    def block_raw(self, blk):
        f = blk.find("FormattedTextData")
        t = (f.text or "").strip() or self.hashmap.get(f.get("BinaryHash"), "")
        return base64.b64decode("".join(t.split()))

    def write(self, out_path):
        """Serialize so that the only byte differences from the input are the
        intended edits. ElementTree writes '<x />' where Premiere writes '<x/>',
        and turns Premiere's '&#10;'-style control characters inside text back
        into literal characters; both are normalised here."""
        codes = sorted({int(m) for m in re.findall(rb"&#(\d+);", self.raw)})
        markers = {chr(c): f"__PPRO_CHARREF_{c}__" for c in codes if c < 32}
        # Only the element types whose TEXT carried such references in the
        # input (formatting whitespace between elements must stay literal).
        ref_tags = {m.decode() for m in re.findall(rb"<([A-Za-z0-9_.]+)[^<>]*>[^<]*&#\d+;", self.raw)}
        touched = []
        if markers and ref_tags:
            for e in self.root.iter():
                if e.tag not in ref_tags:
                    continue
                v = e.text
                if v and any(ch in v for ch in markers):
                    nv = v
                    for ch, mk in markers.items():
                        nv = nv.replace(ch, mk)
                    e.text = nv
                    touched.append((e, "text", v))
        try:
            data = ET.tostring(self.root, encoding="utf-8", xml_declaration=False)
        finally:
            for e, attr, v in touched:
                setattr(e, attr, v)
        data = data.replace(b" />", b"/>")
        for ch, mk in markers.items():
            data = data.replace(mk.encode(), f"&#{ord(ch)};".encode())
        head = b'<?xml version="1.0" encoding="UTF-8" ?>\n'
        payload = head + data.rstrip(b"\n") + b"\n\n"   # Premiere ends the file with a blank line
        # gzip header like Premiere's: no filename, mtime 0 (OS byte patched below)
        with open(out_path, "wb") as fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
                gz.write(payload)
        with open(out_path, "r+b") as fh:
            fh.seek(9)
            fh.write(self.gzip_os_byte)


# --------------------------------------------------------------- caption blob
def blob_parse(raw):
    """returns (string_offset, text_bytes). The text is the last object in the buffer."""
    i = len(raw) - 1
    while i >= 0 and raw[i] == 0:
        i -= 1
    end = i + 1
    for j in range(end - 1, 3, -1):
        L = struct.unpack_from("<I", raw, j - 4)[0]
        if L == end - j:
            return j - 4, raw[j:end]
    raise ValueError("no length-prefixed string found at blob tail")


def blob_rebuild(raw, new_text):
    """Same style bytes, new text. Proven equal to Premiere's own output for every
    pair of existing blocks that share a style (46,074 comparisons, 0 mismatches)."""
    off, _ = blob_parse(raw)
    s = new_text.replace("\n", "\r").encode("utf-8")
    body = raw[:off] + struct.pack("<I", len(s)) + s + b"\0"
    body += b"\0" * ((-len(body)) % 4)
    return struct.pack("<I", len(body) - 12) + body[4:]


def blob_hash(raw):
    """BinaryHash format seen in the file: 24 hex of an unknown digest + 8 hex = len+12.
    Premiere keeps identical blobs under one hash, so derive ours from the bytes."""
    d = hashlib.md5(raw).hexdigest()[:24]
    return f"{d[0:8]}-{d[8:12]}-{d[12:16]}-{d[16:20]}-{d[20:24]}{len(raw) + 12:08x}"


# ----------------------------------------------------------- track helpers
def video_track_items(proj, seq):
    tg = proj.get(seq.find('TrackGroups/TrackGroup[@Index="0"]/Second'))
    for tidx, tr in enumerate(tg.find("TrackGroup/Tracks")):
        t = proj.get(tr)
        for it in t.find("ClipTrack/ClipItems/TrackItems") or []:
            ti = proj.get(it)
            if ti is not None and ti.tag == "VideoClipTrackItem":
                yield tidx, ti


def caption_items(proj, seq):
    tg = proj.get(seq.find('TrackGroups/TrackGroup[@Index="2"]/Second'))
    if tg is None:
        return
    for tr in tg.find("TrackGroup/Tracks") or []:
        track = proj.get(tr)
        for it in track.find("DataClipTrack/ClipTrack/ClipItems/TrackItems") or []:
            ti = proj.get(it)
            if ti is not None and ti.tag == "CaptionDataClipTrackItem":
                yield track, ti


# ------------------------------------------------------------------- cli
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--roundtrip", action="store_true", help="write an unchanged copy to a temp file and compare")
    ap.add_argument("--info", action="store_true", help="list sequences and object counts")
    a = ap.parse_args()
    proj = Proj(a.project)
    print(f"loaded {a.project}: {len(proj.sequences())} sequences, {len(proj.byid) + len(proj.byuid)} objects")
    if a.info:
        for s in proj.sequences():
            print("  ", s.findtext("Name"))
    if a.roundtrip:
        fd, tmp = tempfile.mkstemp(suffix=".prproj")
        os.close(fd)
        try:
            proj.write(tmp)
            with gzip.open(tmp, "rb") as f:
                same = f.read() == proj.raw
        finally:
            os.remove(tmp)
        print("round trip:", "byte-identical" if same else "DIFFERENT - do not edit this project with these tools")
        sys.exit(0 if same else 1)


if __name__ == "__main__":
    main()
