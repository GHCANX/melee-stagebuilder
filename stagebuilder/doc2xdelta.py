#!/usr/bin/env python3
"""Build a Stage Builder stage (StageDoc) into an .xdelta for a vanilla GALE01 1.02 ISO.

The stage is the Canvas engine (engine/canvas.c + hsdtool/Canvas.cs) in
a target slot (--slot GrMc = Mute City, the default; GrFz = Flat Zone; GrPu = Poke Floats; GrVe = Venom;
GrCs = Peach's Castle) with the doc
baked into that slot's .dat (yakumono_param + Tb.docOff). Everything else in the build is independent of
the doc, so two builds for one slot differ only in those 4096 bytes.

  doc2xdelta.py DOC [--slot GrXx] [-o OUT.xdelta]
      DOC is a .json (see ../examples/demo.json) or a binary .stagedoc (stagedoc.py). Writes OUT (default
      <doc name>_<slot>.xdelta next to the doc): vanilla ISO -> ISO with Canvas showing DOC in that slot.

  doc2xdelta.py --combo DOC:GrXx [DOC:GrXx ...] -o OUT.xdelta
      Several custom stages in one ISO, one per slot (each slot at most once): their .dat files, main.dol
      hooks and stage-select icons are independent (checked as for the physics-stage combined ISO).

  doc2xdelta.py --template [--slot GrXx] [-o template_<slot>.xdelta]
      Builds with the doc buffer filled with marker.bin (4096 fixed random bytes) and encodes with
      `xdelta3 -e -n -S none` (no checksum, no secondary compression), so the marker is stored as one
      literal ADD run. Writes the delta and a sidecar <out>.json with the marker's byte offset in the
      delta. Overwriting those 4096 bytes with any StageDoc gives a valid delta for that doc (what the
      builder ISO's in-game export does; patch_template() below does it on the PC).

  doc2xdelta.py --check-template TEMPLATE.xdelta DOC
      Patches the template with DOC, decodes it against the vanilla ISO and compares the result with a
      direct build of DOC (GrMc.dat bytes and the whole ISO's SHA-1; decoding is streamed, no ISO is
      written to disk).

Run builds under the shared build lock, e.g.
  flock <lock> python3 stagebuilder/doc2xdelta.py examples/demo.json
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import stagedoc  # noqa: E402

MARKER = os.path.join(HERE, "marker.bin")
SLOTS = ("GrMc", "GrFz", "GrPu", "GrVe", "GrCs")   # build.CANVAS_SLOTS


def _b():
    import build as b
    return b


def _cfg(slot):
    if slot not in SLOTS:
        raise ValueError(f"slot must be one of {', '.join(SLOTS)}")
    b = _b()
    return b.STAGES[b.CANVAS_KEYS[slot]]


_built = set()


def build_dat(doc_bytes, tag, slot="GrMc", base_sss=None, sss_out=None):
    """Compile the blob and build the slot's canvas .dat with doc_bytes baked in; returns (dat, sss, blob size).
    base_sss chains the stage-select patch onto an already patched MnSlMap.usd (--combo)."""
    b = _b()
    os.environ.pop("CANVAS_CAM_MIN", None)          # debug-only knob: never in a shipped build
    cfg = _cfg(slot)
    os.makedirs(b.WORK, exist_ok=True)
    if "dotnet" not in _built:
        b.run([b.DOTNET, "build", b.BUILDER_DIR, "-c", "Release", "-v", "q"], stdout=subprocess.DEVNULL)
        _built.add("dotnet")
    base = os.path.join(b.WORK, cfg["stage_file"])
    b.extract(cfg["stage_file"], base)
    blob = b.build_blob(cfg, False)
    docp = os.path.join(b.WORK, f"canvas_{tag}_{slot}.stagedoc")
    open(docp, "wb").write(doc_bytes)
    dat = os.path.join(b.WORK, f"canvas_{tag}_{slot}.dat")
    b.run([b.DOTNET, b.BUILDER_DLL, cfg["builder_mode"], base, dat, blob, docp, slot])
    sss = b.build_sss(cfg, base_sss, sss_out)
    return dat, sss, os.path.getsize(blob)


def build_xdelta(doc_bytes, out, tag, template=False, slot="GrMc"):
    """Full ISO build -> xdelta (the temporary 1.4 GB ISO is removed afterwards)."""
    b = _b()
    cfg = _cfg(slot)
    dat, sss, blob_size = build_dat(doc_bytes, tag, slot)
    iso = os.path.join(b.TMP_ISO_DIR, f"canvas_{tag}_{slot}.iso")
    shutil.copyfile(b.VANILLA_ISO, iso)
    try:
        with open(iso, "r+b") as f:
            b.patch_stage(f, cfg, dat, blob_size)
            b.splice_file(f, "MnSlMap.usd", open(sss, "rb").read(), cfg["title"])
        opts = ["-n", "-S", "none"] if template else []
        b.run([b.XDELTA, "-f", "-e", *opts, "-s", b.VANILLA_ISO, iso, out])
    finally:
        os.remove(iso)
    print(f"{out}: {os.path.getsize(out):,} bytes")
    return dat


def build_combo(items, out):
    """items: [(doc bytes, slot)] -> one xdelta with every doc in its slot."""
    b = _b()
    slots = [sl for _, sl in items]
    if len(set(slots)) != len(slots):
        raise ValueError("each slot can hold only one stage in a combined ISO")
    sss = None
    parts = []
    for i, (doc, slot) in enumerate(items):
        dat, sss, blob_size = build_dat(doc, f"combo{i}", slot, sss,
                                        os.path.join(b.WORK, f"canvas_combo{i}_MnSlMap.usd"))
        parts.append((_cfg(slot), dat, blob_size))
    b.check_combo_conflicts(parts)
    iso = os.path.join(b.TMP_ISO_DIR, "canvas_combo.iso")
    shutil.copyfile(b.VANILLA_ISO, iso)
    try:
        with open(iso, "r+b") as f:
            for cfg, dat, blob_size in parts:
                b.patch_stage(f, cfg, dat, blob_size)
            b.splice_file(f, "MnSlMap.usd", open(sss, "rb").read(), "Stage Builder combo")
        b.run([b.XDELTA, "-f", "-e", "-s", b.VANILLA_ISO, iso, out])
    finally:
        os.remove(iso)
    print(f"{out}: {os.path.getsize(out):,} bytes ({', '.join(slots)})")


def find_doc(dat_bytes, doc_bytes):
    off = dat_bytes.find(doc_bytes)
    if off < 0 or dat_bytes.find(doc_bytes, off + 1) >= 0:
        raise RuntimeError("doc not found exactly once in the built .dat")
    return off


def patch_template(template_bytes, meta, doc_bytes):
    """Template delta + a StageDoc -> delta for that doc (the marker run replaced in place)."""
    off, size = meta["marker_offset"], meta["marker_size"]
    if len(doc_bytes) != size:
        raise ValueError(f"doc must be {size} bytes")
    if hashlib.sha1(template_bytes[off:off + size]).hexdigest() != meta["marker_sha1"]:
        raise ValueError("template does not hold the marker at the recorded offset")
    return template_bytes[:off] + doc_bytes + template_bytes[off + size:]


def make_template(out, slot="GrMc"):
    marker = open(MARKER, "rb").read()
    if len(marker) != stagedoc.SIZE:
        raise RuntimeError("marker.bin must be 4096 bytes")
    dat = build_xdelta(marker, out, "template", template=True, slot=slot)
    delta = open(out, "rb").read()
    off = delta.find(marker)
    if off < 0:
        raise RuntimeError("marker is not one contiguous run in the delta (xdelta split or copied it)")
    if delta.find(marker, off + 1) >= 0:
        raise RuntimeError("marker found twice in the delta")
    datb = open(dat, "rb").read()
    b = _b()
    with open(b.VANILLA_ISO, "rb") as iso:
        _, files = b.read_fst(iso)
    gr = next(f for f in files if f["name"] == slot + ".dat")
    sss = os.path.join(b.WORK, b.ftag(_cfg(slot)) + "_MnSlMap.usd")
    meta = dict(slot=slot + ".dat", marker_offset=off, marker_size=len(marker),
                marker_sha1=hashlib.sha1(marker).hexdigest(),
                dat_sha1=hashlib.sha1(datb).hexdigest(), sss_sha1=hashlib.sha1(open(sss, "rb").read()).hexdigest(),
                doc_offset_in_dat=find_doc(datb, marker), dat_size=len(datb),
                dat_iso_offset=gr["offset"], xdelta_options="-e -n -S none",
                delta_size=len(delta), delta_sha1=hashlib.sha1(delta).hexdigest())
    side = os.path.splitext(out)[0] + ".json"
    json.dump(meta, open(side, "w"), indent=2)
    print(f"marker at delta offset {off:#x} ({off:,}); {slot}.dat offset {meta['doc_offset_in_dat']:#x}; sidecar {side}")
    return meta


def template_path(slot="GrMc"):
    return os.path.join(ROOT, "build", "templates", f"template_{slot}.xdelta")


def ensure_template(slot="GrMc", out=None):
    """The template delta for the current Canvas build: (path, sidecar dict). Builds GrMc.dat with the
    marker doc (cheap) and compares it and the stage-select file with the sidecar's hashes; makes a new
    template (full ISO build + encode) only when they differ. Used by the builder ISO build."""
    out = out or template_path(slot)
    marker = open(MARKER, "rb").read()
    dat, sss, _ = build_dat(marker, "tmplcheck", slot)
    dat_sha = hashlib.sha1(open(dat, "rb").read()).hexdigest()
    sss_sha = hashlib.sha1(open(sss, "rb").read()).hexdigest()
    side = os.path.splitext(out)[0] + ".json"
    if os.path.exists(out) and os.path.exists(side):
        meta = json.load(open(side))
        if (meta.get("dat_sha1"), meta.get("sss_sha1")) == (dat_sha, sss_sha) and \
                hashlib.sha1(open(out, "rb").read()).hexdigest() == meta.get("delta_sha1"):
            print(f"template {out} is current (marker at {meta['marker_offset']})")
            return out, meta
    print(f"template {out} is missing or stale: rebuilding")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    return out, make_template(out, slot)


def decode_hash(delta_path, slot_off, slot_size):
    """Decode delta_path against the vanilla ISO into a pipe: (ISO sha1, bytes of [slot_off, +slot_size))."""
    b = _b()
    p = subprocess.Popen([b.XDELTA, "-d", "-c", "-s", b.VANILLA_ISO, delta_path], stdout=subprocess.PIPE)
    h = hashlib.sha1()
    pos, grab = 0, bytearray()
    while True:
        chunk = p.stdout.read(1 << 22)
        if not chunk:
            break
        h.update(chunk)
        lo, hi = max(slot_off, pos), min(slot_off + slot_size, pos + len(chunk))
        if lo < hi:
            grab += chunk[lo - pos:hi - pos]
        pos += len(chunk)
    if p.wait() != 0:
        raise RuntimeError(f"xdelta3 -d failed on {delta_path}")
    return h.hexdigest(), bytes(grab)


def check_template(template, doc_path):
    b = _b()
    meta = json.load(open(os.path.splitext(template)[0] + ".json"))
    slot = meta["slot"][:4]
    doc = stagedoc.load(doc_path)
    patched = os.path.join(b.WORK, "canvas_from_template.xdelta")
    open(patched, "wb").write(patch_template(open(template, "rb").read(), meta, doc))
    direct = os.path.join(b.WORK, "canvas_direct.xdelta")
    dat = build_xdelta(doc, direct, "direct", slot=slot)
    datb = open(dat, "rb").read()
    if len(datb) != meta["dat_size"]:
        raise RuntimeError(f"direct {slot}.dat is {len(datb)} bytes, template's {meta['dat_size']}")
    h1, g1 = decode_hash(patched, meta["dat_iso_offset"], meta["dat_size"])
    h2, g2 = decode_hash(direct, meta["dat_iso_offset"], meta["dat_size"])
    ok = g1 == datb and g2 == datb and h1 == h2
    print(f"template+doc ISO sha1 {h1}\ndirect build ISO sha1 {h2}")
    print(f"{slot}.dat from template == direct build: {g1 == datb}; direct delta's GrMc.dat == built: {g2 == datb}")
    print("OK: the patched template decodes to the direct build" if ok else "MISMATCH")
    return ok


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("doc", nargs="?", help=".json or .stagedoc")
    ap.add_argument("-o", "--out")
    ap.add_argument("--slot", default="GrMc", choices=SLOTS)
    ap.add_argument("--combo", nargs="+", metavar="DOC:SLOT")
    ap.add_argument("--template", action="store_true")
    ap.add_argument("--check-template", nargs=2, metavar=("TEMPLATE", "DOC"))
    a = ap.parse_args(argv)
    if a.check_template:
        return 0 if check_template(*a.check_template) else 1
    if a.combo:
        if not a.out:
            ap.error("--combo needs -o OUT.xdelta")
        items = []
        for it in a.combo:
            path, _, slot = it.rpartition(":")
            if not path or slot not in SLOTS:
                ap.error(f"{it}: expected DOC:SLOT with SLOT one of {', '.join(SLOTS)}")
            doc = stagedoc.load(path)
            for w in stagedoc.validate(doc):
                print(f"warning ({path}):", w)
            items.append((doc, slot))
        build_combo(items, a.out)
        return 0
    if a.template:
        out = a.out or template_path(a.slot)
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        make_template(out, a.slot)
        return 0
    if not a.doc:
        ap.error("give a doc, --template or --check-template")
    doc = stagedoc.load(a.doc)
    for w in stagedoc.validate(doc):
        print("warning:", w)
    out = a.out or f"{os.path.splitext(a.doc)[0]}_{a.slot}.xdelta"
    build_xdelta(doc, out, "doc", slot=a.slot)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
