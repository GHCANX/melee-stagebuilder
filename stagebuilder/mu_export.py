#!/usr/bin/env python3
"""Export a Stage Builder stage for Melee Unlocked.

  mu_export.py STAGE.json --iso melee.iso [-o exported/] [--mex] [--install MU_DIR] [--launch MU_EXE]

STAGE is a StageDoc in JSON (what the editor saves), a shared .sbstage (sbstage.py; the in-game editor's Export
writes one) or a binary .stagedoc from the console edition. The ISO is
your own Melee NTSC 1.02 disc: the host stage file (Battlefield's GrNBa.dat) is read from it and rebuilt with
your stage. Nothing from the disc is written anywhere but the output folder.

Outputs, in OUT/<slug>/ (slug = the stage name in lower case):

  <slug>.zip        Melee Unlocked stage import: PC Settings (F1) > Mods > Import / Refresh. It holds
                    "<Name> (GrNBa).dat" (the name Mods shows), screenshot_0.png (its preview) and the stage
                    source. Install several and pick one per match in Mods, or turn on "Random installed stage
                    skin each match". Offline the stage plays as built. Online (Unranked, Teams, Party),
                    Melee Unlocked 1.0.57 keeps Battlefield's collision and draws the stage's models over it.
  files/GrNBa.dat   a files pack: run melee_source.exe --mod-dir OUT/<slug>/files, or copy GrNBa.dat into
                    Melee Unlocked's Mods/Files folder (loaded automatically, except in YouGame mode). Melee
                    Unlocked 1.0.57 counts the stage as a look: online keeps Battlefield's gameplay under it, and
                    opponents need no same files.
  <slug>.plan.json  the bake plan (geometry, collision, settings), for inspection
  mex/              with --mex: the stage file and a descriptor for adding it to an m-ex build as a new stage
                    that runs Battlefield's code (no code of its own, the kind Melee Unlocked's Source Port loads
                    natively from an m-ex disc). A reference for m-ex Tool, not a ready package.

--install MU_DIR copies files/GrNBa.dat into MU_DIR/Mods/Files (refuses to replace a different GrNBa.dat there
unless --force). --launch MU_BIN_OR_DIR starts Melee Unlocked with this stage as a --mod-dir layer and goes
straight into a 2-player VS match on it (two Foxes; the real pads take over half a second in). --menu starts
on the main menu instead. --game-dll loads a game library built with the native in-game editor. It takes the install folder, the game binary (melee_source,
melee_source.exe) or the launcher (MeleeUnlocked), and always starts the game binary. Both print the installed
Melee Unlocked version, read from the install's README.txt (the updater keeps the folder's old name).
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import bake  # noqa: E402
import iso as isolib  # noqa: E402
import prereqs  # noqa: E402
import stagedoc  # noqa: E402

HSDTOOL_DIR = prereqs.HSDTOOL_DIR
HSDTOOL_DLL = prereqs.HSDTOOL_DLL

# Retail StageData (decomp gr/grbattle.c, gr/grlast.c): NTSC 1.02 callback addresses for m-ex rows.
MEX_BATTLEFIELD = dict(
    based_on="Battlefield (GrNBa.dat, internal stage id 0x24 Gr_Kind_Battle)",
    on_init="0x80219CA4", on_demo_init="0x80219C98", on_load="0x80219D54", on_start="0x80219D58",
    callback4="0x80219D7C", on_touch_line="0x8021A610", on_check_shadow_render="0x8021A618",
    map_gobjs="Battlefield's 7-entry map gobj table (grNBa_StageCallbacks)", flags=1, joints=None, joint_count=0)

MEX_FINALDESTINATION = dict(
    based_on="Final Destination (GrNLa.dat, internal stage id 0x25 Gr_Kind_Last)",
    on_init="0x8021A740", on_demo_init="0x8021A620", on_load="0x8021A7C4", on_start="0x8021A7C8",
    callback4="0x8021A7EC", on_touch_line="0x8021C740", on_check_shadow_render="0x8021C748",
    map_gobjs="Final Destination's 10-entry map gobj table (grLast_StageCallbacks)", flags=1, joints=None, joint_count=0)

MEX_HOSTS = {"battlefield": MEX_BATTLEFIELD, "finaldestination": MEX_FINALDESTINATION}


def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return s or "stage"


def dotnet():
    found = prereqs.find_dotnet()
    if found:
        return found
    raise SystemExit("error: dotnet is needed to run hsdtool: the .NET 10 runtime for a release download, "
                     "the .NET 10 SDK to build it from source. Run ./stagebuilder.sh (stagebuilder.bat on Windows) "
                     "or python3 stagebuilder/prereqs.py to install it.")


_hsdtool_needs_build = prereqs.hsdtool_needs_build


def hsdtool(*args):
    if _hsdtool_needs_build():
        print("building hsdtool...")
        subprocess.run([dotnet(), "build", "-c", "Release", HSDTOOL_DIR], check=True, stdout=subprocess.DEVNULL)
    r = subprocess.run([dotnet(), HSDTOOL_DLL, *args], stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr)
        msg = next((ln[len("hsdtool: "):] for ln in r.stderr.splitlines() if ln.startswith("hsdtool: ")), None)
        raise RuntimeError(f"hsdtool {args[0]} failed: {msg}" if msg else
                           f"hsdtool {args[0]} failed (exit {r.returncode}): {r.stderr.strip()[-500:]}")


def load_doc(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] == stagedoc.MAGIC:
        return stagedoc.unpack(raw)
    if raw[:4] == b"PK\x03\x04":  # a shared .sbstage (sbstage.py): validated, then its stage.json
        import sbstage
        return sbstage.read(raw)[0]
    return json.loads(raw.decode("utf-8"))


def slot_file(doc, slot=None):
    """The disc file a stage is installed as: its "slot" (or slot, a file stem such as "GrOp" from bake.SLOTS),
    else its host's own file. Only the Stage Builder fork plays a stage outside its host's slot."""
    slot = slot or doc.get("slot")
    if not slot:
        return None
    stem = os.path.splitext(os.path.basename(str(slot)))[0]
    match = next((k for k in bake.SLOTS if k.lower() == stem.lower()), None)
    if match is None:
        raise SystemExit(f"error: unknown stage slot {slot!r}; one of {', '.join(sorted(bake.SLOTS))}")
    return match + ".dat"


def export(doc, out_root, host_dat=None, iso_path=None, mex=False, native=False, slot=None):
    plan, warn = bake.plan(doc, native=native)
    target = slot_file(doc, slot)
    if target:
        plan["map_parts"] = bake.SLOT_MAP_PARTS[os.path.splitext(target)[0]]
    slug = slugify(plan["name"])
    out = os.path.join(out_root, slug)
    os.makedirs(os.path.join(out, "files"), exist_ok=True)
    plan_path = os.path.join(out, slug + ".plan.json")
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=1)
    host_file = plan["host_file"]
    if host_dat is None:
        isolib.check_vanilla(iso_path)
        host_dat = os.path.join(out, ".host_" + host_file)
        with open(host_dat, "wb") as f:
            f.write(isolib.read_file(iso_path, host_file))
    baked = os.path.join(out, "files", target or host_file)
    hsdtool("bake", host_dat, plan_path, baked)
    if host_dat.endswith(".host_" + host_file):
        os.remove(host_dat)

    import preview
    shot = os.path.join(out, "screenshot_0.png")
    preview.render(plan, shot)
    stem = os.path.splitext(target or host_file)[0]
    display = re.sub(r"[^A-Za-z0-9 _'!.-]+", "", plan["name"]).strip() or "Stage"
    zpath = os.path.join(out, slug + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(baked, f"{display} ({stem}).dat")
        z.write(shot, "screenshot_0.png")
        z.writestr("mod.json", json.dumps({"name": plan["name"], "native": native}, indent=1))
        z.writestr(f"{slug}.stage.json", json.dumps(doc, indent=1))
    if mex:
        mdir = os.path.join(out, "mex")
        os.makedirs(mdir, exist_ok=True)
        mfile = "GrSb" + (re.sub(r"[^A-Za-z0-9]", "", plan["name"].title())[:12] or "Stage") + ".dat"
        shutil.copyfile(baked, os.path.join(mdir, mfile))
        desc = dict(
            name=plan["name"], file=mfile,
            code=("mu_gr_stagebuilder (native Melee Unlocked module; reads sb_behaviours SBB2 table)"
                  if native else f"none (data-only: the row names {bake.HOSTS[plan['host']]['label']}'s retail code)"),
            stage_data=MEX_HOSTS[plan["host"]], music_bgm_id=plan["music"],
            note=("Uses native/stagebuilder/mu_gr_stagebuilder.c in Melee Unlocked for crumble, bounce, conveyor, "
                  "breakable, flippers, timed item spawners, and title card."
                  if native else
                  "Add with m-ex Tool as a new stage based on Battlefield. Melee Unlocked's Source Port plays such "
                  "a row from an m-ex disc without running any code; the Static Recomp runs m-ex as usual."))
        with open(os.path.join(mdir, "stage.json"), "w", encoding="utf-8") as f:
            json.dump(desc, f, indent=1)
    return dict(plan=plan, warnings=warn, out=out, zip=zpath, files=os.path.join(out, "files"), baked=baked, shot=shot,
                slot=stem, stage_id=bake.SLOTS.get(stem))


def same_file(a, b):
    with open(a, "rb") as fa, open(b, "rb") as fb:
        return fa.read() == fb.read()


def install(baked, mu_dir, force=False):
    dst_dir = os.path.join(mu_dir, "Mods", "Files")
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, os.path.basename(baked))
    if os.path.exists(dst) and not same_file(dst, baked) and not force:
        raise SystemExit(f"error: {dst} exists and differs; pass --force to replace it")
    shutil.copyfile(baked, dst)
    return dst


# Melee Unlocked's launcher (the window with Play, Mods, Replays) sits beside the game binary. It does not
# pass --mod-dir through, so a launch always goes to the game binary itself.
LAUNCHER_NAMES = ("meleeunlocked", "meleeunlocked.exe", "meleeunlocked.appimage")
GAME_NAMES_POSIX = ("melee_source", "melee_source.exe")
GAME_NAMES_NT = ("melee_source.exe", "melee_source")
# The newest Melee Unlocked release this exporter has been checked against.
TESTED_MU_VERSION = "1.0.64"


def resolve_melee_exe(path):
    """Resolve the Melee Unlocked game binary from a binary path, the launcher's path, or an install folder."""
    if not path:
        return None
    p = os.path.expanduser(path)
    if os.path.isfile(p) and os.path.basename(p).lower() not in LAUNCHER_NAMES:
        return os.path.abspath(p)
    folder = os.path.dirname(p) if os.path.isfile(p) else p
    if os.path.isdir(folder):
        for nm in (GAME_NAMES_NT if os.name == "nt" else GAME_NAMES_POSIX):
            cand = os.path.join(folder, nm)
            if os.path.isfile(cand):
                return os.path.abspath(cand)
    return os.path.abspath(p)


