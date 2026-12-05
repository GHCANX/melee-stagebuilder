#!/usr/bin/env python3
"""Install native/stagebuilder/ into a Melee Unlocked checkout (sourceport/game/mexstages/stagebuilder/).

  python3 scripts/install_native_module.py /path/to/melee-unlocked [--build]

Melee Unlocked's CMake (MU_MEX_STAGES=ON) automatically globs mexstages/*/*.c and registers
the single-line `const MuGrStage mu_gr_stagebuilder = { ... };` descriptor in mu_gr_stagebuilder.c.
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


def build_game(mu_repo, build_dir, cpu="AVX2"):
    prep = os.path.join(mu_repo, "tools", "prepare_native_sources.py")
    if os.path.isfile(prep):
        subprocess.run([sys.executable, prep], cwd=mu_repo, check=True)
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
    if a.build:
        build_game(a.melee_unlocked_dir, a.build_dir, cpu=a.cpu)
    return 0


if __name__ == "__main__":
    sys.exit(main())
