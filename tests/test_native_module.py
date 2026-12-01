#!/usr/bin/env python3
"""Cross-platform (Linux & Windows) tests for native/stagebuilder/ (gr_stagebuilder.c + sb_editor.c)
including true C# (Bake.cs) -> C (sb_load_table) SBB2 binary interop and in-game editor -> bake.py JSON round-trip."""
import ctypes
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NATIVE_DIR = os.path.join(REPO, "native", "stagebuilder")
sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
import bake  # noqa: E402
import mu_export  # noqa: E402

SB_BH_CRUMBLE = 3
SB_BH_BOUNCE = 4
SB_BH_CONVEYOR = 5
SB_BH_BREAKABLE = 6
SB_OBJ_FLIPPER = 0
SB_OBJ_ITEM = 1
SB_NO_INDEX = 0xFFFF

SB_BTN_DLEFT = 1 << 0
SB_BTN_DRIGHT = 1 << 1
SB_BTN_DDOWN = 1 << 2
SB_BTN_DUP = 1 << 3
SB_BTN_Z = 1 << 4
SB_BTN_R = 1 << 5
SB_BTN_L = 1 << 6
SB_BTN_A = 1 << 8
SB_BTN_B = 1 << 9
SB_BTN_X = 1 << 10
SB_BTN_Y = 1 << 11
SB_BTN_START = 1 << 12


def pack_sbb2(name, behaviours, objects, title_card=True):
    nm = name.encode("ascii", "replace")[:23].ljust(24, b"\x00")
    out = bytearray(struct.pack(">4sHHHH24s", b"SBB2", 2, len(behaviours), len(objects), 1 if title_card else 0, nm))
    for kind, flags, grp, jobj, period, x, y, w, h, rot, pa, pb in behaviours:
        out += struct.pack(">BBHHHfffffff", kind, flags, grp, jobj, period, x, y, w, h, rot, pa, pb)
    for kind, item_kind, jobj, period, x, y in objects:
        out += struct.pack(">BBHHHff", kind, item_kind, jobj, period, 0, x, y)
    return bytes(out)


def compile_native_lib(tmp_dir):
    srcs = [
        os.path.join(NATIVE_DIR, "gr_stagebuilder.c"),
        os.path.join(NATIVE_DIR, "sb_editor.c"),
    ]
    is_win = platform.system() == "Windows"
    ext = ".dll" if is_win else ".so"
    out_path = os.path.join(tmp_dir, "gr_stagebuilder" + ext)
    gcc = shutil.which("gcc") or shutil.which("clang")
    if gcc:
        cmd = [gcc, "-shared", "-Wall", "-Wextra", "-Werror", "-O2", *srcs, "-o", out_path]
        if not is_win:
            cmd.insert(2, "-fPIC")
            cmd.append("-lm")
        subprocess.run(cmd, check=True)
        return out_path
    cl = shutil.which("cl")
    if is_win and cl:
        subprocess.run([cl, "/nologo", "/LD", "/O2", "/W3", *srcs, f"/Fe:{out_path}"], cwd=tmp_dir, check=True)
        return out_path
    raise unittest.SkipTest("No C compiler (gcc/clang/cl) installed")


class SbHitboxSnapshot(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float), ("radius", ctypes.c_float)]


class SbFighterSnapshot(ctypes.Structure):
    _fields_ = [
        ("gobj", ctypes.c_void_p),
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("grounded", ctypes.c_bool),
        ("state_owns_pos", ctypes.c_bool),
        ("floor_group", ctypes.c_int32),
        ("hitbox_count", ctypes.c_uint8),
        ("hitboxes", SbHitboxSnapshot * 4),
    ]


class SbItemStatus(ctypes.Structure):
    _fields_ = [("alive", ctypes.c_bool), ("held", ctypes.c_bool), ("x", ctypes.c_float), ("y", ctypes.c_float)]


class SbHostOps(ctypes.Structure):
    _fields_ = [
        ("set_group_enabled", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool)),
        ("set_joint_hidden", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool)),
        ("set_joint_offset", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_float, ctypes.c_float)),
        ("apply_bounce", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float)),
        ("apply_conveyor", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_float)),
        ("spawn_flipper", ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_float, ctypes.c_float)),
        ("spawn_item", ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint8, ctypes.c_float, ctypes.c_float)),
        ("query_item", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(SbItemStatus))),
        ("update_title_card", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint8, ctypes.c_bool)),
    ]


