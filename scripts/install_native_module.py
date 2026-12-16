#!/usr/bin/env python3
"""Install native/stagebuilder/ into a Melee Unlocked checkout (sourceport/game/mexstages/stagebuilder/).

  python3 scripts/install_native_module.py /path/to/melee-unlocked [--build]

Melee Unlocked's CMake (MU_MEX_STAGES=ON) automatically globs mexstages/*/*.c and registers
the single-line `const MuGrStage mu_gr_stagebuilder = { ... };` descriptor in mu_gr_stagebuilder.c.

It also patches the checkout (each patch is skipped when already there, and the script stops with a message
when the code it expects has moved):
  - Battlefield's and Final Destination's init (decomp gr/grbattle.c, gr/grlast.c) call sb_attach_runtime, so
    the in-game editor attaches to stock-hosted stages (1.0.78 on, Melee Unlocked's own stagebuilder-native.patch
    does that and the script leaves the decomp alone);
  - sourceport/patches/meleevs-native.patch gets the one context line 1.0.67 left behind (see MU_PATCH_FIXES);
  - the --match boot (sourceport/game/shim/mu_boot_match.c, mu_vi.c) starts the match by itself from the main
    menu, with 99 stocks, no time limit, pause allowed and each fighter in its own port.
Melee Unlocked 1.0.78 also ships a copy of native/stagebuilder/ in sourceport/game/mexstages/stagebuilder (with
extra code in mexstages/stagebuilder_fork/ that calls into it): native/stagebuilder/ is kept identical to that copy.
Build with the same Melee Unlocked version as the install you run it in (the host refuses another version's
game library). Checked against v1.0.90 (host API 44).
"""
import argparse
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO, "native", "stagebuilder")
FILES = (
    "gr_stagebuilder.h",
    "gr_stagebuilder.c",
    "sb_editor.h",
    "sb_editor.c",
    "sb_live_pool.h",
    "sb_live_pool.c",
    "mu_gr_stagebuilder.c",
)


def install(mu_repo):
    mex_dir = os.path.join(mu_repo, "sourceport", "game", "mexstages")
    if not os.path.isdir(mex_dir):
        raise SystemExit(f"error: {mex_dir} not found (is {mu_repo} a hero88go/melee-unlocked checkout?)")
    dst_dir = os.path.join(mex_dir, "stagebuilder")
    os.makedirs(dst_dir, exist_ok=True)
    for name in FILES:
        shutil.copyfile(os.path.join(SRC_DIR, name), os.path.join(dst_dir, name))
    print(f"Installed {len(FILES)} native Stage Builder files into {dst_dir}")
    return dst_dir


HOOK = ("#ifdef MU_NATIVE\n"
        "    {{\n"
        "        extern void sb_attach_runtime(int mover_map_id);\n"
        "        sb_attach_runtime({map_id});\n"
        "    }}\n"
        "#endif\n")

# (relative path, text that shows the patch is already there, anchor, replacement)
DECOMP_PATCHES = (
    ("src/melee/gr/grbattle.c", "sb_attach_runtime",
     "    isDemoFight = 0;\n}\n",
     "    isDemoFight = 0;\n" + HOOK.format(map_id=6) + "}\n"),
    ("src/melee/gr/grlast.c", "sb_attach_runtime",
     "    Camera_800311CC(30000);\n}\n",
     "    Camera_800311CC(30000);\n" + HOOK.format(map_id=3) + "}\n"),
)

OPTIONAL = "optional"  # a patch applied only where its anchor is found
SLOT_LINE = ("        p[4] = (unsigned char) (i + 1); "
             "/* PlayerInitData.slot is 1-based (0 = own index): fighter i on port i (P1, P2, ...) */\n")