HERE = os.path.dirname(os.path.abspath(__file__))
BOOT_SCRIPT = os.path.join(HERE, "boot_match.txt")
BOOT_EDITOR_SCRIPT = os.path.join(HERE, "boot_match_editor.txt")
# External stage ids that Melee Unlocked's --match and MELEE_TEST_VS_STAGE take.
HOST_STAGE_IDS = {"battlefield": 31, "finaldestination": 32}
BOOT_FIGHTER = 2  # Fox


def launch_command(exe, iso, files, host="battlefield", boot=True, game_dll=None, env=None, stage_id=None):
    """The command line and environment that start Melee Unlocked with a baked stage.

    With boot=True the game goes straight into a 2-player VS match on the stage: the release builds refuse
    --boot-match, so this jumps to VS character select (MELEE_TEST_GOTO_MAJOR), picks Fox for both ports
    (MELEE_TEST_CSS_CHAR), skips stage select (MELEE_TEST_VS_STAGE), forces the stage and fighters (--match)
    and presses A and START with a --script that hands the pads back 30 frames into the match. --match also
    attaches the native in-game editor (L + R + D-Pad Up) on a build that has it. The MELEE_TEST_* settings
    are only read when the game binary is started directly, never through the MeleeUnlocked launcher.
    game_dll sets MELEE_GAME_DLL, to load a game library built with the native Stage Builder module
    (scripts/install_native_module.py). That library boots into the --match stage by itself with 99 stocks and
    no time limit, so no MELEE_TEST_* settings are needed, and the boot script only opens the in-game editor.
    stage_id is the external stage id to boot into (a --slot export's), else the host's own.
    """
    env = dict(os.environ if env is None else env)
    cmd = [exe, "--iso", os.path.abspath(iso), "--mod-dir", os.path.abspath(files)]
    if boot:
        stage = stage_id or HOST_STAGE_IDS.get(host, 31)
        if game_dll:
            # The native module's library boots into the --match stage itself, with 99 stocks and no clock;
            # the script only opens the editor.
            cmd += ["--match", f"{stage}:{BOOT_FIGHTER}:{BOOT_FIGHTER}", "--script", BOOT_EDITOR_SCRIPT]
        else:
            env.update(MELEE_TEST_GOTO_MAJOR="120:2", MELEE_TEST_CSS_CHAR=str(BOOT_FIGHTER),
                       MELEE_TEST_VS_STAGE=str(stage))
            cmd += ["--match", f"{stage}:{BOOT_FIGHTER}:{BOOT_FIGHTER}", "--script", BOOT_SCRIPT]
    if game_dll:
        env["MELEE_GAME_DLL"] = os.path.abspath(os.path.expanduser(game_dll))
    return cmd, env


