#!/usr/bin/env python3
"""Read saves from GameCube memory cards: Dolphin GCI folders and raw card images (.raw).

    saves(path) -> [(name, data, mtime_key)]

`path` is a GCI folder (every *.gci in it), one .gci file, or a raw card image. `data` is the save's
contents without the GCI header. For a raw image the active directory and block table (the copy with
the higher update counter) are used and each save's block chain is followed.
"""
import glob
import os
import struct

GCI_HEADER = 0x40
BLOCK = 0x2000
DIR_ENTRY = 0x40
DIR_ENTRIES = 127
FIRST_DATA_BLOCK = 5


def _entry_name(ent):
    return ent[0x08:0x28].split(b"\0", 1)[0].decode("ascii", "replace")


def read_gci(path):
    data = open(path, "rb").read()
    return _entry_name(data[:DIR_ENTRY]), data[GCI_HEADER:]


def _active(img, a, b, counter_off):
    ca = struct.unpack(">h", img[a * BLOCK + counter_off:a * BLOCK + counter_off + 2])[0]
    cb = struct.unpack(">h", img[b * BLOCK + counter_off:b * BLOCK + counter_off + 2])[0]
    return a if ca >= cb else b


def read_raw(path):
    img = open(path, "rb").read()
    if len(img) < FIRST_DATA_BLOCK * BLOCK or len(img) % BLOCK:
        raise ValueError(f"{path}: not a GameCube memory card image ({len(img):,} bytes)")
    d = _active(img, 1, 2, 0x1FFA) * BLOCK   # directory: u16 update counter at 0x1FFA
    t = _active(img, 3, 4, 0x0004) * BLOCK   # block table: u16 update counter at 0x04
    nblocks = len(img) // BLOCK
    out = []
    for i in range(DIR_ENTRIES):
        ent = img[d + i * DIR_ENTRY:d + (i + 1) * DIR_ENTRY]
        if ent[:4] == b"\xff\xff\xff\xff":
            continue
        first, count = struct.unpack(">HH", ent[0x36:0x3A])
        blk, chunks = first, []
        for _ in range(count):
            if not FIRST_DATA_BLOCK <= blk < nblocks:
                raise ValueError(f"{path}: save {_entry_name(ent)!r} has a bad block chain")
            chunks.append(img[blk * BLOCK:(blk + 1) * BLOCK])
            nxt = struct.unpack(">H", img[t + 0x0A + 2 * (blk - FIRST_DATA_BLOCK):][:2])[0]
            blk = nxt
        out.append((_entry_name(ent), b"".join(chunks)))
    return out


def saves(path):
    """[(name, data, key)] where key changes whenever the underlying file changes."""
    path = os.path.expanduser(path)
    if os.path.isdir(path):
        res = []
        for f in sorted(glob.glob(os.path.join(path, "*.gci"))):
            st = os.stat(f)
            name, data = read_gci(f)
            res.append((name, data, (f, st.st_size, st.st_mtime_ns)))
        return res
    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime_ns)
    if path.lower().endswith(".gci"):
        name, data = read_gci(path)
        return [(name, data, key)]
    return [(name, data, key) for name, data in read_raw(path)]
