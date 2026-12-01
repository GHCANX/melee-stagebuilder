#!/usr/bin/env python3
"""Stage Builder end-to-end test (debug builds only): scripted pad input -> build a stage in the builder
ISO -> Save -> Export -> check the export on the PC.

The builder blob compiled with SB_SCRIPT (build.py passes -DSB_SCRIPT when $SB_SCRIPT is
set) plays a list of timed pad states from its .dat in place of P1's pad (engine/builder.c).
This script writes those lists, builds a debug builder ISO per boot (in $SB_TMP_DIR, removed
afterwards), boots it in Slippi Playback Dolphin on a replay of Mute City (headless: Xvfb :96, a private
Dolphin user dir whose memory card slot A is a GCI folder), takes screenshots when the blob logs
"SB shot", then checks on the host:
  boot 1: starter doc -> 4 shapes added/edited (rotated ramp, drop-through slab, deco box, retextured
          floor), spawn 2 moved onto the slab, 3 props (solid crate, a tree turned and scaled, a flag),
          music Battlefield (switched at once: "SB music" log), light Night, name "MY STAGE2", Save slot 1,
          Export, Play (title card), Build
  host:   gci2xdelta.py on the GCI folder; the exported xdelta decoded against vanilla (SHA-1 of the
          ISO, streamed) == doc2xdelta.py's build of the extracted .stagedoc decoded the same way;
          the .stagedoc == SB SLOT1's doc == SB WORK's doc
  boot 2: SB WORK loads at match start; New (starter); Load slot 1 -> the doc hash logged equals boot 1's
Usage (--lock: the shared build lock, held only while building, not while Dolphin runs):
  SB_REPLAY=any_mute_city.slp python3 tests/sb_e2e.py --user DOLPHIN_USER_DIR [--lock LOCKFILE] [--out DIR] [--only 1|2]
"""
import contextlib
import fcntl
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, os.path.join(ROOT, "stagebuilder")]
import build as b  # noqa: E402
import stagedoc  # noqa: E402
import doc2xdelta  # noqa: E402
import gci2xdelta  # noqa: E402

BTN = dict(DL=0x1, DR=0x2, DD=0x4, DU=0x8, Z=0x10, R=0x20, L=0x40, A=0x100, B=0x200, X=0x400, Y=0x800, START=0x1000)
W_WAIT, W_HASH, W_SHOT = 1, 2, 4
DISPLAY = ":96"
LOCK = None


