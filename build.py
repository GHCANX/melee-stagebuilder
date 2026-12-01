#!/usr/bin/env python3
"""Build the Melee Stage Builder ISO / xdelta, or a single Canvas stage, from source.

  python3 build.py builder          # Stage Builder ISO + stage_builder.xdelta (rebuilds export templates)
  python3 build.py canvas_GrFz      # one Canvas stage (examples/demo.json or $CANVAS_DOC) in a slot
  python3 build.py all              # every target below

Pipeline per target:
  1. compile engine/<source>.c to a relocation-free PowerPC blob (clang --target=powerpc-unknown-eabi)
  2. build the stage .dat with hsdtool (clones the vanilla file, adds the Canvas joints / textures / doc)
  3. patch the stage-select screen (MnSlMap.usd) with a generated icon and name
  4. copy the vanilla ISO, splice in the .dat and MnSlMap.usd, patch main.dol, write an .xdelta

Configuration (environment):
  MELEE_ISO        vanilla NTSC 1.02 ISO (GALE01 r2)       default ./vanilla_melee.iso
  SB_OUT_DIR       where the kept Stage Builder ISO goes    default ./out
  SB_TMP_DIR       temporary 1.4 GB ISOs                    default $SB_OUT_DIR/tmp
  DOTNET           dotnet executable                         default `dotnet` on PATH, else /tmp/dotnet/dotnet
  XDELTA           xdelta3 executable                        default `xdelta3` on PATH
  LLVM_SUFFIX      suffix of llvm-objdump / llvm-objcopy     default -19
  CANVAS_DOC       StageDoc baked into canvas_* targets      default examples/demo.json
  SB_SCRIPT        debug: scripted-input player (tests/sb_e2e.py)
"""
import json
import os
import shutil
import struct
import subprocess
import sys
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
VANILLA_ISO = os.path.abspath(os.environ.get("MELEE_ISO", os.path.join(ROOT, "vanilla_melee.iso")))
XDELTA = os.environ.get("XDELTA") or shutil.which("xdelta3") or "xdelta3"
DOTNET = os.environ.get("DOTNET") or shutil.which("dotnet") or "/tmp/dotnet/dotnet"
LLVM = os.environ.get("LLVM_SUFFIX", "-19")
BUILDER_DIR = os.path.join(ROOT, "hsdtool")
BUILDER_DLL = os.path.join(BUILDER_DIR, "bin", "Release", "net8.0", "hsdtool.dll")
PHYS_DIR = os.path.join(ROOT, "engine")
SB_DIR = os.path.join(ROOT, "stagebuilder")
WORK = os.path.join(ROOT, "build")
ISO_DIR = os.path.abspath(os.environ.get("SB_OUT_DIR", os.path.join(ROOT, "out")))
TMP_ISO_DIR = os.path.abspath(os.environ.get("SB_TMP_DIR", os.path.join(ISO_DIR, "tmp")))
os.makedirs(TMP_ISO_DIR, exist_ok=True)

TB_OFF = 0x40
CODE_OFF = 0x200
FN_ICINVALIDATE = 0x803448D4
FN_UPDATE_MAPCOLL = 0x801C2FE0
BASE_SLP = os.environ.get("SB_REPLAY", "")   # tests only: any Slippi replay (.slp)
DOLPHIN = os.environ.get("SB_DOLPHIN", os.path.expanduser("~/.config/Slippi Launcher/playback/Slippi_Playback-x86_64.AppImage"))

# Takeover slots: the slot's main map group carries the whole arena (engine/takeover.py).
sys.path[:0] = [PHYS_DIR, SB_DIR]
import takeover as _takeover  # noqa: E402
STAGES = {}


