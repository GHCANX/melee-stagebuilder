#!/usr/bin/env python3
"""Fuzzing the shared-stage loader (tests/fuzz/fuzz_sbstage.c): the path an online opponent's stage takes into the
game. Built with AddressSanitizer and UndefinedBehaviorSanitizer (float-cast-overflow too); any memory error,
undefined conversion or non-finite value handed to the game fails the test.

Fixed seeds keep a failure reproducible. For a longer local run:
    SB_FUZZ_SEEDS=1-50 SB_FUZZ_ITERS=200000 python -m unittest tests.test_fuzz
"""
import os
import platform
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NATIVE = os.path.join(REPO, "native", "stagebuilder")
HARNESS = os.path.join(REPO, "tests", "fuzz", "fuzz_sbstage.c")
SANITIZE = "-fsanitize=address,undefined,float-cast-overflow"


def _seeds():
    spec = os.environ.get("SB_FUZZ_SEEDS", "1-4")
    lo, _, hi = spec.partition("-")
    return range(int(lo), int(hi or lo) + 1)


@unittest.skipUnless(platform.system() == "Linux", "sanitizer build on Linux only")
class FuzzSbStage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("gcc") or shutil.which("clang")
        if not cc:
            raise unittest.SkipTest("no C compiler")
        cls.tmp = tempfile.mkdtemp()
        cls.exe = os.path.join(cls.tmp, "fuzz_sbstage")
        srcs = [HARNESS] + [os.path.join(NATIVE, f) for f in ("sb_editor.c", "sb_live_pool.c", "gr_stagebuilder.c")]
        r = subprocess.run([cc, "-g", "-O1", SANITIZE, "-fno-sanitize-recover=all", "-I", NATIVE, *srcs, "-lm",
                            "-o", cls.exe], capture_output=True, text=True)
        if r.returncode != 0:
            raise AssertionError("fuzz harness did not build:\n" + r.stderr[-4000:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_hostile_stage_files(self):
        iters = os.environ.get("SB_FUZZ_ITERS", "20000")
        env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="print_stacktrace=1")

        def run(seed):
            work = tempfile.mkdtemp(dir=self.tmp)  # the harness writes fuzz.sbstage and Mods/ here
            return subprocess.run([self.exe, str(seed), iters], cwd=work, capture_output=True, text=True, env=env, timeout=600)

        seeds = list(_seeds())
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
            results = list(pool.map(run, seeds))
        for seed, r in zip(seeds, results):
            with self.subTest(seed=seed):
                self.assertEqual(r.returncode, 0, f"seed {seed}: rerun with tests/fuzz/fuzz_sbstage.c {seed} {iters}\n"
                                 + (r.stdout + r.stderr)[-4000:])
                self.assertIn("loaded", r.stdout)


if __name__ == "__main__":
    unittest.main()