def launch(exe, iso, files, host="battlefield", boot=True, game_dll=None, stage_id=None):
    cmd, env = launch_command(exe, iso, files, host, boot, game_dll, stage_id=stage_id)
    subprocess.Popen(cmd, cwd=os.path.dirname(os.path.abspath(exe)), env=env)
    return cmd


def mu_version(path):
    """The Melee Unlocked version of an install (folder, game binary or launcher), or None.

    The updater writes each release over the same folder, so the folder's name can be an older version than
    the one inside it. README.txt's first line ("Melee Unlocked 1.0.57 for Linux") and the first line of
    melee_port.log ("Melee Unlocked 1.0.57, ...") name the release actually installed.
    """
    if not path:
        return None
    p = os.path.expanduser(path)
    folder = os.path.dirname(p) if os.path.isfile(p) else p
    for name in ("README.txt", "melee_port.log"):
        try:
            with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
                first = f.readline()
        except OSError:
            continue
        m = re.match(r"\s*Melee Unlocked (\d+(?:\.\d+)+)", first)
        if m:
            return m.group(1)
    return None


GAME_LIBRARY_DIR = os.path.join(REPO, "game-library")


def bundled_game_dll(version):
    """The release bundle's in-game editor library for Melee Unlocked `version` (game-library/
    melee_game-muX.Y.Z-linux-x86_64.so), or None: it is Linux x86-64 only and loads only into that version."""
    if not version or not sys.platform.startswith("linux") or platform.machine().lower() not in ("x86_64", "amd64"):
        return None
    p = os.path.join(GAME_LIBRARY_DIR, f"melee_game-mu{version}-linux-x86_64.so")
    return p if os.path.isfile(p) else None