# Canvas engine (engine/canvas.c, hsdtool/Canvas.cs; docs/stage_builder.md): one build per target slot,
# "canvas" = Mute City (GrMc.dat), "canvas_GrXx" = the other CANVAS_SLOTS (slot tables: engine/takeover.py SLOTS,
# hsdtool/Canvas.cs Slots). The StageDoc baked into the .dat comes from $CANVAS_DOC: a .json or binary .stagedoc,
# or any other 4096-byte file taken verbatim (the export template's marker); default examples/demo.json.
# The doc is slot-independent. See stagebuilder/doc2xdelta.py (--slot).
def _canvas_doc(slot):
    def extra():
        import stagedoc
        src = os.environ.get("CANVAS_DOC") or os.path.join(ROOT, "examples", "demo.json")
        raw = open(src, "rb").read()
        data = raw if len(raw) == stagedoc.SIZE and raw[:4] != stagedoc.MAGIC else stagedoc.load(src)
        out = os.path.join(WORK, f"canvas_doc_{slot}.bin")
        os.makedirs(WORK, exist_ok=True)
        open(out, "wb").write(data)
        return [out, slot]
    return extra


# Export slots: the three originals plus the two largest VS stages whose takeover tables already existed
# (Venom 2.3 MB, Princess Peach's Castle 1.5 MB). See docs/slots.md.
CANVAS_SLOTS = ("GrMc", "GrFz", "GrPu", "GrVe", "GrCs")
CANVAS_KEYS = {s: "canvas" if s == "GrMc" else f"canvas_{s}" for s in CANVAS_SLOTS}


def _canvas_cfg(slot):
    s = _takeover.SLOTS[slot + ".dat"]
    key = CANVAS_KEYS[slot]
    cfg = _takeover.stage_cfg(
        "canvas", "Canvas", slot + ".dat", "canvas.c", "cv_entry", s["stage_id"],
        f"Super Smash Bros. Melee (Canvas {slot}).iso" if slot != "GrMc" else "Super Smash Bros. Melee (Canvas).iso",
        "canvas.xdelta" if slot == "GrMc" else f"canvas_{slot}.xdelta",
        s["sss"], _takeover.icon_canvas, defines={"YP_R13": s["yp_r13"]})
    cfg.update(subtitle="STAGE BUILDER", banner="Canvas", builder_extra=_canvas_doc(slot), tag=key)
    return cfg


STAGES["canvas"] = dict(title="Canvas (Stage Builder)", stage_file="GrMc.dat", **_canvas_cfg("GrMc"))
STAGES["canvas_GrFz"] = dict(title="Canvas (Stage Builder, Flat Zone)", stage_file="GrFz.dat", **_canvas_cfg("GrFz"))
STAGES["canvas_GrPu"] = dict(title="Canvas (Stage Builder, Poke Floats)", stage_file="GrPu.dat", **_canvas_cfg("GrPu"))
STAGES["canvas_GrVe"] = dict(title="Canvas (Stage Builder, Venom)", stage_file="GrVe.dat", **_canvas_cfg("GrVe"))
STAGES["canvas_GrCs"] = dict(title="Canvas (Stage Builder, Peach's Castle)", stage_file="GrCs.dat", **_canvas_cfg("GrCs"))


# Stage Builder ISO (engine/builder.c: canvas_core.h + the in-match editor; same Canvas .dat plus marker
# joints, the starter doc and the export templates). A standalone ISO kept in SB_OUT_DIR, plus
# out/stage_builder.xdelta; uses the Mute City slot (GrMc.dat). The export templates (build/templates/,
# doc2xdelta.py --template) are rebuilt first when the Canvas build they were made from has changed.
# SB_SCRIPT=<script.bin> (debug only, see tests/sb_e2e.py) compiles in the scripted-input player.
def _builder_extra():
    import stagedoc
    starter = os.path.join(WORK, "builder_starter.stagedoc")
    open(starter, "wb").write(stagedoc.load(os.path.join(ROOT, "examples", "starter.json")))
    args = [starter]
    if os.environ.get("SB_SCRIPT"):
        args.append(os.environ["SB_SCRIPT"])
    return args


