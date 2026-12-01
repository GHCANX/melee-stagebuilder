#!/usr/bin/env python3
"""Debug only (Stage Builder Phase 5): live CPU match on a Canvas slot, no replay.

Builds a debug Canvas ISO for --key (canvas, canvas_GrFz, canvas_GrPu) with --doc baked in (or takes --iso /
--xdelta), boots it in an extracted Slippi Playback Dolphin whose GALE01r2.ini holds only the General Codes plus
the debug code below (GM_DEBUG_VS on --stage-id, 4 level-9 CPUs: Fox, Mario, Marth, Link), presses A on a pipe
controller until the match starts, takes screenshots and saves dolphin.log (canvas TB_DEBUG: fighters every 20
frames, "CV v 7000" frame / crumble states). Xvfb display --display (default :96).

  python3 live.py --key canvas_GrFz --stage-id 27 --doc examples/behaviours.json \\
      --user DOLPHIN_USER_DIR --dolphin EXTRACTED/AppRun --out OUTDIR [--secs 60]
"""
import argparse, fcntl, json, os, re, shutil, signal, subprocess, sys, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "stagebuilder")]
import build as b  # noqa: E402

GECKO = """$SB live test
*Debug only (Stage Builder live test): boot into a debug VS match on stage {sid} with 4 level-9 CPUs
041BFA20 3860000E
041B13D4 380000{sid:02X}
041B1434 38600001
041B143C 38000001
C21B1484 00000006
981C00D8 38000009
981C006F 981C0093
981C00B7 981C00DB
38000002 981C0060
38000009 981C00A8
60000000 00000000
"""


def write_gamesettings(dolphin, sid):
    gs = os.path.join(os.path.dirname(os.path.abspath(dolphin)), "usr", "bin", "Sys", "GameSettings", "GALE01r2.ini")
    orig = gs + ".orig"
    if not os.path.exists(orig):
        shutil.copyfile(gs, orig)
    lines = open(orig).read().split("\n")
    # General Codes block: from its "$Required: General Codes [" header to the next "$" header
    i = next(k for k, l in enumerate(lines) if l.startswith("$Required: General Codes ["))
    j = next(k for k in range(i + 1, len(lines)) if lines[k].startswith("$"))
    general = "\n".join(lines[i:j]).rstrip() + "\n"
    open(gs, "w").write("# GALE01 - live test (debug)\n\n[Core]\nCPUThread = False\nFastDiscSpeed = True\n\n"
                        "[Gecko_Enabled]\n$Required: General Codes\n$SB live test\n\n[Gecko]\n" + general +
                        GECKO.format(sid=sid))


