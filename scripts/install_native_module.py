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


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install Stage Builder native module into a Melee Unlocked checkout")
    ap.add_argument("melee_unlocked_dir", help="path to your hero88go/melee-unlocked checkout")
    ap.add_argument("--build", action="store_true", help="configure and build with cmake after installing")
    ap.add_argument("--build-dir", default="build-stagebuilder", help="CMake build directory name")
    a = ap.parse_args(argv)
    install(a.melee_unlocked_dir)
    if a.build:
        bdir = os.path.join(a.melee_unlocked_dir, a.build_dir)
        subprocess.run(["cmake", "-S", a.melee_unlocked_dir, "-B", bdir, "-DMU_MEX_STAGES=ON"], check=True)
        subprocess.run(["cmake", "--build", bdir, "--config", "Release", "--parallel"], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