# Export template pack (builder.c startRead / endRead): the builder ISO's GrTe.dat (the debug-only Test stage,
# never loaded in play) holds one template xdelta per export slot (doc2xdelta.ensure_template, rebuilt when its
# slot's Canvas build changed):
#   +00 u32 file size, +04 'SBT1', +08 u32 count, +0C 0, +10 count x { char slot[4]; u32 offset, length,
#   markerOff }; each template 32-byte aligned (offsets from the file start).
def _template_pack():
    import doc2xdelta
    ents = []
    for slot in CANVAS_SLOTS:
        tmpl, meta = doc2xdelta.ensure_template(slot)
        ents.append((slot, open(tmpl, "rb").read(), meta["marker_offset"]))
    pos = (0x10 + 16 * len(ents) + 31) & ~31
    head, body = [], b""
    for slot, data, mark in ents:
        head.append(slot.encode("ascii") + struct.pack(">III", pos + len(body), len(data), mark))
        body += data + b"\x00" * (-len(data) % 32)
    pre = b"SBT1" + struct.pack(">II", len(ents), 0) + b"".join(head)
    pre += b"\x00" * (pos - 4 - len(pre))
    pack = struct.pack(">I", 4 + len(pre) + len(body)) + pre + body
    out = os.path.join(WORK, "builder_GrTe.dat")
    open(out, "wb").write(pack)
    print(f"[Stage Builder] template pack: {', '.join(f'{sl} {len(d):,}' for sl, d, _ in ents)} -> {len(pack):,} bytes")
    return [("GrTe.dat", out)]


_builder_cfg = _takeover.stage_cfg(
    "builder", "Stage Builder", "GrMc.dat", "builder.c", "sb_entry", 10,
    "Super Smash Bros. Melee (Stage Builder).iso", "stage_builder.xdelta",
    ("IconDoubleMatAnimJoint", 2, 1, 10, 16), _takeover.icon_builder)
_builder_cfg.update(subtitle="BUILD YOUR OWN", banner="Stage Builder", builder_extra=_builder_extra, keep_iso=True,
                    extra_files=_template_pack)
STAGES["builder"] = dict(title="Stage Builder", stage_file="GrMc.dat", **_builder_cfg)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def read_fst(iso):
    iso.seek(0x424)
    fst_off, fst_size = struct.unpack(">II", iso.read(8))
    iso.seek(fst_off)
    fst = iso.read(fst_size)
    n = struct.unpack(">I", fst[8:12])[0]
    str_base = n * 12
    files = []
    for i in range(n):
        fn, fo, fl = struct.unpack(">III", fst[i * 12:i * 12 + 12])
        if (fn >> 24) & 1:
            continue
        end = fst.find(b"\x00", str_base + (fn & 0xFFFFFF))
        files.append({"idx": i, "name": fst[str_base + (fn & 0xFFFFFF):end].decode("ascii", "ignore"),
                      "offset": fo, "size": fl})
    return fst_off, files


def extract(name, dst):
    if os.path.exists(dst):
        return
    with open(VANILLA_ISO, "rb") as iso:
        _, files = read_fst(iso)
        f = next(x for x in files if x["name"] == name)
        iso.seek(f["offset"])
        open(dst, "wb").write(iso.read(f["size"]))