SHIM_PATCHES = (
    ("sourceport/game/shim/mu_boot_match.c", "rules.timer_enabled = 0",
     "    VsModeData* vs = gmVsMelee_GetVsData();\n"
     "    mu_replay_apply_game_info(&vs->start, info);\n"
     "    gmVsMelee_EnterVs(state, vs, NULL, NULL);\n"
     "    mu_replay_apply_game_info(gm_GetGameModeStateEnterData(state), info);\n",
     "    VsModeData* vs = gmVsMelee_GetVsData();\n"
     "    StartMeleeData* enter;\n"
     "    lbDvd_SetupVsPreloadCache();\n"
     "    mu_replay_apply_game_info(&vs->start, info);\n"
     "    gmVsMelee_EnterVs(state, vs, NULL, NULL);\n"
     "    enter = gm_GetGameModeStateEnterData(state);\n"
     "    mu_replay_apply_game_info(enter, info);\n"
     "    enter->rules.timer_enabled = 0; /* stagebuilder: no clock in stage tests */\n"
     "    enter->rules.time_limit = 0;\n"),
    ("sourceport/game/shim/mu_boot_match.c", "/* no time limit */",
     "    mu_tourney_game_info(info, stage, 33, 0, 0x78, 33, 1);\n",
     "    mu_tourney_game_info(info, stage, 33, 0, 0x78, 33, 1);\n"
     "    info[2] &= (unsigned char)~0x08; /* allow pause in solo/local stage testing */\n"
     "    info[16] = info[17] = info[18] = info[19] = 0; /* no time limit */\n"),
    ("sourceport/game/shim/mu_boot_match.c", "p[2] = 99;",
     "        p[1] = (unsigned char) (cpu[i] ? 1 : 0);\n",
     "        p[1] = (unsigned char) (cpu[i] ? 1 : 0);\n"
     "        p[2] = 99; /* max u8 stock count in Melee (99 stocks) */\n"),
    # PlayerInitData.slot is 1-based (0 = the player's own index; gm/gmvs.c reads port = slot - 1). Earlier
    # versions of this patch wrote i, which put every fighter on port 1: rewrite that line where it is.
    ("sourceport/game/shim/mu_boot_match.c", "p[4] = (unsigned char) (i + 1);",
     "        p[4] = (unsigned char) i; /* PlayerInitData.slot: each fighter in its own port (P1, P2, ...) */\n",
     SLOT_LINE, OPTIONAL),
    ("sourceport/game/shim/mu_boot_match.c", "p[4] = (unsigned char) (i + 1);",
     "        p[2] = 99; /* max u8 stock count in Melee (99 stocks) */\n",
     "        p[2] = 99; /* max u8 stock count in Melee (99 stocks) */\n" + SLOT_LINE),
    ("sourceport/game/shim/mu_boot_match.c", "mu_boot_match_auto_tick",
     None,
     "\n"
     "/* stagebuilder: with --match, start the match 2 s into the main menu (once). */\n"
     "void mu_boot_match_auto_tick(void)\n"
     "{\n"
     "    static int asked = 0;\n"
     "    static int menu_frames = 0;\n"
     "    if (asked) return;\n"
     "    if (gm_GetCurrentGameMode() != GM_MENU) { menu_frames = 0; return; }\n"
     "    if (++menu_frames < 120) return;\n"
     "    asked = 1;\n"
     "    {\n"
     "        int r = mu_boot_match_boot();\n"
     "        OSReport(\"sb_autoboot: mu_boot_match_boot() -> %d\\n\", r);\n"
     "    }\n"
     "}\n"),
    ("sourceport/game/shim/mu_vi.c", "mu_boot_match_auto_tick",
     "        mu_post_retrace((u32) count);\n",
     "        mu_post_retrace((u32) count);\n"
     "    {\n"
     "        void mu_boot_match_auto_tick(void);\n"
     "        mu_boot_match_auto_tick();\n"
     "    }\n"),
)


# Melee Unlocked 1.0.67 ships meleevs-native.patch out of step with melee-native.patch: melee-native.patch added
# "|| mu_replay_tag(*slot)" to the fn_802FCC44 tag condition in gr/ifnametag.c, but meleevs-native.patch still has
# the old line as context, so prepare_native_sources.py stops at "src/melee/if/ifnametag.c: patch does not apply".
# Bring that context line (one space of patch prefix + the code) up to date; the hunk's line counts stay the same.
MU_PATCH_FIXES = (
    ("sourceport/patches/meleevs-native.patch", "|| mu_replay_tag(*slot)",
     "          || mu_code_tag(*slot) == 1\n",
     "          || mu_code_tag(*slot) == 1 || mu_replay_tag(*slot)   /* a replay's recorded name (12-08) */\n",
     OPTIONAL),
)


def apply_patches(root, patches):
    for rel, marker, anchor, repl, *flags in patches:
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            if OPTIONAL in flags:  # e.g. a Melee Unlocked without that patch file
                continue
            raise SystemExit(f"error: {path} not found")
        with open(path, encoding="utf-8", newline="") as f:
            raw = f.read()
        crlf = "\r\n" in raw  # Windows checkouts (core.autocrlf): match on \n, write the file's own line ends
        text = raw.replace("\r\n", "\n")
        if marker in text:
            continue
        if anchor is None:
            text = text.rstrip("\n") + "\n" + repl
        elif text.count(anchor) == 1:
            text = text.replace(anchor, repl)
        elif OPTIONAL in flags and anchor not in text:
            continue
        else:
            raise SystemExit(f"error: {path}: the code this patch expects is not there (or not once); "
                             f"is this a different Melee Unlocked version than the script was checked against?")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text.replace("\n", "\r\n") if crlf else text)
        print(f"patched {path}")