def build_iso(key, doc, lock, debug=True):
    os.environ["CANVAS_DOC"] = doc
    with open(lock, "a") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        cfg = b.STAGES[key]
        base = os.path.join(b.WORK, cfg["stage_file"]); b.extract(cfg["stage_file"], base)
        b.run([b.DOTNET, "build", b.BUILDER_DIR, "-c", "Release", "-v", "q"], stdout=subprocess.DEVNULL)
        blob = b.build_blob(cfg, debug)
        dat = os.path.join(b.WORK, f"live_{cfg['stage_file']}")
        b.run([b.DOTNET, b.BUILDER_DLL, cfg["builder_mode"], base, dat, blob, *cfg["builder_extra"]()])
        print("dat size", os.path.getsize(dat), "blob", os.path.getsize(blob))
        sss = b.build_sss(cfg)
        iso = os.path.join(b.TMP_ISO_DIR, "live.iso")
        shutil.copyfile(b.VANILLA_ISO, iso)
        with open(iso, "r+b") as f:
            b.patch_stage(f, cfg, dat, os.path.getsize(blob))
            b.splice_file(f, "MnSlMap.usd", open(sss, "rb").read(), cfg["title"])
    os.environ.pop("CANVAS_DOC", None)
    return iso


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default="canvas"); ap.add_argument("--stage-id", type=int, required=True)
    ap.add_argument("--doc"); ap.add_argument("--iso"); ap.add_argument("--xdelta")
    ap.add_argument("--user", required=True); ap.add_argument("--dolphin", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--secs", type=float, default=60); ap.add_argument("--shots", default="1,5,12,20,30,45,58")
    ap.add_argument("--display", default=":96"); ap.add_argument("--lock", required=True)
    # Release builds (e.g. a doc2xdelta --combo xdelta) log no "CV" lines: match start = this pattern instead
    ap.add_argument("--start-re", default=r"CV p 20\d", help="log pattern that marks the match start")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    iso, tmp = a.iso, False
    if a.xdelta:
        iso = os.path.join(b.TMP_ISO_DIR, "live_x.iso"); tmp = True
        b.run([b.XDELTA, "-d", "-f", "-s", b.VANILLA_ISO, a.xdelta, iso])
    elif not iso:
        iso = build_iso(a.key, a.doc, a.lock); tmp = True
    write_gamesettings(a.dolphin, a.stage_id)
    log = os.path.join(a.user, "Logs", "dolphin.log")
    if os.path.exists(log):
        os.remove(log)
    D = a.display
    if os.path.exists(f"/tmp/.X{D[1:]}-lock"):
        os.remove(f"/tmp/.X{D[1:]}-lock")
    xv = subprocess.Popen(["Xvfb", D, "-screen", "0", "960x640x24", "-ac"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    env = dict(os.environ, DISPLAY=D, LIBGL_ALWAYS_SOFTWARE="1", MESA_GL_VERSION_OVERRIDE="4.5")
    p = subprocess.Popen([a.dolphin, "-u", a.user, "-b", "-e", iso], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=env, start_new_session=True)
    stop = threading.Event()

    def presser():
        fifo = os.path.join(a.user, "Pipes", "sb1")
        fd = None
        while not stop.is_set() and fd is None:
            try:
                fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            except OSError:
                time.sleep(0.5)
        while not stop.is_set():
            for c in (b"PRESS A\n", b"RELEASE A\n"):
                try:
                    os.write(fd, c)
                except OSError:
                    pass
                time.sleep(0.25)
            time.sleep(1.25)
        if fd is not None:
            os.close(fd)
    threading.Thread(target=presser, daemon=True).start()
    shots = [float(x) for x in a.shots.split(",")]
    t0 = time.time(); tm = None; taken = 0
    try:
        while time.time() - t0 < 400:
            time.sleep(0.1)
            txt = open(log, errors="replace").read() if os.path.exists(log) else ""
            if tm is None and re.search(a.start_re, txt):
                tm = time.time(); stop.set()
            if tm and taken < len(shots) and time.time() - tm >= shots[taken]:
                subprocess.run(["scrot", "-o", os.path.join(a.out, f"shot{taken}.png")], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                taken += 1
            if tm and time.time() - tm > a.secs:
                break
            if p.poll() is not None:
                print("dolphin exited", p.returncode)
                break
    finally:
        stop.set()
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGTERM); p.wait(timeout=10)
        except Exception:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except Exception:
                pass
        xv.terminate(); xv.wait()
        if tmp and os.path.exists(iso):
            os.remove(iso)
    txt = open(log, errors="replace").read() if os.path.exists(log) else ""
    open(os.path.join(a.out, "dolphin.log"), "w").write(txt)
    from PIL import Image
    for i in range(taken):
        q = os.path.join(a.out, f"shot{i}.png")
        try:
            im = Image.open(q).convert("RGB"); bb = im.getbbox()
            if bb:
                im.crop(bb).save(q)
        except Exception:
            pass
    bad = [l for l in txt.splitlines() if re.search(r"assert|[Pp]anic|\bDSI\b|\bISI\b|Invalid read|Invalid write|[Ee]xception", l)]
    print(f"match started: {tm is not None}; {taken} screenshots; {len(bad)} error lines")
    for l in bad[:10]:
        print("  ", l.strip()[-200:])


if __name__ == "__main__":
    main()