def build_blob(cfg, debug):
    obj = os.path.join(WORK, ftag(cfg) + ".o")
    blob = os.path.join(WORK, ftag(cfg) + ".bin")
    run(["clang", "--target=powerpc-unknown-eabi", "-mcpu=750", "-Os", "-ffreestanding", "-fno-builtin",
         "-fno-pic", "-fno-jump-tables", "-fno-stack-protector", f"-DTB_OFFSET={TB_OFF:#x}",
         f"-DCODE_OFFSET={CODE_OFF:#x}", *(["-DTB_DEBUG"] if debug else []), *(["-DSB_SCRIPT"] if os.environ.get("SB_SCRIPT") else []), *(["-DTB_FORCEFLIP"] if os.environ.get("TB_FORCEFLIP") else []), *(["-DTB_FORCETEST"] if os.environ.get("TB_FORCETEST") else []),
         *[f"-D{k}={v}" for k, v in cfg.get("defines", {}).items()],
         "-c", os.path.join(PHYS_DIR, cfg["source"]), "-o", obj])
    relocs = subprocess.run([f"llvm-objdump{LLVM}", "-r", obj], capture_output=True, text=True).stdout
    if "R_PPC" in relocs:
        raise RuntimeError(f"{cfg['source']} produced relocations:\n{relocs}")
    secs = subprocess.run([f"llvm-objdump{LLVM}", "-h", obj], capture_output=True, text=True).stdout
    for name in (".rodata", ".data", ".sdata", ".bss", ".sbss", ".sdata2"):
        if f" {name}" in secs:
            raise RuntimeError(f"{cfg['source']} emitted {name}; it must be .text only")
    syms = subprocess.run([f"llvm-objdump{LLVM}", "-t", obj], capture_output=True, text=True).stdout
    if not any(l.startswith("00000000") and cfg["entry"] in l for l in syms.splitlines()):
        raise RuntimeError(f"{cfg['entry']} is not at .text+0")
    run([f"llvm-objcopy{LLVM}", "-O", "binary", "--only-section=.text", obj, blob])
    size = os.path.getsize(blob)
    # The stubs flush the instruction cache over the blob before calling it: li r4, size (signed 16-bit) up to
    # 0x7FE0, lis r4, 1 (64 KB) above (stub_words; the takeover init code always uses lis r4, 1).
    if size > 0xFFE0:
        raise RuntimeError("blob too large for the stub's 64 KB icache flush")
    print(f"[{cfg['title']}] physics blob: {size} bytes")
    return blob


def font(size, italic=False):
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold" + ("Oblique" if italic else "") + ".ttf"
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def to_bgra(im):
    r, g, b, a = im.convert("RGBA").split()
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


def build_sss(cfg, base_sss=None, out=None):
    prop, joint, mat, img, name_idx = cfg["sss"]
    size = (48, 48) if prop == "IconSpecialMatAnimJoint" else (64, 56)
    icon = cfg["icon"](*size)
    icon_path = os.path.join(WORK, ftag(cfg) + "_icon.bgra")
    open(icon_path, "wb").write(to_bgra(icon))
    icon.save(os.path.join(WORK, ftag(cfg) + "_icon.png"))
    nm = Image.new("RGBA", (224, 56), (0, 0, 0, 255))
    dn = ImageDraw.Draw(nm)
    dn.text((112, 11), cfg["subtitle"], fill=(235, 235, 235, 255), font=font(13), anchor="mm")
    dn.text((112, 36), cfg.get("banner", cfg["title"]), fill=(255, 255, 255, 255), font=font(26, True), anchor="mm")
    name_path = os.path.join(WORK, ftag(cfg) + "_name.bgra")
    open(name_path, "wb").write(to_bgra(nm))
    nm.save(os.path.join(WORK, ftag(cfg) + "_name.png"))
    if base_sss is None:
        base_sss = os.path.join(WORK, "MnSlMap.usd")
        extract("MnSlMap.usd", base_sss)
    out = out or os.path.join(WORK, ftag(cfg) + "_MnSlMap.usd")
    run([DOTNET, BUILDER_DLL, "sss", base_sss, out, prop, str(joint), str(mat), str(img), icon_path,
         str(name_idx), name_path])
    return out


def bl(src, dst):
    return 0x48000001 | ((dst - src) & 0x03FFFFFC)


def ftag(cfg):
    """Prefix of a stage's work files (blob, icon, .dat): its key ("canvas_GrFz") or its builder mode."""
    return cfg.get("tag", cfg["builder_mode"])


