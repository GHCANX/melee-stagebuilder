#!/usr/bin/env python3
"""Shareable stages (.sbstage): stagebuilder/sbstage.py, and the in-game editor's export (sb_editor_export_sbstage)."""
import ctypes
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
sys.path.insert(0, os.path.join(REPO, "tests"))
import mu_export  # noqa: E402
import sbstage  # noqa: E402


def _zip(entries, method=zipfile.ZIP_STORED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


META = json.dumps({"format": "sbstage", "format_version": 1, "name": "T", "host": "battlefield"})


class SbStageFormat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.doc = mu_export.load_doc(os.path.join(REPO, "examples", "starter.json"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_pack_and_read_back(self):
        out = os.path.join(self.tmp, "s.sbstage")
        meta = sbstage.pack(self.doc, out, author="me", description="hi")
        doc, meta2, preview = sbstage.read(out)
        self.assertEqual(doc, self.doc)
        self.assertEqual(meta2["author"], "me")
        self.assertEqual(meta["format_version"], sbstage.FORMAT_VERSION)
        self.assertIsNone(preview)
        self.assertEqual(mu_export.load_doc(out), self.doc)  # mu_export takes a .sbstage like a stage JSON

    def test_refuses_game_data_and_unsafe_paths(self):
        stage = json.dumps(self.doc)
        for bad in ({"stage.json": stage, "meta.json": META, "GrNBa.dat": b"x"},
                    {"stage.json": stage, "meta.json": META, "../evil.png": b"x"},
                    {"stage.json": stage, "meta.json": META, "notes.txt": b"x"},
                    {"stage.json": stage}):
            with self.assertRaises(sbstage.SbStageError):
                sbstage.read(_zip(bad))

    def test_refuses_newer_format_and_bad_stage(self):
        newer = json.dumps({"format": "sbstage", "format_version": 99})
        with self.assertRaisesRegex(sbstage.SbStageError, "newer"):
            sbstage.read(_zip({"stage.json": json.dumps(self.doc), "meta.json": newer}))
        with self.assertRaises(sbstage.SbStageError):
            sbstage.read(_zip({"stage.json": json.dumps({"host": "moon"}), "meta.json": META}))
        with self.assertRaises(sbstage.SbStageError):
            sbstage.read(b"not a zip")


class InGameExport(unittest.TestCase):
    """The in-game editor writes a .sbstage that sbstage.py reads and bake.py bakes."""

    @classmethod
    def setUpClass(cls):
        from test_native_module import compile_native_lib, ED_BUF_SIZE
        cls.tmp = tempfile.mkdtemp()
        cls.lib = ctypes.CDLL(compile_native_lib(cls.tmp))
        cls.size = ED_BUF_SIZE
        cls.lib.sb_editor_init.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        cls.lib.sb_editor_load_preset.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
        cls.lib.sb_editor_export_sbstage.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_editor_export_sbstage.restype = ctypes.c_int
        cls.lib.sb_editor_import_sbstage.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_editor_import_sbstage.restype = ctypes.c_int
        cls.lib.sb_list_sbstage.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
        cls.lib.sb_list_sbstage.restype = ctypes.c_uint32
        cls.lib.sb_editor_save_json.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        cls.lib.sb_editor_save_json.restype = ctypes.c_int
        cls.lib.sb_editor_export_named.argtypes = [ctypes.c_void_p]
        cls.lib.sb_editor_export_named.restype = ctypes.c_bool
        cls.lib.sb_editor_hud_text_for_player.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint32]

    @classmethod
    def tearDownClass(cls):
        # Windows keeps a loaded DLL locked, so its folder may not go away while the test process runs.
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_export_from_the_game(self):
        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Stage Builder")  # the editor's default name: files named by time
        self.lib.sb_editor_load_preset(ed, 1)  # Battlefield template
        out_dir = os.path.join(self.tmp, "Mods", "StageBuilder", "exports")
        path = ctypes.create_string_buffer(512)
        self.assertEqual(self.lib.sb_editor_export_sbstage(ed, out_dir.encode(), path, 512), 0)
        self.assertTrue(path.value.decode().endswith(".sbstage"), path.value)
        self.assertTrue(os.path.isfile(path.value.decode()))
        # <yyyy>_<mm>_<dd>_<hh>_<mm>_<slug>.sbstage, and a second export never overwrites the first
        self.assertRegex(os.path.basename(path.value.decode()), r"^\d{4}_\d\d_\d\d_\d\d_\d\d_stage-builder(_\d+)?\.sbstage$")
        again = ctypes.create_string_buffer(512)
        self.assertEqual(self.lib.sb_editor_export_sbstage(ed, out_dir.encode(), again, 512), 0)
        self.assertNotEqual(again.value, path.value)
        self.assertTrue(os.path.isfile(path.value.decode()) and os.path.isfile(again.value.decode()))
        os.remove(again.value.decode())
        self.assertFalse([f for f in os.listdir(out_dir) if f.endswith(".tmp")])
        doc, meta, _ = sbstage.read(path.value.decode())
        self.assertEqual(meta["format"], "sbstage")
        self.assertEqual(meta["made_with"], "in-game editor")
        self.assertGreater(len(doc.get("shapes", [])), 0)
        with zipfile.ZipFile(path.value.decode()) as z:
            self.assertEqual(sorted(z.namelist()), ["meta.json", "stage.json"])
            self.assertIsNone(z.testzip())

    def test_export_named_stage(self):
        """A stage with a name of its own exports to <slug>.sbstage and exporting again replaces that file."""
        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Sky Gears: Final!")
        self.lib.sb_editor_load_preset(ed, 1)
        out_dir = os.path.join(self.tmp, "named")
        path = ctypes.create_string_buffer(512)
        self.assertEqual(self.lib.sb_editor_export_sbstage(ed, out_dir.encode(), path, 512), 0)
        self.assertEqual(os.path.basename(path.value.decode()), "sky-gears-final.sbstage")
        again = ctypes.create_string_buffer(512)
        self.assertEqual(self.lib.sb_editor_export_sbstage(ed, out_dir.encode(), again, 512), 0)
        self.assertEqual(again.value, path.value)
        self.assertEqual(sorted(os.listdir(out_dir)), ["sky-gears-final.sbstage"])
        _, meta, _ = sbstage.read(path.value.decode())
        self.assertEqual(meta["name"], "Sky Gears: Final!")
        for default in (b"Stage Builder", b"Custom stage", b"   "):
            self.lib.sb_editor_init(ed, default)
            self.assertFalse(self.lib.sb_editor_export_named(ed), default)

    def test_name_page(self):
        """Y opens the stage menu; the Name row's page types a name on its keyboard: the stick, A, B, X and Y."""
        from test_native_module import (SbEditorInput, SB_BTN_L, SB_BTN_R, SB_BTN_DUP, SB_BTN_DDOWN, SB_BTN_A,
                                        SB_BTN_B, SB_BTN_X, SB_BTN_Y)
        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Stage Builder")

        def step(held=0, pressed=0, sx=0.0, sy=0.0):
            self.lib.sb_editor_step(ed, ctypes.byref(SbEditorInput(sx, sy, 0.0, 0.0, held, pressed)))

        def push(sx=0.0, sy=0.0, times=1):
            for _ in range(times):
                step(sx=sx, sy=sy)
                step()

        def hud():
            buf = ctypes.create_string_buffer(1024)
            self.lib.sb_editor_hud_text_for_player(ed, 0, buf, 1024)
            return buf.value.decode()

        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)  # edit mode
        self.assertIn("Y: Stage menu", hud())
        step(pressed=SB_BTN_Y)
        self.assertIn("Stage Settings", hud())
        for _ in range(5):
            step(pressed=SB_BTN_DDOWN)
        self.assertIn("> Name: Stage Builder", hud())
        step(pressed=SB_BTN_A)                               # the name page, cursor after the last letter
        self.assertIn("Stage name", hud())
        self.assertIn("(1)", hud())                          # the keyboard, its first key picked
        for _ in range(20):
            step(pressed=SB_BTN_B)                           # delete it all (B deletes the letter before the cursor)
        self.assertIn("Stage name", hud())                   # still on the page
        step(pressed=SB_BTN_X)                               # Caps on
        push(sy=-1.0, times=3)                               # down to Z
        push(sx=1.0, times=4)                                # B
        step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_X)                               # Caps off
        push(sy=1.0)                                         # up to g
        push(sx=-1.0, times=4)                               # a
        self.assertIn("(a)", hud())
        step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_Y)                               # done
        self.assertIn("> Name: Ba", hud())
        self.assertTrue(self.lib.sb_editor_export_named(ed))
        step(pressed=SB_BTN_Y)                               # Y closes the menu too
        self.assertIn("Y: Stage menu", hud())

    def _import(self, ed, path):
        err = ctypes.create_string_buffer(64)
        cwd = os.getcwd()
        os.chdir(self.tmp)  # the import writes beside Mods/StageBuilder/ingame_stage.json, relative to the game folder
        try:
            r = self.lib.sb_editor_import_sbstage(ed, path.encode(), err, 64)
        finally:
            os.chdir(cwd)
        return r, err.value.decode()

    def _saved(self, ed, name):
        out = os.path.join(self.tmp, name)
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out) as f:
            return json.load(f)

    def test_import_round_trip(self):
        """A stage exported in the game, and one packed by sbstage.py, load back into the editor (Load stage)."""
        src = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(src, b"Round Trip")
        self.lib.sb_editor_load_preset(src, 2)
        out_dir = os.path.join(self.tmp, "rt")
        path = ctypes.create_string_buffer(512)
        self.assertEqual(self.lib.sb_editor_export_sbstage(src, out_dir.encode(), path, 512), 0)
        want = self._saved(src, "want.json")

        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Mine")
        self.assertEqual(self._import(ed, path.value.decode()), (0, ""))
        got = self._saved(ed, "got.json")
        self.assertEqual(got["name"], "Round Trip")
        self.assertEqual(got["shapes"], want["shapes"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "Mods", "StageBuilder", "ingame_stage.json.import")))

        packed = os.path.join(self.tmp, "packed.sbstage")
        sbstage.pack(sbstage.read(path.value.decode())[0], packed, author="someone")
        with zipfile.ZipFile(packed) as z:  # the game reads stored zips only
            self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist()))
        self.assertEqual(self._import(ed, packed)[0], 0)
        self.assertEqual(self._saved(ed, "got2.json")["shapes"], want["shapes"])

    def test_import_huge_exponent(self):
        """A hostile number such as 1e999999999 loads at once and stays finite."""
        import re, time
        src = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(src, b"Big")
        self.lib.sb_editor_load_preset(src, 2)
        text = json.dumps(self._saved(src, "big_src.json"))
        text, n = re.subn(r'"x": -?[0-9.]+', '"x": 1e999999999', text, count=1)
        self.assertEqual(n, 1)
        p = os.path.join(self.tmp, "big.sbstage")
        with open(p, "wb") as f:
            f.write(_zip({"stage.json": text, "meta.json": META}))
        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Mine")
        t = time.monotonic()
        self.assertEqual(self._import(ed, p)[0], 0)
        self.assertLess(time.monotonic() - t, 2.0)
        x = self._saved(ed, "big_got.json")["shapes"][0]["x"]
        self.assertTrue(abs(x) < 1e31, x)

    def test_import_clamps_out_of_range_numbers(self):
        """Every number a shared stage carries is held to the ranges stagedoc.py accepts (an online peer's file too)."""
        stage = {"name": "Huge", "host": "battlefield", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "grass", "x": 1e30, "y": -1e30, "w": 1e30, "h": -5,
             "rot": 7290, "depth": -3, "behaviour": {"type": "move", "period": -1, "dx": 1e30, "dy": -1e30}},
            {"kind": "box", "solidity": "solid", "texture": "grass", "x": 0, "y": 0, "w": 10, "h": 10,
             "behaviour": {"type": "spin", "period": 1e20}},
            {"kind": "polygon", "solidity": "solid", "texture": "sand", "x": 0, "y": 0, "w": 10, "h": 10,
             "points": [[-1e30, 0], [1e30, 0], [0, 1e30]]}],
            "props": [{"kind": "crate", "x": 1e30, "y": 5, "scale": 1e30, "rot": -1e30}],
            "objects": [{"kind": "item", "item": "tomato", "respawn": 1e30, "x": -1e30, "y": 1e30}]}
        p = os.path.join(self.tmp, "huge.sbstage")
        with open(p, "wb") as f:
            f.write(_zip({"stage.json": json.dumps(stage), "meta.json": META}))
        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Mine")
        self.assertEqual(self._import(ed, p)[0], 0)
        got = self._saved(ed, "huge_got.json")
        a, b, poly = got["shapes"]
        self.assertEqual((a["x"], a["y"], a["w"], a["h"]), (20000, -20000, 4000, 0.5))
        self.assertLessEqual(abs(a["rot"]), 360)
        self.assertEqual(a["behaviour"]["dx"], 2000)
        self.assertEqual(a["behaviour"]["dy"], -2000)
        self.assertNotIn("period", a["behaviour"])  # -1 -> 0, the default
        self.assertEqual(b["behaviour"]["period"], 65535)
        self.assertTrue(all(abs(c) <= 20000 for pt in poly["points"] for c in pt), poly["points"])
        pr, = got["props"]
        self.assertEqual((pr["x"], pr["scale"]), (20000, 8))
        self.assertLessEqual(abs(pr["rot"]), 360)
        ob, = got["objects"]
        self.assertEqual((ob["x"], ob["y"]), (-20000, 20000))
        self.assertLessEqual(ob["respawn"], 1092)

    def test_import_refuses_bad_files(self):
        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Mine")
        stage = json.dumps({"name": "x", "host": "battlefield", "shapes": []})
        cases = {
            "deflated": (_zip({"stage.json": stage, "meta.json": META}, zipfile.ZIP_DEFLATED), "compressed"),
            "extra": (_zip({"stage.json": stage, "meta.json": META, "GrNBa.dat": "x"}), "unexpected"),
            "nometa": (_zip({"stage.json": stage}), "not a .sbstage"),
            "newer": (_zip({"stage.json": stage, "meta.json": json.dumps({"format": "sbstage", "format_version": 99})}),
                      "newer"),
            "junk": (b"PK\x03\x04 nothing else here at all, really", "damaged"),
        }
        for name, (data, why) in cases.items():
            with self.subTest(name):
                p = os.path.join(self.tmp, name + ".sbstage")
                with open(p, "wb") as f:
                    f.write(data)
                r, err = self._import(ed, p)
                self.assertEqual(r, -1)
                self.assertIn(why, err)

    def test_load_stage_page(self):
        """Stage menu, D-Pad Right twice: the Load stage page asks the host for the list; A on a row asks it to load
        that file (SbEditor: active, export_request, import_refresh, import_request, ...; import_count near the end)."""
        from test_native_module import SbEditorInput, SB_BTN_L, SB_BTN_R, SB_BTN_DUP, SB_BTN_DRIGHT, SB_BTN_A, SB_BTN_Y
        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Mine")

        def step(held=0, pressed=0):
            self.lib.sb_editor_step(ed, ctypes.byref(SbEditorInput(0.0, 0.0, 0.0, 0.0, held, pressed)))

        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)  # edit mode
        step(pressed=SB_BTN_Y)                               # stage menu (Y)
        step(pressed=SB_BTN_DRIGHT)                          # templates
        self.assertEqual(ed.raw[2], 0)
        step(pressed=SB_BTN_DRIGHT)                          # load stage
        self.assertEqual(ed.raw[2], 1)                       # port 1 asked for the list
        ed[2] = 0
        step(pressed=SB_BTN_A)                               # empty list: nothing to load
        self.assertEqual(ed.raw[3], 0)
        self.lib.sb_editor_size.restype = ctypes.c_uint32
        count_at = self.lib.sb_editor_size() - 32 * 40 - 4   # import_count, before the pad and the names
        ed[count_at] = 2                                     # the host found two
        step(pressed=SB_BTN_A)
        self.assertEqual(ed.raw[3], 1)                       # load the first

    def test_list_sbstage(self):
        d = os.path.join(self.tmp, "imports")
        os.makedirs(d)
        for n in ["b.sbstage", "A.SBSTAGE", "notes.txt", ".hidden.sbstage", "x" * 45 + ".sbstage"]:
            open(os.path.join(d, n), "w").close()
        names = (ctypes.c_char * 40 * 32)()
        n = self.lib.sb_list_sbstage(d.encode(), names, 32)
        self.assertEqual([names[i].value.decode() for i in range(n)], ["A.SBSTAGE", "b.sbstage"])
        self.assertEqual(self.lib.sb_list_sbstage(os.path.join(self.tmp, "missing").encode(), names, 32), 0)


if __name__ == "__main__":
    unittest.main()
