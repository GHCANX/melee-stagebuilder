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


def _zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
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

    @classmethod
    def tearDownClass(cls):
        # Windows keeps a loaded DLL locked, so its folder may not go away while the test process runs.
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_export_from_the_game(self):
        ed = ctypes.create_string_buffer(self.size)
        self.lib.sb_editor_init(ed, b"Sky Gears: Final!")
        self.lib.sb_editor_load_preset(ed, 1)  # Battlefield template
        out_dir = os.path.join(self.tmp, "Mods", "StageBuilder", "exports")
        path = ctypes.create_string_buffer(512)
        self.assertEqual(self.lib.sb_editor_export_sbstage(ed, out_dir.encode(), path, 512), 0)
        self.assertTrue(path.value.decode().endswith(".sbstage"), path.value)
        self.assertTrue(os.path.isfile(path.value.decode()))
        self.assertFalse([f for f in os.listdir(out_dir) if f.endswith(".tmp")])
        doc, meta, _ = sbstage.read(path.value.decode())
        self.assertEqual(meta["format"], "sbstage")
        self.assertEqual(meta["made_with"], "in-game editor")
        self.assertGreater(len(doc.get("shapes", [])), 0)
        with zipfile.ZipFile(path.value.decode()) as z:
            self.assertEqual(sorted(z.namelist()), ["meta.json", "stage.json"])
            self.assertIsNone(z.testzip())


if __name__ == "__main__":
    unittest.main()