def stub_words(cfg, blob_size):
    """Frame-callback stub: flush the icache over the blob, run it as entry(gobj, 0, 0), then refresh
    the group's collision from its joints (Ground_UpdateMapColl) - also when yakumono_param is null."""
    va = cfg["stub_va"]
    d = cfg["yp_r13"] & 0xFFFF
    w = [0x7C0802A6, 0x90010004, 0x9421FFF0, 0x93E1000C, 0x7C7F1B78,
         0x80000000 | (3 << 21) | (13 << 16) | d,          # lwz r3, yp(r13)
         0x2C030000,                                        # cmpwi r3, 0
         None,                                              # beq end
         0x38630000 | CODE_OFF,                             # addi r3, r3, CODE_OFF
         0x38800000 | ((blob_size + 31) & ~31) if blob_size <= 0x7FE0 else 0x3C800001,   # li r4, size / lis r4, 1
         None,                                              # bl ICInvalidateRange
         0x80000000 | (12 << 21) | (13 << 16) | d,         # lwz r12, yp(r13)
         0x398C0000 | CODE_OFF, 0x7D8903A6,                 # addi r12, r12, CODE_OFF; mtctr r12
         0x7FE3FB78, 0x38800000, 0x38A00000, 0x4E800421,    # mr r3, r31; li r4, 0; li r5, 0; bctrl
         0x7FE3FB78, None,                                  # end: mr r3, r31; bl Ground_UpdateMapColl
         0x83E1000C, 0x80010014, 0x38210010, 0x7C0803A6, 0x4E800020]
    end = 18
    w[7] = 0x41820000 | ((end - 7) * 4)
    w[10] = bl(va + 10 * 4, FN_ICINVALIDATE)
    w[19] = bl(va + 19 * 4, FN_UPDATE_MAPCOLL)
    return w


class Dol:
    def __init__(self, iso):
        self.iso = iso
        iso.seek(0x420)
        self.off = struct.unpack(">I", iso.read(4))[0]
        iso.seek(self.off)
        h = iso.read(0x100)
        self.secs = list(zip(struct.unpack(">18I", h[0:72]), struct.unpack(">18I", h[72:144]),
                             struct.unpack(">18I", h[144:216])))

    def at(self, va):
        for o, a, s in self.secs:
            if s and a <= va < a + s:
                return self.off + o + va - a
        raise ValueError(f"VA {va:#x} not in main.dol")

    def read(self, va):
        self.iso.seek(self.at(va))
        return struct.unpack(">I", self.iso.read(4))[0]

    def write(self, va, words):
        self.iso.seek(self.at(va))
        for x in words:
            self.iso.write(struct.pack(">I", x))


def splice_file(iso, name, data, tag):
    fst_off, files = read_fst(iso)
    by_off = sorted(files, key=lambda x: x["offset"])
    if name.endswith(".dat") and struct.unpack(">I", data[:4])[0] != len(data):
        raise ValueError(f"{name}: header size does not match file length")
    f = next(x for x in files if x["name"] == name)
    k = next(i for i, x in enumerate(by_off) if x["offset"] == f["offset"])
    gap = by_off[k + 1]["offset"] - f["offset"]
    if len(data) > gap:
        raise ValueError(f"{name}: {len(data):,} bytes exceeds its ISO gap {gap:,}")
    iso.seek(fst_off + f["idx"] * 12 + 8)
    iso.write(struct.pack(">I", len(data)))
    iso.seek(f["offset"])
    iso.write(data + b"\x00" * (gap - len(data)))
    print(f"[{tag}] {name}: {len(data):,} / {gap:,} bytes")


def read_iso_file(iso_path, name):
    with open(iso_path, "rb") as iso:
        _, files = read_fst(iso)
        f = next(x for x in files if x["name"] == name)
        iso.seek(f["offset"])
        return iso.read(f["size"])


