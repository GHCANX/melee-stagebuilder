#!/usr/bin/env python3
"""Turn Stage Builder exports (memory card saves) into .xdelta + .stagedoc files.

The builder ISO's Export writes a memory card file whose data holds an export container:

    offset  size  field
    0       4     magic 'SBX1'
    4       4     u32 BE  xdelta length (X)
    8       4     u32 BE  stagedoc length (D)
    12      4     u32 BE  target slot file name, 4 ASCII chars (e.g. 'GrMc')
    16      X     xdelta (vanilla 1.02 ISO -> ISO with this stage in the target slot)
    16+X    D     stagedoc (binary StageDoc, see stagedoc.py)

The container may sit after the save's banner/icon/comment data, so it is found by its magic.
Input can be a Dolphin GCI-folder save (.gci: 0x40-byte header + data), a raw save dump, or a
directory (every *.gci in it is converted; e.g. Dolphin's User/GC/USA/Card A).

Usage:
    gci2xdelta.py SAVE.gci [...] [-o OUTDIR]
    gci2xdelta.py "~/.local/share/dolphin-emu/GC/USA/Card A" -o exported_stages
"""
import argparse
import glob
import os
import struct
import sys

MAGIC = b"SBX1"
GCI_HEADER = 0x40


def extract(data):
    i = data.find(MAGIC)
    if i < 0:
        return None
    xlen, dlen = struct.unpack(">II", data[i + 4:i + 12])
    slot = data[i + 12:i + 16].decode("ascii", "replace")
    xs = i + 16
    xd = data[xs:xs + xlen]
    doc = data[xs + xlen:xs + xlen + dlen]
    if len(xd) != xlen or len(doc) != dlen:
        raise ValueError("truncated export container")
    if xd[:3] != b"\xd6\xc3\xc4":
        raise ValueError("container does not hold a VCDIFF/xdelta stream")
    return slot, xd, doc


def doc_name(doc):
    # StageDoc header: 'STG1', u16 version, name[24]
    if doc[:4] == b"STG1":
        raw = doc[6:30].split(b"\0", 1)[0].decode("ascii", "replace").strip()
        if raw:
            return "".join(c if c.isalnum() or c in "-_ " else "_" for c in raw).strip().replace(" ", "_")
    return None


def convert(path, outdir):
    data = open(path, "rb").read()
    res = extract(data)
    if res is None:
        return False
    slot, xd, doc = res
    base = doc_name(doc) or os.path.splitext(os.path.basename(path))[0]
    stem = os.path.join(outdir, f"{base}_{slot}")
    open(stem + ".xdelta", "wb").write(xd)
    open(stem + ".stagedoc", "wb").write(doc)
    print(f"{path} -> {stem}.xdelta ({len(xd):,} bytes), {stem}.stagedoc ({len(doc):,} bytes), slot {slot}")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("-o", "--outdir", default=".")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    files = []
    for p in a.inputs:
        p = os.path.expanduser(p)
        files += sorted(glob.glob(os.path.join(p, "*.gci"))) if os.path.isdir(p) else [p]
    n = 0
    for f in files:
        try:
            n += convert(f, a.outdir)
        except ValueError as e:
            print(f"{f}: {e}", file=sys.stderr)
    if not n:
        print("no Stage Builder exports found", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