def bundled_game_dll_versions():
    """Melee Unlocked versions the bundled in-game editor libraries are built for."""
    try:
        names = os.listdir(GAME_LIBRARY_DIR)
    except OSError:
        return []
    return sorted(m.group(1) for n in names if (m := re.fullmatch(r"melee_game-mu([\d.]+)-linux-x86_64\.so", n)))


def version_tuple(v):
    return tuple(int(x) for x in v.split("."))


def mu_notes(version):
    """Lines worth printing about a Melee Unlocked version before playing a built stage on it."""
    notes = []
    if version is None:
        return notes
    if version_tuple(version) > version_tuple(TESTED_MU_VERSION):
        notes.append(f"Melee Unlocked {version} is newer than {TESTED_MU_VERSION}, the newest version this exporter "
                     "was checked against")
    notes.append("online, Unranked, Teams and Party keep Battlefield's own collision and draw this stage's models "
                 "over it, so platforms can show where there is no floor; play built stages offline, or in Direct "
                 "with Mods in Direct on at both ends")
    return notes


def main(argv=None):
    ap = argparse.ArgumentParser(description="Export a Stage Builder stage for Melee Unlocked",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("stage", help="StageDoc (.json, or a .stagedoc from the console edition)")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--iso", default=os.environ.get("MELEE_ISO"), help="your Melee NTSC 1.02 ISO ($MELEE_ISO)")
    src.add_argument("--host-dat", help="the host stage file (GrNBa.dat) already extracted from your ISO")
    ap.add_argument("-o", "--out", default="exported", help="output folder (default: exported/)")
    ap.add_argument("--mex", action="store_true", help="also write an m-ex stage file and descriptor")
    ap.add_argument("--native", action="store_true",
                    help="bake crumble/bounce/conveyor/breakable, objects, and title card into sb_behaviours (SBB2) "
                         "for the native Melee Unlocked Stage Builder module")
    ap.add_argument("--slot", metavar="GrXx",
                    help="install the stage as this stage slot's file (bake.SLOTS, e.g. GrOp for Dream Land) instead "
                         "of its host's; only the Melee Unlocked Stage Builder fork plays it there (offline)")
    ap.add_argument("--install", metavar="MU_DIR", help="copy GrNBa.dat into MU_DIR/Mods/Files")
    ap.add_argument("--force", action="store_true", help="with --install: replace a different GrNBa.dat")
    ap.add_argument("--launch", metavar="MU_BIN_OR_DIR",
                    help="start Melee Unlocked (pass its install folder, melee_source / melee_source.exe, or the MeleeUnlocked launcher)")
    ap.add_argument("--menu", action="store_true",
                    help="with --launch: start on the main menu instead of going straight into a match on the stage")
    ap.add_argument("--game-dll", default=os.environ.get("MELEE_GAME_DLL"), metavar="MELEE_GAME_SO",
                    help="with --launch: game library to load (MELEE_GAME_DLL), e.g. a build with the native "
                         "in-game editor from scripts/install_native_module.py; it must match the installed version")
    a = ap.parse_args(argv)
    if not a.iso and not a.host_dat:
        ap.error("give --iso (or set MELEE_ISO) or --host-dat")
    try:
        doc = load_doc(a.stage)
        r = export(doc, a.out, host_dat=a.host_dat, iso_path=a.iso, mex=a.mex, native=a.native,
                   slot=a.slot)
    except (stagedoc.DocError, isolib.IsoError) as e:
        print("error:", e)
        return 2
    for w in r["warnings"]:
        print("warning:", w)
    print(f"Melee Unlocked import: {r['zip']}")
    print(f"files pack:            {r['files']}")
    version = mu_version(a.install or a.launch)
    if version:
        print(f"Melee Unlocked:        {version}")
    if a.install or a.launch:
        for n in mu_notes(version):
            print("note:", n)
    if a.install:
        print(f"installed:             {install(r['baked'], a.install, a.force)}")
        # As the editor's Bake & Launch does: the in-game editor edits and exports this stage (not its default
        # one), and the fork's VS Mode Stage Builder row plays its slot.
        import ingame
        launched = dict(doc, slot=r["slot"]) if r.get("slot") else doc
        ingame.remember_launch(a.install, launched, r["plan"])
        print(f"in-game editor:        {ingame.path(a.install, ingame.BASE)} (session stage {ingame.session_stage(launched)})")
    if a.launch:
        if not a.iso:
            ap.error("--launch needs --iso")
        exe = resolve_melee_exe(a.launch)
        cmd = launch(exe, a.iso, r["files"], r["plan"].get("host", "battlefield"),
                     boot=not a.menu, game_dll=a.game_dll, stage_id=r.get("stage_id"))
        print("launching:", " ".join(cmd))
    return 0


if __name__ == "__main__":
    sys.exit(main())