def patch_stage(iso, cfg, dat, blob_size):
    """Splice a stage's .dat and patch its main.dol hook into an open ISO (MnSlMap is separate)."""
    data = open(dat, "rb").read()
    # Corneria and Venom also ship an English GrXx.usd, which the NTSC game loads instead of the .dat
    # (without this, Portal Gap ran its main.dol hook on vanilla GrVe.usd data and crashed). The stage is
    # written once, into the .usd, and the .dat's FST entry points at the same bytes: one copy in the ISO and
    # in its xdelta (a Stage Builder export template must hold the doc once).
    usd = cfg["stage_file"][:-4] + ".usd"
    fst_off, files = read_fst(iso)
    u = next((x for x in files if x["name"] == usd), None)
    if u is None:
        splice_file(iso, cfg["stage_file"], data, cfg["title"])
    else:
        splice_file(iso, usd, data, cfg["title"])
        f = next(x for x in files if x["name"] == cfg["stage_file"])
        iso.seek(fst_off + f["idx"] * 12 + 4)
        iso.write(struct.pack(">II", u["offset"], len(data)))
        print(f"[{cfg['title']}] {cfg['stage_file']}: FST entry -> {usd}'s data")
    dol = Dol(iso)
    for va, expect, new in (cfg["dol_words"]() if callable(cfg["dol_words"]) else cfg["dol_words"]):
        got = dol.read(va)
        if got != expect:
            raise ValueError(f"main.dol {va:#x}: expected {expect:#x}, found {got:#x}")
        dol.write(va, [new])
    for va, words in cfg["dol_code"]():
        dol.write(va, words)
    dol.write(cfg["stub_va"], (cfg["stub"] if "stub" in cfg else stub_words)(cfg, blob_size))
    print(f"[{cfg['title']}] main.dol: stub @ {cfg['stub_va']:#x}, {len(cfg['dol_words']() if callable(cfg['dol_words']) else cfg['dol_words'])} data patches")


def finish_iso(out_iso, xd, tag):
    run([XDELTA, "-f", "-e", "-s", VANILLA_ISO, out_iso, xd])
    print(f"[{tag}] {out_iso}\n[{tag}] {xd} ({os.path.getsize(xd):,} bytes)")


def patch_iso(cfg, dat, sss, blob_size):
    # A temporary per-stage ISO in TMP_ISO_DIR (build() removes it once the xdelta is written);
    # keep_iso stages (the standalone Stage Builder ISO) are written to ISO_DIR and kept.
    out_iso = os.path.join(ISO_DIR if cfg.get("keep_iso") else TMP_ISO_DIR, cfg["iso"])
    shutil.copyfile(VANILLA_ISO, out_iso)
    with open(out_iso, "r+b") as iso:
        patch_stage(iso, cfg, dat, blob_size)
        splice_file(iso, "MnSlMap.usd", open(sss, "rb").read(), cfg["title"])
        for name, path in (cfg["extra_files"]() if "extra_files" in cfg else []):
            splice_file(iso, name, open(path, "rb").read(), cfg["title"])
    finish_iso(out_iso, os.path.join(ISO_DIR, cfg["xdelta"]), cfg["title"])
    return out_iso


def make_replay(stage_id, path):
    if not BASE_SLP:
        sys.exit("set SB_REPLAY to any Slippi replay (.slp); its stage and characters are rewritten")
    data = bytearray(open(BASE_SLP, "rb").read())
    raw = data.find(b"raw\x5b")
    if raw == -1:
        raw = data.find(b"rawU")
    p = data.find(b"\x35", raw if raw != -1 else 0)
    ev36 = p + 1 + data[p + 1]
    assert data[ev36] == 0x36
    gib = ev36 + 5
    struct.pack_into(">H", data, gib + 0x0E, stage_id)
    data[gib + 0x60 + 0 * 0x24 + 0] = 2   # P1 Fox
    data[gib + 0x60 + 1 * 0x24 + 1] = 3
    data[gib + 0x60 + 2 * 0x24 + 1] = 3
    data[gib + 0x60 + 3 * 0x24 + 0] = 25  # P4 Ganondorf
    data[gib + 0x60 + 3 * 0x24 + 3] = 0
    open(path, "wb").write(data)