@contextlib.contextmanager
def build_lock():
    if not LOCK:
        yield
        return
    with open(LOCK, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


class Script:
    """Timed pad states (builder.c SB_SCRIPT entry: u16 frames, u16 buttons, s8 sx sy cx cy, u8 l r flags 0)."""

    def __init__(self):
        self.e = []

    def hold(self, frames, buttons="", stick=(0, 0), c=(0, 0), flags=0):
        m = 0
        for k in buttons.split():
            m |= BTN[k]
        self.e.append((frames, m, stick, c, flags))
        return self

    def idle(self, frames=4, flags=0):
        return self.hold(frames, flags=flags)

    def press(self, buttons, times=1, hold=2, gap=3):
        for _ in range(times):
            self.hold(hold, buttons).idle(gap)
        return self

    def wait(self, frames=20):          # until no card job runs or is queued, then idle
        return self.idle(frames, W_WAIT)

    def shot(self, frames=150):
        return self.idle(frames, W_SHOT)

    def hashlog(self):
        return self.idle(2, W_HASH)

    def move(self, dx, dy, grid=False):
        """Cursor by (dx, dy) units: full tilt is 4 units/frame, raw 40 is 1 unit/frame (builder.c moveCursor)."""
        z = "Z" if grid else ""
        for d, axis in ((dx, 0), (dy, 1)):
            sgn = 1 if d >= 0 else -1
            full, rest = divmod(abs(int(d)), 4)
            st = lambda v: (v, 0) if axis == 0 else (0, v)
            if full:
                self.hold(full, z, st(80 * sgn))
            if rest:
                self.hold(rest, z, st(40 * sgn))
        return self.hold(3, z)

    def menu(self, *path):
        """Open the menu (Z + D-pad Down) and pick items by index, one level per number."""
        self.hold(2, "Z DD").idle(4)
        for i in path:
            if i:
                self.press("DD", i)
            self.press("A").idle(4)
        return self

    def bin(self):
        out = bytearray()
        for frames, m, (sx, sy), (cx, cy), flags in self.e:
            out += struct.pack(">HHbbbbBBBB", frames, m, sx, sy, cx, cy, 0, 0, flags, 0)
        return bytes(out)


def boot1_script():
    s = Script()
    s.wait(30, ).shot(120)                                  # 0: Build mode, starter doc
    # Anchor the cursor: Stage > Spawn 1 puts it on spawn 1 (-45, 10); B cancels the move.
    s.menu(2, 1).idle(6).press("B").idle(6)
    # Ramp at (95, 10), turned 15 degrees, brick
    s.move(140, 0).press("A").idle(4).press("DD").press("A").idle(6)
    s.press("L").press("DU").idle(4)
    s.press("B")
    # Drop-through slab (platform) at (0, 40), orange
    s.move(-95, 30).press("A").idle(4).press("DD", 3).press("A").idle(6)
    s.press("DD", 2)
    s.press("B")
    # Box at (-95, -5): ice, decoration, wider; screenshot with it selected
    s.move(-95, -45).press("A").idle(4).press("A").idle(6)
    s.press("DU", 3).press("DL", 2).hold(20, c=(80, 0)).idle(4)
    s.shot(120)                                             # 1: selected shape
    s.press("B")
    # Starter floor: select it, grass -> stone
    s.move(95, -5).press("A").idle(4).press("DU", 2).press("B")
    # Spawn 2 onto the slab: Stage > Spawn 2, move (45, 10) -> (0, 50) on the grid
    s.menu(2, 2).idle(4).move(-45, 40, grid=True).hold(2, "Z A").idle(6)
    # Props (Phase 4): re-anchor on spawn 1 (-45, 10), then a solid crate at (-30, 0), a tree at (30, 0)
    # turned 15 degrees and scaled up, a flag at (60, 0)
    s.menu(2, 1).idle(6).press("B").idle(6)
    s.move(15, -10).menu(1, 3).idle(6).press("B")
    s.move(60, 0).menu(1, 0).idle(6).press("L").hold(10, c=(80, 0)).idle(4)
    s.shot(120)                                             # 2: props, the tree selected (blinks)
    s.press("B")
    s.move(30, 0).menu(1, 6).idle(6).press("B")
    # Music: Stage > Music once (Battlefield; switches the track now); Light: three times (Night)
    s.menu(2, 8).idle(10)
    s.press("DD").press("A").idle(4).press("A").idle(4).press("A").idle(10)
    s.shot(100)                                             # 3: stage menu with music and light
    s.hold(2, "Z DD").idle(6)
    # Name: "MY STAGE" -> "MY STAGE2" (position 9: space -> down 8 times -> '2')
    s.menu(3).press("DR", 8).press("DD", 8).press("A").idle(6)
    s.hashlog()
    # Save to slot 1 (also SB WORK); menu screenshot before choosing the slot
    s.hold(2, "Z DD").idle(4).press("DD", 4).press("A").idle(4).shot(100)   # 4
    s.press("A").wait(30).hashlog()
    # Export to every target slot (Export > Mute City / Flat Zone / Poke Floats): one SBX file per slot
    s.menu(6, 1).wait(60)
    s.menu(6, 2).wait(60)
    s.menu(6, 3).wait(60)
    s.menu(6, 4).wait(60)
    s.menu(6, 0).wait(60).shot(120)                         # 5: export message
    # Play (autosave SB WORK; title card), then back to Build
    # (the shot waits for the autosave: OSReports sent while the card is busy can be lost)
    s.hold(2, "Z DU").idle(4).idle(150, W_WAIT | W_SHOT)   # 6: Play mode, title card
    s.wait(30)
    s.hold(2, "Z DU").idle(30).shot(100)                    # 7: Build again
    s.hashlog().idle(30)
    return s


def boot2_script():
    s = Script()
    s.wait(30).hashlog().shot(100)                          # 0: SB WORK loaded at match start
    s.menu(7, 0).idle(10).hashlog().shot(80)                # 1: New -> starter
    s.menu(5, 0).wait(30).hashlog().shot(100)               # 2: Load slot 1
    s.hold(2, "Z DU").idle(4).wait(60).idle(30)             # Play: autosave SB WORK
    return s


def build_debug_iso(script_bytes, tag):
    """Debug builder ISO (scripted input) in WORK; returns its path."""
    sp = os.path.join(b.WORK, f"sb_script_{tag}.bin")
    open(sp, "wb").write(script_bytes)
    os.environ["SB_SCRIPT"] = sp
    with build_lock():
        cfg = b.STAGES["builder"]
        base = os.path.join(b.WORK, cfg["stage_file"])
        b.extract(cfg["stage_file"], base)
        b.run([b.DOTNET, "build", b.BUILDER_DIR, "-c", "Release", "-v", "q"], stdout=subprocess.DEVNULL)
        blob = b.build_blob(cfg, False)
        dat = os.path.join(b.WORK, f"sbtest_{cfg['stage_file']}")
        b.run([b.DOTNET, b.BUILDER_DLL, cfg["builder_mode"], base, dat, blob, *cfg["builder_extra"]()])
        sss = b.build_sss(cfg)
        iso = os.path.join(b.TMP_ISO_DIR, f"sbtest_{tag}.iso")
        shutil.copyfile(b.VANILLA_ISO, iso)
        with open(iso, "r+b") as f:
            b.patch_stage(f, cfg, dat, os.path.getsize(blob))
            b.splice_file(f, "MnSlMap.usd", open(sss, "rb").read(), cfg["title"])
            for name, path in cfg["extra_files"]():          # GrTe.dat: the export template pack
                b.splice_file(f, name, open(path, "rb").read(), cfg["title"])
        os.environ.pop("SB_SCRIPT", None)
        return iso


def run_dolphin(iso, user, out, tag, timeout=900):
    """Boot iso on a Mute City replay; screenshot on 'SB shot'; stop after the script's end marker."""
    os.makedirs(out, exist_ok=True)
    log = os.path.join(user, "Logs", "dolphin.log")
    if os.path.exists(log):
        os.remove(log)
    slp = os.path.join(out, "mc.slp")
    b.make_replay(b.STAGES["builder"]["stage_id"], slp)
    comm = os.path.join(out, "comm.json")
    json.dump({"mode": "normal", "replay": slp, "isRealTimeMode": False}, open(comm, "w"))
    lock = f"/tmp/.X{DISPLAY[1:]}-lock"
    if os.path.exists(lock):
        os.remove(lock)
    xvfb = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", "960x640x24", "-ac"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    env = dict(os.environ, DISPLAY=DISPLAY, LIBGL_ALWAYS_SOFTWARE="1", MESA_GL_VERSION_OVERRIDE="4.5")
    proc = subprocess.Popen([b.DOLPHIN, "-u", user, "-b", "-i", comm, "-e", iso],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, start_new_session=True)
    shots, done_at = [], None
    t0 = time.time()
    try:
        while time.time() - t0 < timeout:
            time.sleep(0.25)
            if proc.poll() is not None:
                print("dolphin exited", proc.returncode)
                break
            text = open(log, errors="replace").read() if os.path.exists(log) else ""
            n = len(re.findall(r"SB shot \d+", text))
            if n > len(shots):
                p = os.path.join(out, f"{tag}_shot{len(shots)}.png")
                subprocess.run(["scrot", "-o", p], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                shots.append(p)
            if done_at is None and "SB script 9999" in text:
                done_at = time.time()
            if done_at and time.time() - done_at > 8:      # let Dolphin flush the GCI folder
                break
    finally:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            proc.wait(timeout=10)
        except Exception:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
        xvfb.terminate()
        xvfb.wait()
    text = open(log, errors="replace").read() if os.path.exists(log) else ""
    open(os.path.join(out, f"{tag}_dolphin.log"), "w").write(text)
    from PIL import Image
    for p in shots:
        try:
            im = Image.open(p).convert("RGB")
            if im.getbbox():
                im.crop(im.getbbox()).save(p)
        except Exception:
            pass
    return text, shots, done_at is not None


def sb_lines(text):
    return [l[l.index("SB "):].strip() for l in text.splitlines() if "SB " in l and "OSREPORT" in l.upper()]


def fnv(doc):
    h = 0x811C9DC5
    for x in doc:
        h = ((h ^ x) * 0x01000193) & 0xFFFFFFFF
    return h


def gci_data(path):
    return open(path, "rb").read()[0x40:]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", required=True, help="private Dolphin user dir (Config/Dolphin.ini: SlotA = 8)")
    ap.add_argument("--out", default=os.path.join(b.WORK, "sb_e2e"))
    ap.add_argument("--only", choices=["1", "2"], help="run one boot only")
    ap.add_argument("--lock", help="shared build lock file (flock)")
    a = ap.parse_args()
    global LOCK
    LOCK = a.lock
    card = os.path.join(a.user, "GC", "USA", "Card A")
    os.makedirs(card, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    ok = True
    if a.only != "2":
        for f in glob.glob(os.path.join(card, "*-GALE-SB*.gci")):
            os.remove(f)
        iso = build_debug_iso(boot1_script().bin(), "boot1")
        try:
            text, shots, done = run_dolphin(iso, a.user, a.out, "boot1")
        finally:
            os.remove(iso)
        for l in sb_lines(text):
            print("  ", l)
        print("boot 1:", "script finished" if done else "SCRIPT DID NOT FINISH", f"{len(shots)} screenshots")
        ok &= done
        print("card:", sorted(os.listdir(card)))
        # Host checks
        xdir = os.path.join(a.out, "export")
        shutil.rmtree(xdir, ignore_errors=True)
        os.makedirs(xdir)
        sbx = sorted(glob.glob(os.path.join(card, "*-GALE-SBX *.gci")))
        print("exports:", [os.path.basename(x) for x in sbx])
        if not sbx:
            print("FAIL: no SBX export on the card")
            return 1
        xds = {}
        for g in sbx:
            res = gci2xdelta.convert(g, xdir)
        for x in glob.glob(os.path.join(xdir, "*.xdelta")):
            xds[os.path.splitext(x)[0][-4:]] = x
        print("exported slots:", sorted(xds))
        ok &= sorted(xds) == sorted(doc2xdelta.SLOTS)
        xd = xds.get("GrMc") or next(iter(xds.values()))
        sd = sorted(glob.glob(os.path.join(xdir, "*.stagedoc")))[0]
        doc = open(sd, "rb").read()
        same_docs = all(open(x, "rb").read() == doc for x in glob.glob(os.path.join(xdir, "*.stagedoc")))
        print("OK: every slot's export carries the same doc" if same_docs else "MISMATCH: exports carry different docs")
        ok &= same_docs
        slot1 = gci_data(glob.glob(os.path.join(card, "*-GALE-SB SLOT1.gci"))[0])[:4096]
        work = gci_data(glob.glob(os.path.join(card, "*-GALE-SB WORK.gci"))[0])[:4096]
        print(f"export doc fnv {fnv(doc):08x}, slot1 {fnv(slot1):08x}, work {fnv(work):08x}")
        print(json.dumps(stagedoc.unpack(doc), indent=1)[:3000])
        for w in stagedoc.validate(doc):
            print("stagedoc warning:", w)
        ok &= doc == slot1 == work
        # Phase 4 content: 3 props (solid crate, tree turned 15 degrees and scaled up, flag), music, light
        dj = stagedoc.unpack(doc)
        pk = [(p["kind"], p["solid"]) for p in dj["props"]]
        tree = next((p for p in dj["props"] if p["kind"] == "tree"), None)
        content = (pk == [("crate", True), ("tree", False), ("flag", False)] and tree is not None and
                   abs(tree["rot"] - 15) < 0.1 and tree["scale"] > 1.2 and dj["music"] == "battlefield" and
                   dj["light"] == "night")
        print("OK: props, music and light in the doc" if content else f"MISMATCH in props / music / light: {pk} {tree} "
              f"{dj['music']} {dj['light']}")
        mus = re.findall(r"SB music (\d+) bgm (\d+) now (-?\d+)", text)
        print("music switches logged:", mus)
        ok &= content and any(m[0] == "1" and m[1] == "85" for m in mus)
        sums = {}
        for slot, x in sorted(xds.items()):
            meta = json.load(open(os.path.splitext(doc2xdelta.template_path(slot))[0] + ".json"))
            h_export, g_export = doc2xdelta.decode_hash(x, meta["dat_iso_offset"], meta["dat_size"])
            direct = os.path.join(a.out, f"direct_{slot}.xdelta")
            with build_lock():
                dat = doc2xdelta.build_xdelta(doc, direct, "e2e", slot=slot)
                datb = open(dat, "rb").read()
            h_direct, g_direct = doc2xdelta.decode_hash(direct, meta["dat_iso_offset"], meta["dat_size"])
            same = h_export == h_direct and g_export == datb
            print(f"[{slot}] exported xdelta -> ISO sha1 {h_export}\n[{slot}] doc2xdelta     -> ISO sha1 {h_direct}\n"
                  f"[{slot}] {'OK: export decodes to the doc2xdelta build' if same else 'MISMATCH'}")
            ok &= same
            sums[slot] = dict(export=h_export, direct=h_direct, xdelta=x, size=os.path.getsize(x))
        h_export = sums.get("GrMc", {}).get("export"); h_direct = sums.get("GrMc", {}).get("direct")
        json.dump(dict(doc_fnv=f"{fnv(doc):08x}", iso_sha1_export=h_export, iso_sha1_direct=h_direct,
                       xdelta=xd, xdelta_size=os.path.getsize(xd), slots=sums), open(os.path.join(a.out, "boot1.json"), "w"), indent=1)
    if a.only != "1":
        before = fnv(gci_data(glob.glob(os.path.join(card, "*-GALE-SB SLOT1.gci"))[0])[:4096])
        iso = build_debug_iso(boot2_script().bin(), "boot2")
        try:
            text, shots, done = run_dolphin(iso, a.user, a.out, "boot2")
        finally:
            os.remove(iso)
        lines = sb_lines(text)
        for l in lines:
            print("  ", l)
        hashes = [int(m.group(1), 16) for m in re.finditer(r"SB doc hash ([0-9a-f]{8})", "\n".join(lines))]
        print("boot 2:", "script finished" if done else "SCRIPT DID NOT FINISH", f"{len(shots)} screenshots;",
              "hashes", [f"{h:08x}" for h in hashes], f"slot 1 {before:08x}")
        # hashes: [startup load, script start, after New, after Load slot 1, Play]
        loaded_ok = len(hashes) >= 4 and hashes[0] == before and hashes[-2] == before and \
            hashes[2] == fnv(stagedoc.load(os.path.join(ROOT, "examples", "starter.json")))
        print("OK: SB WORK loaded at start, New gave the starter doc, Load slot 1 restored the doc" if loaded_ok
              else "MISMATCH in boot 2")
        ok &= done and loaded_ok
    print("E2E PASS" if ok else "E2E FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