class SbEditorInput(ctypes.Structure):
    _fields_ = [
        ("stick_x", ctypes.c_float),
        ("stick_y", ctypes.c_float),
        ("cstick_x", ctypes.c_float),
        ("cstick_y", ctypes.c_float),
        ("held", ctypes.c_uint32),
        ("pressed", ctypes.c_uint32),
    ]


class NativeModuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="sb_native_")
        cls.lib_path = compile_native_lib(cls.tmp)
        cls.lib = ctypes.CDLL(cls.lib_path)

        cls.lib.sb_load_table.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_load_table.restype = ctypes.c_int
        cls.lib.sb_step_frame.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(SbFighterSnapshot), ctypes.c_uint32,
            ctypes.POINTER(SbHostOps), ctypes.c_void_p,
        ]
        cls.lib.sb_title_alpha.argtypes = [ctypes.c_uint32]
        cls.lib.sb_title_alpha.restype = ctypes.c_uint8

        cls.lib.sb_editor_init.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        cls.lib.sb_editor_step.argtypes = [ctypes.c_void_p, ctypes.POINTER(SbEditorInput)]
        cls.lib.sb_editor_undo.argtypes = [ctypes.c_void_p]
        cls.lib.sb_editor_undo.restype = ctypes.c_bool
        cls.lib.sb_editor_save_json.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        cls.lib.sb_editor_save_json.restype = ctypes.c_int
        cls.lib.sb_editor_load_json.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        cls.lib.sb_editor_load_json.restype = ctypes.c_int
        cls.lib.sb_editor_save_slot.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_editor_save_slot.restype = ctypes.c_int
        cls.lib.sb_editor_load_slot.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_editor_load_slot.restype = ctypes.c_int
        cls.lib.sb_editor_hud_text.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_editor_hud_text.restype = ctypes.c_int
        cls.lib.sb_editor_build_sbb2.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_editor_build_sbb2.restype = ctypes.c_int

    def test_all_iso_features(self):
        state = ctypes.create_string_buffer(8192)
        blob = pack_sbb2(
            "Sky Arena",
            behaviours=[
                (SB_BH_CRUMBLE, 0, 1, 1, 0, 0.0, 0.0, 20.0, 10.0, 0.0, 0.0, 0.0),
                (SB_BH_BOUNCE, 0, 2, SB_NO_INDEX, 0, 40.0, 0.0, 20.0, 10.0, 0.0, 5.5, 0.0),
                (SB_BH_CONVEYOR, 0, 3, SB_NO_INDEX, 0, -40.0, 0.0, 20.0, 10.0, 0.0, 1.2, 0.0),
                (SB_BH_BREAKABLE, 0, 4, 3, 5, 80.0, 0.0, 20.0, 10.0, 0.0, 0.0, 0.0),
            ],
            objects=[
                (SB_OBJ_FLIPPER, 0, 5, 0, -20.0, 30.0),
                (SB_OBJ_ITEM, 9, 6, 4, 20.0, 30.0),
            ],
            title_card=True,
        )
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 6)

        events = []
        item_held = [False]
        next_handle = [100]

        def spawn_flipper(_c, jobj, x, y):
            events.append(("flipper", jobj))
            next_handle[0] += 1
            return next_handle[0]

        def spawn_item(_c, kind, x, y):
            events.append(("item", kind))
            next_handle[0] += 1
            return next_handle[0]

        def query_item(_c, h, out):
            out.contents.alive = True
            out.contents.held = item_held[0]
            out.contents.x = 20.0
            out.contents.y = 30.0

        ops = SbHostOps(
            set_group_enabled=SbHostOps._fields_[0][1](lambda _c, g, en: events.append(("group", g, en))),
            set_joint_hidden=SbHostOps._fields_[1][1](lambda _c, j, h: events.append(("hide", j, h))),
            set_joint_offset=SbHostOps._fields_[2][1](lambda _c, j, dx, dy: None),
            apply_bounce=SbHostOps._fields_[3][1](lambda _c, _f, v: events.append(("bounce", round(v, 2)))),
            apply_conveyor=SbHostOps._fields_[4][1](lambda _c, _f, dx, dy: events.append(("conveyor", round(dx, 2), round(dy, 2)))),
            spawn_flipper=SbHostOps._fields_[5][1](spawn_flipper),
            spawn_item=SbHostOps._fields_[6][1](spawn_item),
            query_item=SbHostOps._fields_[7][1](query_item),
            update_title_card=SbHostOps._fields_[8][1](lambda _c, nm, a, vis: events.append(("title", nm.decode(), a, vis))),
        )

        ft = SbFighterSnapshot(gobj=1, x=0.0, y=5.0, grounded=True, state_owns_pos=False, floor_group=1, hitbox_count=0)
        self.lib.sb_step_frame(state, ctypes.byref(ft), 1, ctypes.byref(ops), None)
        self.assertIn(("flipper", 5), events)
        self.assertIn(("item", 9), events)

        events.clear()
        for _ in range(89):
            self.lib.sb_step_frame(state, ctypes.byref(ft), 1, ctypes.byref(ops), None)
        self.assertIn(("hide", 1, True), events)
        self.assertIn(("group", 1, False), events)

        ft_away = SbFighterSnapshot(gobj=1, x=-200.0, y=50.0, grounded=False, state_owns_pos=False, floor_group=-1, hitbox_count=0)
        events.clear()
        for _ in range(241):
            self.lib.sb_step_frame(state, ctypes.byref(ft_away), 1, ctypes.byref(ops), None)
        self.assertIn(("hide", 1, False), events)
        self.assertIn(("group", 1, True), events)

        events.clear()
        ft_b = SbFighterSnapshot(gobj=1, x=40.0, y=5.0, grounded=True, state_owns_pos=False, floor_group=2, hitbox_count=0)
        self.lib.sb_step_frame(state, ctypes.byref(ft_b), 1, ctypes.byref(ops), None)
        self.assertIn(("bounce", 5.5), events)

        events.clear()
        ft_c = SbFighterSnapshot(gobj=1, x=-40.0, y=5.0, grounded=True, state_owns_pos=False, floor_group=3, hitbox_count=0)
        self.lib.sb_step_frame(state, ctypes.byref(ft_c), 1, ctypes.byref(ops), None)
        self.assertIn(("conveyor", 1.2, 0.0), events)

        events.clear()
        ft_hit = SbFighterSnapshot(gobj=1, x=60.0, y=0.0, grounded=True, state_owns_pos=False, floor_group=-1, hitbox_count=1)
        ft_hit.hitboxes[0] = SbHitboxSnapshot(x=80.0, y=0.0, radius=4.0)
        self.lib.sb_step_frame(state, ctypes.byref(ft_hit), 1, ctypes.byref(ops), None)
        self.assertIn(("hide", 3, True), events)
        self.assertIn(("group", 4, False), events)
        events.clear()
        for _ in range(6):
            self.lib.sb_step_frame(state, ctypes.byref(ft_away), 1, ctypes.byref(ops), None)
        self.assertIn(("hide", 3, False), events)
        self.assertIn(("group", 4, True), events)

        events.clear()
        item_held[0] = True
        self.lib.sb_step_frame(state, ctypes.byref(ft_away), 1, ctypes.byref(ops), None)
        item_held[0] = False
        for _ in range(4):
            self.lib.sb_step_frame(state, ctypes.byref(ft_away), 1, ctypes.byref(ops), None)
        self.assertIn(("item", 9), events)

    def test_csharp_to_c_sbb2_interop(self):
        """Bake a real --native .dat with C# hsdtool, extract sb_behaviours, and load it directly in C."""
        base = os.path.join(self.tmp, "GrNBa.dat")
        mu_export.hsdtool("synth-base", base)
        doc = mu_export.load_doc(os.path.join(REPO, "examples", "behaviours.json"))
        doc["objects"] = [
            {"kind": "flipper", "x": -25, "y": 35},
            {"kind": "item", "item": "tomato", "respawn": 5, "x": 25, "y": 35},
        ]
        r = mu_export.export(doc, os.path.join(self.tmp, "interop"), host_dat=base, native=True)
        sbb_bin = os.path.join(self.tmp, "sb_behaviours.bin")
        mu_export.hsdtool("dump-sbb2", r["baked"], sbb_bin)
        with open(sbb_bin, "rb") as f:
            raw = f.read()
        state = ctypes.create_string_buffer(8192)
        loaded = self.lib.sb_load_table(state, raw, len(raw))
        self.assertEqual(loaded, 5)  # 3 behaviours + 2 objects

    def test_ingame_editor_and_json_bake(self):
        """Drive the C in-game editor with controller inputs, build live SBB2, save JSON, and bake it."""
        ed = ctypes.create_string_buffer(65536)
        self.lib.sb_editor_init(ed, b"InGame Arena")

        def step(sx=0.0, sy=0.0, cx=0.0, cy=0.0, held=0, pressed=0):
            inp = SbEditorInput(sx, sy, cx, cy, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        # Enter edit mode with L + R + D-Pad Up
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        # Move cursor up to y ~ 45 and place a box (A)
        for _ in range(15):
            step(sy=1.0)
        step(pressed=SB_BTN_A)
        # Cycle behaviour 4 times: none -> move -> spin -> crumble -> bounce
        for _ in range(4):
            step(pressed=SB_BTN_Y)
        # Cycle tool to Flipper (box=0 -> wedge=1 -> circle=2 -> slab=3 -> prop=4 -> flipper=5)
        for _ in range(5):
            step(pressed=SB_BTN_DRIGHT)
        for _ in range(15):
            step(sx=1.0)
        step(pressed=SB_BTN_A)

        # Build live SBB2 and verify C runtime loads it (1 bounce + 1 flipper = 2 entries)
        sbb_buf = ctypes.create_string_buffer(4096)
        nbytes = self.lib.sb_editor_build_sbb2(ed, sbb_buf, 4096)
        self.assertGreater(nbytes, 36)
        state = ctypes.create_string_buffer(8192)
        self.assertEqual(self.lib.sb_load_table(state, sbb_buf.raw[:nbytes], nbytes), 2)

        # Verify HUD text renders active tool & counts while editing
        hud_buf = ctypes.create_string_buffer(256)
        self.assertGreater(self.lib.sb_editor_hud_text(ed, hud_buf, 256), 0)
        self.assertIn(b"EDIT [FLIPPER]", hud_buf.value)

        # Save JSON to disk and verify bake.plan(..., native=True) succeeds with 0 warnings
        out_json = os.path.join(self.tmp, "ingame_stage.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out_json.encode("utf-8")), 0)
        with open(out_json, encoding="utf-8") as f:
            saved_doc = json.load(f)
        plan, warn = bake.plan(saved_doc, native=True)
        self.assertEqual(warn, [])
        self.assertEqual(plan["stats"]["native_behaviours"], 1)
        self.assertEqual(plan["stats"]["native_objects"], 1)

        # Reload saved JSON into a fresh SbEditor and verify SBB2 output still has 2 entries
        ed2 = ctypes.create_string_buffer(65536)
        self.assertEqual(self.lib.sb_editor_load_json(ed2, out_json.encode("utf-8")), 2)
        sbb_buf2 = ctypes.create_string_buffer(4096)
        n2 = self.lib.sb_editor_build_sbb2(ed2, sbb_buf2, 4096)
        self.assertEqual(self.lib.sb_load_table(state, sbb_buf2.raw[:n2], n2), 2)

        # Multi-slot save & reload
        slot_dir = os.path.join(self.tmp, "slots")
        os.makedirs(slot_dir, exist_ok=True)
        self.assertEqual(self.lib.sb_editor_save_slot(ed, slot_dir.encode("utf-8"), 3), 0)
        ed3 = ctypes.create_string_buffer(65536)
        self.assertEqual(self.lib.sb_editor_load_slot(ed3, slot_dir.encode("utf-8"), 3), 2)

    def test_title_alpha_curve(self):
        self.assertEqual(self.lib.sb_title_alpha(0), 0)
        self.assertEqual(self.lib.sb_title_alpha(15), 255)
        self.assertEqual(self.lib.sb_title_alpha(150), 255)
        self.assertLess(self.lib.sb_title_alpha(170), 255)
        self.assertEqual(self.lib.sb_title_alpha(180), 0)

    def test_bad_table_rejected(self):
        state = ctypes.create_string_buffer(8192)
        self.assertEqual(self.lib.sb_load_table(state, b"BAD!", 4), -1)


if __name__ == "__main__":
    unittest.main()
