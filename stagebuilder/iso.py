"""Read files out of a Melee NTSC 1.02 disc image (the player's own; nothing from the game is in this repo)."""
import hashlib
import struct


class IsoError(ValueError):
    pass


def check_vanilla(path):
    """Raise IsoError unless the image is Melee NTSC 1.02 (GALE01, revision 2)."""
    with open(path, "rb") as f:
        head = f.read(8)
    if head[:4] in (b"CISO", b"RVZ\x01", b"WIA\x01"):
        fmt = head[:4].rstrip(b"\x01").decode("ascii", "replace")
        raise IsoError(f"{path}: compressed {fmt} disc image; convert it to an uncompressed .iso in Dolphin first")
    if head[:6] != b"GALE01":
        raise IsoError(f"{path}: not a Melee NTSC disc image (game id {head[:6]!r})")
    if head[7] != 2:
        raise IsoError(f"{path}: Melee NTSC 1.0{head[7]}; version 1.02 is required")


def read_fst(f):
    f.seek(0x424)
    fst_off, fst_size = struct.unpack(">II", f.read(8))
    f.seek(fst_off)
    fst = f.read(fst_size)
    n = struct.unpack(">I", fst[8:12])[0]
    str_base = n * 12
    files = {}
    for i in range(n):
        fn, fo, fl = struct.unpack(">III", fst[i * 12:i * 12 + 12])
        if (fn >> 24) & 1:
            continue
        end = fst.find(b"\x00", str_base + (fn & 0xFFFFFF))
        files[fst[str_base + (fn & 0xFFFFFF):end].decode("ascii", "ignore").lower()] = (fo, fl)
    return files


def read_file(path, name):
    """One file of the disc by name (case-insensitive), as bytes."""
    with open(path, "rb") as f:
        files = read_fst(f)
        if name.lower() not in files:
            raise IsoError(f"{path}: no {name} on the disc")
        off, size = files[name.lower()]
        f.seek(off)
        return f.read(size)


def sha1(data):
    return hashlib.sha1(data).hexdigest()