def remove_patches(root, patches):
    """Undo apply_patches (prepare_native_sources.py refuses decomp sources with local changes)."""
    for rel, marker, anchor, repl, *flags in patches:
        path = os.path.join(root, rel)
        if anchor is None or not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", newline="") as f:
            raw = f.read()
        crlf = "\r\n" in raw
        text = raw.replace("\r\n", "\n")
        if marker not in text or text.count(repl) != 1:
            continue
        text = text.replace(repl, anchor)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text.replace("\n", "\r\n") if crlf else text)


def decomp_roots(mu_repo):
    roots = [os.path.join(mu_repo, "sourceport", "extern", "melee"), os.path.join(mu_repo, "build-native", "decomp")]
    return [r for r in roots if os.path.isfile(os.path.join(r, DECOMP_PATCHES[0][0]))]


def hooks_bundled(mu_repo):
    """True when Melee Unlocked's own sourceport/patches/stagebuilder-native.patch (1.0.78 on) hooks the stock
    stages: prepare_native_sources.py then adds sb_attach_runtime itself and needs the decomp left alone."""
    path = os.path.join(mu_repo, "sourceport", "patches", "stagebuilder-native.patch")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8", errors="replace") as f:
        return "sb_attach_runtime" in f.read()


def patch_checkout(mu_repo):
    apply_patches(mu_repo, SHIM_PATCHES)
    apply_patches(mu_repo, MU_PATCH_FIXES)
    if hooks_bundled(mu_repo):
        return
    roots = decomp_roots(mu_repo)
    if not roots:
        print("note: decomp sources not found yet; the grbattle.c/grlast.c hooks are added after "
              "prepare_native_sources.py runs (--build)")
    for root in roots:
        apply_patches(root, DECOMP_PATCHES)


def build_game(mu_repo, build_dir, cpu="AVX2"):
    prep = os.path.join(mu_repo, "tools", "prepare_native_sources.py")
    bundled = hooks_bundled(mu_repo)
    if os.path.isfile(prep):
        for root in ([] if bundled else decomp_roots(mu_repo)):  # a fresh checkout is prepared only from clean decomp sources
            remove_patches(root, DECOMP_PATCHES)
        subprocess.run([sys.executable, prep], cwd=mu_repo, check=True)
    for root in ([] if bundled else decomp_roots(mu_repo)):  # prepare_native_sources.py can rewrite the decomp sources
        apply_patches(root, DECOMP_PATCHES)
    game_src = os.path.join(mu_repo, "sourceport", "game")
    if not os.path.isdir(game_src):
        raise SystemExit(f"error: {game_src} not found")
    bdir = os.path.join(mu_repo, build_dir)
    cmd = [
        "cmake",
        "-S", game_src,
        "-B", bdir,
        "-DMU_MEX_STAGES=ON",
        "-DCMAKE_BUILD_TYPE=Release",
        f"-DMELEE_CPU_BASELINE={cpu}",
    ]
    if shutil.which("ninja"):
        cmd += ["-G", "Ninja"]
    if sys.platform == "linux":
        cc = shutil.which("gcc-14") or shutil.which("gcc")
        cxx = shutil.which("g++-14") or shutil.which("g++")
        if cc:
            cmd.append(f"-DCMAKE_C_COMPILER={cc}")
        if cxx:
            cmd.append(f"-DCMAKE_CXX_COMPILER={cxx}")
    decomp = os.path.join(mu_repo, "build-native", "decomp")
    if os.path.isdir(os.path.join(decomp, "src", "melee")):
        cmd.append(f"-DMELEE_DECOMP_DIR={decomp}")
    subprocess.run(cmd, check=True)
    subprocess.run(["cmake", "--build", bdir, "--target", "melee_game", "--parallel"], check=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install Stage Builder native module into a Melee Unlocked checkout")
    ap.add_argument("melee_unlocked_dir", help="path to your hero88go/melee-unlocked checkout")
    ap.add_argument("--build", action="store_true", help="configure and build melee_game with cmake after installing")
    ap.add_argument("--build-dir", default="build-stagebuilder", help="CMake build directory name")
    ap.add_argument("--cpu", choices=("SSE2", "AVX", "AVX2"), default="AVX2", help="CPU baseline for melee_game (default: AVX2)")
    a = ap.parse_args(argv)
    install(a.melee_unlocked_dir)
    patch_checkout(a.melee_unlocked_dir)
    if a.build:
        build_game(a.melee_unlocked_dir, a.build_dir, cpu=a.cpu)
    return 0


if __name__ == "__main__":
    sys.exit(main())