def build(key, debug):
    cfg = STAGES[key]
    os.makedirs(WORK, exist_ok=True)
    base = os.path.join(WORK, cfg["stage_file"])
    extract(cfg["stage_file"], base)
    blob = build_blob(cfg, debug)
    dat = os.path.join(WORK, ftag(cfg) + "_" + cfg["stage_file"])
    run([DOTNET, BUILDER_DLL, cfg["builder_mode"], base, dat, blob, *(cfg["builder_extra"]() if "builder_extra" in cfg else [])])
    sss = build_sss(cfg)
    iso = patch_iso(cfg, dat, sss, os.path.getsize(blob))
    # Canvas ISOs are temporary (the xdelta is the product); SB_KEEP_ISO=1 keeps them.
    if not os.environ.get("SB_KEEP_ISO") and not cfg.get("keep_iso"):
        os.remove(iso)
        print(f"[{cfg['title']}] removed the temporary ISO")
    return True


def dol_ranges(cfg, blob_size):
    """Every main.dol byte range a stage writes: its data words, its code blocks and its stub."""
    words = cfg["dol_words"]() if callable(cfg["dol_words"]) else cfg["dol_words"]
    out = [(va, va + 4) for va, _, _ in words]
    out += [(va, va + 4 * len(w)) for va, w in cfg["dol_code"]()]
    stub = (cfg["stub"] if "stub" in cfg else stub_words)(cfg, blob_size)
    out.append((cfg["stub_va"], cfg["stub_va"] + 4 * len(stub)))
    return out


def check_combo_conflicts(parts):
    """Refuse to build if two stages share a slot, a stage-select icon or name, or main.dol bytes."""
    seen_file, seen_icon, seen_name, ranges = {}, {}, {}, []
    for cfg, _, size in parts:
        t = cfg["title"]
        prop, joint, mat, img, name_idx = cfg["sss"]
        for table, key in ((seen_file, cfg["stage_file"]), (seen_icon, (prop, joint, mat, img)), (seen_name, name_idx)):
            if key in table:
                raise ValueError(f"combined: {t} and {table[key]} both use {key}")
            table[key] = t
        ranges += [(a, b, t) for a, b in dol_ranges(cfg, size)]
    ranges.sort()
    for (a0, b0, t0), (a1, b1, t1) in zip(ranges, ranges[1:]):
        if a1 < b0 and t0 != t1:
            raise ValueError(f"combined: main.dol {a1:#x} is patched by both {t0} and {t1}")


def check_env():
    missing = [n for n, p in (("vanilla ISO ($MELEE_ISO)", VANILLA_ISO),) if not os.path.exists(p)]
    missing += [n for n in ("clang", f"llvm-objcopy{LLVM}", f"llvm-objdump{LLVM}") if not shutil.which(n)]
    missing += [n for n, p in (("xdelta3 ($XDELTA)", XDELTA), ("dotnet ($DOTNET)", DOTNET))
                if not (os.path.exists(p) or shutil.which(p))]
    if missing:
        sys.exit("missing: " + ", ".join(missing) + " (see README.md)")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    which = args[0] if args else "builder"
    if which not in STAGES and which != "all":
        sys.exit(f"usage: build.py [{' | '.join(STAGES)} | all] [--debug]")
    check_env()
    os.makedirs(ISO_DIR, exist_ok=True)
    keys = list(STAGES) if which == "all" else [which]
    run([DOTNET, "build", BUILDER_DIR, "-c", "Release", "-v", "q"], stdout=subprocess.DEVNULL)
    ok = all(build(k, "--debug" in sys.argv) for k in keys)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
