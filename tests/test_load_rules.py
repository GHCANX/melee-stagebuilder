#!/usr/bin/env python3
"""The in-game loader's rules for hand-edited stages (native/stagebuilder/sb_editor.c), as an online opponent can send
them: a polygon with crossing edges or no area is left out (the editors and the baker never make one, and it would
reach the game's collision as a loop over itself), and a .sbstage holding stage.json twice is refused (the online key
is the first one's; the stage played must be the same one)."""
import json
import os
import platform
import shutil
import subprocess
import tempfile
import unittest
import warnings
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NATIVE = os.path.join(REPO, "native", "stagebuilder")
META = json.dumps({"format": "sbstage", "format_version": 1, "name": "t"}).encode()
GROUND = {"kind": "box", "x": 0, "y": 0, "w": 100, "h": 10}


def _stage(path, extra, twice=None):
    doc = json.dumps({"name": "Rules", "host": "battlefield", "shapes": [GROUND] + extra}).encode()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns about the duplicate name on purpose
        with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
            z.writestr("stage.json", doc)
            z.writestr("meta.json", META)
            if twice is not None:
                z.writestr("stage.json", json.dumps(twice).encode())


def _poly(points):
    return {"kind": "polygon", "x": 0, "y": 30, "points": points}


@unittest.skipUnless(platform.system() == "Linux", "built with gcc/clang on Linux only")
class LoadRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("gcc") or shutil.which("clang")
        if not cc:
            raise unittest.SkipTest("no C compiler")
        cls.tmp = tempfile.mkdtemp()
        cls.exe = os.path.join(cls.tmp, "load_rules")
        srcs = [os.path.join(REPO, "tests", "fuzz", "load_rules.c"), os.path.join(NATIVE, "sb_editor.c")]
        r = subprocess.run([cc, "-O1", "-fsanitize=address,undefined", "-I", NATIVE, *srcs, "-lm", "-o", cls.exe],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise AssertionError("load_rules did not build:\n" + r.stderr[-4000:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _load(self, **files):
        paths = []
        for name, (extra, twice) in files.items():
            p = os.path.join(self.tmp, name + ".sbstage")
            _stage(p, extra, twice)
            paths.append(p)
        r = subprocess.run([self.exe, *paths], cwd=self.tmp, capture_output=True, text=True,
                           env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        out = {}
        for line in r.stdout.splitlines():
            path, res, shapes = line.rsplit(" ", 2)
            out[os.path.basename(path)[:-8]] = (int(res), int(shapes))
        return out

    def test_polygons(self):
        got = self._load(
            triangle=([_poly([[-20, -10], [20, -10], [0, 10]])], None),
            bowtie=([_poly([[-20, -10], [20, 10], [20, -10], [-20, 10]])], None),
            flat=([_poly([[-20, 0], [0, 0], [20, 0]])], None),
            two_points=([_poly([[-20, 0], [20, 0]])], None),
            after=([_poly([[-20, -10], [20, 10], [20, -10], [-20, 10]]), dict(GROUND, y=60)], None),
        )
        self.assertEqual(got["triangle"], (0, 2))
        self.assertEqual(got["bowtie"], (0, 1))
        self.assertEqual(got["flat"], (0, 1))
        self.assertEqual(got["two_points"], (0, 1))
        self.assertEqual(got["after"], (0, 2))  # the shapes after a dropped one still load

    def test_entry_twice_refused(self):
        other = {"name": "Other", "host": "battlefield", "shapes": [GROUND, dict(GROUND, y=60)]}
        got = self._load(once=([], None), twice=([], other))
        self.assertEqual(got["once"], (0, 1))
        self.assertEqual(got["twice"][0], -1)


if __name__ == "__main__":
    unittest.main()
