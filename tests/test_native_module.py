#!/usr/bin/env python3
"""Cross-platform (Linux & Windows) tests for native/stagebuilder/ (gr_stagebuilder.c + sb_editor.c)
including true C# (Bake.cs) -> C (sb_load_table) SBB2 binary interop and in-game editor -> bake.py JSON round-trip."""
import ctypes
import random
import math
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
import stagedoc  # noqa: E402

SB_BH_CRUMBLE = 3
SB_BH_BOUNCE = 4
SB_BH_CONVEYOR = 5
SB_BH_BREAKABLE = 6
SB_BH_SWING = 7
SB_BH_PENDULUM = 8
SB_BH_SEESAW = 9
SB_BH_BRIDGE = 10
SB_BH_CANNON = 11
SB_BH_TOPPLE = 13
SB_BH_PORTAL = 14
SB_BH_VINE = 15
SB_BH_LOG = 16
SB_BH_SAND = 17
SB_BH_CRATER = 18
SB_BH_BUMPER = 19
SB_BH_ORB = 20
SB_BH_LAVA = 21
SB_BH_WATER = 22
SB_BH_RAM = 23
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
        os.path.join(NATIVE_DIR, "sb_live_pool.c"),
    ]
    # what the tests read out of SbStageState: the crater field and the quicksand pits (nodes x, height, depth)
    peek = os.path.join(tmp_dir, "peek.c")
    with open(peek, "w", encoding="utf-8") as f:
        f.write("""#include "%s/gr_stagebuilder.h"
#ifdef _WIN32
__declspec(dllexport)
#endif
void* sb_test_ground(SbStageState* s, int sand) { return sand == 2 ? (void*)s->splash : sand ? (void*)s->sands : (void*)&s->crater; }
#ifdef _WIN32
__declspec(dllexport)
#endif
int sb_test_node(SbStageState* s, int sand, int i, float* o) {
    if (sand) { o[0] = s->sands[0].rx[i]; o[1] = s->sands[0].ry[i]; o[2] = s->sands[0].d[i]; return s->sands[0].n; }
    o[0] = s->crater.rx[i]; o[1] = s->crater.ry[i]; o[2] = s->crater.d[i]; return s->crater.n;
}
""" % NATIVE_DIR.replace("\\", "/"))
    srcs.append(peek)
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
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float), ("radius", ctypes.c_float),
                ("prev_x", ctypes.c_float), ("prev_y", ctypes.c_float), ("damage", ctypes.c_float),
                ("angle", ctypes.c_int32), ("kbg", ctypes.c_int32), ("bkb", ctypes.c_int32), ("index", ctypes.c_uint8)]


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
        ("slot", ctypes.c_uint8),
        ("port", ctypes.c_uint8),
        ("shield", ctypes.c_bool),
        ("shield_x", ctypes.c_float),
        ("shield_y", ctypes.c_float),
        ("shield_r", ctypes.c_float),
        ("on_ledge", ctypes.c_bool),
        ("facing", ctypes.c_float),
        ("weight", ctypes.c_float),
        ("vel_y", ctypes.c_float),
        ("idle", ctypes.c_bool),
        ("vel_x", ctypes.c_float),
        ("mid_y", ctypes.c_float),
        ("damaged", ctypes.c_bool),
        ("busy", ctypes.c_bool),
        ("jumps_used", ctypes.c_uint8),
        ("jumps_max", ctypes.c_uint8),
        ("pressed", ctypes.c_uint32),
        ("stick_x", ctypes.c_float),
        ("stick_y", ctypes.c_float),
        ("percent", ctypes.c_float),
        ("motion", ctypes.c_uint16),
        ("held", ctypes.c_uint32),
        ("kb_vel_y", ctypes.c_float),
    ]


class SbFighterCommand(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_uint32), ("dx", ctypes.c_float), ("dy", ctypes.c_float), ("vx", ctypes.c_float),
                ("vy", ctypes.c_float), ("facing", ctypes.c_float), ("scale", ctypes.c_float), ("jumps", ctypes.c_uint8),
                ("pad", ctypes.c_uint8 * 3), ("turn", ctypes.c_float * 4)]


class SbHurtCapsule(ctypes.Structure):
    _fields_ = [("ax", ctypes.c_float), ("ay", ctypes.c_float), ("bx", ctypes.c_float), ("by", ctypes.c_float),
                ("radius", ctypes.c_float)]


class SbStageHit(ctypes.Structure):
    _fields_ = [("damage", ctypes.c_int32), ("angle", ctypes.c_int32), ("kbg", ctypes.c_int32), ("wdsk", ctypes.c_int32),
                ("sfx", ctypes.c_int32), ("bkb", ctypes.c_int32), ("element", ctypes.c_int32),
                ("snd_severity", ctypes.c_int32), ("snd_kind", ctypes.c_int32)]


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
        ("set_joint_rotation", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_float, ctypes.c_float,
                                                ctypes.c_float)),
        ("attacker_hit", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint8, ctypes.c_int32)),
        ("shield_hit", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32, ctypes.c_float,
                                        ctypes.c_float, ctypes.c_float)),
        ("set_owner", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_void_p, ctypes.c_uint8)),
        ("set_tint", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint32)),
        ("set_solid", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool)),
        ("play_sound", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int32)),
        ("set_joint_scale", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_float)),
        ("set_counter", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16)),
        ("set_camera", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint8, ctypes.c_bool, ctypes.c_float, ctypes.c_float,
                                        ctypes.c_float)),
        ("command_fighter", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(SbFighterCommand))),
        ("spawn_drop", ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint8, ctypes.c_float, ctypes.c_float,
                                        ctypes.c_float)),
        ("set_view_flip", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_float, ctypes.c_uint8)),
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


class SbHudEntry(ctypes.Structure):
    _fields_ = [("glyphs", ctypes.c_uint8 * 3), ("combo", ctypes.c_uint8), ("label", ctypes.c_char * 24)]


class SbHudKey(ctypes.Structure):
    _fields_ = [("label", ctypes.c_char * 6), ("row", ctypes.c_uint8), ("col", ctypes.c_uint8),
                ("width", ctypes.c_uint8), ("pad", ctypes.c_uint8)]


class SbHud(ctypes.Structure):
    _fields_ = [("title", ctypes.c_char * 56), ("entries", (SbHudEntry * 2) * 5), ("kb_count", ctypes.c_uint8),
                ("kb_sel", ctypes.c_uint8), ("kb_pad", ctypes.c_uint8 * 2), ("kb", SbHudKey * 48)]


class SbPoolSkin(ctypes.Structure):
    _fields_ = [("scale_u", ctypes.c_float), ("scale_v", ctypes.c_float), ("move_u", ctypes.c_float),
                ("move_v", ctypes.c_float), ("alpha", ctypes.c_float)]


class SbLivePoolOps(ctypes.Structure):
    _fields_ = [
        ("set_slot_transform", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_bool)),
        ("set_slot_coll_enabled", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool)),
        ("set_cursor_pos", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint8, ctypes.c_float, ctypes.c_float, ctypes.c_bool)),
        ("set_tri_transform", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_bool)),
        ("set_slot_texture", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_uint16, ctypes.c_uint8)),
        ("set_slot_owner", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16)),
        ("set_slot_depth", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_uint16, ctypes.c_float, ctypes.c_float)),
        ("set_outline", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(ctypes.c_float), ctypes.c_uint8,
                                         ctypes.c_uint16, ctypes.c_bool)),
        ("set_ledges", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_uint16, ctypes.c_bool)),
        ("set_one_way", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_uint16, ctypes.c_uint8)),
        ("set_slot_tint", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_uint16, ctypes.c_uint32)),
        ("set_slot_skin", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint16, ctypes.POINTER(SbPoolSkin))),
        ("set_outline_edges", ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint32, ctypes.c_uint32)),
    ]


class SbPoolLive(ctypes.Structure):
    _fields_ = [("frame", ctypes.c_uint32), ("hidden", ctypes.c_uint64), ("offset", (ctypes.c_float * 2) * 64),
                ("outlines", ctypes.c_uint8), ("outline_verts", ctypes.c_uint8), ("angle", ctypes.c_float * 64),
                ("tint", ctypes.c_uint32 * 64), ("ghost", ctypes.c_uint64), ("scale_x", ctypes.c_float * 64),
                ("counter", ctypes.c_uint16 * 64), ("ground", ctypes.c_void_p), ("sands", ctypes.c_void_p), ("splash", ctypes.c_void_p)]


SHIPPED = ("barrel_roll", "castle_gate", "clockwork_tower", "crater_field", "crumble_tiles", "foundry_line", "gravity_flip",
           "log_roll", "moonlit_pier", "mushroom_hollow", "night_express", "pendulum_pit", "portal_gap", "quicksand_pit",
           "rope_bridge", "seesaw", "topple_towers", "twin_pendulum", "vine_swing")  # Melee Unlocked's stages/
ED_BUF_SIZE = 1024 * 1024  # generously sized for SbEditor (includes 16-deep undo/redo stacks)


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
        cls.lib.sb_pendulum_contact.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_bool, ctypes.c_float,
                                                ctypes.POINTER(SbHurtCapsule), ctypes.c_uint32, ctypes.POINTER(SbStageHit)]
        cls.lib.sb_pendulum_contact.restype = ctypes.c_bool
        cls.lib.sb_seesaw_launch.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(SbStageHit)]
        cls.lib.sb_seesaw_launch.restype = ctypes.c_bool
        cls.lib.sb_title_alpha.argtypes = [ctypes.c_uint32]
        cls.lib.sb_title_alpha.restype = ctypes.c_uint8

        cls.lib.sb_editor_init.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        cls.lib.sb_editor_load_preset.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
        cls.lib.sb_editor_step.argtypes = [ctypes.c_void_p, ctypes.POINTER(SbEditorInput)]
        cls.lib.sb_editor_step_multi.argtypes = [ctypes.c_void_p, ctypes.POINTER(SbEditorInput), ctypes.c_uint32]
        cls.lib.sb_editor_undo.argtypes = [ctypes.c_void_p]
        cls.lib.sb_editor_undo.restype = ctypes.c_bool
        cls.lib.sb_editor_redo.argtypes = [ctypes.c_void_p]
        cls.lib.sb_editor_redo.restype = ctypes.c_bool
        cls.lib.sb_editor_mirror_selected.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
        cls.lib.sb_editor_mirror_selected.restype = ctypes.c_bool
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
        cls.lib.sb_editor_hud_text_for_player.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_editor_hud_text_for_player.restype = ctypes.c_int
        cls.lib.sb_editor_hud_layout.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.POINTER(SbHud)]
        cls.lib.sb_editor_hud_layout.restype = ctypes.c_bool
        cls.lib.sb_sis_text.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p]
        cls.lib.sb_sis_text.restype = ctypes.c_uint32
        cls.lib.sb_glyph_name.argtypes = [ctypes.c_uint8]
        cls.lib.sb_glyph_name.restype = ctypes.c_char_p
        cls.lib.sb_editor_load_baked.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        cls.lib.sb_editor_load_baked.restype = ctypes.c_int
        cls.lib.sb_editor_adopt_baked.argtypes = [ctypes.c_void_p]
        cls.lib.sb_editor_adopt_baked.restype = ctypes.c_bool
        cls.lib.sb_editor_shape_pristine.argtypes = [ctypes.c_void_p, ctypes.c_uint16]
        cls.lib.sb_editor_shape_pristine.restype = ctypes.c_bool
        cls.lib.sb_editor_baked_shown.argtypes = [ctypes.c_void_p, ctypes.c_uint16]
        cls.lib.sb_editor_baked_shown.restype = ctypes.c_bool
        cls.lib.sb_editor_build_sbb2.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cls.lib.sb_editor_build_sbb2.restype = ctypes.c_int
        cls.lib.sb_live_pool_sync.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p]
        cls.lib.sb_live_pool_sync.restype = ctypes.c_uint16
        cls.lib.sb_live_pool_sync2.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.POINTER(SbLivePoolOps),
                                               ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint16)]
        cls.lib.sb_live_pool_sync2.restype = ctypes.c_uint16
        cls.lib.sb_live_pool_sync_frame.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.POINTER(SbLivePoolOps),
                                                    ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint16), ctypes.c_uint32]
        cls.lib.sb_live_pool_sync_frame.restype = ctypes.c_uint16

    def test_all_iso_features(self):
        state = ctypes.create_string_buffer(16384)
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
        if not mu_export.prereqs.find_dotnet():
            self.skipTest("needs the .NET 10 SDK (python3 stagebuilder/prereqs.py installs it)")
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
        state = ctypes.create_string_buffer(16384)
        loaded = self.lib.sb_load_table(state, raw, len(raw))
        self.assertEqual(loaded, 5)  # 3 behaviours + 2 objects

    def test_ingame_editor_and_json_bake(self):
        """Drive the C in-game editor with controller inputs, build live SBB2, save JSON, and bake it."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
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
        # Cycle tool to Flipper (box=0 -> wedge=1 -> circle=2 -> slab=3 -> polygon=4 -> prop=5 -> flipper=6)
        for _ in range(6):
            step(pressed=SB_BTN_DRIGHT)
        for _ in range(15):
            step(sx=1.0)
        step(pressed=SB_BTN_A)

        # Build live SBB2 and verify C runtime loads it (1 bounce + 1 flipper = 2 entries)
        sbb_buf = ctypes.create_string_buffer(4096)
        nbytes = self.lib.sb_editor_build_sbb2(ed, sbb_buf, 4096)
        self.assertGreater(nbytes, 36)
        state = ctypes.create_string_buffer(16384)
        self.assertEqual(self.lib.sb_load_table(state, sbb_buf.raw[:nbytes], nbytes), 2)

        # Verify HUD text renders active tool & counts while editing
        hud_buf = ctypes.create_string_buffer(512)
        self.assertGreater(self.lib.sb_editor_hud_text(ed, hud_buf, 512), 0)
        self.assertIn(b"P1  Flipper 1", hud_buf.value)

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
        ed2 = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertEqual(self.lib.sb_editor_load_json(ed2, out_json.encode("utf-8")), 2)
        sbb_buf2 = ctypes.create_string_buffer(4096)
        n2 = self.lib.sb_editor_build_sbb2(ed2, sbb_buf2, 4096)
        self.assertEqual(self.lib.sb_load_table(state, sbb_buf2.raw[:n2], n2), 2)

        # Multi-slot save & reload
        slot_dir = os.path.join(self.tmp, "slots")
        os.makedirs(slot_dir, exist_ok=True)
        self.assertEqual(self.lib.sb_editor_save_slot(ed, slot_dir.encode("utf-8"), 3), 0)
        ed3 = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertEqual(self.lib.sb_editor_load_slot(ed3, slot_dir.encode("utf-8"), 3), 2)

    def test_multiplayer_online_cursors_and_private_menus(self):
        """Verify 2 online players have independent cursors, private text menus, and grab conflict locks."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Co-op Arena")

        def step2(p1=None, p2=None):
            arr = (SbEditorInput * 2)(p1 or SbEditorInput(), p2 or SbEditorInput())
            self.lib.sb_editor_step_multi(ed, arr, 2)

        # P1 toggles edit mode on
        step2(p1=SbEditorInput(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP))

        # Both players move their own cursors independently: P1 right/up, P2 left/up
        for _ in range(15):
            step2(p1=SbEditorInput(stick_x=1.0, stick_y=1.0), p2=SbEditorInput(stick_x=-1.0, stick_y=1.0))

        # P1 opens its private Stage menu (Y) while P2 places a box at P2's cursor
        step2(p1=SbEditorInput(pressed=SB_BTN_Y), p2=SbEditorInput(pressed=SB_BTN_A))

        hud1 = ctypes.create_string_buffer(512)
        hud2 = ctypes.create_string_buffer(512)
        self.lib.sb_editor_hud_text_for_player(ed, 0, hud1, 512)
        self.lib.sb_editor_hud_text_for_player(ed, 1, hud2, 512)

        # P1 sees ONLY P1's private menu; P2 sees ONLY P2's edit HUD (never P1's menu!)
        self.assertIn(b"P1  Stage Settings", hud1.value)
        self.assertNotIn(b"P2 ", hud1.value)
        self.assertIn(b"P2  Box", hud2.value)
        self.assertNotIn(b"Stage Settings", hud2.value)

        # Verify P2's placed shape is in the shared document (starter floor + P2's box = 2 shapes)
        out_json = os.path.join(self.tmp, "coop_stage.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out_json.encode("utf-8")), 0)
        with open(out_json, encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(len(doc["shapes"]), 2)
        self.assertLess(doc["shapes"][1]["x"], 0)  # P2 moved left

        # Live pool sync reports both P1 and P2 cursors at distinct positions
        cursors = {}
        ops = SbLivePoolOps(
            set_slot_transform=SbLivePoolOps._fields_[0][1](lambda *args: None),
            set_slot_coll_enabled=SbLivePoolOps._fields_[1][1](lambda *args: None),
            set_cursor_pos=SbLivePoolOps._fields_[2][1](lambda _c, port, x, y, vis: cursors.__setitem__(port, (round(x, 1), round(y, 1), vis))),
        )
        synced = self.lib.sb_live_pool_sync(ed, 16, ctypes.byref(ops), None)
        self.assertEqual(synced, 2)
        self.assertTrue(cursors[0][2] and cursors[1][2])
        self.assertGreater(cursors[0][0], cursors[1][0])

    def test_ingame_polygon_tool_and_roundtrip(self):
        """Draw a 4-vertex polygon in the in-game C editor, commit it, save JSON, bake, and reload."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Poly Arena")

        def step(sx=0.0, sy=0.0, held=0, pressed=0):
            inp = SbEditorInput(sx, sy, 0.0, 0.0, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        # Switch tool to Polygon (4 DRIGHT presses: box->wedge->circle->slab->polygon)
        for _ in range(4):
            step(pressed=SB_BTN_DRIGHT)

        # Place 4 vertices forming a non-self-intersecting square above the floor
        for _ in range(10):
            step(sy=1.0)
        step(pressed=SB_BTN_A)  # v0
        for _ in range(10):
            step(sx=1.0)
        step(pressed=SB_BTN_A)  # v1
        for _ in range(10):
            step(sy=1.0)
        step(pressed=SB_BTN_A)  # v2
        for _ in range(10):
            step(sx=-1.0)
        step(pressed=SB_BTN_A)  # v3
        # Commit polygon with Start
        step(pressed=SB_BTN_START)

        poly_json = os.path.join(self.tmp, "poly_stage.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, poly_json.encode("utf-8")), 0)
        with open(poly_json, encoding="utf-8") as f:
            doc = json.load(f)
        polys = [s for s in doc["shapes"] if s.get("kind") == "polygon"]
        self.assertEqual(len(polys), 1)
        self.assertEqual(len(polys[0]["points"]), 4)

        plan, warn = bake.plan(doc, native=True)
        self.assertEqual(warn, [])
        self.assertGreater(plan["stats"]["lines"], 4)

        # Reload and re-save to verify polygon JSON parser round-trip
        ed2 = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertEqual(self.lib.sb_editor_load_json(ed2, poly_json.encode("utf-8")), 2)
        poly_json2 = os.path.join(self.tmp, "poly_stage2.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed2, poly_json2.encode("utf-8")), 0)
        with open(poly_json2, encoding="utf-8") as f:
            doc2 = json.load(f)
        polys2 = [s for s in doc2["shapes"] if s.get("kind") == "polygon"]
        self.assertEqual(len(polys2), 1)
        self.assertEqual(len(polys2[0]["points"]), 4)

    def test_live_pool_draws_polygon_corners_and_edges(self):
        """The live pool shows each placed corner while drawing and the polygon's edges once committed."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Pool")

        def step(sx=0.0, sy=0.0, held=0, pressed=0):
            inp = SbEditorInput(sx, sy, 0.0, 0.0, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        slots = {}

        def on_transform(ctx, slot, x, y, w, h, rot, visible):
            slots[slot] = (round(x, 2), round(y, 2), round(w, 2), round(h, 2), round(rot, 3), visible)

        ops = SbLivePoolOps(SbLivePoolOps._fields_[0][1](on_transform), SbLivePoolOps._fields_[1][1](lambda *a: None),
                            SbLivePoolOps._fields_[2][1](lambda *a: None), SbLivePoolOps._fields_[3][1](0))

        def sync(cap=48):
            slots.clear()
            used = self.lib.sb_live_pool_sync(ed, cap, ctypes.byref(ops), None)
            return used, [slots[i] for i in range(used)]

        used0, _ = sync()  # the starter stage's own shapes
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        for _ in range(4):
            step(pressed=SB_BTN_DRIGHT)
        for _ in range(10):
            step(sy=1.0)
        step(pressed=SB_BTN_A)
        for _ in range(10):
            step(sx=1.0)
        step(pressed=SB_BTN_A)
        for _ in range(5):
            step(sy=1.0)
        used, got = sync()
        # 2 corner markers, 1 edge between them, 1 edge from the last corner to the cursor
        self.assertEqual(used, used0 + 4)
        x0, y0 = got[0][:2]
        self.assertEqual(got[0][2:4], (4.0, 4.0))
        self.assertEqual(got[1][:2], (x0 + 30.0, y0))
        self.assertEqual(got[2][:3], (x0 + 15.0, y0, 31.5))
        self.assertEqual(got[3][:3], (x0 + 30.0, y0 + 7.5, 16.5))
        for _ in range(5):
            step(sy=1.0)
        step(pressed=SB_BTN_A)
        # a self-crossing 4th corner keeps the draft instead of dropping it
        for _ in range(10):
            step(sx=1.0)
        for _ in range(5):
            step(sy=-1.0)
        step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_X)
        used, _ = sync()
        self.assertEqual(used, used0 + 4 + 3)  # still a draft: 4 corners, 3 edges (cursor on the last corner)
        step(pressed=SB_BTN_B)  # take the crossing corner back
        step(pressed=SB_BTN_X)  # X commits the triangle (Start pauses the match in-game)
        used, got = sync()
        self.assertEqual(used, used0 + 3)  # three edge bars, no draft
        edges = got[used0:]
        # each bar is exactly as long as its edge and set inside the triangle, so neighbouring bars' outer faces
        # meet at the corners with no lip to walk into
        self.assertEqual(sorted(round(e[2], 1) for e in edges), [30.0, 30.0, round(30 * 2 ** 0.5, 1)])
        self.assertTrue(all(e[3] == 4.0 for e in edges))
        cx = sum(c[0] for c in [(x0, y0), (x0 + 30.0, y0), (x0 + 30.0, y0 + 30.0)]) / 3
        cy = sum(c[1] for c in [(x0, y0), (x0 + 30.0, y0), (x0 + 30.0, y0 + 30.0)]) / 3
        for e in edges:  # the outer face's midpoint is 2 units out from the bar's centre, on the triangle's edge
            nx, ny = -math.sin(e[4]), math.cos(e[4])
            if (cx - e[0]) * nx + (cy - e[1]) * ny > 0:
                nx, ny = -nx, -ny
            fx, fy = e[0] + 2.0 * nx, e[1] + 2.0 * ny
            on_edge = (abs(fy - y0) < 0.05 or abs(fx - (x0 + 30.0)) < 0.05 or abs((fx - x0) - (fy - y0)) < 0.05)
            self.assertTrue(on_edge, (e, fx, fy))
        self.assertFalse(slots[used][5])  # leftover slots are hidden

    def test_live_pool_layout_comes_from_the_baked_file(self):
        """The native module reads the pool's slot counts from the info joint hsdtool writes, so nothing is hardcoded."""
        import re
        with open(os.path.join(NATIVE_DIR, "mu_gr_stagebuilder.c"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("SB_LIVE_POOL_SLOTS", src)
        self.assertIn("info->translate", src)
        self.assertNotIn('"X"', src)  # the yellow cursor joint is the only crosshair
        plan, _ = bake.plan({"name": "P", "shapes": [{"kind": "box", "x": 0, "y": -10, "w": 100, "h": 20}]})
        lp = plan["live_pool"]
        self.assertEqual((lp["box_slots"], lp["tri_slots"]), (bake.LIVE_POOL_BOX_SLOTS, bake.LIVE_POOL_TRI_SLOTS))
        self.assertEqual(len(lp["groups"]), lp["box_slots"])
        dyn = plan["collision"]["groups"][lp["groups"][0]]["dynamic"]
        self.assertEqual(dyn[1], 4)  # a dynamic unit square per box slot

    def test_live_pool_fills_polygons_and_decoration(self):
        """With triangle slots, polygons, wedges and decoration boxes are filled; only solid shapes get box slots."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Fill")
        self.lib.sb_editor_load_preset(ed, 0)
        boxes, tris = {}, {}

        def on_box(ctx, slot, x, y, w, h, rot, visible):
            boxes[slot] = (x, y, w, h, rot, visible)

        def on_tri(ctx, slot, x, y, sx, sy, rot, visible):
            tris[slot] = (x, y, sx, sy, rot, visible)

        ops = SbLivePoolOps(SbLivePoolOps._fields_[0][1](on_box), SbLivePoolOps._fields_[1][1](lambda *a: None),
                            SbLivePoolOps._fields_[2][1](lambda *a: None), SbLivePoolOps._fields_[3][1](on_tri))
        keep = [ops]

        def sync():
            boxes.clear()
            tris.clear()
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync2(ed, 48, 48, ctypes.byref(ops), None, ctypes.byref(nt))
            return nb, nt.value

        def step(sx=0.0, sy=0.0, held=0, pressed=0):
            inp = SbEditorInput(sx, sy, 0.0, 0.0, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        nb0, nt0 = sync()
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        for _ in range(4):
            step(pressed=SB_BTN_DRIGHT)
        moves = [(0, 10), (10, 0), (0, 10)]  # a right triangle, legs 30 and 30
        for i, (mx, my) in enumerate(moves):
            for _ in range(mx):
                step(sx=1.0)
            for _ in range(my):
                step(sy=1.0)
            if i < 2:
                step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_X)
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)  # playtest
        nb, nt = sync()
        self.assertEqual(nb - nb0, 3)  # solid polygon: one collision bar per edge
        new_tris = [tris[i] for i in range(nt0, nt)]
        self.assertEqual(len(new_tris), 2)  # a triangle splits into two right triangles
        area = sum(0.5 * t[2] * t[3] for t in new_tris)
        self.assertAlmostEqual(area, 0.5 * 30 * 30, places=2)
        for i in range(nt, 48):
            self.assertFalse(tris[i][5])  # unused triangle slots hidden
        _ = keep

    def _pool_recorder(self):
        boxes, tris, tex = {}, {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda c, i, x, y, sx, sy, r, v: tris.__setitem__(i, (x, y, sx, sy, r, v))),
            SbLivePoolOps._fields_[4][1](lambda c, tri, i, t: tex.__setitem__((bool(tri), i), t)),
        )

        def sync(ed, frame=0):
            boxes.clear(); tris.clear(); tex.clear()
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync_frame(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), frame)
            return nb, nt.value
        return ops, sync, boxes, tris, tex

    def test_live_pool_circles_effects_textures_and_objects(self):
        """Circles draw as the baker's 16-gon, move and spin effects play in playtest, every slot gets its shape's
        texture, and flippers show a marker while editing."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Fx")
        ops, sync, boxes, tris, tex = self._pool_recorder()

        def step(sx=0.0, sy=0.0, cy=0.0, held=0, pressed=0):
            inp = SbEditorInput(sx, sy, 0.0, cy, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        def playtest():
            step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)

        playtest()  # open the editor
        nb0, nt0 = sync(ed)
        # a solid circle (tool 2), 40 x 20: a filled 16-gon (14 triangles, two slots each) and 16 edge bars
        step(pressed=SB_BTN_DRIGHT)
        step(pressed=SB_BTN_DRIGHT)
        step(pressed=SB_BTN_A)
        nb, nt = sync(ed)
        self.assertEqual(nt - nt0, 28)
        self.assertEqual(nb - nb0, 16)
        area = sum(0.5 * tris[i][2] * tris[i][3] for i in range(nt0, nt))
        self.assertAlmostEqual(area, 0.5 * 16 * math.sin(2 * math.pi / 16) * 20 * 10, places=1)
        self.assertEqual({tex[(True, i)] for i in range(nt0, nt)}, {2})  # stone, the default
        step(pressed=SB_BTN_DDOWN)  # next texture: brick
        sync(ed)
        self.assertEqual({tex[(True, i)] for i in range(nt0, nt)}, {3})
        step(pressed=SB_BTN_B)  # delete it

        # a box with Spin (Y twice) turns a quarter at frame 90 of 360 in playtest, and not while editing
        for _ in range(7):
            step(pressed=SB_BTN_DRIGHT)
        step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_Y)
        step(pressed=SB_BTN_Y)
        playtest()
        nb, _ = sync(ed, frame=90)
        spun = [boxes[i] for i in range(nb) if abs(boxes[i][2] - 40.0) < 0.01]
        self.assertEqual(len(spun), 1)
        self.assertAlmostEqual(abs(spun[0][4]), math.pi / 2, places=3)
        playtest()  # back to editing: at rest
        nb, _ = sync(ed, frame=90)
        self.assertEqual([round(boxes[i][4], 3) for i in range(nb) if abs(boxes[i][2] - 40.0) < 0.01], [0.0])
        # Move (Y cycles on to Crumble..., so delete and place a new box with one Y): +30 at half the period
        step(pressed=SB_BTN_B)
        step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_Y)
        nb, _ = sync(ed)
        x_rest = [boxes[i][0] for i in range(nb) if abs(boxes[i][2] - 40.0) < 0.01][0]
        playtest()
        nb, _ = sync(ed, frame=120)
        x_half = [boxes[i][0] for i in range(nb) if abs(boxes[i][2] - 40.0) < 0.01][0]
        self.assertAlmostEqual(x_half - x_rest, 30.0, places=3)
        playtest()

        # a flipper (tool 6) shows a metal diamond while editing, and nothing in playtest
        step(pressed=SB_BTN_B)
        for _ in range(6):
            step(pressed=SB_BTN_DRIGHT)
        _, nt_before = sync(ed)
        step(pressed=SB_BTN_A)
        _, nt_after = sync(ed)
        self.assertEqual(nt_after - nt_before, 4)
        self.assertEqual({tex[(True, i)] for i in range(nt_before, nt_after)}, {5})
        playtest()
        _, nt_play = sync(ed)
        self.assertEqual(nt_play, nt_before)
        _ = ops

    def test_effects_and_depth_on_shapes_placed_in_game(self):
        """Effects on shapes placed in a match reach them through the live pool: the editor's SBB2 table keys each
        behaviour to its shape, every box slot reports the shape it belongs to, crumbled or broken shapes take no
        slots, crumble offsets move them, and holding D-Pad Up makes the C-Stick set a shape's depth."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Live")
        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, owners, depths = {}, {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda *a: None),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
            SbLivePoolOps._fields_[6][1](lambda c, tri, i, z, d: depths.__setitem__((bool(tri), i), round(d, 2))),
        )

        def sync(live=None):
            boxes.clear(); owners.clear(); depths.clear()
            nt = ctypes.c_uint16(0)
            return self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt),
                                                   ctypes.byref(live) if live is not None else None)

        def step(sx=0.0, sy=0.0, cy=0.0, held=0, pressed=0):
            inp = SbEditorInput(sx, sy, 0.0, cy, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        nb = sync()
        k = max(owners[i] for i in range(nb)) + 1  # the starter stage's shapes are 0 .. k-1
        for _ in range(20):
            step(sy=1.0)
        step(pressed=SB_BTN_A)  # a solid box: shape k
        for _ in range(4):
            step(pressed=SB_BTN_Y)  # none -> move -> spin -> crumble -> bounce
        nb = sync()
        mine = [i for i in range(nb) if owners[i] == k]
        self.assertEqual(len(mine), 1)
        self.assertTrue(all(owners[i] == 0xFFFF for i in range(nb, 64)))
        self.assertEqual(depths[(False, mine[0])], 20.0)  # the default depth

        sbb = ctypes.create_string_buffer(4096)
        n = self.lib.sb_editor_build_sbb2(ed, sbb, 4096)
        entry = sbb.raw[36:36 + 36]
        self.assertEqual(entry[0], SB_BH_BOUNCE)
        self.assertEqual(struct.unpack(">HH", entry[2:6]), (0x8000 | k, 0x8000 | k))  # group and joint: shape k's key
        self.assertGreater(n, 36)

        # hold D-Pad Up: the C-Stick sets depth, not height
        h_before = boxes[mine[0]][3]
        for _ in range(10):
            step(cy=1.0, held=SB_BTN_DUP)
        sync()
        mine = [i for i in owners if owners[i] == k]
        self.assertEqual(depths[(False, mine[0])], 40.0)
        self.assertEqual(boxes[mine[0]][3], h_before)
        out_json = os.path.join(self.tmp, "depth_stage.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out_json.encode("utf-8")), 0)
        with open(out_json, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["shapes"][k]["depth"], 40)
        ed2 = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed2, out_json.encode("utf-8")), 0)

        # in playtest, a gone shape takes no slots and an offset moves it; while editing both are ignored
        live = SbPoolLive()
        live.hidden = 1 << k
        nb_edit = sync(live)
        self.assertIn(k, owners.values())
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)  # playtest
        sync(live)
        self.assertNotIn(k, owners.values())
        live.hidden = 0
        live.offset[k][0], live.offset[k][1] = 3.0, -7.0
        sync()
        x0 = [boxes[i] for i in owners if owners[i] == k][0]
        sync(live)
        x1 = [boxes[i] for i in owners if owners[i] == k][0]
        self.assertAlmostEqual(x1[0] - x0[0], 3.0, places=4)
        self.assertAlmostEqual(x1[1] - x0[1], -7.0, places=4)
        self.assertGreater(nb_edit, 0)
        _ = ops

    def test_solid_outlines_use_linked_collision_loops(self):
        """With outline loops from the baked file, a solid wedge's collision is one clockwise loop of the loop's
        corner count (edges split to fit, none zero length) owned by the shape, instead of separate edge bars."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Loops")
        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        loops, owners = {}, {}

        def on_outline(c, idx, xy, m, shape, visible):
            loops[idx] = ([(xy[2 * i], xy[2 * i + 1]) for i in range(m)] if visible else None, shape)

        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda *a: None), SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None), SbLivePoolOps._fields_[3][1](lambda *a: None),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
            SbLivePoolOps._fields_[6][1](lambda *a: None),
            SbLivePoolOps._fields_[7][1](on_outline),
        )
        live = SbPoolLive()
        live.outlines, live.outline_verts = 6, 16

        def sync():
            loops.clear(); owners.clear()
            nt = ctypes.c_uint16(0)
            return self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))

        step = lambda **k: self.lib.sb_editor_step(ed, ctypes.byref(SbEditorInput(0.0, k.get("sy", 0.0), 0.0, 0.0, k.get("held", 0), k.get("pressed", 0))))
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        nb0 = sync()
        k = max(owners[i] for i in range(nb0)) + 1
        for _ in range(20):
            step(sy=1.0)
        step(pressed=SB_BTN_DRIGHT)  # wedge
        step(pressed=SB_BTN_A)
        nb = sync()
        self.assertEqual(nb, nb0)  # no edge bars for the wedge
        pts, shape = loops[0]
        self.assertEqual(shape, k)
        self.assertEqual(len(pts), 16)
        area = sum(pts[i][0] * pts[(i + 1) % 16][1] - pts[(i + 1) % 16][0] * pts[i][1] for i in range(16)) / 2
        self.assertAlmostEqual(area, -0.5 * 40 * 20, places=2)  # clockwise, the wedge's area
        for i in range(16):
            j = (i + 1) % 16
            self.assertGreater(math.hypot(pts[j][0] - pts[i][0], pts[j][1] - pts[i][1]), 0.1)
        self.assertTrue(all(loops[i][0] is None for i in range(1, 6)))  # the rest parked
        _ = ops

    def test_ledges_and_export_from_the_in_game_editor(self):
        """Hold D-Pad Up and press X: a shape's ledges go on (saved as "ledges", shown on the HUD), and in playtest its
        box slot and outline loop are marked as ledges, floors keeping their own corners. The stage menu's Export
        row asks the host to export."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Ledges")
        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        owners, ledges, loops = {}, {}, {}

        def on_outline(c, idx, xy, m, shape, visible):
            loops[idx] = [(xy[2 * i], xy[2 * i + 1]) for i in range(m)] if visible else None

        F = SbLivePoolOps._fields_
        ops = SbLivePoolOps(F[0][1](lambda *a: None), F[1][1](lambda *a: None), F[2][1](lambda *a: None),
                            F[3][1](lambda *a: None), F[4][1](lambda *a: None),
                            F[5][1](lambda c, i, shape: owners.__setitem__(i, shape)), F[6][1](lambda *a: None),
                            F[7][1](on_outline),
                            F[8][1](lambda c, outline, i, on: ledges.__setitem__((bool(outline), i), bool(on))))
        live = SbPoolLive()
        live.outlines, live.outline_verts = 6, 16

        def sync():
            owners.clear(); ledges.clear(); loops.clear()
            nt = ctypes.c_uint16(0)
            return self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))

        def step(sx=0.0, sy=0.0, held=0, pressed=0):
            self.lib.sb_editor_step(ed, ctypes.byref(SbEditorInput(sx, sy, 0.0, 0.0, held, pressed)))

        def hud_labels():
            hud = SbHud()
            self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
            return [hud.entries[r][c].label.decode() for r in range(5) for c in range(2)]

        def saved():
            path = os.path.join(self.tmp, "ledges.json")
            self.assertEqual(self.lib.sb_editor_save_json(ed, path.encode("utf-8")), 0)
            with open(path, encoding="utf-8") as f:
                return json.load(f)

        toggle = lambda: step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        toggle()
        for _ in range(20):
            step(sy=1.0)
        step(pressed=SB_BTN_A)  # a box, selected
        self.assertNotIn("ledges", saved()["shapes"][1])
        for _ in range(6):
            step(pressed=SB_BTN_X)  # X alone cycles the type: platform, from above, from below, top and bottom,
            # decoration, solid
        self.assertNotIn("ledges", saved()["shapes"][1])
        self.assertIn("Depth, Ledges: Off", hud_labels())
        step(held=SB_BTN_DUP, pressed=SB_BTN_X)
        box = saved()["shapes"][1]
        self.assertEqual((box["solidity"], box.get("ledges")), ("solid", True))
        self.assertIn("Ledges: On", hud_labels())  # the D-Pad Up layer while it is held
        step()
        self.assertIn("Depth, Ledges: On", hud_labels())
        sync()
        slot = next(i for i, o in owners.items() if o == 1)
        self.assertFalse(ledges[(False, slot)])  # no collision while editing
        # a wedge with ledges: one outline loop
        for _ in range(20):
            step(sx=1.0)
        step(pressed=SB_BTN_DRIGHT)
        step(pressed=SB_BTN_A)
        step(held=SB_BTN_DUP, pressed=SB_BTN_X)
        toggle()  # playtest
        sync()
        slot = next(i for i, o in owners.items() if o == 1)
        self.assertTrue(ledges[(False, slot)])
        self.assertTrue(ledges[(True, 0)])
        self.assertFalse(ledges[(True, 1)])  # parked loops are not ledges
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "ledges.json.tmp")))  # written aside, then renamed
        self.assertFalse(ledges[(False, 63)])  # nor unused slots
        pts = loops[0]
        floors = [i for i in range(16) if pts[(i + 1) % 16][0] - pts[i][0] > 0
                  and abs(pts[(i + 1) % 16][1] - pts[i][1]) <= 1.7320508 * (pts[(i + 1) % 16][0] - pts[i][0])]
        self.assertEqual(len(floors), 1)  # the ramp is one floor line, ending at the wedge's corners
        # and off again: D-Pad Up and X on the selected wedge takes its ledges away
        toggle()
        step(held=SB_BTN_DUP, pressed=SB_BTN_X)
        self.assertNotIn("ledges", saved()["shapes"][2])
        self.assertTrue(saved()["shapes"][1]["ledges"])  # the box keeps its own
        toggle()
        sync()
        self.assertFalse(ledges[(True, 0)])
        self.assertTrue(ledges[(False, next(i for i, o in owners.items() if o == 1))])
        # the stage menu (Y, with nothing selected: move the cursor off the wedge first): Export is its seventh row
        toggle()
        for _ in range(80):
            step(sy=-1.0)
        step(pressed=SB_BTN_Y)
        for _ in range(6):
            step(pressed=SB_BTN_DDOWN)
        self.assertTrue(any(lbl.startswith("> Export") for lbl in hud_labels()))
        self.assertEqual(ed.raw[1], 0)
        step(pressed=SB_BTN_A)
        self.assertEqual(ed.raw[1], 1)  # SbEditor.export_request: 1 + port
        self.assertEqual(len(saved()["shapes"]), 3)
        _ = ops

    def test_baked_shapes_join_the_in_game_editor(self):
        """base_stage.json (written by mu_export.py --install with where each shape was baked) puts the baked shapes into the
        in-game editor: left alone they stay as baked (no pool slots, their effects on the baked group and joint),
        changed or deleted they are hidden as baked and the pool draws the change, and the layer file, written for
        that launch, holds them as they are now."""
        import bake
        import ingame
        ring = [[round(20 * math.cos(i / 20 * 6.283), 2), round(20 * math.sin(-i / 20 * 6.283), 2)] for i in range(20)]
        doc = {"name": "Base", "host": "battlefield", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "grass", "x": 0, "y": -15, "w": 180, "h": 30, "ledges": True,
             "tint": [200, 100, 50]},
            {"kind": "box", "x": -60, "y": 40, "w": 40, "h": 10, "solidity": 2, "behaviour": "crumble"},
            {"kind": "polygon", "solidity": "solid", "texture": "stone", "x": 60, "y": 40, "points": ring},
            {"kind": "wedge", "solidity": "solid", "texture": "ice", "x": 60, "y": -60, "w": 40, "h": 20, "rot": 0}],
            "objects": [{"kind": "flipper", "x": 0, "y": 60}]}
        plan, _ = bake.plan(doc, native=True)
        self.assertEqual([m[1:] for m in plan["shape_map"]], [[0, -1], [-1, 0], [1, -1], [2, -1]])
        base = dict(doc, shapes=[ingame.explicit_shape(sh) for sh in doc["shapes"]],
                    objects=[ingame.explicit_object(o) for o in doc["objects"]], **ingame.bake_info(doc, plan))
        base_p = os.path.join(self.tmp, "base_stage.json")
        ingame.write_json(base_p, base)
        layer_p = os.path.join(self.tmp, "fresh_layer.json")
        ingame.write_json(layer_p, {"name": "Layer", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "metal", "x": 0, "y": 80, "w": 20, "h": 20, "rot": 0,
             "baked": 7}], "props": [], "objects": []})  # a tag from an older launch: ignored
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        lib = self.lib
        self.assertGreaterEqual(lib.sb_editor_load_json(ed, layer_p.encode()), 0)
        self.assertEqual(lib.sb_editor_load_baked(ed, base_p.encode()), 4)
        self.assertTrue(lib.sb_editor_adopt_baked(ed))
        out_p = os.path.join(self.tmp, "whole_layer.json")

        def save():
            self.assertEqual(lib.sb_editor_save_json(ed, out_p.encode()), 0)
            with open(out_p, encoding="utf-8") as f:
                return json.load(f)

        whole = save()
        self.assertEqual(whole["bake_id"], base["bake_id"])
        # the 20-corner polygon does not fit the editor: it stays as baked, outside the editor
        self.assertEqual([sh.get("baked") for sh in whole["shapes"]], [0, 1, 3, None])
        self.assertEqual(len(whole["objects"]), 1)
        self.assertEqual([lib.sb_editor_shape_pristine(ed, i) for i in range(4)], [True, True, True, False])
        self.assertEqual([lib.sb_editor_baked_shown(ed, b) for b in range(4)], [True, True, True, True])
        # the pool draws only the shape placed in the game
        owners = {}
        F = SbLivePoolOps._fields_
        noop = lambda *a: None
        ops = SbLivePoolOps(F[0][1](noop), F[1][1](noop), F[2][1](noop), F[3][1](noop), F[4][1](noop),
                            F[5][1](lambda c, i, shape: owners.__setitem__(i, shape)), F[6][1](noop), F[7][1](noop),
                            F[8][1](noop))
        lib.sb_live_pool_sync.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p]
        lib.sb_live_pool_sync(ed, 64, ctypes.byref(ops), None)
        self.assertEqual({o for o in owners.values() if o != 0xFFFF}, {3})
        # the crumbling platform keeps its baked group and joint while unchanged
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(lib.sb_editor_build_sbb2(ed, sbb, 4096), 0)
        entry = sbb.raw[36:72]
        crumble_group = plan["shape_map"][1][0]
        self.assertEqual((entry[0], int.from_bytes(entry[2:4], "big"), int.from_bytes(entry[4:6], "big")),
                         (3, crumble_group, 1))
        # in the game: the floor moved, the wedge deleted; the next match reads the layer written for this launch
        whole["shapes"][0]["x"] = 10.0
        del whole["shapes"][2]
        ingame.write_json(out_p, whole)
        ed2 = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(lib.sb_editor_load_json(ed2, out_p.encode()), 0)
        self.assertEqual(lib.sb_editor_load_baked(ed2, base_p.encode()), 4)
        self.assertTrue(lib.sb_editor_adopt_baked(ed2))
        self.assertEqual([lib.sb_editor_baked_shown(ed2, b) for b in range(4)], [False, True, True, False])
        self.assertEqual([lib.sb_editor_shape_pristine(ed2, i) for i in range(3)], [False, True, False])
        owners.clear()
        lib.sb_live_pool_sync(ed2, 64, ctypes.byref(ops), None)
        self.assertEqual({o for o in owners.values() if o != 0xFFFF}, {0, 2})  # the moved floor and the new box
        # changed back (as undo would): shown as baked again
        whole["shapes"][0]["x"] = 0.0
        ingame.write_json(out_p, whole)
        self.assertGreaterEqual(lib.sb_editor_load_json(ed2, out_p.encode()), 0)
        lib.sb_editor_load_baked(ed2, base_p.encode())
        lib.sb_editor_adopt_baked(ed2)
        self.assertTrue(lib.sb_editor_baked_shown(ed2, 0))
        # a base_stage.json from another launch with no bake map: nothing is editable
        ingame.write_json(base_p, doc)
        self.assertEqual(lib.sb_editor_load_baked(ed2, base_p.encode()), -1)
        self.assertFalse(lib.sb_editor_adopt_baked(ed2))
        _ = ops

    def test_in_game_editor_reads_layer_written_by_ingame_py(self):
        """mu_export.py --install rewrites ingame_stage.json (ingame.drop_baked); the in-game editor must still read it."""
        import ingame
        layer = {"name": "Layer", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": -120.0, "y": 55.0, "w": 40.0, "h": 20.0,
             "rot": -30.0, "ledges": True},
            {"kind": "polygon", "solidity": "solid", "texture": "ice", "x": 0.0, "y": 0.0,
             "points": [[round(20 * math.cos(i / 16 * 6.283), 2), round(20 * math.sin(-i / 16 * 6.283), 2)] for i in range(16)],
             "rot": 0.0, "depth": 40, "behaviour": {"type": "move", "dx": 30.0, "dy": 0.0, "period": 120}}],
            "props": [{"kind": "crate", "solid": True, "x": 5.0, "y": 0.0, "scale": 1.0, "rot": 0.0}],
            "objects": [{"kind": "item", "item": "tomato", "respawn": 10.0, "x": 1.0, "y": 2.0}]}
        p = os.path.join(self.tmp, "layer_from_py.json")
        ingame.write_json(p, layer)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertEqual(self.lib.sb_editor_load_json(ed, p.encode("utf-8")), 2)
        out = os.path.join(self.tmp, "layer_back.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode("utf-8")), 0)
        with open(out, encoding="utf-8") as f:
            back = json.load(f)
        self.assertEqual(ingame.new_in(back, layer), {"shapes": [], "props": [], "objects": [], "items": []})
        self.assertEqual(back["shapes"][1]["behaviour"]["period"], 120)
        self.assertTrue(back["shapes"][0]["ledges"])

    def test_one_way_solidity_in_game(self):
        """Solid from above / below load, save and cycle with X like the other types; in playtest the host is told
        which lines of each slot and loop collide, and a one-way wedge drawn with edge bars only gets bars for the
        edges that collide."""
        layer = {"name": "OneWay", "shapes": [
            {"kind": "box", "solidity": "above", "texture": "wood", "x": 0.0, "y": 20.0, "w": 40.0, "h": 6.0},
            {"kind": "box", "solidity": "below", "texture": "stone", "x": 0.0, "y": 60.0, "w": 40.0, "h": 6.0},
            {"kind": "wedge", "solidity": "platform", "texture": "stone", "x": 80.0, "y": 0.0, "w": 40.0, "h": 20.0},
            {"kind": "wedge", "solidity": "below", "texture": "stone", "x": -80.0, "y": 0.0, "w": 40.0, "h": 20.0}]}
        p = os.path.join(self.tmp, "one_way.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(layer, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"OneWay")
        self.assertEqual(self.lib.sb_editor_load_json(ed, p.encode("utf-8")), 4)
        out = os.path.join(self.tmp, "one_way_back.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode("utf-8")), 0)
        with open(out, encoding="utf-8") as f:
            self.assertEqual([s["solidity"] for s in json.load(f)["shapes"]], ["above", "below", "platform", "below"])

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        owners, modes, bars = {}, {}, {}
        F = SbLivePoolOps._fields_
        ops = SbLivePoolOps(F[0][1](lambda c, i, x, y, w, h, r, v: bars.__setitem__(i, (x, y, w, h, r)) if v else None),
                            F[1][1](lambda *a: None), F[2][1](lambda *a: None),
                            F[3][1](lambda *a: None), F[4][1](lambda *a: None),
                            F[5][1](lambda c, i, shape: owners.__setitem__(i, shape)), F[6][1](lambda *a: None),
                            F[7][1](lambda *a: None), F[8][1](lambda *a: None),
                            F[9][1](lambda c, outline, i, m: modes.__setitem__((bool(outline), i), m)))

        def sync(outlines):
            owners.clear(); modes.clear(); bars.clear()
            live = SbPoolLive()
            live.outlines, live.outline_verts = outlines, 16
            nt = ctypes.c_uint16(0)
            self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))

        slots = lambda shape: [i for i, o in owners.items() if o == shape]
        sync(6)  # playtest (not editing): boxes take one slot, wedges an outline loop each
        self.assertEqual([modes[(False, slots(k)[0])] for k in (0, 1)], [3, 4])
        self.assertEqual((modes[(True, 0)], modes[(True, 1)], modes[(True, 2)]), (2, 4, 1))  # the third is parked
        self.assertEqual(modes[(False, 63)], 1)  # unused slots collide on every side
        sync(0)  # no loops: edge bars, only for the edges that collide
        self.assertEqual(len(slots(2)), 1)  # the platform wedge: its ramp
        self.assertGreater(bars[slots(2)[0]][4], 0.1)
        self.assertEqual(len(slots(3)), 1)  # the "from below" wedge: its flat underside
        self.assertAlmostEqual(bars[slots(3)[0]][4] % math.pi, 0.0, places=4)
        self.assertEqual(modes[(False, slots(3)[0])], 4)

        # X cycles through all six types
        def step(held=0, pressed=0):
            self.lib.sb_editor_step(ed, ctypes.byref(SbEditorInput(0.0, 0.0, 0.0, 0.0, held, pressed)))
        self.lib.sb_editor_init(ed, b"Cycle")
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        step(pressed=SB_BTN_A)  # a box at the cursor, selected
        seen = []
        for _ in range(6):
            step(pressed=SB_BTN_X)
            self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode("utf-8")), 0)
            with open(out, encoding="utf-8") as f:
                seen.append(json.load(f)["shapes"][-1]["solidity"])
        self.assertEqual(seen, ["platform", "above", "below", "topbottom", "deco", "solid"])

    def test_ledges_on_every_solid_type_in_game(self):
        """Ledges work on platforms, from-above, from-below and top-and-bottom shapes: their slots are marked as
        ledges, and a from-below shape (which has no floor) gets a short drop-through floor at each top corner
        carrying the ledge. Top and bottom collides on floors and ceilings."""
        layer = {"name": "Ledges", "shapes": [
            {"kind": "box", "solidity": "platform", "texture": "wood", "x": 0.0, "y": 0.0, "w": 40.0, "h": 6.0, "ledges": True},
            {"kind": "box", "solidity": "above", "texture": "wood", "x": 0.0, "y": 30.0, "w": 40.0, "h": 6.0, "ledges": True},
            {"kind": "box", "solidity": "topbottom", "texture": "wood", "x": 0.0, "y": 60.0, "w": 40.0, "h": 6.0, "ledges": True},
            {"kind": "box", "solidity": "below", "texture": "wood", "x": 0.0, "y": 90.0, "w": 40.0, "h": 6.0, "ledges": True},
            {"kind": "box", "solidity": "below", "texture": "wood", "x": 80.0, "y": 90.0, "w": 40.0, "h": 6.0}]}
        p = os.path.join(self.tmp, "ledges_all.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(layer, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Ledges")
        self.assertEqual(self.lib.sb_editor_load_json(ed, p.encode("utf-8")), 5)
        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        owners, modes, ledges, boxes = {}, {}, {}, {}
        F = SbLivePoolOps._fields_
        ops = SbLivePoolOps(F[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r)) if v else None),
                            F[1][1](lambda *a: None), F[2][1](lambda *a: None),
                            F[3][1](lambda *a: None), F[4][1](lambda *a: None),
                            F[5][1](lambda c, i, shape: owners.__setitem__(i, shape)), F[6][1](lambda *a: None),
                            F[7][1](lambda *a: None),
                            F[8][1](lambda c, outline, i, on: ledges.__setitem__((bool(outline), i), bool(on))),
                            F[9][1](lambda c, outline, i, m: modes.__setitem__((bool(outline), i), m)))
        live = SbPoolLive()
        live.outlines, live.outline_verts = 6, 16
        nt = ctypes.c_uint16(0)
        self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
        slots = lambda shape: sorted(i for i, o in owners.items() if o == shape)
        for shape, mode in ((0, 2), (1, 3), (2, 5)):
            self.assertEqual(len(slots(shape)), 1)
            self.assertEqual((modes[(False, slots(shape)[0])], ledges[(False, slots(shape)[0])]), (mode, True))
        body, *stubs = slots(3)
        self.assertEqual((modes[(False, body)], len(stubs)), (4, 2))
        for st, corner in zip(stubs, (-20.0, 20.0)):
            x, y, w, h, r = boxes[st]
            self.assertEqual((modes[(False, st)], ledges[(False, st)]), (2, True))  # drop-through, ledges
            self.assertAlmostEqual(y + h / 2, 93.0, places=4)  # its top face on the shape's top
            self.assertAlmostEqual(abs(x - corner), 0.5, places=4)  # 1 long, from the corner inward
            self.assertAlmostEqual(w, 1.0, places=4)
        self.assertEqual(len(slots(4)), 1)  # no ledges: no stubs

    def test_live_pool_drops_doubled_back_polygon_corners(self):
        """A polygon whose outline doubles back over itself (a zero-area spike) gets no overlapping edge bars."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Spike")
        step = lambda **k: self.lib.sb_editor_step(ed, ctypes.byref(SbEditorInput(k.get("sx", 0.0), k.get("sy", 0.0), 0.0, 0.0, k.get("held", 0), k.get("pressed", 0))))
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        _, sync, boxes, _, _ = self._pool_recorder()
        nb0, _ = sync(ed)
        # a square polygon, then poke a spike in by hand: the corner list ends going up the first edge and back
        doc_off = 4 + 4 * 164  # SbEditor: active, export_request, pad, 4 SbPlayerState
        for _ in range(4):
            step(pressed=SB_BTN_DRIGHT)
        for mx, my in [(0, 0), (10, 0), (0, 10), (-10, 0)]:
            for _ in range(abs(mx)):
                step(sx=1.0 if mx > 0 else -1.0)
            for _ in range(abs(my)):
                step(sy=1.0 if my > 0 else -1.0)
            step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_X)
        nb1, _ = sync(ed)
        self.assertEqual(nb1 - nb0, 4)
        self.assertAlmostEqual(sum(boxes[i][2] for i in range(nb0, nb1)), 120.0, places=2)
        # SbEdDoc: shape_count at +112, shapes at +356, 176 bytes each (kind +0, poly_count +44, points +48)
        raw = bytearray(ed.raw)
        count = struct.unpack_from("<H", raw, doc_off + 112)[0]
        sh = doc_off + 356 + 176 * (count - 1)
        self.assertEqual((raw[sh], raw[sh + 44]), (4, 4))
        pts = [struct.unpack_from("<ff", raw, sh + 48 + 8 * i) for i in range(4)]
        a, b = pts[0], pts[1]
        spike = [a, (a[0] + (b[0] - a[0]) * 0.5, a[1] + (b[1] - a[1]) * 0.5)]  # back to A, up the first edge, closing back
        for i, p in enumerate(spike):
            struct.pack_into("<ff", raw, sh + 48 + 8 * (4 + i), *p)
        raw[sh + 44] = 6
        ctypes.memmove(ed, bytes(raw), len(raw))
        nb2, _ = sync(ed)
        # the spike is dropped: the bars cover the square's perimeter once (a straight edge may be split in two)
        self.assertAlmostEqual(sum(boxes[i][2] for i in range(nb0, nb2)), 120.0, places=2)
        _ = boxes

    def test_cstick_zooms_when_nothing_is_selected(self):
        """The C-Stick resizes the shape under the cursor; moving off it lets it go, and then the C-Stick zooms."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Zoom")
        zoom = lambda: struct.unpack_from("<f", ed.raw, 4 + 152)[0]  # players[0].zoom

        def step(sx=0.0, sy=0.0, cy=0.0, held=0, pressed=0):
            inp = SbEditorInput(sx, sy, 0.0, cy, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        self.assertEqual(zoom(), 1.0)
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        for _ in range(20):
            step(sy=1.0)  # into open air above the starter floor
        step(pressed=SB_BTN_A)  # place a box: selected
        for _ in range(5):
            step(cy=1.0)
        self.assertEqual(zoom(), 1.0)  # resized the box instead
        hud = SbHud()
        self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud))
        self.assertTrue(hud.title.decode().startswith("P1  Box"))
        for _ in range(15):
            step(sy=1.0)  # off the box
        self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud))
        self.assertTrue(hud.title.decode().startswith("P1  Placing"))
        for _ in range(10):
            step(cy=-1.0)  # down zooms out
        self.assertGreater(zoom(), 1.2)
        for _ in range(200):
            step(cy=1.0)
        self.assertAlmostEqual(zoom(), 0.5, places=4)  # clamped

    def test_name_keyboard(self):
        """The name page is typed on an on-screen keyboard: the stick picks a key (one key a push, then repeating),
        A types it at the cursor, B deletes the letter before it, X or the Caps key switches case, Y or Done is done."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Kb")
        hud = SbHud()
        doc_off = 4 + 4 * 164
        name = lambda: ed.raw[doc_off:doc_off + 24].split(b"\0")[0].decode()

        def step(pressed=0, held=0, sx=0.0, sy=0.0):
            inp = SbEditorInput(sx, sy, 0.0, 0.0, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        def picked():
            self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
            return hud.kb[hud.kb_sel].label.decode()

        def push(sx=0.0, sy=0.0):
            step(sx=sx, sy=sy)
            step()

        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        step(pressed=SB_BTN_Y)
        for _ in range(5):
            step(pressed=SB_BTN_DDOWN)
        step(pressed=SB_BTN_A)  # the Name row: its keyboard
        self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
        self.assertTrue(hud.title.decode().startswith("P1  Stage name"))
        self.assertEqual(hud.kb_count, 45)
        rows = {}
        for i in range(hud.kb_count):
            k = hud.kb[i]
            rows.setdefault(k.row, []).append(k.label.decode())
            for ch in "+[]":
                self.assertNotIn(ch, k.label.decode())
            self.assertLessEqual(k.col + k.width, 11)
        self.assertEqual("".join(rows[0]), "1234567890-")
        self.assertEqual(rows[4], ["Caps", "Space", "Done"])
        self.assertEqual(picked(), "1")
        # B at the end of "Kb" deletes letters; the name keeps the keyboard's case
        step(pressed=SB_BTN_B)
        step(pressed=SB_BTN_B)
        self.assertEqual(name(), "")
        push(sy=-1.0)  # down to Q
        self.assertEqual(picked(), "q")  # "Kb" was not empty when opened: Caps stays off
        step(pressed=SB_BTN_X)
        self.assertEqual(picked(), "Q")
        step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_X)
        push(sx=1.0)
        push(sx=1.0)
        step(pressed=SB_BTN_A)  # e
        self.assertEqual(name(), "Qe")
        # a held stick moves one key, waits, then repeats
        for _ in range(15):
            step(sx=1.0)
        self.assertEqual(picked(), "r")
        for _ in range(11):
            step(sx=1.0)
        step()
        self.assertEqual(picked(), "y")  # 2 more, 16 and 21 frames in
        # rows wrap, and a shorter row keeps the column in range
        for _ in range(6):
            push(sx=1.0)
        self.assertEqual(picked(), "q")  # past _ back to the row's start
        push(sx=-1.0)
        self.assertEqual(picked(), "_")
        push(sy=-1.0)
        push(sy=-1.0)
        self.assertEqual(picked(), "!")  # the last key of "ZXCVBNM.!"
        push(sy=-1.0)
        self.assertEqual(picked(), "Done")
        push(sx=-1.0)
        self.assertEqual(picked(), "Space")
        step(pressed=SB_BTN_A)
        push(sx=-1.0)
        step(pressed=SB_BTN_A)  # Caps
        self.assertEqual(picked(), "Caps")
        push(sy=1.0)
        self.assertEqual(picked(), "Z")  # up from Caps: its first column
        push(sy=-1.0)
        push(sy=-1.0)
        self.assertEqual(picked(), "1")  # the bottom row wraps to the top
        step(pressed=SB_BTN_A)
        self.assertEqual(name(), "Qe 1")
        # D-Pad Left moves the cursor: A types there, B deletes before it
        step(pressed=SB_BTN_DLEFT)
        step(pressed=SB_BTN_DLEFT)
        step(pressed=SB_BTN_A)
        self.assertEqual(name(), "Qe1 1")
        step(pressed=SB_BTN_B)
        step(pressed=SB_BTN_B)
        self.assertEqual(name(), "Q 1")
        buf = ctypes.create_string_buffer(2048)
        self.lib.sb_editor_hud_text_for_player(ed, 0, buf, 2048)
        self.assertIn("(1)", buf.value.decode())
        # no more than 23 letters
        for _ in range(40):
            step(pressed=SB_BTN_A)
        self.assertEqual(len(name()), 23)
        # Done keeps the name, trailing spaces dropped, back on the Name row
        for _ in range(40):
            step(pressed=SB_BTN_B)
        self.assertEqual(name(), " 1")  # what was after the cursor
        for _ in range(4):
            step(pressed=SB_BTN_DRIGHT)
        push(sy=1.0)  # the bottom row
        push(sx=1.0)  # Space
        step(pressed=SB_BTN_A)
        step(pressed=SB_BTN_A)
        self.assertEqual(name(), " 1  ")
        push(sx=1.0)
        step(pressed=SB_BTN_A)  # Done
        self.assertEqual(name(), "1")  # spaces at either end dropped
        self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
        self.assertTrue(hud.title.decode().startswith("P1  Stage Settings"))
        self.assertEqual(hud.kb_count, 0)
        # B on an empty name stays on the page; Y is done; a new name starts in capitals
        step(pressed=SB_BTN_A)
        for _ in range(3):
            step(pressed=SB_BTN_B)
        self.assertEqual(name(), "")
        self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
        self.assertTrue(hud.title.decode().startswith("P1  Stage name"))
        step(pressed=SB_BTN_Y)
        self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
        self.assertTrue(hud.title.decode().startswith("P1  Stage Settings"))
        step(pressed=SB_BTN_A)
        self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
        self.assertIn("Caps: On", " ".join(hud.entries[r][c].label.decode() for r in range(5) for c in range(2)))

    def test_sis_text_is_safe_for_the_game_text_encoder(self):
        """Every string the HUD hands the game's text encoder (HSD_SisLib_803A67EC) is one it reads safely: it knows
        letters, digits, space and " ' , - . : and reads any other byte as the first of a two-byte Shift-JIS pair. A
        lone '&', '!' or '_' (name keyboard keys) took the string's end with it and encoded stack garbage, which
        filled the match's SisLib heap and stopped the game. Retail's 128-byte encoded buffer is never overrun."""
        plain = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 \"',-.:")
        begins = set(b" .:0123456789")
        pairs = {(0x81, lo) for lo in (0x49, 0x94, 0x90, 0x93, 0x95, 0x69, 0x6A, 0x96, 0x7B, 0x5E, 0x47, 0x83,
                                       0x81, 0x84, 0x48, 0x97, 0x6D, 0x8F, 0x6E, 0x4F, 0x51, 0x6F, 0x62, 0x70, 0x60)}

        def encode(raw):
            """The retail encoder's output length, failing where it would read past the string's end."""
            out, kern, i = 0, False, 0
            while i < len(raw) and i < 0x80:
                c = raw[i]
                if c in begins:
                    out += (0 if kern else 5) + 2
                    kern = True
                elif c in plain:
                    out += 3
                    kern = False
                else:
                    self.assertLess(i + 1, len(raw), raw)  # a pair's second byte, never the terminator
                    self.assertIn((c, raw[i + 1]), pairs, raw)
                    out += 3
                    kern = False
                    i += 1
                i += 1
            return out + (1 if kern else 0)

        def clean(text, cap=64):
            buf = ctypes.create_string_buffer(cap)
            n = self.lib.sb_sis_text(buf, cap, text)
            self.assertEqual(n, len(buf.value))
            self.assertLess(n, cap)
            self.assertLessEqual(encode(buf.value), 127, buf.value)
            return buf.value

        # Every key on the name keyboard, both cases.
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Sis")
        hud = SbHud()

        def step(pressed=0, held=0):
            self.lib.sb_editor_step(ed, ctypes.byref(SbEditorInput(0.0, 0.0, 0.0, 0.0, held, pressed)))

        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        step(pressed=SB_BTN_Y)
        for _ in range(5):
            step(pressed=SB_BTN_DDOWN)
        step(pressed=SB_BTN_A)
        labels = set()
        for _ in range(2):
            self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
            self.assertEqual(hud.kb_count, 45)
            labels |= {hud.kb[i].label for i in range(hud.kb_count)}
            labels.add(hud.title)
            step(pressed=SB_BTN_X)  # Caps
        self.assertTrue({b"&", b"!", b"_"} <= labels)
        for label in labels:
            clean(label)
        self.assertEqual(clean(b"&"), b"\x81\x95")
        self.assertEqual(clean(b"Hi!"), b"Hi\x81\x49")
        self.assertEqual(clean(b"A_B"), b"A\x81\x51B")
        self.assertEqual(clean(b"Stage 1: Rock's"), b"Stage 1: Rock's")
        self.assertEqual(clean(b"\xff\x01x\x7f"), b"  x ")  # a hostile name: no stray pair leads
        self.assertEqual(clean(b"&&&", cap=4), b"\x81\x95")  # never half a pair
        self.assertEqual(clean(b"", cap=1), b"")
        # Long, mixed text stays within retail's buffer; random bytes never leave a pair half read.
        clean(b"1a" * 40, cap=128)
        rng = random.Random(7)
        for _ in range(500):
            clean(bytes(rng.randrange(1, 256) for _ in range(rng.randrange(0, 80))), cap=rng.choice((8, 64, 128)))

    def test_hud_text_fits_the_in_game_text_box(self):
        """Every HUD screen fits the game's text box: a title of at most 52 characters and 5 rows of two 26-character
        columns, each entry's button shapes (about two characters each) plus its label. SisLib eats '+', '[', ']'."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Hud")
        hud = SbHud()
        buf = ctypes.create_string_buffer(1024)

        def step(pressed=0, held=0, sx=0.0, sy=0.0):
            inp = SbEditorInput(sx, sy, 0.0, 0.0, held, pressed)
            self.lib.sb_editor_step(ed, ctypes.byref(inp))

        screens = []

        def grab(name):
            self.assertTrue(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))
            entries = [hud.entries[r][c] for r in range(5) for c in range(2)]
            screens.append((name, hud.title.decode(), [(list(e.glyphs), e.label.decode()) for e in entries]))
            self.lib.sb_editor_hud_text_for_player(ed, 0, buf, 1024)
            self.assertEqual(buf.value.decode().split("\n")[0], hud.title.decode())

        self.assertFalse(self.lib.sb_editor_hud_layout(ed, 0, ctypes.byref(hud)))  # editor closed: nothing shown
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        for t in range(9):  # every tool
            grab(f"tool {t}")
            step(pressed=SB_BTN_DRIGHT)
        step(pressed=SB_BTN_A)  # tool 0 again: place a box, which selects it
        grab("box selected")
        step(held=SB_BTN_DUP)
        grab("box, D-Pad Up held")
        step(held=SB_BTN_DUP, pressed=SB_BTN_X)
        grab("box, ledges on")
        for _ in range(2):
            step(pressed=SB_BTN_X)
        step(held=SB_BTN_DUP)
        grab("box, ledges on, not solid")
        step()
        for _ in range(4):  # polygon tool, two corners
            step(pressed=SB_BTN_DRIGHT)
        step(pressed=SB_BTN_A)
        for _ in range(10):
            step(sx=1.0)
        step(pressed=SB_BTN_A)
        grab("polygon draft")
        step(pressed=SB_BTN_B)
        step(pressed=SB_BTN_B)
        step(pressed=SB_BTN_Y)
        for r in range(7):
            grab(f"stage row {r}")
            step(pressed=SB_BTN_DDOWN)
        step(pressed=SB_BTN_DUP)
        step(pressed=SB_BTN_A)                       # the Name row's page
        grab("name page")
        for _ in range(30):
            step(pressed=SB_BTN_A)  # type the picked key over and over
        grab("name page, long name")
        step(pressed=SB_BTN_Y)
        grab("stage row 5, long name")
        for _ in range(5):
            step(pressed=SB_BTN_DUP)
        step(pressed=SB_BTN_DRIGHT)
        for r in range(6):
            grab(f"templates row {r}")
            step(pressed=SB_BTN_DDOWN)
        for name, title, entries in screens:
            self.assertLessEqual(len(title), 52, (name, title))
            for glyphs, label in entries:
                n = sum(1 for g in glyphs if g)
                self.assertLessEqual(len(label) + 2 * n + (1 if n else 0), 26, (name, label))
                for ch in "+[]":
                    self.assertNotIn(ch, label, (name, label))
                    self.assertNotIn(ch, title, (name, title))
        # the menus mark the chosen row and scroll the template list
        self.assertTrue(any(lbl.startswith(">") for _, lbl in screens[-1][2]))
        self.assertIn("Fountain", " ".join(lbl for _, lbl in screens[-1][2]))
        self.assertEqual(self.lib.sb_glyph_name(10), b"C-Stick")

    def test_install_script_patches_are_idempotent(self):
        """install_native_module.py adds the editor hooks and the --match boot once, and skips them after."""
        sys.path.insert(0, os.path.join(REPO, "scripts"))
        import install_native_module as inm
        files = {
            "sourceport/extern/melee/src/melee/gr/grbattle.c":
                "void grBattle_OnInit(void)\n{\n    grLib_801C9A10();\n    isDemoFight = 0;\n}\n\nvoid grBattle_OnLoad(void) {}\n",
            "sourceport/extern/melee/src/melee/gr/grlast.c":
                "static void grLast_OnInit(void)\n{\n    Camera_800311CC(30000);\n}\n",
            "sourceport/game/shim/mu_boot_match.c":
                "static void vs_prep(GameModeState* state)\n{\n"
                "    VsModeData* vs = gmVsMelee_GetVsData();\n"
                "    mu_replay_apply_game_info(&vs->start, info);\n"
                "    gmVsMelee_EnterVs(state, vs, NULL, NULL);\n"
                "    mu_replay_apply_game_info(gm_GetGameModeStateEnterData(state), info);\n}\n"
                "static int build_info(void)\n{\n"
                "    mu_tourney_game_info(info, stage, 33, 0, 0x78, 33, 1);\n"
                "    for (i = 0; i < 6; ++i) {\n"
                "        p[1] = (unsigned char) (cpu[i] ? 1 : 0);\n"
                "    }\n}\n",
            "sourceport/game/shim/mu_vi.c":
                "static void mu_retrace_event(void* a, intptr_t count)\n{\n"
                "    if (mu_post_retrace)\n        mu_post_retrace((u32) count);\n}\n",
        }
        with tempfile.TemporaryDirectory() as d:
            for rel, text in files.items():
                os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
                with open(os.path.join(d, rel), "w") as f:
                    f.write(text)
            # one file with Windows line ends, as a core.autocrlf checkout has them
            crlf = os.path.join(d, "sourceport/game/shim/mu_vi.c")
            with open(crlf, "w", newline="") as f:
                f.write(files["sourceport/game/shim/mu_vi.c"].replace("\n", "\r\n"))
            inm.patch_checkout(d)
            with open(crlf, newline="") as f:
                self.assertNotIn("\n", f.read().replace("\r\n", ""))  # line ends kept
            snap = {rel: open(os.path.join(d, rel)).read() for rel in files}
            inm.patch_checkout(d)  # second run changes nothing
            for rel in files:
                self.assertEqual(open(os.path.join(d, rel)).read(), snap[rel])
            self.assertIn("sb_attach_runtime(6);", snap["sourceport/extern/melee/src/melee/gr/grbattle.c"])
            self.assertIn("sb_attach_runtime(3);", snap["sourceport/extern/melee/src/melee/gr/grlast.c"])
            bm = snap["sourceport/game/shim/mu_boot_match.c"]
            self.assertEqual(bm.count("p[4] ="), 1)
            for needle in ("p[2] = 99;", "p[4] = (unsigned char) (i + 1);", "info[16] = info[17]", "rules.timer_enabled = 0",
                           "void mu_boot_match_auto_tick(void)"):
                self.assertIn(needle, bm)
            self.assertIn("mu_boot_match_auto_tick();", snap["sourceport/game/shim/mu_vi.c"])
            # a tree patched by the earlier version (slot = i, every fighter on port 1) is corrected in place
            bmp = os.path.join(d, "sourceport/game/shim/mu_boot_match.c")
            with open(bmp) as f:
                old = f.read().replace(inm.SLOT_LINE, "        p[4] = (unsigned char) i; /* PlayerInitData.slot: "
                                                      "each fighter in its own port (P1, P2, ...) */\n")
            with open(bmp, "w") as f:
                f.write(old)
            inm.patch_checkout(d)
            with open(bmp) as f:
                fixed = f.read()
            self.assertEqual(fixed.count("p[4] ="), 1)
            self.assertIn("p[4] = (unsigned char) (i + 1);", fixed)
            # prepare_native_sources.py needs the decomp clean: the hooks come out exactly, then go back in
            root = os.path.join(d, "sourceport/extern/melee")
            inm.remove_patches(root, inm.DECOMP_PATCHES)
            for rel in ("sourceport/extern/melee/src/melee/gr/grbattle.c", "sourceport/extern/melee/src/melee/gr/grlast.c"):
                self.assertEqual(open(os.path.join(d, rel)).read(), files[rel])
            inm.apply_patches(root, inm.DECOMP_PATCHES)
            self.assertIn("sb_attach_runtime(6);", open(os.path.join(root, "src/melee/gr/grbattle.c")).read())

    def test_presets_mirror_undo_redo(self):
        """Test stage presets, Mirror X, and Undo/Redo stack."""
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed, b"Preset Test")
        self.lib.sb_editor_load_preset(ed, 1)  # Battlefield (4 shapes)
        p_json = os.path.join(self.tmp, "preset_bf.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, p_json.encode("utf-8")), 0)
        with open(p_json, encoding="utf-8") as f:
            bf = json.load(f)
        self.assertEqual(len(bf["shapes"]), 4)
        self.assertEqual(bf["name"], "Preset Test")

        # Undo restores previous doc, Redo reapplies Battlefield
        self.assertTrue(self.lib.sb_editor_undo(ed))
        self.assertTrue(self.lib.sb_editor_redo(ed))

        # Enter edit mode, place a box at x > 0, and mirror it across X=0
        inp_on = SbEditorInput(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        self.lib.sb_editor_step(ed, ctypes.byref(inp_on))
        for _ in range(15):
            inp_mv = SbEditorInput(stick_x=1.0, stick_y=1.0)
            self.lib.sb_editor_step(ed, ctypes.byref(inp_mv))
        inp_place = SbEditorInput(pressed=SB_BTN_A)
        self.lib.sb_editor_step(ed, ctypes.byref(inp_place))
        self.assertTrue(self.lib.sb_editor_mirror_selected(ed, 0))
        m_json = os.path.join(self.tmp, "mirrored.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, m_json.encode("utf-8")), 0)
        with open(m_json, encoding="utf-8") as f:
            mdoc = json.load(f)
        self.assertEqual(len(mdoc["shapes"]), 6)
        self.assertAlmostEqual(mdoc["shapes"][4]["x"], -mdoc["shapes"][5]["x"], places=1)

    def _pend_ops(self, events):
        return SbHostOps(
            set_group_enabled=SbHostOps._fields_[0][1](lambda *a: None),
            set_joint_hidden=SbHostOps._fields_[1][1](lambda *a: None),
            set_joint_offset=SbHostOps._fields_[2][1](lambda *a: None),
            apply_bounce=SbHostOps._fields_[3][1](lambda *a: None),
            apply_conveyor=SbHostOps._fields_[4][1](lambda *a: None),
            spawn_flipper=SbHostOps._fields_[5][1](lambda *a: None),
            spawn_item=SbHostOps._fields_[6][1](lambda *a: None),
            query_item=SbHostOps._fields_[7][1](lambda *a: None),
            update_title_card=SbHostOps._fields_[8][1](lambda *a: None),
            set_joint_rotation=SbHostOps._fields_[9][1](
                lambda _c, j, px, py, th: events.append(("rot", j, round(px, 2), round(py, 2), th))),
            attacker_hit=SbHostOps._fields_[10][1](lambda _c, f, h, lag: events.append(("attacker", f, h, lag))),
            shield_hit=SbHostOps._fields_[11][1](lambda _c, f, dmg, d, x, y: events.append(("shield", f, dmg, d))),
            set_owner=SbHostOps._fields_[12][1](lambda _c, j, f, port: events.append(("owner", j, f, port))),
        )

    def test_pendulum_physics(self):
        """A pendulum (Pendulum Pit's physics): a hit freezes it for the hitlag, then sends it away from the attacker;
        once fast enough it hits other fighters' hurtboxes (not the one who hit it, and once per cooldown), and a
        raised shield turns it back."""
        state = ctypes.create_string_buffer(16384)
        key = 0x8000
        blob = pack_sbb2("Pendulum Pit", [(SB_BH_PENDULUM, 0, key, key, 0, 0.0, 38.0, 20.4, 20.4, 0.0, 0.0, 58.0)], [],
                         title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 1)
        events = []
        ops = self._pend_ops(events)
        idle = SbFighterSnapshot(gobj=1, x=-200.0, y=0.0, grounded=True, slot=0, port=0)
        self.lib.sb_step_frame(state, ctypes.byref(idle), 1, ctypes.byref(ops), None)
        self.assertEqual(events[-1][:4], ("rot", key, 0.0, 96.0))  # pivot: 58 above the ball's centre
        self.assertAlmostEqual(events[-1][4], 0.0)

        hit = SbStageHit()
        on_ball = (SbHurtCapsule * 1)(SbHurtCapsule(ax=0.0, ay=30.0, bx=0.0, by=46.0, radius=3.0))
        self.assertFalse(self.lib.sb_pendulum_contact(state, 2, 1, False, 1.0, on_ball, 1, ctypes.byref(hit)))  # at rest

        # P1 hits it from the left: 12 damage, 45 degrees, kbg 100, bkb 30 -> strength 12 + 3 + 5 = 20
        attacker = SbFighterSnapshot(gobj=7, x=-10.0, y=30.0, grounded=True, slot=0, port=0, hitbox_count=1)
        attacker.hitboxes[0] = SbHitboxSnapshot(x=-5.0, y=38.0, radius=4.0, prev_x=-15.0, prev_y=38.0, damage=12.0,
                                                angle=45, kbg=100, bkb=30, index=2)
        events.clear()
        self.lib.sb_step_frame(state, ctypes.byref(attacker), 1, ctypes.byref(ops), None)
        self.assertIn(("attacker", 7, 2, 6), events)  # hitlag from half the damage
        self.assertIn(("owner", key, 7, 0), events)  # P1 owns it now: their colour and icon on it
        thetas = []
        for _ in range(6):  # frozen for 6 * 0.5 / 3 + 3 = 4 more frames, then off to the right (theta grows)
            events.clear()
            self.lib.sb_step_frame(state, ctypes.byref(idle), 1, ctypes.byref(ops), None)
            thetas.append(events[-1][4])
        self.assertEqual(thetas[:4], [0.0] * 4)
        w = math.cos(math.radians(45)) * 20 * 0.43125 / 58
        self.assertAlmostEqual(thetas[4], w * 0.998 - 0.0, places=3)
        self.assertGreater(thetas[5], thetas[4])

        # Fast now: P2's hurtbox where the ball is gets hit; P1 (who hit it last) does not, nor P2 again right away
        th = thetas[-1]
        bx, by = 58 * math.sin(th), 96 - 58 * math.cos(th)
        near = (SbHurtCapsule * 1)(SbHurtCapsule(ax=bx + 12.0, ay=by - 5.0, bx=bx + 12.0, by=by + 5.0, radius=3.0))
        self.assertFalse(self.lib.sb_pendulum_contact(state, 0, 0, False, 1.0, near, 1, ctypes.byref(hit)))
        self.assertFalse(self.lib.sb_pendulum_contact(state, 2, 1, True, 1.0, near, 1, ctypes.byref(hit)))  # shield up
        self.assertTrue(self.lib.sb_pendulum_contact(state, 2, 1, False, -1.0, near, 1, ctypes.byref(hit)))
        speed = abs(w) * 58
        self.assertLessEqual(abs(hit.damage - (6 + (speed - 1.6) * 1.5)), 2)
        self.assertLessEqual(abs(hit.kbg - (58 + (speed - 1.6) * 8.7)), 2)
        self.assertLessEqual(abs(hit.wdsk - (36.2 + (speed - 1.6) * 21.7)), 3)
        self.assertLess(abs(hit.angle - round(math.degrees(math.atan2(0.0, 1.0)))), 2)  # ball centre -> contact
        self.assertFalse(self.lib.sb_pendulum_contact(state, 2, 1, False, -1.0, near, 1, ctypes.byref(hit)))  # cooldown
        far = (SbHurtCapsule * 1)(SbHurtCapsule(ax=bx + 40.0, ay=by, bx=bx + 40.0, by=by + 1.0, radius=3.0))
        self.assertFalse(self.lib.sb_pendulum_contact(state, 4, 2, False, 1.0, far, 1, ctypes.byref(hit)))

        # P3's shield in its path turns it back at 0.6 of its speed
        self.lib.sb_step_frame(state, ctypes.byref(idle), 1, ctypes.byref(ops), None)
        th = events[-1][4]
        shield = SbFighterSnapshot(gobj=9, x=60.0, y=40.0, grounded=True, slot=4, port=2, shield=True,
                                   shield_x=58 * math.sin(th) + 10.0, shield_y=96 - 58 * math.cos(th), shield_r=8.0)
        events.clear()
        self.lib.sb_step_frame(state, ctypes.byref(shield), 1, ctypes.byref(ops), None)
        self.assertEqual([e[0] for e in events], ["shield", "rot"])
        self.assertEqual(events[0][1], 9)
        self.assertGreaterEqual(events[0][2], 6)
        self.assertEqual(events[0][3], -1.0)  # pushed away from the ball
        before = events[-1][4]
        for _ in range(12):
            events.clear()
            self.lib.sb_step_frame(state, ctypes.byref(idle), 1, ctypes.byref(ops), None)
        self.assertLess(events[-1][4], before)  # swinging back

    def _seesaw(self, tilt=0.0):
        state = ctypes.create_string_buffer(16384)
        blob = pack_sbb2("Seesaw", [(SB_BH_SEESAW, 0, 0x8000, 0x8000, 0, 0.0, 0.0, 180.0, 6.0, 0.0, tilt, 0.0)], [],
                         title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 1)
        return state

    def _seesaw_ops(self, events):
        ops = self._pend_ops(events)
        ops.apply_conveyor = SbHostOps._fields_[4][1](lambda _c, f, dx, dy: events.append(("slide", f, dx, dy)))
        return ops

    def _step(self, state, fighters, ops):
        arr = (SbFighterSnapshot * len(fighters))(*fighters)
        self.lib.sb_step_frame(state, arr, len(fighters), ctypes.byref(ops), None)

    def test_seesaw_physics(self):
        """A seesaw (Seesaw's physics): a fighter's weight tips it toward their side up to its stops, a still fighter
        slides downhill, a landing kicks it, a fighter on an end that rises fast is launched straight up once, and
        attacks push it along the vertical part of their angle."""
        key = 0x8000
        events = []
        ops = self._seesaw_ops(events)
        state = self._seesaw()
        heavy = SbFighterSnapshot(gobj=1, x=80.0, y=3.0, grounded=True, floor_group=key, slot=0, port=0, weight=100.0)
        thetas = []
        for _ in range(240):
            events.clear()
            self._step(state, [heavy], ops)
            rot = [e for e in events if e[0] == "rot"]
            self.assertEqual(rot[-1][:4], ("rot", key, 0.0, 0.0))  # about its own centre
            thetas.append(rot[-1][4])
        self.assertLess(thetas[0], 0.0)  # clockwise: the right end goes down
        self.assertLess(min(thetas), math.radians(-24.9))
        self.assertGreaterEqual(min(thetas), math.radians(-25.0) - 1e-6)  # the stop
        # Off the plank it springs back toward level
        away = SbFighterSnapshot(gobj=1, x=0.0, y=200.0, grounded=False, slot=0, port=0, weight=100.0)
        for _ in range(600):
            events.clear()
            self._step(state, [away], ops)
        self.assertGreater([e for e in events if e[0] == "rot"][-1][4], thetas[-1])

        # Hanging from its ledge weighs on that end; hanging from somewhere else does not
        for x, y, tips in ((97.0, -16.0, -1.0), (-97.0, -16.0, 1.0), (160.0, -16.0, 0.0), (97.0, -120.0, 0.0)):
            state = self._seesaw()
            hang = SbFighterSnapshot(gobj=1, x=x, y=y, grounded=False, floor_group=-1, slot=0, port=0, weight=100.0,
                                     on_ledge=True, busy=True)
            events.clear()
            for _ in range(30):
                self._step(state, [hang], ops)
            tilt = [e for e in events if e[0] == "rot"][-1][4]
            self.assertTrue(tilt * tips > math.radians(1.0) if tips else tilt == 0.0, (x, y, tilt))

        # Standing still on the slope: slides downhill along the plank
        state = self._seesaw()
        still = SbFighterSnapshot(gobj=2, x=80.0, y=3.0, grounded=True, floor_group=key, slot=0, port=0, weight=100.0,
                                  idle=True)
        for _ in range(120):
            events.clear()
            self._step(state, [still], ops)
        slides = [e for e in events if e[0] == "slide"]
        self.assertEqual(len(slides), 1)
        self.assertGreater(slides[0][2], 0.0)  # right end low: to the right
        self.assertLess(slides[0][3], 0.0)     # and down

        # A heavy landing on the right end flings the left end up: the fighter there is launched straight up, once
        state = self._seesaw()
        rider = SbFighterSnapshot(gobj=3, x=-80.0, y=3.0, grounded=True, floor_group=key, slot=2, port=1, weight=80.0)
        lander = SbFighterSnapshot(gobj=4, x=80.0, y=12.0, grounded=False, slot=4, port=2, weight=120.0, vel_y=-6.0)
        hit = SbStageHit()
        self._step(state, [rider, lander], ops)
        self.assertFalse(self.lib.sb_seesaw_launch(state, 2, ctypes.byref(hit)))
        lander.grounded, lander.floor_group, lander.y, lander.vel_y = True, key, 3.0, 0.0
        launched = False
        for _ in range(5):
            self._step(state, [rider, lander], ops)
            if self.lib.sb_seesaw_launch(state, 2, ctypes.byref(hit)):
                launched = True
                break
        self.assertTrue(launched)
        self.assertEqual((hit.damage, hit.angle, hit.kbg), (1, 90, 100))
        self.assertTrue(40 <= hit.wdsk <= 110, hit.wdsk)
        self.assertFalse(self.lib.sb_seesaw_launch(state, 2, ctypes.byref(hit)))  # once
        self.assertFalse(self.lib.sb_seesaw_launch(state, 4, ctypes.byref(hit)))  # not the lander

        # A downward hit on the left half pushes the left end down (counter-clockwise)
        state = self._seesaw()
        atk = SbFighterSnapshot(gobj=5, x=-60.0, y=20.0, grounded=False, slot=0, port=0, weight=100.0, hitbox_count=1)
        atk.hitboxes[0] = SbHitboxSnapshot(x=-60.0, y=6.0, radius=5.0, prev_x=-60.0, prev_y=10.0, damage=14.0,
                                           angle=270, kbg=80, bkb=20, index=0)
        events.clear()
        self._step(state, [atk], ops)
        self.assertGreater([e for e in events if e[0] == "rot"][-1][4], 0.0)

        # Its stops follow "tilt"
        state = self._seesaw(tilt=10.0)
        for _ in range(240):
            events.clear()
            self._step(state, [heavy], ops)
        self.assertAlmostEqual([e for e in events if e[0] == "rot"][-1][4], math.radians(-10.0), places=4)

    def test_seesaw_hostile_values(self):
        """A shared stage's seesaw numbers and hostile fighter values never make it leave its stops or blow up."""
        for a, w in ((float("nan"), float("nan")), (1e30, 1e30), (-1e9, -5.0), (float("inf"), 0.0)):
            state = ctypes.create_string_buffer(16384)
            blob = pack_sbb2("X", [(SB_BH_SEESAW, 0xFF, 0x8000, 0x8000, 0xFFFF, float("nan"), 1e38, w, w, 1e30, a, a)],
                             [], title_card=False)
            self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 1)
            events = []
            ops = self._seesaw_ops(events)
            ft = SbFighterSnapshot(gobj=1, x=float("nan"), y=1e30, grounded=True, floor_group=0x8000, slot=200,
                                   port=200, hitbox_count=200, weight=float("inf"), vel_y=float("nan"), idle=True)
            for h in range(4):
                ft.hitboxes[h] = SbHitboxSnapshot(x=0.0, y=0.0, radius=float("inf"), prev_x=float("nan"),
                                                  prev_y=0.0, damage=1e30, angle=-99999, kbg=2**31 - 1, bkb=-5, index=9)
            for i in range(200):
                ft.grounded = bool(i % 2)
                self._step(state, [ft], ops)
            rots = [e for e in events if e[0] == "rot"]
            self.assertTrue(rots)
            for e in rots:
                self.assertTrue(math.isfinite(e[2]) and math.isfinite(e[3]) and abs(e[4]) <= math.radians(80) + 1e-6, e)
            for e in events:
                if e[0] == "slide":
                    self.assertTrue(math.isfinite(e[2]) and math.isfinite(e[3]), e)
            hit = SbStageHit()
            self.lib.sb_seesaw_launch(state, 255, ctypes.byref(hit))

    def test_seesaw_in_the_editor(self):
        """A seesaw loads and saves its tilt, is in the SBB2 table, needs the native module, and the live pool turns
        it about its centre by the angle the engine reached."""
        doc = {"name": "Tilt", "shapes": [
            {"kind": "slab", "solidity": "solid", "texture": "wood", "x": 0, "y": 0, "w": 180, "h": 6,
             "behaviour": {"type": "seesaw", "tilt": 20}},
            {"kind": "slab", "solidity": "solid", "texture": "wood", "x": 0, "y": 60, "w": 40, "h": 6,
             "behaviour": {"type": "seesaw"}},
        ]}
        path = os.path.join(self.tmp, "tilt.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "tilt_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual([s.get("behaviour") for s in saved["shapes"]],
                         [{"type": "seesaw", "tilt": 20.0}, {"type": "seesaw"}])
        bake.plan(saved, native=True)  # the baker reads what the game writes
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed, sbb, 4096), 0)
        self.assertEqual(struct.unpack_from(">H", sbb.raw, 6)[0], 2)
        kind, _fl, grp, jobj = struct.unpack_from(">BBHH", sbb.raw, 36)
        self.assertEqual((kind, grp, jobj), (SB_BH_SEESAW, 0x8000, 0x8000))

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, owners = {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda *a: None),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        live = SbPoolLive()
        live.angle[0] = -0.3
        live.angle[1] = float("nan")
        live.frame = 10
        nt = ctypes.c_uint16(0)
        nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
        plank = [boxes[i] for i in range(nb) if owners.get(i) == 0]
        self.assertTrue(plank)
        self.assertTrue(all(abs(b[4] - -0.3) < 1e-4 and abs(b[0]) < 1e-3 and abs(b[1]) < 1e-3 for b in plank), plank)
        other = [boxes[i] for i in range(nb) if owners.get(i) == 1]
        self.assertTrue(other and all(abs(b[4]) < 1e-6 for b in other))  # a broken angle is level

    def _bridge(self, planks=10):
        """Rope Bridge's bridge: planks 11 wide from x = -55, sagging 0.4 * i * (10 - i) at node i."""
        state = ctypes.create_string_buffer(16384)
        ents = []
        for k in range(planks):
            ya, yb = -0.4 * k * (planks - k), -0.4 * (k + 1) * (planks - k - 1)
            rot = math.atan2(yb - ya, 11.0)
            ents.append((SB_BH_BRIDGE, 0, 0x8000 + k, 0x8000 + k, 0, -55.0 + 11.0 * k + 5.5, (ya + yb) / 2,
                         math.hypot(11.0, yb - ya), 3.0, rot, 0.0, 0.0))
        ents.reverse()  # the engine orders them by x
        blob = pack_sbb2("Bridge", ents, [], title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), planks)
        return state

    def _bridge_ops(self, events):
        ops = self._pend_ops(events)
        ops.set_joint_offset = SbHostOps._fields_[2][1](lambda _c, j, dx, dy: events.append(("off", j, dx, dy)))
        ops.set_joint_hidden = SbHostOps._fields_[1][1](lambda _c, j, h: events.append(("hidden", j, bool(h))))
        ops.set_solid = SbHostOps._fields_[14][1](lambda _c, g, sol: events.append(("solid", g, bool(sol))))
        ops.play_sound = SbHostOps._fields_[15][1](lambda _c, sfx: events.append(("sound", sfx)))
        return ops

    def test_rope_bridge_physics(self):
        """A rope bridge (Rope Bridge's physics): at rest its planks stay as drawn; a fighter's weight dips the plank
        under them; a strong upward hit whips it up and launches a fighter standing there; too much weight snaps it,
        the snapped plank goes, the halves hang and drop their collision as they turn steep, and 6 s later they are
        reeled back in and everything returns."""
        events = []
        ops = self._bridge_ops(events)
        state = self._bridge()

        def offs():
            return {e[1]: (e[2], e[3]) for e in events if e[0] == "off"}

        empty = SbFighterSnapshot(gobj=9, x=0.0, y=300.0, grounded=False, slot=10, port=5)
        self._step(state, [empty], ops)
        self.assertTrue(all(abs(dx) < 1e-4 and abs(dy) < 1e-4 for dx, dy in offs().values()))
        self.assertEqual(len(offs()), 10)

        stand = SbFighterSnapshot(gobj=1, x=0.0, y=-10.0, grounded=True, floor_group=0x8005, slot=0, port=0, weight=100.0)
        for _ in range(120):
            events.clear()
            self._step(state, [stand], ops)
        o = offs()
        self.assertLess(o[0x8005][1], -2.0)               # under them it dips
        self.assertLess(o[0x8005][1], o[0x8001][1])        # more than near the cliff
        self.assertFalse([e for e in events if e[0] == "hidden"])

        # A strong upward hit on the plank whips it up under a fighter standing on it: launched straight up, once
        state = self._bridge()
        hitter = SbFighterSnapshot(gobj=2, x=-30.0, y=-5.0, grounded=False, slot=2, port=1, weight=100.0, hitbox_count=1)
        hitter.hitboxes[0] = SbHitboxSnapshot(x=-32.5, y=-7.0, radius=4.0, prev_x=-32.5, prev_y=-7.0, damage=100.0,
                                              angle=90, kbg=50, bkb=50, index=0)
        rider = SbFighterSnapshot(gobj=3, x=-32.5, y=-7.0, grounded=True, floor_group=0x8002, slot=4, port=2,
                                  weight=100.0)
        self._step(state, [hitter, rider], ops)
        hit = SbStageHit()
        self.assertTrue(self.lib.sb_seesaw_launch(state, 4, ctypes.byref(hit)))
        self.assertEqual((hit.damage, hit.angle, hit.kbg), (1, 90, 100))
        self.assertTrue(35 <= hit.wdsk <= 110, hit.wdsk)
        self.assertFalse(self.lib.sb_seesaw_launch(state, 4, ctypes.byref(hit)))

        # Four heavyweights in the middle snap it
        state = self._bridge()
        events.clear()
        crowd = [SbFighterSnapshot(gobj=10 + i, x=-2.0 + i, y=-10.0, grounded=True, floor_group=0x8004 + (i & 1),
                                   slot=2 * i, port=i, weight=400.0) for i in range(4)]
        snapped_at = None
        for f in range(120):
            self._step(state, crowd, ops)
            if any(e[0] == "hidden" and e[2] for e in events):
                snapped_at = f
                break
        self.assertIsNotNone(snapped_at)
        gone = [e[1] for e in events if e[0] == "hidden" and e[2]]
        self.assertEqual(len(gone), 1)
        self.assertIn(("solid", gone[0], False), events)
        self.assertIn(("sound", 0x56), events)
        # Hanging: the planks next to the cut turn steep and stop colliding
        events.clear()
        for _ in range(120):
            self._step(state, [empty], ops)
        self.assertTrue([e for e in events if e[0] == "solid" and not e[2]])
        # Then reeled back: the plank returns, everything collides again and sits where it was drawn
        events.clear()
        for _ in range(360):
            self._step(state, [empty], ops)
        self.assertIn(("hidden", gone[0], False), events)
        self.assertTrue(all(e[2] for e in events if e[0] == "solid"))
        events.clear()
        self._step(state, [empty], ops)
        self.assertTrue(all(abs(dx) < 1e-3 and abs(dy) < 1e-3 for dx, dy in offs().values()), offs())

    def _cannon_run(self, entries, script):
        """Steps a cannon table; script(frame) gives the fighter snapshots; returns the commands and sounds per frame."""
        state = ctypes.create_string_buffer(16384)
        blob = pack_sbb2("Seesaw", entries, [], title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), len(entries))
        log = []
        frame = [0]

        def command(_c, g, cmd):
            c = cmd.contents
            log.append((frame[0], g, c.flags, round(c.dx, 3), round(c.dy, 3), round(c.vx, 3), round(c.vy, 3),
                        c.facing, c.jumps))

        ops = SbHostOps(play_sound=SbHostOps._fields_[15][1](lambda _c, sfx: log.append((frame[0], "sound", sfx))),
                        command_fighter=SbHostOps._fields_[19][1](command))
        for f in range(1, 400):
            frame[0] = f
            fts = script(f)
            if fts is None:
                break
            arr = (SbFighterSnapshot * len(fts))(*fts)
            self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)
        return log

    def test_barrel_cannon_physics(self):
        """Seesaw's barrel cannon: an airborne fighter whose middle comes near it is caught (Fall), held 6 below its
        centre for `hold` frames with no speed, shot (one sound) on a fixed arc that reaches the apex after `flight`
        frames, then let go drifting toward the apex side with its double jump back; it can't be caught again for 60
        frames. Grounded or busy fighters aren't caught, and a hit ends a ride."""
        FC_FALL, FC_SHIFT, FC_VEL, FC_FACING, FC_JUMPS = 1, 2, 4, 8, 16
        cannon = (SB_BH_CANNON, 0, 0xFFFF, 0xFFFF, 20 | 40 << 8, -165.0, -75.0, 22.0, 26.0, 0.0, 140.0, 140.0)
        pos = {"x": -165.0, "y": -80.0}

        def fighter(**kw):
            base = dict(gobj=7, x=pos["x"], y=pos["y"], mid_y=pos["y"] + 8.0, grounded=False, floor_group=-1, slot=0,
                        port=0, facing=1.0)
            base.update(kw)
            return SbFighterSnapshot(**base)

        def follow(f):
            return [fighter()]

        log = self._cannon_run([cannon], follow)
        cmds = [e for e in log if e[1] == 7]
        first = cmds[0]
        self.assertEqual(first[0], 1)
        self.assertEqual(first[2] & (FC_FALL | FC_SHIFT | FC_VEL | FC_FACING), FC_FALL | FC_SHIFT | FC_VEL | FC_FACING)
        self.assertEqual((first[3], first[4]), (0.0, -1.0))  # to 6 below the centre (its feet were at -80)
        self.assertEqual((first[5], first[6]), (0.0, 0.0))
        self.assertEqual([e for e in log if e[1] == "sound" and e[0] <= 60], [(21, "sound", 0x5B)])  # after 20 held
        # the arc: from (-165, -81), apex (-25, 65) 40 frames later
        sx, sy, tx, ty, F = -165.0, -81.0, -25.0, 65.0, 40.0
        vx0, g = (tx - sx) / F, 2 * (ty - sy) / F ** 2
        vy0 = g * F
        for c in cmds:
            x, y = -165.0 + c[3], -80.0 + c[4]  # where it is sent (the snapshot stays put)
            n = c[0]
            k = max(0, n - 20)
            self.assertAlmostEqual(x, sx + vx0 * k, places=2)
            self.assertAlmostEqual(y, sy + vy0 * k - 0.5 * g * k * k, places=2)
            if n == 60:
                break
        last = [c for c in cmds if c[0] == 60][0]
        self.assertTrue(last[2] & FC_JUMPS)
        self.assertEqual(last[8], 1)
        self.assertEqual((last[5], last[6]), (0.6, 0.0))  # let go, drifting right (toward the apex)
        self.assertAlmostEqual(x, tx, places=2)
        self.assertAlmostEqual(y, ty, places=2)
        self.assertFalse([c for c in cmds if 60 < c[0] < 120])  # not caught again for 60 frames (it never moved)
        self.assertTrue([c for c in cmds if c[0] == 120])

        log = self._cannon_run([cannon], lambda f: [fighter(grounded=True)] if f < 5 else None)
        self.assertFalse(log)  # grounded: not caught
        log = self._cannon_run([cannon], lambda f: [fighter(busy=True)] if f < 5 else None)
        self.assertFalse(log)  # on a ledge, grabbed, reviving: not caught
        log = self._cannon_run([cannon], lambda f: [fighter(damaged=f >= 10)] if f < 30 else None)
        self.assertEqual(max(e[0] for e in log), 9)  # hit: the ride ends
        far = self._cannon_run([cannon], lambda f: [fighter(x=-120.0)] if f < 5 else None)
        self.assertFalse(far)
        # The barrel as drawn is what catches: touching any side of it, turned as it is, and nothing past 5 from it
        a = math.radians(-25.62)
        tilted = cannon[:9] + (a,) + cannon[10:]
        for ux, uy, half in ((1, 0, 11.0), (-1, 0, 11.0), (0, 1, 13.0), (0, -1, 13.0)):
            for gap, want in ((1.0, True), (12.0, False)):
                lx, ly = ux * (half + gap), uy * (half + gap)
                x, y = -165.0 + lx * math.cos(a) - ly * math.sin(a), -75.0 + lx * math.sin(a) + ly * math.cos(a)
                log = self._cannon_run([tilted], lambda f: [fighter(x=x, y=y, mid_y=y)] if f < 3 else None)
                self.assertEqual(bool(log), want, (ux, uy, gap))

    def test_barrel_cannon_hostile_values_and_editor(self):
        """Hostile cannon values stay finite and in range, two cannons never hold one fighter, and a cannon saves and
        loads its apex (world units), hold and flight, is in the SBB2 table, and round-trips through stagedoc."""
        for a, b, per in ((float("nan"), 1e38, 0xFFFF), (-1e30, float("inf"), 0), (0.0, -500.0, 1)):
            cannon = (SB_BH_CANNON, 0xFF, 0x8000, 0x8000, per, float("nan"), 1e38, 1e30, -5.0, 0.0, a, b)
            log = self._cannon_run([cannon, cannon], lambda f: [SbFighterSnapshot(
                gobj=1, x=float("nan") if f & 1 else 0.0, y=1e38, mid_y=0.0, slot=200, port=9)] if f < 200 else None)
            for e in log:
                if e[1] == 1:
                    self.assertTrue(all(math.isfinite(v) for v in e[3:8]))
        two = [(SB_BH_CANNON, 0, 0xFFFF, 0xFFFF, 0, 0.0, 0.0, 20.0, 20.0, 0.0, 0.0, 100.0)] * 2
        log = self._cannon_run(two, lambda f: [SbFighterSnapshot(gobj=3, x=0.0, y=-2.0, mid_y=0.0, slot=1)]
                               if f < 3 else None)
        self.assertEqual(len([e for e in log if e[0] == 1 and e[1] == 3]), 1)

        doc = {"name": "Barrels", "shapes": [
            {"kind": "box", "solidity": "deco", "texture": "wood", "x": -165, "y": -75, "w": 22, "h": 26,
             "behaviour": {"type": "cannon", "apex": [-25, 65], "hold": 20, "flight": 40}},
            {"kind": "box", "solidity": "deco", "texture": "wood", "x": 165, "y": -75, "w": 22, "h": 26,
             "behaviour": {"type": "cannon", "apex": [25, 65]}},
        ]}
        path = os.path.join(self.tmp, "barrels.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "barrels_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual([s.get("behaviour") for s in saved["shapes"]],
                         [{"type": "cannon", "apex": [-25.0, 65.0], "hold": 20, "flight": 40},
                          {"type": "cannon", "apex": [25.0, 65.0]}])
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed, sbb, 4096), 0)
        self.assertEqual(struct.unpack_from(">H", sbb.raw, 6)[0], 2)
        kind, per = struct.unpack_from(">BxxxxxH", sbb.raw, 36)
        self.assertEqual((kind, per), (SB_BH_CANNON, 20 | 40 << 8))
        self.assertEqual(stagedoc.unpack(stagedoc.pack(saved))["shapes"][0]["behaviour"],
                         {"type": "cannon", "apex": [-25.0, 65.0], "hold": 20, "flight": 40})
        with self.assertRaises(stagedoc.DocError):
            stagedoc.pack({"name": "x", "shapes": [dict(doc["shapes"][0], behaviour={"type": "cannon"})]})
        with self.assertRaises(stagedoc.DocError):
            stagedoc.pack({"name": "x", "shapes": [dict(doc["shapes"][0], behaviour={"type": "cannon", "apex": [0, 0],
                                                                                      "hold": 500})]})

    TOPPLE = (SB_BH_TOPPLE, 0, 0x8000, 0x8000, 120, 66.0, 18.0, 12.0, 60.0, 0.0, 30.0, 0.0)  # x 60..72, y -12..48

    def _topple_run(self, entries, script, frames=400):
        """Steps a topple table; script(frame) gives the fighters; returns events (frame first) and the state."""
        state = ctypes.create_string_buffer(16384)
        blob = pack_sbb2("Topple", entries, [], title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), len(entries))
        log, frame = [], [0]
        ev = lambda *a: log.append((frame[0],) + a)
        ops = self._pend_ops([])
        ops.set_joint_rotation = SbHostOps._fields_[9][1](lambda _c, j, px, py, th: ev("rot", j, round(px, 3), round(py, 3), th))
        ops.attacker_hit = SbHostOps._fields_[10][1](lambda _c, f, h, lag: ev("attacker", f, h, lag))
        ops.set_tint = SbHostOps._fields_[13][1](lambda _c, j, rgb: ev("tint", j, rgb))
        ops.set_solid = SbHostOps._fields_[14][1](lambda _c, g, on: ev("solid", g, bool(on)))
        ops.play_sound = SbHostOps._fields_[15][1](lambda _c, sfx: ev("sound", sfx))
        ops.set_counter = SbHostOps._fields_[17][1](lambda _c, j, v: ev("counter", j, v))
        ops.command_fighter = SbHostOps._fields_[19][1](lambda _c, g, cmd: ev("cmd", g, cmd.contents.flags))
        hit = SbStageHit()
        for f in range(1, frames + 1):
            frame[0] = f
            fts = script(f)
            arr = (SbFighterSnapshot * max(1, len(fts)))(*fts)
            self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)
            for slot in range(12):
                if self.lib.sb_seesaw_launch(state, slot, ctypes.byref(hit)):
                    ev("launch", slot, hit.angle, hit.wdsk)
        return log, state

    def test_topple_physics(self):
        """Topple Towers' pillar: hits damage it (a white count of the damage left under it, darker as it takes more, a
        crack at half), and at full damage it stops colliding, drops whoever stands on it, tips over about its foot
        (faster as it leans), launching anyone it sweeps through once, and lies solid a quarter turn over with a land
        sound and an amber count of the seconds until it rises; then, once nobody stands on it, it swings back up in
        75 frames and is solid and whole again."""
        key = 0x8000
        WHOLE, WHITE, AMBER = 0x8000, 0x4000, 0x2000
        hb = SbHitboxSnapshot(x=58.0, y=20.0, radius=4.0, prev_x=58.0, prev_y=20.0, damage=14.0, angle=40, kbg=80,
                              bkb=20, index=2)  # strength 14 + 2 + 4 = 20

        def attacker(f):
            a = SbFighterSnapshot(gobj=1, x=50.0, y=10.0, grounded=False, slot=0, port=0, hitbox_count=1)
            a.hitboxes[0] = hb
            return a

        stander = lambda: SbFighterSnapshot(gobj=2, x=66.0, y=48.0, grounded=True, floor_group=key, slot=2, port=1)
        swept = lambda: SbFighterSnapshot(gobj=3, x=20.0, y=0.0, grounded=True, floor_group=-1, slot=4, port=2)

        def script(f):
            fts = [swept()]
            if f in (1, 2, 17):
                fts.append(attacker(f))
            if f < 18:
                fts.append(stander())
            return fts

        log, _ = self._topple_run([self.TOPPLE], script)
        at = lambda kind: [e for e in log if e[1] == kind]
        self.assertEqual([e[0] for e in at("attacker")], [1, 17])  # 15 frames before the same fighter again
        self.assertEqual(at("attacker")[0][2:], (1, 2, 14))
        self.assertEqual([(e[0], e[3]) for e in at("counter")][:2], [(1, WHOLE | WHITE | 10), (17, 0)])
        self.assertEqual([e[0] for e in at("sound") if e[2] == 0x5A], [1])  # cracked at half
        self.assertLess(at("tint")[0][3] & 0xFF, 255)
        self.assertEqual(at("solid")[0][:4], (17, "solid", key, False))
        self.assertEqual(at("cmd"), [(17, "cmd", 2, 1)])  # the fighter on top falls with it
        rots = [e for e in at("rot") if e[0] >= 17]
        self.assertEqual(rots[0][3:5], (60.0, -12.0))  # about its bottom left corner
        down = [e[0] for e in at("solid") if e[3]][0]
        thetas = [e[5] for e in rots if e[0] < down]
        steps = [b - a for a, b in zip(thetas, thetas[1:])]
        self.assertTrue(all(0 < a < b for a, b in zip(steps, steps[1:])))  # it speeds up
        self.assertAlmostEqual(dict((e[0], e[5]) for e in rots)[down], math.pi / 2, places=5)
        self.assertIn((down, "sound", 0x5D), log)
        self.assertTrue(20 < down - 17 < 60, down)
        launches = at("launch")
        self.assertEqual(len(launches), 1)
        self.assertEqual(launches[0][2:4], (4, 90))
        self.assertTrue(50 <= launches[0][4] <= 120)
        counts = [e for e in at("counter") if e[0] >= down]
        self.assertEqual(counts[0][3], WHOLE | AMBER | 2)  # 120 frames: two seconds
        rise = [e[0] for e in at("solid") if not e[3] and e[0] > down][0]
        self.assertEqual(rise - down, 120)
        back = [e[0] for e in at("solid") if e[3] and e[0] > rise][0]
        self.assertEqual(back - rise, 75)
        self.assertEqual([e[5] for e in rots if e[0] == back][0], 0.0)
        self.assertEqual([e for e in at("counter") if e[0] == back][0][3], WHOLE | WHITE | 30)
        self.assertEqual([e for e in at("tint") if e[0] <= back][-1][3], 0)

        # Falling right: clockwise about its bottom right corner; someone standing on it keeps it down
        right = (SB_BH_TOPPLE, 1, key, key, 60, -66.0, 18.0, 12.0, 60.0, 0.0, 10.0, 0.0)
        hb.x = -58.0
        lie = lambda: SbFighterSnapshot(gobj=5, x=-30.0, y=0.0, grounded=True, floor_group=key, slot=6, port=3)
        log, _ = self._topple_run([right], lambda f: [attacker(f)] if f == 1 else [lie()], frames=300)
        rots = [e for e in log if e[1] == "rot"]
        self.assertEqual(rots[-1][3:5], (-60.0, -12.0))
        self.assertAlmostEqual(rots[-1][5], -math.pi / 2, places=5)
        self.assertEqual(len([e for e in log if e[1] == "solid"]), 2)  # off, then on as it lands: never rises

    def test_topple_hostile_values_and_editor(self):
        """Hostile topple values stay finite, and a topple saves and loads its damage and side, mirrors to fall the
        other way, is in the SBB2 table, round-trips through stagedoc, and the pool turns it about its foot and draws
        its whole-number counts in white or amber."""
        for a, per, w in ((float("nan"), 0xFFFF, float("nan")), (1e30, 0, 1e38), (-5.0, 1, -1.0)):
            bad = (SB_BH_TOPPLE, 0xFF, 0x8000, 0x8000, per, float("nan"), 1e38, w, w, 1e30, a, a)
            fts = lambda f: [SbFighterSnapshot(gobj=1, x=float("nan") if f & 1 else 0.0, y=1e38, slot=200, port=9,
                                               hitbox_count=9)]
            log, _ = self._topple_run([bad, bad], fts, frames=200)
            for e in log:
                if e[1] == "rot":
                    self.assertTrue(all(math.isfinite(v) for v in e[3:6]))
                    self.assertTrue(-1.6 < e[5] < 1.6)

        doc = {"name": "Towers", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": -66, "y": 18, "w": 12, "h": 60,
             "behaviour": {"type": "topple", "damage": 30, "falls": "right", "period": 1200}},
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": 66, "y": 18, "w": 12, "h": 60,
             "behaviour": {"type": "topple"}},
        ]}
        path = os.path.join(self.tmp, "towers.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "towers_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual([s.get("behaviour") for s in saved["shapes"]],
                         [{"type": "topple", "period": 1200, "damage": 30, "falls": "right"}, {"type": "topple"}])
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed, sbb, 4096), 0)
        self.assertEqual(struct.unpack_from(">BBxxxxH", sbb.raw, 36), (SB_BH_TOPPLE, 1, 1200))
        self.assertEqual(struct.unpack_from(">B", sbb.raw, 36 + 36 + 1)[0], 0)
        self.assertEqual(stagedoc.unpack(stagedoc.pack(saved))["shapes"][0]["behaviour"],
                         {"type": "topple", "period": 1200, "damage": 30, "falls": "right"})
        for bad in ({"type": "topple", "falls": "up"}, {"type": "topple", "damage": 1000},
                    {"type": "topple", "damage": 2.5}, {"type": "topple", "clockwise": True}):
            with self.assertRaises(stagedoc.DocError):
                stagedoc.pack({"name": "x", "shapes": [dict(doc["shapes"][0], behaviour=bad)]})

        # The pool: turned about its foot, with its counts
        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, owners, tris, tints = {}, {}, {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda c, i, x, y, sx, sy, r, v: tris.__setitem__(i, (x, y, sx, sy, r, v))),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        ops.set_slot_tint = SbLivePoolOps._fields_[10][1](lambda c, tri, i, rgb: tints.__setitem__((tri, i), rgb))
        live = SbPoolLive()

        def sync():
            for d in (boxes, owners, tris, tints):
                d.clear()
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
            return nb, nt.value

        self.lib.sb_editor_set_active(ed, False) if hasattr(self.lib, "sb_editor_set_active") else None
        live.angle[1] = math.pi / 2  # the right one lies to the left of its bottom left corner (60, -12)
        live.angle[0] = -math.pi / 2
        live.counter[1] = 0x8000 | 0x2000 | 7
        live.counter[0] = 0x8000 | 0x4000 | 25
        nb, nt = sync()
        r = [boxes[i] for i in range(nb) if owners.get(i) == 1][0]
        self.assertAlmostEqual(r[0], 30.0, places=3)
        self.assertAlmostEqual(r[1], -6.0, places=3)
        l = [boxes[i] for i in range(nb) if owners.get(i) == 0][0]
        self.assertAlmostEqual(l[0], -30.0, places=3)
        self.assertAlmostEqual(l[1], -6.0, places=3)
        amber = [i for (tri, i), rgb in tints.items() if tri and rgb == 0x01FFBE3C and tris[i][5]]
        white = [i for (tri, i), rgb in tints.items() if tri and rgb == 0x01F5F5F5 and tris[i][5]]
        self.assertEqual(len(amber), 2 * 3)  # "7": three segments, no point, no leading zero
        self.assertEqual(len(white), 2 * (5 + 5))  # "25"

    def _portal_run(self, entries, script, frames=60):
        state = ctypes.create_string_buffer(32768)
        blob = pack_sbb2("Portals", entries, [], title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), len(entries))
        log, frame = [], [0]

        def command(_c, g, cmd):
            c = cmd.contents
            log.append((frame[0], "cmd", g, c.flags, round(c.dx, 3), round(c.dy, 3), tuple(round(v, 3) for v in c.turn)))

        ops = SbHostOps(play_sound=SbHostOps._fields_[15][1](lambda _c, sfx: log.append((frame[0], "sound", sfx))),
                        set_joint_scale=SbHostOps._fields_[16][1](lambda _c, j, k: log.append((frame[0], "scale", j, k))),
                        command_fighter=SbHostOps._fields_[19][1](command))
        for f in range(1, frames + 1):
            frame[0] = f
            fts = script(f)
            arr = (SbFighterSnapshot * max(1, len(fts)))(*fts)
            self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)
        return log

    PORTALS = [
        (SB_BH_PORTAL, 0, 0x8000, 0x8000, 0, -98.0, -50.0, 44.0, 44.0, 0.0, 0.0, 0.0),        # A in: the left pit
        (SB_BH_PORTAL, 2, 0x8001, 0x8001, 0, 0.0, 100.0, 44.0, 44.0, 0.0, 0.0, 0.0),          # A out: exit only
        (SB_BH_PORTAL, 1, 0x8002, 0x8002, 0, -105.0, 25.0, 52.0, 52.0, -math.pi / 2, 1.0, 0.0),  # B left, mirrored
        (SB_BH_PORTAL, 1, 0x8003, 0x8003, 0, 105.0, 25.0, 52.0, 52.0, math.pi / 2, 1.0, 0.0),    # B right, mirrored
    ]

    def test_portal_physics(self):
        """Portal Gap's portals: a fighter whose body touches any part of a portal's face, from either side, comes out of
        its pair where it went in (kept inside the rim), speed and knockback turned to match and its double jump back:
        one sound, a pulse on both. It cannot go again until it has come clear of every portal and 12 frames passed. An
        exit-only portal sends nobody, and nobody busy, out of reach or put down somewhere else in one frame goes."""
        FC = 0x02 | 0x10 | 0x40 | 0x80  # shift, jumps, turn, refresh (a helpless fighter can act again)
        two_way = [e[:1] + (e[1] & 1,) + e[2:] for e in self.PORTALS]
        cmds = lambda log: [e for e in log if e[1] == "cmd"]
        at = lambda x, y, **kw: SbFighterSnapshot(**dict(dict(gobj=1, x=x, y=y, mid_y=y + 6.0, slot=0), **kw))
        # Falling into the pit portal: out of the top one, once, and on down out of it without going back
        def fall(f, pos=[0.0, 0.0]):
            if f == 1:
                pos[:] = [-90.0, -10.0]
            pos[1] -= 3.0
            return [at(pos[0], pos[1])]
        log = self._portal_run(two_way, fall, frames=20)
        first = cmds(log)[0]
        self.assertEqual((first[2], first[3], first[6]), (1, FC, (1.0, 0.0, 0.0, 1.0)))
        y = -10.0 - 3.0 * first[0]
        self.assertTrue(-28.0 <= y + 12.0 + 3.0 and y <= -28.0 + 3.0, y)  # its feet reach the rim (top at -28)
        self.assertLess(math.hypot(-90.0 + first[4] - 0.0, y + first[5] + 6.0 - 100.0), 22.0)  # inside the pair's face
        self.assertEqual(len(cmds(log)), 1)
        self.assertEqual([e for e in log if e[1] == "sound"], [(first[0], "sound", 0x6F)])
        pulses = [e for e in log if e[1] == "scale" and e[2] == 0x8000]
        self.assertAlmostEqual(pulses[0][3], 1.25, places=4)
        self.assertEqual(len([e for e in log if e[1] == "scale" and e[2] == 0x8001]), len(pulses))  # its pair too
        self.assertFalse([e for e in log if e[1] == "scale" and e[2] in (0x8002, 0x8003)])
        # Every portal, touched anywhere on its face from any side, sends to its pair
        for k, e in enumerate(two_way):
            q = two_way[k ^ 1]
            for deg in range(0, 360, 30):
                a = math.radians(deg)
                spot = lambda d: (e[5] + d * math.cos(a), e[6] - 6.0 + d * math.sin(a))
                log = self._portal_run(two_way, lambda f: [at(*spot(e[7] * 0.5 + 25.0 - 6.0 * f))], frames=6)
                got = cmds(log)
                self.assertEqual(len(got), 1, (k, deg))
                sx, sy = spot(e[7] * 0.5 + 25.0 - 6.0 * got[0][0])
                self.assertLessEqual(math.hypot(sx + got[0][4] - q[5], sy + got[0][5] + 6.0 - q[6]), q[7] * 0.5, (k, deg))
        # Flying left into the left side: out of the right side, still moving outward
        log = self._portal_run(two_way, lambda f: [at(-60.0 - 8.0 * f, 20.0, gobj=2, slot=3)], frames=3)
        self.assertEqual([e[6] for e in cmds(log)], [(-1.0, 0.0, 0.0, 1.0)])
        # It stays put in the pair until it has left it; then, and 12 frames on, it can go back
        seq = {f: (105.0, 19.0) if f < 40 or f > 45 else (60.0, 0.0) for f in range(1, 61)}
        self.assertEqual([e[0] for e in cmds(self._portal_run(two_way, lambda f: [at(*seq[f])], frames=60))], [1, 46])
        # An exit-only portal, a miss, a busy fighter, one moved there in one frame
        for entries, script in ((self.PORTALS, lambda f: [at(0.0, 110.0 - 5.0 * f)]),
                                (two_way, lambda f: [at(-60.0 - 8.0 * f, 60.0)]),
                                (two_way, lambda f: [at(-60.0 - 8.0 * f, 20.0, busy=True)])):
            self.assertFalse(cmds(self._portal_run(entries, script, frames=6)))

    def test_portal_hostile_values_and_editor(self):
        """Hostile portal values send nobody anywhere wild, a lone or too distant portal sends nobody, and a portal
        saves and loads its pair, mirror and exit, is in the SBB2 table, round-trips through stagedoc, and a round
        one turns in the pool."""
        for v in (float("nan"), 1e30, -1e30):
            bad = (SB_BH_PORTAL, 0xFF, 0x8000, 0x8000, 0xFFFF, v, v, v, v, v, v, v)
            log = self._portal_run([bad, bad, self.PORTALS[0]], lambda f: [SbFighterSnapshot(
                gobj=1, x=float("nan") if f & 1 else -90.0, y=-45.0 - f * 7.0, slot=200)], frames=10)
            for e in log:
                if e[1] == "cmd":
                    self.assertTrue(all(math.isfinite(x) for x in e[4:6] + e[6]))
                    self.assertTrue(abs(e[4]) <= 1000 and abs(e[5]) <= 1000)
        lone = [self.PORTALS[0]]
        far = [self.PORTALS[0], (SB_BH_PORTAL, 2, 0x8001, 0x8001, 0, 3000.0, 100.0, 44.0, 44.0, 0.0, 0.0, 0.0)]
        for entries in (lone, far):
            log = self._portal_run(entries, lambda f: [SbFighterSnapshot(gobj=1, x=-90.0, y=-45.0 - 7.0 * f, slot=0)],
                                   frames=3)
            self.assertFalse([e for e in log if e[1] == "cmd"])

        doc = {"name": "Portals", "shapes": [
            {"kind": "circle", "solidity": "deco", "texture": "lava", "x": -98, "y": -50, "w": 44, "h": 44,
             "behaviour": {"type": "portal", "pair": 0}},
            {"kind": "circle", "solidity": "deco", "texture": "lava", "x": 0, "y": 100, "w": 44, "h": 44,
             "behaviour": {"type": "portal", "pair": 0, "exit": True}},
            {"kind": "circle", "solidity": "deco", "texture": "water", "x": -105, "y": 25, "w": 52, "h": 52, "rot": -90,
             "behaviour": {"type": "portal", "pair": 1, "mirror": True}},
        ]}
        path = os.path.join(self.tmp, "portals.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "portals_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual([s.get("behaviour") for s in saved["shapes"]],
                         [{"type": "portal", "pair": 0}, {"type": "portal", "pair": 0, "exit": True},
                          {"type": "portal", "pair": 1, "mirror": True}])
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed, sbb, 4096), 0)
        self.assertEqual([struct.unpack_from(">BB", sbb.raw, 36 + 36 * k) for k in range(3)],
                         [(SB_BH_PORTAL, 0), (SB_BH_PORTAL, 2), (SB_BH_PORTAL, 1)])
        self.assertEqual([s["behaviour"] for s in stagedoc.unpack(stagedoc.pack(saved))["shapes"]],
                         [{"type": "portal", "pair": 0}, {"type": "portal", "pair": 0, "exit": True},
                          {"type": "portal", "pair": 1, "mirror": True}])
        for bad in ({"type": "portal", "pair": 8}, {"type": "portal", "pair": 1.5}, {"type": "portal", "clockwise": True}):
            with self.assertRaises(stagedoc.DocError):
                stagedoc.pack({"name": "x", "shapes": [dict(doc["shapes"][0], behaviour=bad)]})

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        rots, owners = {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda *a: None), SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda c, i, x, y, sx, sy, r, v: rots.__setitem__(i, r) if v else None),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        live = SbPoolLive()

        def turned(frame):
            rots.clear()
            live.frame = frame
            nt = ctypes.c_uint16(0)
            self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
            return sorted(rots.values())

        self.lib.sb_editor_set_active(ed, False) if hasattr(self.lib, "sb_editor_set_active") else None
        self.assertNotEqual(turned(0), turned(10))  # its fill turns with the frame

    VINE = (SB_BH_VINE, 0, 0x8000, 0x8000, 0, 0.0, 79.0, 2.0, 66.0, 0.0, 0.0, 0.0)  # hangs from (0, 112), 66 long

    def _vine_run(self, entries, script, frames=60):
        state = ctypes.create_string_buffer(32768)
        blob = pack_sbb2("Vines", entries, [], title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), len(entries))
        log, frame = [], [0]

        def command(_c, g, cmd):
            c = cmd.contents
            log.append((frame[0], "cmd", g, c.flags, round(c.dx, 3), round(c.dy, 3), round(c.vx, 4), round(c.vy, 4)))

        ops = SbHostOps(set_joint_rotation=SbHostOps._fields_[9][1](
                            lambda _c, j, px, py, th: log.append((frame[0], "rot", j, round(px, 3), round(py, 3), th))),
                        attacker_hit=SbHostOps._fields_[10][1](lambda _c, f, h, lag: log.append((frame[0], "atk", f, lag))),
                        command_fighter=SbHostOps._fields_[19][1](command))
        for f in range(1, frames + 1):
            frame[0] = f
            fts = script(f)
            arr = (SbFighterSnapshot * max(1, len(fts)))(*fts)
            self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)
        return log

    def test_vine_physics(self):
        """Vine Swing's vines: shield held in the air with a hand near a vine grabs it where the hand is (Fall, moved
        so its middle is on the vine, jumps back to one); the rider is held along the swinging vine with its swing speed
        each frame and pumps it with the stick; a jump off adds most of the swing and a boost, stick down drops with
        the swing, a hit lets go; it can't grab again for 20 frames. Attacks push a vine, and an empty vine swings
        back toward hanging."""
        FALL, SHIFT, VEL, JUMPS, ADDVEL, LEAN = 0x01, 0x02, 0x04, 0x10, 0x100, 0x1000
        L, X = 0x40, 0x400
        MS_JUMPF, MS_JUMPAERIALF, MS_FALL = 0x19, 0x1B, 0x1D
        pos = {"x": 3.0, "y": 50.0}

        def rider(f, motion=MS_FALL, **kw):
            base = dict(gobj=7, x=pos["x"], y=pos["y"], mid_y=pos["y"] + 8.0, grounded=False, slot=0, motion=motion,
                        vel_x=2.0, facing=1.0)
            base.update(kw)
            return SbFighterSnapshot(**base)

        log = self._vine_run([self.VINE], lambda f: [rider(f, MS_JUMPF if f == 1 else MS_FALL, held=L if f == 1 else 0,
                                                            stick_x=1.0 if f > 1 else 0.0)], frames=40)
        cmds = [e for e in log if e[1] == "cmd"]
        self.assertEqual(cmds[0][:4], (1, "cmd", 7, FALL | SHIFT | VEL | JUMPS | LEAN))
        self.assertTrue(all(c[3] == SHIFT | VEL | LEAN for c in cmds[1:]))
        thetas = [e[5] for e in log if e[1] == "rot"]
        self.assertGreater(thetas[5], 0.0)  # swung right by its speed and the stick
        self.assertGreater(thetas[-1], thetas[5])
        self.assertTrue(all(abs(t) <= math.radians(75) + 1e-6 for t in thetas))
        # Held on the vine as drawn that frame: its middle 54 from the pivot, its feet 8 further along the vine, once the
        # game has moved it by the speed it was given
        for c, t in list(zip(cmds, thetas))[1:]:
            self.assertAlmostEqual(pos["x"] + c[4] + c[6], 62.0 * math.sin(t), places=2)
            self.assertAlmostEqual(pos["y"] + c[5] + c[7], 112.0 - 62.0 * math.cos(t), places=2)
        self.assertTrue(all(math.hypot(c[6], c[7]) <= 2.0 * 62.0 / 54.0 + 0.01 for c in cmds))  # no faster than 2 at its middle
        # Pumped for ten seconds with the swing it still leaves gently
        stick = lambda f: 1.0 if (f // 90) % 2 == 0 else -1.0
        long = self._vine_run([self.VINE], lambda f: [rider(f, MS_JUMPF if f == 1 else MS_JUMPAERIALF if f == 600 else MS_FALL,
                                                             held=L if f == 1 else 0, stick_x=stick(f))], frames=600)
        off = [e for e in long if e[1] == "cmd" and e[0] == 600][0]
        self.assertLessEqual(math.hypot(off[6], off[7] - 0.4), 1.2 + 0.01)

        # A jump off keeps most of the swing, with a boost and the double jump back; no regrab for 20 frames
        log = self._vine_run([self.VINE], lambda f: [rider(f, MS_JUMPF if f == 1 else MS_JUMPAERIALF if f == 6 else MS_FALL,
                                                            held=L)], frames=30)
        off = [e for e in log if e[1] == "cmd" and e[0] == 6][0]
        self.assertEqual(off[3], ADDVEL | JUMPS)
        self.assertGreater(off[6], 0.0)
        self.assertGreater(off[7], 0.35)
        regrab = [e[0] for e in log if e[1] == "cmd" and e[3] & FALL]
        self.assertEqual(regrab[0], 1)
        self.assertTrue(all(f >= 26 for f in regrab[1:]))  # held L in Fall all along: not back for 20 frames
        # Stick down drops with the swing; a hit lets go with no command
        log = self._vine_run([self.VINE], lambda f: [rider(f, MS_JUMPF if f == 1 else MS_FALL, held=L if f == 1 else 0,
                                                            stick_y=-1.0 if f == 4 else 0.0)], frames=5)
        self.assertEqual([e[3] for e in log if e[1] == "cmd" and e[0] == 4], [VEL | LEAN])
        self.assertFalse([e for e in log if e[1] == "cmd" and e[0] == 5])
        log = self._vine_run([self.VINE], lambda f: [rider(f, MS_JUMPF if f == 1 else MS_FALL, held=L if f == 1 else 0,
                                                            damaged=f == 4)], frames=5)
        self.assertFalse([e for e in log if e[1] == "cmd" and e[0] >= 4])
        # Nobody grabs on the ground, without shield, or out of reach
        for kw in (dict(grounded=True, held=L), dict(held=0), dict(x=20.0, held=L)):
            log = self._vine_run([self.VINE], lambda f: [rider(f, MS_JUMPF, **kw)], frames=3)
            self.assertFalse([e for e in log if e[1] == "cmd"])

        # An attack pushes it the way the attacker faces, with the hit sound (no hitlag)
        atk = SbFighterSnapshot(gobj=9, x=-10.0, y=60.0, grounded=False, slot=2, facing=-1.0, hitbox_count=1)
        atk.hitboxes[0] = SbHitboxSnapshot(x=1.0, y=70.0, radius=3.0, damage=12.0, angle=40, kbg=60, bkb=30, index=1)
        log = self._vine_run([self.VINE], lambda f: [atk] if f == 1 else [], frames=3)
        self.assertEqual([e for e in log if e[1] == "atk"], [(1, "atk", 9, 0)])
        self.assertLess([e[5] for e in log if e[1] == "rot"][0], 0.0)
        # Drawn swung out, an empty vine swings back through hanging
        out = (SB_BH_VINE, 0, 0x8000, 0x8000, 0, 16.5, 83.42, 2.0, 66.0, math.radians(30), 0.0, 0.0)
        log = self._vine_run([out], lambda f: [], frames=60)
        rots = [e for e in log if e[1] == "rot"]
        self.assertAlmostEqual(rots[0][3], 0.0, places=1)  # its pivot: the top of the drawn vine
        self.assertAlmostEqual(rots[0][4], 112.0, places=1)
        self.assertLess(min(e[5] for e in rots), -math.radians(30) + 0.05)  # relative to as drawn: back past hanging

    def test_vine_hostile_values_and_editor(self):
        """Hostile vine values keep every command finite and within the host's limits, and a vine saves and loads, is
        in the SBB2 table and round-trips through stagedoc."""
        for v in (float("nan"), 1e30, -1e30):
            bad = (SB_BH_VINE, 0xFF, 0x8000, 0x8000, 0xFFFF, v, v, v, v, v, v, v)
            log = self._vine_run([bad, self.VINE], lambda f: [SbFighterSnapshot(
                gobj=1, x=float("nan") if f & 1 else 1.0, y=60.0, mid_y=v, vel_x=v, vel_y=v, stick_x=v, stick_y=v,
                slot=200, motion=0x19 if f < 3 else 0x1D, held=0xFFFFFFFF)], frames=30)
            for e in log:
                if e[1] == "cmd":
                    self.assertTrue(all(math.isfinite(x) for x in e[4:8]))
                    self.assertTrue(abs(e[4]) <= 1000 and abs(e[5]) <= 1000 and abs(e[6]) <= 20 and abs(e[7]) <= 20)
                if e[1] == "rot":
                    self.assertTrue(math.isfinite(e[5]))
        doc = {"name": "Vines", "shapes": [
            {"kind": "box", "solidity": "deco", "texture": "grass", "x": -16, "y": 79, "w": 2, "h": 66,
             "behaviour": {"type": "vine"}}]}
        path = os.path.join(self.tmp, "vines.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "vines_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["shapes"][0]["behaviour"], {"type": "vine"})
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed, sbb, 4096), 0)
        self.assertEqual(struct.unpack_from(">B", sbb.raw, 36)[0], SB_BH_VINE)
        self.assertEqual(stagedoc.unpack(stagedoc.pack(saved))["shapes"][0]["behaviour"], {"type": "vine"})

    LOG = (SB_BH_LOG, 0, 0x8000, 0x8000, 0, 0.0, -38.0, 112.0, 112.0, 0.0, 0.0, 0.0)  # radius 56, top at 18

    def _log_run(self, script, frames=120, entries=None):
        state = ctypes.create_string_buffer(32768)
        blob = pack_sbb2("Log", entries or [self.LOG], [], title_card=False)
        self.lib.sb_load_table(state, blob, len(blob))
        log, frame = [], [0]
        ops = SbHostOps(
            set_joint_offset=SbHostOps._fields_[2][1](lambda _c, j, dx, dy: log.append((frame[0], "off", dx, dy))),
            apply_conveyor=SbHostOps._fields_[4][1](lambda _c, g, dx, dy: log.append((frame[0], "carry", g, dx, dy))),
            set_joint_rotation=SbHostOps._fields_[9][1](lambda _c, j, px, py, th: log.append((frame[0], "rot", px, py, th))),
            attacker_hit=SbHostOps._fields_[10][1](lambda _c, g, h, lag: log.append((frame[0], "atk", g, lag))))
        for f in range(1, frames + 1):
            frame[0] = f
            fts = script(f)
            arr = (SbFighterSnapshot * max(1, len(fts)))(*fts)
            self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)
        return log

    def test_log_physics(self):
        """Log Roll's drum: running right on it spins its top left and carries the runner back, it keeps its spin and
        loses it to friction, it sinks under weight and bobs on a swell, a landing kicks it down, and a hit turns it by
        its torque about the centre."""
        key = 0x8000
        runner = lambda f: SbFighterSnapshot(gobj=1, x=10.0, y=18.0, grounded=True, floor_group=key, slot=0, weight=100.0,
                                             vel_x=1.5 if f <= 60 else 0.0)
        log = self._log_run(lambda f: [runner(f)], frames=200)
        carry = {e[0]: e[3] for e in log if e[1] == "carry"}
        self.assertLess(carry[60], -0.5)  # carried left, against the run
        self.assertTrue(all(abs(carry[f]) <= 2.56 + 1e-6 for f in carry))
        self.assertLess(abs(carry[200]), abs(carry[60]) * 0.2)  # friction once the running stops
        rots = [e for e in log if e[1] == "rot"]
        self.assertGreater(rots[59][4], 0.0)  # the top moving left is a counter-clockwise turn
        dips = [e[3] for e in log if e[1] == "off"]
        self.assertLess(min(dips), -2.0)  # weighed down
        self.assertTrue(all(-9.0 - 1e-6 <= d <= 4.0 + 1e-6 for d in dips))
        self.assertAlmostEqual(rots[0][3], -38.0 + dips[0], places=4)  # turns about its bobbing centre

        empty = self._log_run(lambda f: [], frames=240)
        bob = [e[3] for e in empty if e[1] == "off"]
        self.assertGreater(max(bob), 0.5)  # the swell lifts it
        self.assertLess(min(bob), -0.5)
        self.assertFalse([e for e in empty if e[1] == "carry"])

        # A landing kicks it down harder than standing still
        def lander(f):
            air = f < 10
            return [SbFighterSnapshot(gobj=2, x=0.0, y=30.0 if air else 18.0, grounded=not air, floor_group=-1 if air else key,
                                      slot=1, weight=100.0, vel_y=-3.0 if air else 0.0)]
        stand = lambda f: [SbFighterSnapshot(gobj=2, x=0.0, y=18.0, grounded=True, floor_group=key, slot=1, weight=100.0)]
        landed = [e[3] for e in self._log_run(lander, frames=20) if e[1] == "off"]
        stood = [e[3] for e in self._log_run(stand, frames=20) if e[1] == "off"]
        self.assertLess(landed[12] - landed[9], stood[12] - stood[9])

        # A sideways hit on its top pushes the top that way, with the hit sound and no hitlag
        atk = SbFighterSnapshot(gobj=3, x=-10.0, y=18.0, grounded=False, slot=2, facing=1.0, hitbox_count=1)
        atk.hitboxes[0] = SbHitboxSnapshot(x=0.0, y=18.0, radius=4.0, damage=12.0, angle=0, kbg=60, bkb=30, index=0)
        log = self._log_run(lambda f: [atk] if f == 1 else [], frames=3)
        self.assertEqual([e for e in log if e[1] == "atk"], [(1, "atk", 3, 0)])
        self.assertLess([e[4] for e in log if e[1] == "rot"][0], 0.0)  # the top moving right: clockwise

    def test_log_hostile_values_and_editor(self):
        """Hostile log values stay finite and within its limits, and a log saves, loads and round-trips."""
        for v in (float("nan"), 1e30, -1e30, 0.0):
            bad = (SB_BH_LOG, 0xFF, 0x8000, 0x8000, 0xFFFF, v, v, v, v, v, v, v)
            def fts(f, v=v):
                a = SbFighterSnapshot(gobj=1, x=v, y=v, grounded=f & 1 == 1, floor_group=0x8000, slot=200, weight=v,
                                      vel_x=v, vel_y=v, facing=v, hitbox_count=1)
                a.hitboxes[0] = SbHitboxSnapshot(x=v, y=v, radius=v, damage=v, angle=361, kbg=999999, bkb=-5, index=9)
                return [a]
            for e in self._log_run(fts, frames=40, entries=[bad]):
                if e[1] != "atk":
                    self.assertTrue(all(math.isfinite(x) for x in e[2:] if isinstance(x, float)), e)
                if e[1] == "carry":
                    self.assertLessEqual(abs(e[3]), 2.56 + 1e-6)
        doc = {"name": "Log", "shapes": [{"kind": "circle", "solidity": "solid", "texture": "wood", "x": 0, "y": -38,
                                          "w": 112, "h": 112, "behaviour": {"type": "log"}}]}
        path = os.path.join(self.tmp, "log.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "log_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["shapes"][0]["behaviour"], {"type": "log"})
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed, sbb, 4096), 0)
        self.assertEqual(struct.unpack_from(">B", sbb.raw, 36)[0], SB_BH_LOG)
        self.assertEqual(stagedoc.unpack(stagedoc.pack(saved))["shapes"][0]["behaviour"], {"type": "log"})

    SAND = [(SB_BH_SAND, 0, 0x8000 + k, 0x8000 + k, 0, -41.25 + 7.5 * k, -1.5, 7.5, 3.0, 0.0, 0.0, 0.0) for k in range(12)]

    def _sand_run(self, script, frames=60, entries=None):
        state = ctypes.create_string_buffer(65536)
        self._sand_y = {}  # each segment's sink, so a scripted fighter can stand on it
        blob = pack_sbb2("Sand", entries or self.SAND, [], title_card=False)
        self.lib.sb_load_table(state, blob, len(blob))
        log, frame = [], [0]

        def command(_c, g, cmd):
            c = cmd.contents
            log.append((frame[0], "cmd", g, c.flags, round(c.dx, 3), round(c.scale, 4), c.facing))

        ops = SbHostOps(
            set_joint_offset=SbHostOps._fields_[2][1](lambda _c, j, dx, dy: (log.append((frame[0], "off", j, dx, dy)),
                                                                             self._sand_y.__setitem__(j, dy))),
            set_joint_rotation=SbHostOps._fields_[9][1](lambda _c, j, px, py, th: log.append((frame[0], "rot", j, th))),
            set_joint_scale=SbHostOps._fields_[16][1](lambda _c, j, k: log.append((frame[0], "scale", j, k))),
            command_fighter=SbHostOps._fields_[19][1](command))
        for f in range(1, frames + 1):
            frame[0] = f
            fts = script(f)
            arr = (SbFighterSnapshot * max(1, len(fts)))(*fts)
            self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)
        return log

    def test_sand_physics(self):
        """Quicksand Pit's sand: standing on it sinks it under weight into a bowl and slows the fighter more the
        deeper it is; after 75 frames standing there it is stuck (held where it stands, no ground speed) for 120 frames
        or until hit, then immune; a jump off it loses part of it; knocked down on it, it is buried, and its facing is
        put back when it comes out. Where nobody stands the sand rises back level."""
        SHIFT, SLOW, FACING, BURY, MODEL = 0x02, 0x20, 0x08, 0x200, 0x400
        WAIT, JUMPF, DOWNBOUNDU, BURYWAIT, BURYJUMP = 0x0E, 0x19, 0xB7, 0x127, 0x128
        stand = lambda f, **kw: SbFighterSnapshot(**dict(dict(gobj=1, x=1.0 + (0.4 if f % 2 else 0.0), y=self._sand_y.get(0x8006, 0.0),
                                                               grounded=True,
                                                               floor_group=0x8006, slot=0, weight=100.0, motion=WAIT,
                                                               facing=-1.0), **kw))
        log = self._sand_run(lambda f: [stand(f)], frames=400)
        slows = {e[0]: e[5] for e in log if e[1] == "cmd" and e[3] == SLOW}
        self.assertAlmostEqual(slows[1], 0.86, places=3)
        self.assertLess(slows[60], slows[1])  # deeper, slower
        stuck = [e for e in log if e[1] == "cmd" and e[3] == SHIFT | SLOW]
        self.assertEqual(stuck[0][0], 76)  # 75 frames, then stuck
        self.assertEqual(stuck[0][5], 0.0)  # no ground speed
        self.assertEqual((stuck[0][4], stuck[1][4]), (0.4, 0.0))  # held where it was caught (frame 75 at x 1.4)
        self.assertEqual(len(stuck), 120)
        self.assertFalse([e for e in log if e[1] == "cmd" and e[3] & SHIFT and e[0] > 196])  # then immune for 240
        offs = [e for e in log if e[1] == "off" and e[2] == 0x8006 and e[0] == 60][0]
        self.assertLess(offs[4], -3.0)  # sunk under it
        edge = [e for e in log if e[1] == "off" and e[2] == 0x8000 and e[0] == 60][0]
        self.assertGreater(edge[4], offs[4])  # a bowl: the ends pinned

        # A hit frees it at once
        log = self._sand_run(lambda f: [stand(f, damaged=f >= 90)], frames=100)
        self.assertEqual(max(e[0] for e in log if e[1] == "cmd" and e[3] == SHIFT | SLOW), 89)
        # A jump off the sand loses part of it
        hop = lambda f: [stand(f) if f < 30 else stand(f, grounded=False, floor_group=-1, y=3.0, motion=JUMPF, vel_y=3.0)]
        jump = [e for e in self._sand_run(hop, frames=30) if e[1] == "cmd" and e[0] == 30]
        self.assertEqual(jump[0][3], SLOW)
        self.assertTrue(0.55 < jump[0][5] < 1.0)
        # Knocked down on it: buried, then its facing (left) put back on the way out
        motions = {1: DOWNBOUNDU, 2: 0x126, 3: BURYWAIT, 4: BURYWAIT, 5: BURYJUMP, 6: JUMPF}
        log = self._sand_run(lambda f: [stand(f, motion=motions.get(f, JUMPF), facing=-1.0 if f == 1 else 1.0,
                                              grounded=f < 6)], frames=7)
        cmds = [(e[0], e[3], e[6]) for e in log if e[1] == "cmd" and e[3] != SLOW]
        self.assertEqual(cmds, [(1, BURY, -1.0), (5, FACING | MODEL, -1.0), (6, FACING | MODEL, -1.0)])
        # Off the sand it rises back
        log = self._sand_run(lambda f: [stand(f) if f < 60 else stand(f, x=200.0, floor_group=-1)], frames=700)
        back = [e for e in log if e[1] == "off" and e[2] == 0x8006 and e[0] == 700][0]
        self.assertAlmostEqual(back[4], 0.0, places=3)

    def test_sand_hostile_values_and_editor(self):
        """Hostile sand values keep every command finite and in range, and sand saves, loads and round-trips."""
        for v in (float("nan"), 1e30, -1e30):
            bad = [(SB_BH_SAND, 0xFF, 0x8000 + k, 0x8000 + k, 0xFFFF, v if k % 2 else 0.0, v, v, v, v, v, v)
                   for k in range(20)]
            log = self._sand_run(lambda f: [SbFighterSnapshot(gobj=1, x=v if f % 3 else 0.0, y=v, grounded=True,
                                                              floor_group=0x8001, slot=200, weight=v, vel_y=v, motion=f * 7,
                                                              facing=v)], frames=150, entries=bad)
            for e in log:
                if e[1] == "cmd":
                    self.assertTrue(math.isfinite(e[4]) and abs(e[4]) <= 1000 and 0.0 <= e[5] <= 1.0)
                elif e[1] in ("off", "rot", "scale"):
                    self.assertTrue(all(math.isfinite(x) for x in e[3:]))
        doc = {"name": "Sand", "shapes": [{"kind": "slab", "solidity": "above", "texture": "sand", "x": -3.75 + 7.5 * k,
                                           "y": -1.5, "w": 7.5, "h": 3, "behaviour": {"type": "sand", "pit": k // 2}}
                                          for k in range(4)]}
        path = os.path.join(self.tmp, "sand.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "sand_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual([s["behaviour"] for s in saved["shapes"]],
                         [{"type": "sand"}, {"type": "sand"}, {"type": "sand", "pit": 1}, {"type": "sand", "pit": 1}])
        self.assertEqual([s["behaviour"] for s in stagedoc.unpack(stagedoc.pack(saved))["shapes"]],
                         [{"type": "sand"}, {"type": "sand"}, {"type": "sand", "pit": 1}, {"type": "sand", "pit": 1}])
        with self.assertRaises(stagedoc.DocError):
            stagedoc.pack({"name": "x", "shapes": [dict(doc["shapes"][0], behaviour={"type": "sand", "pit": 2})]})

    # Crater Field: ten 8-wide segments from x -40 to 40, top at 0, 60 deep; the switch over the middle.
    CRATER = [(SB_BH_CRATER, 0, 0x8000 + k, 0x8000 + k, 0, -36.0 + 8.0 * k, -30.0, 8.0, 60.0, 0.0, 0.0, 0.0)
              for k in range(10)] + [(SB_BH_CRATER, 1, 0x8040, 0x8040, 0, 0.0, 54.5, 10.0, 9.0, 0.0, 0.0, 0.0)]

    def _nodes(self, state, sand=False):
        """(x, height, depth) of every node of the crater field or the first quicksand pit."""
        o = (ctypes.c_float * 3)()
        n = self.lib.sb_test_node(state, int(sand), 0, o)
        out = []
        for i in range(n + 1 if n else 0):
            self.lib.sb_test_node(state, int(sand), i, o)
            out.append(tuple(o))
        return out

    def _dug(self, log, frame):
        return next(e[2] for e in log if e[0] == frame and e[1] == "nodes")

    def _crater_run(self, script, frames=60, entries=None, drop=True):
        state = ctypes.create_string_buffer(65536)
        blob = pack_sbb2("Crater", entries or self.CRATER, [], title_card=False)
        self.lib.sb_load_table(state, blob, len(blob))
        log, frame = [], [0]
        F = dict(SbHostOps._fields_)

        def command(_c, g, cmd):
            c = cmd.contents
            log.append((frame[0], "cmd", g, c.flags, round(c.dx, 3), round(c.dy, 3), round(c.vy, 3)))

        def spawn(_c, kind, x, y, vy):
            log.append((frame[0], "drop", kind, x, y, vy))
            return 1

        cbs = dict(
            set_group_enabled=F["set_group_enabled"](lambda _c, g, on: log.append((frame[0], "group", g, on))),
            set_joint_hidden=F["set_joint_hidden"](lambda _c, j, h: log.append((frame[0], "hide", j, h))),
            set_joint_offset=F["set_joint_offset"](lambda _c, j, dx, dy: log.append((frame[0], "off", j, dx, dy))),
            set_tint=F["set_tint"](lambda _c, j, rgb: log.append((frame[0], "tint", j, rgb))),
            attacker_hit=F["attacker_hit"](lambda _c, g, h, lag: log.append((frame[0], "hit", g, h, lag))),
            command_fighter=F["command_fighter"](command))
        if drop:
            cbs["spawn_drop"] = F["spawn_drop"](spawn)
        ops = SbHostOps(**cbs)
        for f in range(1, frames + 1):
            frame[0] = f
            fts = script(f)
            arr = (SbFighterSnapshot * max(1, len(fts)))(*fts)
            self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)
            log.append((f, "nodes", self._nodes(state)))
        return log

    @staticmethod
    def _crater_fighter(x=0.0, y=0.0, hit=None, **kw):
        ft = SbFighterSnapshot(**dict(dict(gobj=1, x=x, y=y, grounded=True, floor_group=-1, slot=0, weight=100.0,
                                           facing=1.0), **kw))
        if hit:
            ft.hitbox_count = 1
            ft.hitboxes[0] = SbHitboxSnapshot(**hit)
        return ft

    def test_crater_digs(self):
        """Crater Field's ground: cut into thin segments whatever it is drawn with, it dents where a fighter jumps or
        lands; a downward attack that touches it digs a bowl (strength x 0.5 deep, at most 24), the ground sinks toward
        it at 2 a frame, and the fighter's attacks don't dig again for 20 frames; upward, Sakurai-angle and weak attacks
        dig nothing; a hard landing digs by weight x speed^2. Only the surface near it moves, in small steps, and 4 of
        the field are always left."""
        spike = dict(x=0.0, y=-20.0, radius=3.0, damage=14.0, angle=270, kbg=0, bkb=0, index=2)  # reaches down
        stand = lambda f, **kw: [self._crater_fighter(**kw)]
        log = self._crater_run(lambda f: stand(f, hit=spike if f <= 30 else None), frames=30)
        hits = [e for e in log if e[1] == "hit"]
        self.assertEqual([(e[0], e[3], e[4]) for e in hits], [(1, 2, 0), (21, 2, 0)])  # its sound, then 20 frames
        nodes = self._dug(log, 20)
        self.assertGreaterEqual(len(nodes), 31)  # the 10 shapes cut into three each
        self.assertAlmostEqual(max(d for _, _, d in self._dug(log, 1)), 2.0, places=4)
        deep = max(nodes, key=lambda nd: nd[2])
        self.assertAlmostEqual(deep[0], 0.0, places=4)
        self.assertAlmostEqual(deep[2], 7.0, places=4)
        self.assertTrue(all(d == 0.0 for x, _, d in nodes if abs(x) > 14.0 + 0.6 * 7.0))  # the rest holds still
        self.assertTrue(all(abs(a[2] - b[2]) < 1.6 for a, b in zip(nodes, nodes[1:])))  # smooth
        for hb in (dict(spike, angle=90), dict(spike, angle=361), dict(spike, damage=7.0)):
            log = self._crater_run(lambda f: stand(f, hit=hb), frames=10)
            self.assertFalse([e for e in log if e[1] == "hit"])
            self.assertTrue(all(d == 0.0 for _, _, d in self._dug(log, 10)))
        # A jump dents it where it was, gently; walking off or being hit up does not
        def hop(f, **kw):
            return stand(f, x=-20.0) if f < 5 else stand(f, x=-20.0, y=2.0 * (f - 4), grounded=False, vel_y=2.0, **kw)
        nodes = self._dug(self._crater_run(hop, frames=12), 12)
        self.assertAlmostEqual(max(d for _, _, d in nodes), 1.6, delta=0.1)
        self.assertTrue(all(d == 0.0 for x, _, d in nodes if abs(x + 20.0) >= 10.0))
        self.assertTrue(all(d == 0.0 for _, _, d in self._dug(self._crater_run(lambda f: hop(f, damaged=f >= 5), frames=12), 12)))
        # Landings: a hard one digs deep, an ordinary one a little
        def land(vy):
            return lambda f: stand(f, x=20.0, y=4.0, grounded=False, vel_y=vy) if f == 1 else stand(f, x=20.0)
        self.assertGreater(max(d for _, _, d in self._dug(self._crater_run(land(-6.0), frames=30), 30)), 20.0)
        self.assertAlmostEqual(max(d for _, _, d in self._dug(self._crater_run(land(-2.0), frames=30), 30)), 1.0, delta=0.1)
        # A shallow field is never dug through
        shallow = [(k, fl, g, j, p, x, -5.0, w, 10.0, r, a, b) if k == SB_BH_CRATER and not fl else (k, fl, g, j, p, x, y, w, h, r, a, b)
                   for k, fl, g, j, p, x, y, w, h, r, a, b in self.CRATER]
        log = self._crater_run(lambda f: stand(f, hit=spike), frames=90, entries=shallow)
        self.assertAlmostEqual(max(d for _, _, d in self._dug(log, 90)), 6.0, places=4)
        # One wide shape digs just as smoothly
        one = [(SB_BH_CRATER, 0, 0x8000, 0x8000, 0, 0.0, -24.0, 300.0, 48.0, 0.0, 0.0, 0.0)]
        nodes = self._dug(self._crater_run(lambda f: stand(f, hit=spike), frames=20, entries=one), 20)
        self.assertEqual(len(nodes), 43)

    def test_crater_buried_items_and_switch(self):
        """Six items are buried at seeded random spots and depths (8..51; the same on every load) and pop out, rising
        at 2.2 from 4 above the ground, when the ground over one is dug down to it. Hitting the switch (hitlag by its
        damage) refills the field at 0.6 a frame, lifting fighters under the rising ground; the switch is grey and
        down meanwhile, then amber as it rises back over 150 frames, then red; a new set is buried."""
        def digger(f):  # spikes sweeping the field, one fighter a slot
            return [self._crater_fighter(x=-36.0 + 8.0 * ((f + 3 * s) % 10), y=-60.0, slot=s, gobj=10 + s,
                                         hit=dict(x=-36.0 + 8.0 * ((f + 3 * s) % 10), y=-58.0, radius=200.0,
                                                  damage=60.0, angle=270, kbg=0, bkb=0, index=0)) for s in range(4)]
        log = self._crater_run(digger, frames=200)
        drops = [e for e in log if e[1] == "drop"]
        self.assertEqual(len(drops), 6)
        self.assertTrue(all(e[2] in (0x00, 0x01, 0x02, 0x07, 0x2B, 0x2C, 0x2D) and abs(e[5] - 2.2) < 1e-6 for e in drops))
        again = [e for e in self._crater_run(digger, frames=200) if e[1] == "drop"]
        self.assertEqual(drops, again)  # seeded: the same field buries the same things
        self.assertEqual(len([e for e in self._crater_run(digger, frames=200, drop=False) if e[1] == "drop"]), 0)

        # Dig, then hit the switch at frame 40 with a fighter standing under the ground at x 20
        sw = dict(x=0.0, y=54.5, radius=2.0, damage=12.0, angle=45, kbg=0, bkb=0, index=1)
        spike = dict(x=20.0, y=2.0, radius=3.0, damage=40.0, angle=270, kbg=0, bkb=0, index=2)

        def script(f):
            fts = [self._crater_fighter(x=20.0, y=-30.0, slot=2, gobj=5, hit=spike if f < 30 else None)]
            if f == 40:
                fts.append(self._crater_fighter(x=0.0, y=46.0, slot=4, gobj=6, hit=sw))
            return fts
        log = self._crater_run(script, frames=400)
        self.assertIn((40, "hit", 6, 1, 12), log)
        tint = {e[0]: e[3] for e in log if e[1] == "tint" and e[2] == 0x8040}
        self.assertEqual((tint[39], tint[41]), (0x01EB3228, 0x01828282))
        lifts = [e for e in log if e[1] == "cmd" and e[2] == 5]
        self.assertTrue(lifts and all(e[3] & 0x02 and e[5] > 0.0 for e in lifts))
        off = {(e[0], e[2]): e[4] for e in log if e[1] == "off"}
        done = min(f for f in range(41, 401) if all(d == 0.0 for _, _, d in self._dug(log, f)))
        self.assertEqual(tint[done + 1], 0x01E6AA32)  # amber, rising
        self.assertAlmostEqual(off[(done + 1, 0x8040)], -0.65 * 9.0 * (149 / 150), places=3)
        self.assertEqual(tint[done + 151], 0x01EB3228)
        # A pressed switch can't be hit again until it is back up
        self.assertEqual(len([e for e in log if e[1] == "hit" and e[2] == 6]), 1)

    def test_crater_hostile_values_and_editor(self):
        """Hostile crater values keep every call finite, and the switch saves, loads and round-trips."""
        for v in (float("nan"), 1e30, -1e30):
            bad = [(SB_BH_CRATER, 0xFF if k == 7 else k % 2, 0x8000 + k, 0x8000 + k, 0xFFFF, v if k % 3 else 0.0, v, v,
                    v if k % 2 else 0.0, v, v, v) for k in range(60)]
            hit = dict(x=v, y=v, radius=v, damage=v, angle=270, kbg=-5, bkb=99999, index=0)
            log = self._crater_run(lambda f: [self._crater_fighter(x=v if f % 2 else 0.0, y=v, vel_y=v, kb_vel_y=v,
                                                                   weight=v, grounded=bool(f % 3), hit=hit, slot=200)],
                                   frames=120, entries=bad)
            for e in log:
                if e[1] == "nodes":
                    self.assertTrue(all(math.isfinite(v) for nd in e[2] for v in nd))
                if e[1] in ("off", "cmd", "drop"):
                    self.assertTrue(all(math.isfinite(x) for x in e[3:]), e)
        doc = {"name": "Crater", "shapes": [{"kind": "box", "solidity": "solid", "texture": "grass", "x": -4 + 8 * k,
                                             "y": -30, "w": 8, "h": 60, "behaviour": {"type": "crater"}} for k in range(2)]
               + [{"kind": "box", "solidity": "solid", "texture": "metal", "x": 0, "y": 54.5, "w": 10, "h": 9,
                   "behaviour": {"type": "crater", "switch": True}}]}
        path = os.path.join(self.tmp, "crater.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "crater_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        want = [{"type": "crater"}, {"type": "crater"}, {"type": "crater", "switch": True}]
        self.assertEqual([s["behaviour"] for s in saved["shapes"]], want)
        self.assertEqual([s["behaviour"] for s in stagedoc.unpack(stagedoc.pack(saved))["shapes"]], want)
        with self.assertRaises(stagedoc.DocError):
            stagedoc.pack({"name": "x", "shapes": [dict(doc["shapes"][0], behaviour={"type": "crater", "clockwise": True})]})

    def _pool(self, doc, live, boxes=64, tris=112):
        """What the live pool draws of a stage document in playtest: box slots, triangles and outline loops."""
        path = os.path.join(self.tmp, "pool.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        box, tri, loops, F = {}, {}, {}, dict(SbLivePoolOps._fields_)
        put = lambda d, k, **kw: d.setdefault(k, {}).update(kw)
        slot = lambda t, k, **kw: put(tri if t else box, k, **kw)
        ops = SbLivePoolOps(
            set_slot_transform=F["set_slot_transform"](lambda c, k, x, y, w, h, r, v: put(box, k, x=x, y=y, w=w, h=h, r=r, on=v)),
            set_tri_transform=F["set_tri_transform"](lambda c, k, x, y, w, h, r, v: put(tri, k, x=x, y=y, w=w, h=h, r=r, on=v)),
            set_slot_owner=F["set_slot_owner"](lambda c, k, o: put(box, k, owner=o)),
            set_slot_texture=F["set_slot_texture"](lambda c, t, k, x: slot(t, k, tex=x)),
            set_slot_tint=F["set_slot_tint"](lambda c, t, k, x: slot(t, k, tint=x)),
            set_slot_depth=F["set_slot_depth"](lambda c, t, k, z, d: slot(t, k, z=z, depth=d)),
            set_one_way=F["set_one_way"](lambda c, o, k, m: put(loops if o else box, k, mode=m)),
            set_ledges=F["set_ledges"](lambda c, o, k, m: put(loops if o else box, k, ledges=m)),
            set_outline=F["set_outline"](lambda c, k, xy, m, o, v: put(
                loops, k, pts=[(xy[2 * n], xy[2 * n + 1]) for n in range(m)] if v else [], owner=o, on=v)),
            set_outline_edges=F["set_outline_edges"](lambda c, k, off, led: put(loops, k, off=off, edges=led)),
            set_slot_skin=F["set_slot_skin"](lambda c, k, sk: put(
                box, k, skin=tuple(getattr(sk.contents, f[0]) for f in SbPoolSkin._fields_) if sk else None)),
            set_slot_coll_enabled=F["set_slot_coll_enabled"](lambda *a: None),
            set_cursor_pos=F["set_cursor_pos"](lambda *a: None))
        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        live.outlines, live.outline_verts = 6, 16
        self.lib.sb_live_pool_sync_live(ed, boxes, tris, ctypes.byref(ops), None, None, ctypes.byref(live))
        on = lambda d: [v for _, v in sorted(d.items()) if v.get("on")]
        return on(box), on(tri), on(loops)

    def _field_state(self, kind, entries, steps):
        state = ctypes.create_string_buffer(65536)
        blob = pack_sbb2("Field", entries, [], title_card=False)
        self.lib.sb_load_table(state, blob, len(blob))
        for f in range(1, steps + 1):
            fts = kind(f)
            self.lib.sb_step_frame(state, (SbFighterSnapshot * len(fts))(*fts), len(fts), ctypes.byref(SbHostOps()), None)
        self.lib.sb_test_ground.restype = ctypes.c_void_p
        self.lib.sb_test_ground.argtypes = [ctypes.c_void_p, ctypes.c_int]
        return state

    def _check_surface(self, loops, nodes, top):
        """The loops' floors run along the nodes from end to end with no gap: each starts where the last one ended."""
        floors = []
        for lp in loops:  # as far as it runs right: the rest are walls, with a short loop's spare points on them
            pts = lp["pts"]
            floors.append(pts[:next(k + 1 for k in range(len(pts) - 1) if pts[k + 1][0] <= pts[k][0])])
        self.assertEqual(floors[0][0][0], nodes[0][0])
        self.assertEqual(floors[-1][-1][0], nodes[-1][0])
        for a, b in zip(floors, floors[1:]):
            self.assertEqual(a[-1], b[0])
        height = {round(x, 3): top(y) - d for x, y, d in nodes}
        for f in floors:
            for (x, y), (x2, _) in zip(f, f[1:]):
                self.assertLess(x, x2)
            for x, y in f:
                self.assertAlmostEqual(y, height[round(x, 3)], places=3)

    def test_bending_ground_is_one_surface(self):
        """Quicksand Pit's sand and Crater Field's ground bend as one unbroken surface: solid from above along every
        node, filled to a bottom that never moves, inside the pool's slots at any depth."""
        n = 12
        entries = [(SB_BH_SAND, 0, 0x8000 + k, 0x8000 + k, 0, -41.25 + 7.5 * k, -14.0, 7.5, 28.0, 0.0, 0.0, 0.0) for k in range(n)]
        doc = {"name": "Sand", "shapes": [{"kind": "slab", "solidity": "above", "texture": "sand", "x": -41.25 + 7.5 * k,
                                           "y": -14, "w": 7.5, "h": 28, "behaviour": {"type": "sand"}} for k in range(n)]}
        heavy = lambda f: [SbFighterSnapshot(gobj=k + 1, x=-20.0 + 30.0 * k, y=0.0, grounded=True, floor_group=0x8000, slot=k,
                                             weight=110.0, facing=1.0) for k in range(2)]
        state = self._field_state(heavy, entries, 150)
        nodes = self._nodes(state, sand=True)
        self.assertGreater(max(d for _, _, d in nodes), 3.0)
        live = SbPoolLive(sands=self.lib.sb_test_ground(state, 1))
        box, tri, loops = self._pool(doc, live)
        self._check_surface(loops, nodes, lambda y: y + 14.0)
        self.assertTrue(all(lp["mode"] == 3 for lp in loops))  # above
        self.assertTrue(all(b["mode"] == 0 for b in box))      # what is drawn does not collide
        self.assertEqual(len(box), n)                          # one column a segment, a hair wider so none shows a gap
        self.assertTrue(all(7.5 < b["w"] < 7.6 for b in box))
        for b in box:
            self.assertAlmostEqual(b["y"] - b["h"] / 2, -28.0, places=3)
            self.assertEqual(b["r"], 0.0)
        # the crater field: one wide shape after 8 others' worth of slots, dug all over
        one = [(SB_BH_CRATER, 0, 0x8000, 0x8000, 0, 0.0, -24.0, 300.0, 48.0, 0.0, 0.0, 0.0)]
        dig = lambda f: [self._crater_fighter(x=-140.0 + 11.0 * (f % 26), y=0.0, slot=0, hit=dict(
            x=-140.0 + 11.0 * (f % 26), y=0.0, radius=60.0, damage=14.0, angle=270, kbg=0, bkb=0, index=0)
            if f % 21 == 0 else None)]
        state = self._field_state(dig, one, 130)
        nodes = self._nodes(state)
        doc = {"name": "Crater", "shapes": [{"kind": "box", "solidity": "solid", "texture": "grass", "x": 0, "y": -24,
                                             "w": 300, "h": 48, "ledges": True, "behaviour": {"type": "crater"}}]}
        box, tri, loops = self._pool(doc, SbPoolLive(ground=self.lib.sb_test_ground(state, 0)))
        self._check_surface(loops, nodes, lambda y: y)
        self.assertEqual([lp["mode"] for lp in loops], [5] * 6)  # its own ends' walls are unseen boxes
        self.assertEqual([b["mode"] for b in box if b["mode"] != 0], [1, 1])
        self.assertEqual([bool(lp["ledges"]) for lp in loops], [True] + [False] * (len(loops) - 2) + [True])
        self.assertEqual([lp["edges"] for lp in loops], [1, 0, 0, 0, 0, 1 << 6])  # at the field's own ends only
        self.assertEqual(len(box), 42 + 2)
        self.assertTrue(all(abs(b["y"] - b["h"] / 2 + 48.0) < 1e-3 for b in box))
        self.assertTrue(any(b["tint"] == 0x01A8784E for b in box) and any(b["tint"] == 0 for b in box))
        # undug: the same boxes, level
        flat = self._field_state(lambda f: [self._crater_fighter(x=9999.0)], one, 1)
        box, tri, loops = self._pool(doc, SbPoolLive(ground=self.lib.sb_test_ground(flat, 0)))
        self.assertEqual((len([b for b in box if b["mode"] == 0]), len(tri)), (42, 0))  # and the two unseen walls

    def test_liquids_conveyors_and_fallen_towers_in_the_pool(self):
        """Lava is strips riding waves over a body, joined end to end and moving; water one see-through sheet over a
        see-through body, moving too; neither collides. A conveyor's texture runs its way. A toppled tower lying down is solid
        from above only, standing from all sides."""
        water = lambda kind: {"name": "W", "shapes": [{"kind": "box", "solidity": "deco", "texture": "water", "x": 0, "y": -80,
                                                       "w": 600, "h": 150, "depth": 400, "behaviour": {"type": kind}}]}
        frames = [self._pool(water("lava"), SbPoolLive(frame=f)) for f in (0, 30)]
        for box, tri, loops in frames:
            self.assertEqual((len(tri), len(loops)), (0, 0))
            self.assertTrue(all(b["mode"] == 0 and b["skin"][4] == 1.0 for b in box))
            surface = sorted((b for b in box if b["depth"] > 100), key=lambda b: b["x"])
            self.assertGreaterEqual(len(surface), 8)
            ends = [(b["x"] - math.cos(b["r"]) * b["w"] / 2, b["y"] - math.sin(b["r"]) * b["w"] / 2,
                     b["x"] + math.cos(b["r"]) * b["w"] / 2, b["y"] + math.sin(b["r"]) * b["w"] / 2) for b in surface]
            for a, b in zip(ends, ends[1:]):
                self.assertAlmostEqual(a[2], b[0], places=2)
                self.assertAlmostEqual(a[3], b[1], places=2)
            self.assertTrue(all(-8.0 < e[1] < -4.9 for e in ends))
        a, b = frames[0][0], frames[1][0]
        self.assertNotEqual([q["y"] for q in a], [q["y"] for q in b])
        self.assertNotEqual([q["skin"][2] for q in a], [q["skin"][2] for q in b])
        sea = [self._pool(water("water"), SbPoolLive(frame=f))[0] for f in (0, 30)]
        for box in sea:  # its body, its surface and the ripples over it: no seam anywhere
            self.assertEqual([(b["x"], b["r"], b["mode"]) for b in box], [(0.0, 0.0, 0)] * 3)
            self.assertTrue(all(b["w"] >= 598.0 and b["skin"][4] < 0.9 for b in box))
        self.assertNotEqual([q["skin"][2:4] for q in sea[0]], [q["skin"][2:4] for q in sea[1]])
        self.assertTrue(self._pool(water("water"), SbPoolLive(), boxes=2)[0])  # short of slots
        self.assertTrue(self._pool(water("lava"), SbPoolLive(), boxes=2)[0])  # fewer, wider strips

        belt = {"name": "B", "shapes": [{"kind": "box", "solidity": "solid", "texture": "stone", "x": 0, "y": -10, "w": 200,
                                         "h": 20, "behaviour": {"type": "conveyor", "speed": -5}}]}
        u = [self._pool(belt, SbPoolLive(frame=f))[0][0] for f in (0, 1)]
        self.assertEqual(u[0]["mode"], 1)
        self.assertAlmostEqual((u[1]["skin"][2] - u[0]["skin"][2]) * 200.0, 5.0 * -1.0 if u[1]["skin"][2] < 0 else 5.0, places=3)

        tower = {"name": "T", "shapes": [{"kind": "box", "solidity": "solid", "texture": "stone", "x": 0, "y": 30, "w": 12,
                                          "h": 60, "behaviour": {"type": "topple"}}]}
        self.assertEqual([b["mode"] for b in self._pool(tower, SbPoolLive())[0]], [1])
        down = SbPoolLive()
        down.angle[0] = -math.pi / 2
        self.assertEqual([b["mode"] for b in self._pool(tower, down)[0]], [3])

    def test_lava_and_rams_hit(self):
        """Foundry Line's lava burns whoever touches it upward (10%, 90 degrees, base 90, growth 50), Night Express'
        front rams right whichever way its victim faces (20%, base 60, growth 80); each fighter again 30 frames on, and
        nobody holding a ledge is rammed."""
        state = ctypes.create_string_buffer(65536)
        blob = pack_sbb2("Hazards", [(SB_BH_LAVA, 0, 0x8000, 0x8000, 0, 0.0, -60.0, 400.0, 20.0, 0.0, 0.0, 0.0),
                                     (SB_BH_RAM, 0, 0x8001, 0x8001, 0, 125.0, -30.0, 4.0, 40.0, 0.0, 0.0, 0.0)], [],
                         title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 2)
        self.lib.sb_hazard_contact.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_bool, ctypes.c_float,
                                               ctypes.POINTER(SbHurtCapsule), ctypes.c_uint32, ctypes.POINTER(SbStageHit)]
        self.lib.sb_hazard_contact.restype = ctypes.c_bool
        hit = SbStageHit()
        def touch(x, y, slot=0, facing=1.0, ledge=False):
            cap = (SbHurtCapsule * 1)(SbHurtCapsule(ax=x, ay=y, bx=x, by=y + 10.0, radius=3.0))
            return self.lib.sb_hazard_contact(state, slot, ledge, facing, cap, 1, ctypes.byref(hit))
        self.assertFalse(touch(0.0, -46.0))  # 4 above its top, 3 thick
        self.assertTrue(touch(0.0, -48.0))
        self.assertEqual((hit.damage, hit.angle, hit.bkb, hit.kbg, hit.element), (10, 90, 90, 50, 1))
        self.assertFalse(touch(0.0, -48.0))
        noone = (SbFighterSnapshot * 1)()
        for _ in range(30):
            self.lib.sb_step_frame(state, noone, 0, ctypes.byref(SbHostOps()), None)
        self.assertTrue(touch(0.0, -48.0))
        # a stage hit launches backwards from the facing: 140 facing right is 40 to the right
        self.assertTrue(touch(129.0, -30.0, slot=2, facing=1.0))
        self.assertEqual((hit.damage, hit.angle, hit.bkb, hit.kbg), (20, 140, 60, 80))
        self.assertTrue(touch(129.0, -30.0, slot=3, facing=-1.0))
        self.assertEqual(hit.angle, 40)
        self.assertFalse(touch(129.0, -30.0, slot=4, ledge=True))
        doc = {"name": "x", "shapes": [{"kind": "box", "solidity": "deco", "texture": "lava", "x": 0, "y": 0, "w": 40, "h": 20,
                                        "behaviour": b} for b in ({"type": "lava"}, {"type": "water"}, {"type": "ram"},
                                                                  {"type": "ram", "dir": "left"})]}
        saved, _ed = self._resave(doc)
        self.assertEqual([s["behaviour"] for s in saved["shapes"]], [s["behaviour"] for s in doc["shapes"]])
        self.assertEqual([s["behaviour"] for s in stagedoc.unpack(stagedoc.pack(saved))["shapes"]],
                         [s["behaviour"] for s in doc["shapes"]])

    def _resave(self, doc):
        path, out = os.path.join(self.tmp, "re.json"), os.path.join(self.tmp, "re_out.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            return json.load(f), ed

    def test_stage_points_load(self):
        """A stage's own start points (4 to 6), respawn, items, camera and blast zone load and save; a file without them
        keeps the defaults, and a stage with four points gets the last two from those."""
        doc = {"name": "P", "blast": [-250, 250, 220, -150], "camera": [-180, 180, 140, -80], "camera_distance": [200, 900],
               "spawns": [[-50, 5], [50, 5], [-30, 5], [30, 5], [-10, 5], [10, 5]], "respawn": [3, 99],
               "items": [[0, 60], [-20, 30]], "shapes": [{"kind": "box", "solidity": "solid", "texture": "grass", "x": 0,
                                                          "y": -10, "w": 200, "h": 20}],
               "objects": [{"kind": "item", "item": "heart", "respawn": 12, "x": 0, "y": 40}]}
        saved, ed = self._resave(doc)
        for k in ("blast", "camera", "camera_distance", "spawns", "respawn", "items"):
            self.assertEqual(saved[k], doc[k], k)
        four, _ = self._resave(dict(doc, spawns=doc["spawns"][:4]))
        self.assertEqual(four["spawns"], doc["spawns"][:4])
        bare = {"name": "P", "shapes": doc["shapes"], "objects": doc["objects"]}
        plain, _ = self._resave(bare)
        self.assertEqual((plain["spawns"], plain["respawn"], plain["items"]), ([[-60, 10], [60, 10], [-20, 10], [20, 10]], [0, 80], []))
        # hostile numbers stay in range
        wild, _ = self._resave(dict(doc, spawns=[[1e30, -1e30]] * 6, blast=[1], items=[[k, k] for k in range(500)]))
        self.assertEqual((wild["spawns"][0], wild["blast"]), ([2000, -2000], [-240, 240, 200, -140]))

    def _play(self, name, fighters, frames):
        """An example stage played as the host plays it: for each frame its floors ({box slot: (shape, place)}) and
        loops ({loop: (shape, corners, edges off)}), the shapes that collide with nothing now, and everything drawn
        ({(triangle, slot): (x, y, w, h, colour)})."""
        with open(os.path.join(REPO, "examples", name + ".json")) as f:
            doc = json.load(f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, os.path.join(REPO, "examples", name + ".json").encode()), 0)
        sbb = ctypes.create_string_buffer(65536)
        state = ctypes.create_string_buffer(65536)
        self.lib.sb_load_table(state, sbb, self.lib.sb_editor_build_sbb2(ed, sbb, 65536))
        live, falling = SbPoolLive(outlines=6, outline_verts=16), set()
        H, F = dict(SbHostOps._fields_), dict(SbLivePoolOps._fields_)
        shape = lambda j: j & 0x7FFF
        lib_ground = self.lib.sb_test_ground
        lib_ground.restype, lib_ground.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int]
        live.ground, live.sands, live.splash = (lib_ground(state, k) for k in range(3))

        def offset(_c, j, x, y):
            live.offset[shape(j)][0], live.offset[shape(j)][1] = x, y

        def flag(field, on, j):
            v = getattr(live, field)
            setattr(live, field, v | (1 << shape(j)) if on else v & ~(1 << shape(j)))

        def solid(_c, j, on):
            flag("ghost", not on, j)
            (falling.discard if on else falling.add)(shape(j))
        host = SbHostOps(set_joint_offset=H["set_joint_offset"](offset), set_solid=H["set_solid"](solid),
                         set_joint_hidden=H["set_joint_hidden"](lambda _c, j, h: flag("hidden", h, j)),
                         set_joint_rotation=H["set_joint_rotation"](lambda _c, j, x, y, r: live.angle.__setitem__(shape(j), r)),
                         set_joint_scale=H["set_joint_scale"](lambda _c, j, k: live.scale_x.__setitem__(shape(j), k)),
                         set_counter=H["set_counter"](lambda _c, j, v: live.counter.__setitem__(shape(j), v)),
                         set_tint=H["set_tint"](lambda _c, j, k: live.tint.__setitem__(shape(j), k)))
        slots, tris, loops, out = {}, {}, {}, []
        near = lambda *v: tuple(round(q, 3) for q in v)
        ops = SbLivePoolOps(
            set_slot_transform=F["set_slot_transform"](lambda c, k, x, y, w, h, r, v: slots.setdefault(k, {}).update(r=(x, y, w, h), a=r, on=v)),
            set_tri_transform=F["set_tri_transform"](lambda c, k, x, y, w, h, r, v: tris.setdefault(k, {}).update(r=(x, y, w, h), on=v)),
            set_slot_owner=F["set_slot_owner"](lambda c, k, o: slots[k].update(o=o)),
            set_slot_tint=F["set_slot_tint"](lambda c, t, k, x: (tris if t else slots)[k].update(t=x)),
            set_one_way=F["set_one_way"](lambda c, o, k, m: None if o else slots[k].update(m=m)),
            set_outline=F["set_outline"](lambda c, k, xy, m, o, v: loops.setdefault(k, {}).update(
                o=o, on=v, p=near(*xy[:2 * m]) if v else ())),
            set_outline_edges=F["set_outline_edges"](lambda c, k, off, led: loops.setdefault(k, {}).update(off=off)),
            set_slot_coll_enabled=F["set_slot_coll_enabled"](lambda *a: None))
        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        for f in range(frames):
            live.frame = f
            self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, None, ctypes.byref(live))
            drawn = {(False, k): v["r"] + (v["t"],) for k, v in slots.items() if v["on"] and v["m"] == 0}
            drawn.update({(True, k): v["r"] + (v["t"],) for k, v in tris.items() if v["on"]})
            out.append(dict(floors={k: (v["o"], v["r"] + (v["a"],)) for k, v in slots.items() if v["on"] and v["m"] != 0},
                            loops={k: (v["o"], v["p"], v["off"]) for k, v in loops.items() if v["on"]},
                            falling=set(falling), drawn=drawn, nodes=self._nodes(state)))
            fts = fighters(f)
            self.lib.sb_step_frame(state, (SbFighterSnapshot * len(fts))(*fts), len(fts), ctypes.byref(host), None)
        return doc, out

    def _nothing_jumps(self, out, most=30.0):
        """No slot is drawn in one place, then the next frame somewhere else: Melee Unlocked draws it on its way.
        (Not the countdowns under crumbles and topples: it does not draw those.)"""
        for f, (a, b) in enumerate(zip(out, out[1:])):
            for k in a["drawn"].keys() & b["drawn"].keys():
                if a["drawn"][k][4] in (0x01FFE66E, 0x01F5F5F5, 0x01FFBE3C):
                    continue
                self.assertLess(math.dist(a["drawn"][k][:2], b["drawn"][k][:2]), most, (f, k, a["drawn"][k], b["drawn"][k]))

    @staticmethod
    def _walk(f, x, group, until):
        """A fighter standing at x on a shape until a frame, then far above."""
        on = f < until
        return SbFighterSnapshot(gobj=1, x=x if on else 0.0, y=0.0 if on else 300.0, grounded=on, floor_group=group if on else -1,
                                 slot=0, weight=100.0)

    def test_floors_stay_put_while_the_stage_plays(self):
        """What a fighter stands on keeps its own pool slot and place for the whole match: Crumble Tiles' row while tiles
        wear, shake, fall, are gone and unfold (each tile whole and still until the frame it falls, and shaking down, never
        aside), Quicksand Pit's stone while the sand beside it bends, and Rope Bridge's cliffs and cloud while the bridge
        snaps and comes back. Nor does anything drawn jump from place to place."""
        # one fighter wears a middle tile (shape 9) to its fall, then leaves; another stands on the next one throughout
        doc, out = self._play("crumble_tiles", lambda f: [self._walk(f, -12.0, 0x8009, 130), SbFighterSnapshot(
            gobj=2, x=110.0, y=0.0, grounded=True, floor_group=0x8001, slot=1, weight=100.0)], 760)
        first = out[0]["floors"]
        self.assertEqual({len(o["falling"]) for o in out}, {0, 1})
        self.assertEqual(out[-1]["falling"], set())  # it came back
        for o in out:
            self.assertEqual(o["floors"], {k: v for k, v in first.items() if v[0] not in o["falling"]})
        spans = sorted((r[0] - r[2] / 2, r[0] + r[2] / 2) for _, r in first.values() if abs(r[1] + r[3] / 2) < 1e-3)
        for a, b in zip(spans, spans[1:]):
            self.assertAlmostEqual(a[1], b[0], places=3)  # cliff to cliff without a gap
        tile = [o["drawn"][k][:2] for o in out if not o["falling"] for k in o["drawn"]
                if not k[0] and abs(o["drawn"][k][0] - doc["shapes"][9]["x"]) < 5.0 and abs(o["drawn"][k][1] - doc["shapes"][9]["y"]) < 5.0]
        self.assertEqual({round(x, 3) for x, _ in tile}, {doc["shapes"][9]["x"]})
        self.assertGreater(max(y for _, y in tile) - min(y for _, y in tile), 0.5)  # it shakes, but only down
        self._nothing_jumps(out)

        heavy = lambda f: [SbFighterSnapshot(gobj=1, x=-30.0 + (f % 60), y=0.0, grounded=f % 200 < 120, floor_group=0x8000,
                                             slot=0, weight=120.0)]
        doc, out = self._play("quicksand_pit", heavy, 400)
        self.assertEqual(len({tuple(sorted(o["floors"].items())) for o in out}), 1)
        self._nothing_jumps(out)

        # four heavies in the middle snap the bridge
        crowd = lambda f: [SbFighterSnapshot(gobj=k + 1, x=-6.0 + 4.0 * k, y=-11.0, grounded=True, floor_group=0x8009 + k // 2,
                                             slot=k, weight=140.0) if f < 300 else SbFighterSnapshot(
                                                 gobj=k + 1, x=0.0, y=300.0, slot=k) for k in range(4)]
        doc, out = self._play("rope_bridge", crowd, 1500)
        plank = {i for i, sh in enumerate(doc["shapes"]) if sh.get("behaviour", {}).get("type") == "bridge"}
        rest = lambda o: {k: v for k, v in o["floors"].items() if v[0] not in plank}
        cloud = next(i for i, sh in enumerate(doc["shapes"]) if sh["solidity"] == "platform" and sh["texture"] == "cloud")
        self.assertTrue(any(o["falling"] for o in out) and not out[-1]["falling"])  # it snapped and came back
        for o in out:
            self.assertEqual({k: v[0] for k, v in rest(o).items()}, {k: v[0] for k, v in rest(out[0]).items()})
            self.assertIn(cloud, {v[0] for v in rest(o).values()})
        self.assertEqual({k: v for k, v in rest(out[0]).items() if v[0] != cloud},
                         {k: v for k, v in rest(out[-1]).items() if v[0] != cloud})
        self._nothing_jumps(out)
        # while it is up its planks' tops run from cliff to cliff, each from where the last one ended, however it bends
        for o in out:
            tops = []
            for sh, (x, y, w, h, a) in o["floors"].values():
                if sh in plank:
                    c, sn = math.cos(a), math.sin(a)
                    tops.append(((x - c * w / 2 - sn * h / 2, y - sn * w / 2 + c * h / 2), (x + c * w / 2 - sn * h / 2, y + sn * w / 2 + c * h / 2)))
            if o["falling"] or len(tops) != len(plank):
                continue
            tops.sort()
            ends = [(-55.0, 0.0)] + [p for t in tops for p in t] + [(55.0, 0.0)]
            for a, b in zip(ends[::2], ends[1::2]):
                self.assertLess(math.dist(a, b), 0.05)

    def test_nothing_drawn_jumps(self):
        """Everything drawn keeps its own pool slots on every stage Melee Unlocked ships, whatever happens on it."""
        def busy(f):
            x = -90.0 + 7.0 * (f // 8 % 27)
            hit = SbHitboxSnapshot(x=x, y=2.0, radius=9.0, prev_x=x, prev_y=6.0, damage=22.0, angle=270, kbg=60, bkb=40)
            ft = SbFighterSnapshot(gobj=1, x=x, y=0.0, grounded=True, floor_group=0x8000 + f // 40 % 20, slot=0, weight=110.0,
                                   hitbox_count=1 if f % 9 == 0 else 0)
            ft.hitboxes[0] = hit
            up = SbFighterSnapshot(gobj=2, x=0.0, y=60.0 - f % 150, vel_y=-1.0, slot=2, weight=90.0, hitbox_count=f % 2)
            up.hitboxes[0] = SbHitboxSnapshot(x=0.0, y=80.0, radius=5.0, prev_x=3.0, prev_y=80.0, damage=9.0, angle=45)
            return [ft, up]
        for name in SHIPPED:
            with self.subTest(name):
                self._nothing_jumps(self._play(name, busy, 700)[1])

    def test_crater_holes(self):
        """Crater Field dug through: a segment dug to the bottom all along is no longer drawn and its edges, above and
        below, are no ground, so there is a gap down to the blast zone; the rest of the field still joins up and holds its
        slots and loops. The switch closes it. Nothing solid lies under the field."""
        spike = dict(x=60.0, radius=5.0, prev_x=60.0, damage=40.0, angle=270, kbg=0, bkb=0, index=0)

        def script(f):
            fts = [self._crater_fighter(x=60.0, y=-10.0, slot=0, hit=dict(spike, y=-45.0, prev_y=-45.0) if f < 120 else None)]
            if f == 160:
                fts.append(self._crater_fighter(x=0.0, y=46.0, slot=2, hit=dict(spike, x=0.0, y=50.0, angle=45)))
            return fts
        doc, out = self._play("crater_field", script, 400)
        self.assertLessEqual(len(doc["shapes"]), 3)
        nodes = out[150]["nodes"]
        gone = [k for k, (a, b) in enumerate(zip(nodes, nodes[1:])) if min(a[2], b[2]) > 43.9]
        self.assertGreaterEqual(len(gone), 2)
        n = len(nodes) - 1
        self.assertEqual(n, 42)
        for o, holes in ((out[150], gone), (out[0], []), (out[-1], [])):
            off = []
            for k, (_, pts, mask) in sorted(o["loops"].items()):
                for e in range(7):  # seven segments a loop: along the top, then back along the bottom
                    self.assertEqual((mask >> e) & 1, (mask >> (14 - e)) & 1)
                    self.assertLess(pts[2 * e], pts[2 * e + 2])
                    self.assertAlmostEqual(pts[2 * (14 - e) + 1], -48.0, places=3)
                    off += [7 * k + e] if (mask >> e) & 1 else []
            self.assertEqual(off, holes)
            boxes = {k: v for k, v in o["drawn"].items() if not k[0] and v[3] > 0.0 and abs(v[1] - v[3] / 2 + 48.0) < 0.01}
            self.assertEqual(len(boxes), n - len(holes))
            for h in holes:
                mid = (nodes[h][0] + nodes[h + 1][0]) / 2
                self.assertFalse([v for v in boxes.values() if abs(v[0] - mid) < v[2] / 2])
        self.assertEqual({len(o["loops"]) for o in out}, {6})
        self.assertFalse([v for v in out[150]["floors"].values() if v[1][1] + v[1][3] / 2 < -48.0])
        self._nothing_jumps(out)

    def test_water_splashes(self):
        """A fighter going through Log Roll's water line throws up drops and foam there, in and out, bigger the faster; one
        standing in it, moving slowly through it or falling out of the bottom of the stage's water does not."""
        fall = lambda f: [SbFighterSnapshot(gobj=1, x=80.0, y=20.0 - 3.0 * f, vel_y=-3.0, slot=0)]
        doc, out = self._play("log_roll", fall, 90)
        white = lambda o: [v for v in o["drawn"].values() if v[4] == 0x01DCF0FF]
        line = doc["shapes"][3]["y"] + doc["shapes"][3]["h"] / 2
        at = next(f for f in range(90) if 20.0 - 3.0 * f < line)
        self.assertFalse(any(white(o) for o in out[:at + 1]))
        self.assertGreaterEqual(len(white(out[at + 4])), 8)
        self.assertTrue(all(abs(v[0] - 80.0) < 25.0 and line - 8.0 < v[1] < line + 40.0 for o in out for v in white(o)))
        self.assertFalse(any(white(o) for o in out[at + 45:]))
        self._nothing_jumps(out)
        slow = lambda f: [SbFighterSnapshot(gobj=1, x=80.0, y=line + 5.0 - 0.1 * f, vel_y=-0.1, slot=0)]
        self.assertFalse(any(white(o) for o in self._play("log_roll", slow, 90)[1]))
        # the water is one sheet from side to side, and one body under it
        big = [v for k, v in out[0]["drawn"].items() if v[2] > 500.0]
        self.assertEqual(len(big), 3)
        self.assertEqual({v[0] for v in big}, {0.0})

    def test_example_stages_start_six(self):
        """The stages Melee Unlocked ships give the game six start points, a left one then its mirror image, apart."""
        for name in SHIPPED:
            with open(os.path.join(REPO, "examples", name + ".json")) as f:
                doc = json.load(f)
            spawns = doc["spawns"]
            self.assertEqual(len(spawns), 6, name)
            for left, right in zip(spawns[::2], spawns[1::2]):
                self.assertEqual((left[0], left[1]), (-right[0], right[1]), name)
                self.assertLess(left[0], 0, name)
            self.assertGreaterEqual(min(math.dist(a, b) for i, a in enumerate(spawns) for b in spawns[:i]), 14.0, name)
            self.assertEqual([[float(v) for v in p] for p in self._resave(doc)[0]["spawns"]], [[float(v) for v in p] for p in spawns])

    def test_polygon_behaviours_have_a_size(self):
        """A polygon's effect is told the size of its corners' box: Portal Gap's portals are polygons."""
        doc = {"name": "x", "shapes": [{"kind": "polygon", "solidity": "deco", "texture": "lava", "x": 5, "y": 6,
                                        "points": [[-10, 0], [0, 7], [10, 0], [0, -7]], "behaviour": {"type": "portal", "pair": 0}}]}
        _, ed = self._resave(doc)
        out = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed, out, 4096), 0)
        self.assertEqual(struct.unpack_from(">ffff", out.raw, 36 + 8), (5.0, 6.0, 20.0, 14.0))

    def test_bumper_hits(self):
        """Smash Pinball's bumpers: a hurtbox touching the capsule inscribed in the shape is hit away from it (10%,
        kbg 110, set knockback 155, the angle mirrored for right-facing victims as a stage hit reads it), or straight up
        with "up" (6%, 100, 185); no extra sound; each fighter again 20 frames later; shields are left alone; it
        flashes white for 8 frames."""
        state = ctypes.create_string_buffer(65536)
        blob = pack_sbb2("Pinball", [(SB_BH_BUMPER, 0, 0x8000, 0x8000, 0, 0.0, 50.0, 21.0, 21.0, 0.0, 0.0, 0.0),
                                     (SB_BH_BUMPER, 1, 0x8001, 0x8001, 0, 86.0, -13.0, 18.0, 2.0, 0.0, 0.0, 0.0)], [],
                         title_card=False)
        self.lib.sb_load_table(state, blob, len(blob))
        hit = SbStageHit()
        cap = lambda ax, ay, bx, by, r=3.0: (SbHurtCapsule * 1)(SbHurtCapsule(ax=ax, ay=ay, bx=bx, by=by, radius=r))
        right = cap(14.0, 45.0, 14.0, 55.0)  # 14 right of the centre: 10.5 + 3 reaches 13.5, not yet
        self.assertFalse(self.lib.sb_pendulum_contact(state, 0, 0, False, -1.0, right, 1, ctypes.byref(hit)))
        right = cap(13.0, 45.0, 13.0, 55.0)
        self.assertFalse(self.lib.sb_pendulum_contact(state, 0, 0, True, -1.0, right, 1, ctypes.byref(hit)))  # shield
        self.assertTrue(self.lib.sb_pendulum_contact(state, 0, 0, False, -1.0, right, 1, ctypes.byref(hit)))
        self.assertEqual((hit.damage, hit.angle, hit.kbg, hit.wdsk, hit.sfx), (10, 0, 110, 155, 0))  # off to the right
        self.assertFalse(self.lib.sb_pendulum_contact(state, 0, 0, False, -1.0, right, 1, ctypes.byref(hit)))  # cooldown
        above = cap(0.0, 62.0, 0.0, 70.0)
        self.assertTrue(self.lib.sb_pendulum_contact(state, 2, 1, False, 1.0, above, 1, ctypes.byref(hit)))
        self.assertEqual(hit.angle, 90)
        left = cap(-13.0, 45.0, -13.0, 55.0)
        self.assertTrue(self.lib.sb_pendulum_contact(state, 4, 2, False, 1.0, left, 1, ctypes.byref(hit)))
        self.assertEqual(hit.angle, 0)  # facing right, launched left: backwards, as a stage hit reads it
        across = cap(-30.0, 50.0, 30.0, 50.0)  # a capsule straight through it
        self.assertTrue(self.lib.sb_pendulum_contact(state, 6, 3, False, 1.0, across, 1, ctypes.byref(hit)))
        # The pad: a bar from x 78 to 94 (radius 1); a fighter standing on it goes straight up either way it faces
        feet = cap(90.0, -11.0, 90.0, 0.0, 1.5)
        self.assertTrue(self.lib.sb_pendulum_contact(state, 1, 0, False, 1.0, feet, 1, ctypes.byref(hit)))
        self.assertEqual((hit.damage, hit.angle, hit.kbg, hit.wdsk), (6, 90, 100, 185))
        self.assertFalse(self.lib.sb_pendulum_contact(state, 3, 1, False, 1.0, cap(97.0, -11.0, 97.0, 0.0, 1.5), 1,
                                                      ctypes.byref(hit)))
        # Cooldown and flash run with the frames
        events = []
        F = dict(SbHostOps._fields_)
        ops = SbHostOps(set_tint=F["set_tint"](lambda _c, j, rgb: events.append((j, rgb))))
        idle = SbFighterSnapshot(gobj=1, x=500.0, y=0.0, slot=0)
        for _ in range(8):
            self.lib.sb_step_frame(state, ctypes.byref(idle), 1, ctypes.byref(ops), None)
        self.assertEqual([e for e in events if e[0] == 0x8000], [(0x8000, 0x01FFFFFF)] * 7 + [(0x8000, 0)])
        for _ in range(12):
            self.lib.sb_step_frame(state, ctypes.byref(idle), 1, ctypes.byref(ops), None)
        self.assertTrue(self.lib.sb_pendulum_contact(state, 0, 0, False, -1.0, right, 1, ctypes.byref(hit)))
        # Hostile values: no hit leaves the ranges
        for v in (float("nan"), 1e30, -1e30):
            blob = pack_sbb2("Bad", [(SB_BH_BUMPER, 0xFF, 0x8000, 0x8000, 0, v, v, v, v, v, v, v)], [], title_card=False)
            self.lib.sb_load_table(state, blob, len(blob))
            for c in (cap(v, v, v, v, v), cap(0.0, 0.0, 0.0, 0.0, 1.0), cap(-1e4, 0.0, 1e4, 0.0, 100.0)):
                if self.lib.sb_pendulum_contact(state, 0, 0, False, v, c, 1, ctypes.byref(hit)):
                    self.assertTrue(0 <= hit.angle < 360 and hit.damage in (6, 10))

    def test_bumper_editor_round_trip(self):
        doc = {"name": "Pinball", "shapes": [
            {"kind": "circle", "solidity": "solid", "texture": "tile", "x": 0, "y": 50, "w": 21, "h": 21,
             "behaviour": {"type": "bumper"}},
            {"kind": "slab", "solidity": "solid", "texture": "metal", "x": 86, "y": -13, "w": 18, "h": 2,
             "behaviour": {"type": "bumper", "up": True}}]}
        path = os.path.join(self.tmp, "bumper.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "bumper_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        want = [{"type": "bumper"}, {"type": "bumper", "up": True}]
        self.assertEqual([s["behaviour"] for s in saved["shapes"]], want)
        self.assertEqual([s["behaviour"] for s in stagedoc.unpack(stagedoc.pack(saved))["shapes"]], want)

    def test_orb_flips_gravity(self):
        """Gravity Flip's orb: a hitbox sweeping through it charges it by its damage with hitlag for half
        of it, each fighter again 20 frames later; at 35 everyone not busy is mirrored across
        the line through it (SB_FC_MIRROR, dy = twice its height), the view flips, a 30-frame rumble starts and the orb
        rests 600 frames (hits then charge nothing); the next full charge flips back. Its counter is the damage it still
        takes, or the seconds it rests, marked when the match is upside down, and the camera always frames it."""
        state = ctypes.create_string_buffer(65536)
        blob = pack_sbb2("Flip", [(SB_BH_ORB, 0, 0x8000, 0x8000, 0, 0.0, 80.0, 14.0, 14.0, 0.0, 0.0, 0.0)], [],
                         title_card=False)
        self.lib.sb_load_table(state, blob, len(blob))
        log, frame = [], [0]
        F = dict(SbHostOps._fields_)

        def command(_c, g, cmd):
            c = cmd.contents
            log.append((frame[0], "cmd", g, c.flags, round(c.dy, 3), round(c.vx, 3)))
        ops = SbHostOps(attacker_hit=F["attacker_hit"](lambda _c, g, h, lag: log.append((frame[0], "hit", g, h, lag))),
                        set_counter=F["set_counter"](lambda _c, j, v: log.append((frame[0], "count", j, v))),
                        set_camera=F["set_camera"](lambda _c, k, on, x, y, ext: log.append((frame[0], "cam", k, on, x, y, ext))),
                        play_sound=F["play_sound"](lambda _c, sfx: log.append((frame[0], "sfx", sfx))),
                        set_view_flip=F["set_view_flip"](lambda _c, fl, ax, q: log.append((frame[0], "view", fl, ax, q))),
                        command_fighter=F["command_fighter"](command))

        def swing(gobj, slot, port, dmg=15.0):
            ft = SbFighterSnapshot(gobj=gobj, x=-12.0, y=70.0, grounded=True, slot=slot, port=port, hitbox_count=1)
            ft.hitboxes[0] = SbHitboxSnapshot(x=-4.0, y=80.0, radius=2.0, prev_x=-20.0, prev_y=80.0, damage=dmg,
                                              angle=45, kbg=100, bkb=30, index=1)
            return ft
        bystander = lambda f: SbFighterSnapshot(gobj=9, x=40.0, y=0.0, grounded=True, slot=4, port=2)
        held = SbFighterSnapshot(gobj=8, x=30.0, y=0.0, grounded=True, slot=6, port=3, busy=True)

        def run(script, frames):
            for f in range(frames):
                frame[0] += 1
                fts = script(frame[0])
                arr = (SbFighterSnapshot * len(fts))(*fts)
                self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)
        run(lambda f: [swing(1, 0, 0), bystander(f), held], 45)  # hits on frames 1, 22 (cooldown 20), 43
        hits = [e for e in log if e[1] == "hit"]
        self.assertEqual([(e[0], e[4]) for e in hits], [(1, 7), (22, 7), (43, 7)])
        self.assertEqual({e[2:] for e in log if e[1] == "cam"}, {(3, True, 0.0, 80.0, 29.0)})
        self.assertEqual(len([e for e in log if e[1] == "cam"]), 45)
        count = {e[0]: e[3] for e in log if e[1] == "count"}
        self.assertEqual((count[1], count[22]), (0x8000 | 20, 0x8000 | 5))  # damage left
        mirror = [e for e in log if e[1] == "cmd"]
        self.assertEqual(sorted((e[0], e[2]) for e in mirror), [(43, 1), (43, 9)])  # not the held one
        self.assertTrue(all(e[3] == 0x800 and e[4] == 160.0 and e[5] == 1.0 for e in mirror))
        view = {e[0]: e[2:] for e in log if e[1] == "view"}
        self.assertEqual(view[42], (False, 160.0, 0))
        self.assertEqual(view[43], (True, 160.0, 29))
        self.assertIn((43, "sfx", 0x5D), log)
        self.assertEqual(count[43], 0x8000 | 0x2000 | 0x1000 | 10)  # resting: 10 s, amber; upside down
        # Resting: hits give hitlag but no charge
        log.clear()
        run(lambda f: [swing(2, 2, 1), bystander(f)], 590)
        self.assertTrue([e for e in log if e[1] == "hit"])
        self.assertFalse([e for e in log if e[1] == "cmd"])
        self.assertEqual({e[0]: e[3] for e in log if e[1] == "count"}[frame[0]], 0x8000 | 0x2000 | 0x1000 | 1)
        log.clear()
        run(lambda f: [bystander(f)], 20)
        run(lambda f: [swing(2, 2, 1), bystander(f)], 70)
        flips = [e for e in log if e[1] == "view" and not e[2]]
        self.assertTrue(flips)  # back the right way up
        # Hostile values stay finite
        for v in (float("nan"), 1e30, -1e30):
            blob = pack_sbb2("Bad", [(SB_BH_ORB, 0xFF, 0x8000, 0x8000, 0, v, v, v, v, v, v, v)] * 2, [], title_card=False)
            self.lib.sb_load_table(state, blob, len(blob))
            log.clear()
            run(lambda f: [swing(1, 200, 9, dmg=v)], 30)
            for e in log:
                if e[1] in ("cmd", "view"):
                    self.assertTrue(all(math.isfinite(x) for x in e[3:] if isinstance(x, float)), e)

    def test_rope_bridge_planks_stretch(self):
        """Each plank is stretched between its two nodes (scale = their distance over the drawn one): 1 at rest, and a
        weighted dip pulls the planks next to it longer."""
        events = []
        ops = self._bridge_ops(events)
        ops.set_joint_scale = SbHostOps._fields_[16][1](lambda _c, j, sx: events.append(("scale", j, sx)))
        state = self._bridge()
        empty = SbFighterSnapshot(gobj=9, x=0.0, y=300.0, grounded=False, slot=10, port=5)
        self._step(state, [empty], ops)
        sc = {e[1]: e[2] for e in events if e[0] == "scale"}
        self.assertEqual(len(sc), 10)
        self.assertTrue(all(abs(v - 1.0) < 1e-4 for v in sc.values()))
        stand = SbFighterSnapshot(gobj=1, x=0.0, y=-10.0, grounded=True, floor_group=0x8005, slot=0, port=0, weight=100.0)
        events.clear()
        for _ in range(40):
            self._step(state, [stand], ops)
        sc = {e[1]: e[2] for e in events if e[0] == "scale"}
        self.assertGreater(max(sc.values()), 1.0001)
        self.assertTrue(all(0.25 <= v <= 4.0 for v in sc.values()))

    def test_loop_travels_randalls_path(self):
        """A loop shape travels a rectangle from where it is drawn (along the top by width, + left first, down by
        height, back and up) once a period (0: at 0.5 units a frame); it saves, loads, packs and is never in the SBB2
        table (the live pool moves it)."""
        doc = {"name": "Cloud", "shapes": [
            {"kind": "slab", "solidity": "platform", "texture": "cloud", "x": 32, "y": -51.5, "w": 24, "h": 3,
             "behaviour": {"type": "loop", "width": 64, "height": 25, "period": 356}},
            {"kind": "slab", "solidity": "platform", "texture": "cloud", "x": 0, "y": 0, "w": 24, "h": 3,
             "behaviour": {"type": "loop", "width": -10, "height": 10}},
        ]}
        path = os.path.join(self.tmp, "cloud.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "cloud_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["shapes"][0]["behaviour"], {"type": "loop", "period": 356, "width": 64.0, "height": 25.0})
        self.assertEqual(saved["shapes"][1]["behaviour"], {"type": "loop", "width": -10.0, "height": 10.0})
        sbb = ctypes.create_string_buffer(4096)
        self.assertEqual(self.lib.sb_editor_build_sbb2(ed, sbb, 4096), 36)  # header only
        self.assertEqual(stagedoc.unpack(stagedoc.pack(saved))["shapes"][0]["behaviour"],
                         {"type": "loop", "period": 356, "width": 64.0, "height": 25.0})

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, owners = {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda *a: None),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        live = SbPoolLive()

        def at(frame, shape=0):
            boxes.clear(); owners.clear()
            live.frame = frame
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
            b = [boxes[i] for i in range(nb) if owners.get(i) == shape][0]
            return round(b[0], 2), round(b[1], 2)

        self.assertEqual(at(0), (32.0, -51.5))
        self.assertEqual(at(64), (0.0, -51.5))       # half the top edge at 0.5 a frame: 356 frames for 178 units
        self.assertEqual(at(128), (-32.0, -51.5))    # the top left corner
        self.assertEqual(at(153), (-32.0, -64.0))    # halfway down the left
        self.assertEqual(at(178 + 64), (0.0, -76.5))  # along the bottom, going right
        self.assertEqual(at(356 - 25), (32.0, -64.0))  # up the right side
        self.assertEqual(at(356), (32.0, -51.5))
        self.assertEqual(at(20, 1), (10.0, 0.0))     # width -10: right first, at 0.5 a frame (40 frames a loop)

    def test_rope_bridge_in_the_editor(self):
        """Bridge planks load and save their chain, are in the SBB2 table, and the live pool moves each one by its
        offset and turns it about its centre."""
        doc = {"name": "Span", "shapes": [
            {"kind": "slab", "solidity": "platform", "texture": "wood", "x": -10, "y": 0, "w": 20, "h": 3,
             "behaviour": {"type": "bridge"}},
            {"kind": "slab", "solidity": "platform", "texture": "wood", "x": 10, "y": 0, "w": 20, "h": 3,
             "behaviour": {"type": "bridge", "chain": 1}},
            {"kind": "slab", "solidity": "platform", "texture": "wood", "x": 30, "y": 0, "w": 20, "h": 3,
             "behaviour": {"type": "bridge", "chain": 7}},
        ]}
        path = os.path.join(self.tmp, "span.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "span_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual([s.get("behaviour") for s in saved["shapes"]],
                         [{"type": "bridge"}, {"type": "bridge", "chain": 1}, {"type": "bridge", "chain": 1}])
        bake.plan(saved, native=True)
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed, sbb, 4096), 0)
        self.assertEqual(struct.unpack_from(">H", sbb.raw, 6)[0], 3)

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, owners = {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda *a: None),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        live = SbPoolLive()
        live.offset[0][0], live.offset[0][1] = 1.0, -4.0
        live.angle[0] = 0.2
        nt = ctypes.c_uint16(0)
        nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
        plank = [boxes[i] for i in range(nb) if owners.get(i) == 0]
        self.assertTrue(plank)
        # its floor: the middle of its top right above its middle, so that the next plank's top meets it at the node
        self.assertTrue(all(abs(b[0] - math.sin(0.2) * 1.5 - -9.0) < 1e-3 and abs(b[1] + math.cos(0.2) * 1.5 - -2.5) < 1e-3 and
                            abs(b[4] - 0.2) < 1e-4 for b in plank), plank)
        self.assertTrue(any(abs(b[0] - -9.0) < 1e-3 and abs(b[1] - -4.0) < 1e-3 and abs(b[4] - 0.2) < 1e-4
                            for i, b in boxes.items() if owners.get(i) == 0))  # what is drawn turns about its middle

    def test_rope_bridge_hostile_values(self):
        """Hostile plank numbers and fighters never give non-finite offsets or turns, and a 17th plank is ignored."""
        for v in (float("nan"), 1e30, -1e30, float("inf")):
            state = ctypes.create_string_buffer(16384)
            ents = [(SB_BH_BRIDGE, 0xFF, 0x8000 + k, 0x8000 + k, 0xFFFF, v if k % 3 == 0 else k * 5.0, v, v, v, v,
                     v if k % 2 else 0.0, v) for k in range(20)]
            blob = pack_sbb2("X", ents, [], title_card=False)
            self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 20)
            events = []
            ops = self._bridge_ops(events)
            ft = SbFighterSnapshot(gobj=1, x=v, y=v, grounded=True, floor_group=0x8003, slot=200, port=200,
                                   hitbox_count=200, weight=v, vel_y=v, facing=v)
            for h in range(4):
                ft.hitboxes[h] = SbHitboxSnapshot(x=0.0, y=0.0, radius=float("inf"), prev_x=v, prev_y=0.0, damage=1e30,
                                                  angle=-99999, kbg=2**31 - 1, bkb=-5, index=9)
            for i in range(600):
                ft.grounded = bool(i % 2)
                self._step(state, [ft], ops)
            for e in events:
                if e[0] in ("off", "rot"):
                    self.assertTrue(all(math.isfinite(x) for x in e[2:]), e)
            hit = SbStageHit()
            self.lib.sb_seesaw_launch(state, 255, ctypes.byref(hit))

    def test_pendulum_hostile_values(self):
        """A shared stage's pendulum numbers are clamped: no NaN or huge value makes it leave one turn or blow up."""
        for a, b, w in ((float("nan"), float("nan"), float("nan")), (1e30, -1e30, 1e30), (-1e9, 1e-30, 0.0),
                        (float("inf"), float("inf"), -5.0)):
            state = ctypes.create_string_buffer(16384)
            blob = pack_sbb2("X", [(SB_BH_PENDULUM, 0xFF, 0x8000, 0x8000, 0xFFFF, float("nan"), 1e38, w, w, 0.0, a, b)],
                             [], title_card=False)
            self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 1)
            events = []
            ops = self._pend_ops(events)
            ft = SbFighterSnapshot(gobj=1, x=0.0, y=0.0, slot=200, port=200, hitbox_count=200)
            for h in range(4):
                ft.hitboxes[h] = SbHitboxSnapshot(x=0.0, y=0.0, radius=float("inf"), prev_x=float("nan"),
                                                  prev_y=0.0, damage=1e30, angle=-99999, kbg=2**31 - 1, bkb=-5, index=9)
            for _ in range(200):
                self.lib.sb_step_frame(state, ctypes.byref(ft), 1, ctypes.byref(ops), None)
            rots = [e for e in events if e[0] == "rot"]
            self.assertTrue(rots)
            for e in rots:
                self.assertTrue(math.isfinite(e[2]) and math.isfinite(e[3]) and abs(e[4]) <= math.pi + 1e-6, e)
            hit = SbStageHit()
            caps = (SbHurtCapsule * 1)(SbHurtCapsule(ax=float("nan"), ay=0.0, bx=0.0, by=float("inf"), radius=1e30))
            self.lib.sb_pendulum_contact(state, 255, 255, False, float("nan"), caps, 1, ctypes.byref(hit))
            self.assertTrue(0 <= hit.angle < 360 or hit.angle == 0)

    def _wear_ops(self, events, solid=True):
        ops = SbHostOps(
            set_group_enabled=SbHostOps._fields_[0][1](lambda _c, g, en: events.append(("group", g, bool(en)))),
            set_joint_hidden=SbHostOps._fields_[1][1](lambda _c, j, h: events.append(("hide", j, bool(h)))),
            set_joint_offset=SbHostOps._fields_[2][1](lambda _c, j, dx, dy: events.append(("off", j, dx, dy))),
            apply_bounce=SbHostOps._fields_[3][1](lambda *a: None),
            apply_conveyor=SbHostOps._fields_[4][1](lambda *a: None),
            spawn_flipper=SbHostOps._fields_[5][1](lambda *a: None),
            spawn_item=SbHostOps._fields_[6][1](lambda *a: None),
            query_item=SbHostOps._fields_[7][1](lambda *a: None),
            update_title_card=SbHostOps._fields_[8][1](lambda *a: None),
            set_tint=SbHostOps._fields_[13][1](lambda _c, j, rgb: events.append(("tint", j, rgb))),
            play_sound=SbHostOps._fields_[15][1](lambda _c, sfx: events.append(("sound", sfx))),
        )
        if solid:
            ops.set_solid = SbHostOps._fields_[14][1](lambda _c, g, s: events.append(("solid", g, bool(s))))
        return ops

    @staticmethod
    def _wear_of(events, wear_max=120):
        """The wear the last tint a worn crumble sent shows (255 x (1 - 0.55 x wear / max) grey; 0 = unworn)."""
        t = [e[2] for e in events if e[0] == "tint"]
        if not t or t[-1] == 0:
            return 0
        c = t[-1] & 0xFF
        return next(w for w in range(wear_max + 1) if int(255.0 * (1.0 - 0.55 * w / wear_max)) == c)

    WORN_TILE = (SB_BH_CRUMBLE, 0, 0x8000, 0x8000, 480, -84.0, -3.0, 24.0, 6.0, 0.0, 120.0, 3.0)

    def test_worn_crumble_physics(self):
        """A worn crumble (Crumble Tiles' tiles): each fighter standing on it wears it a frame at a time; at half wear
        it cracks (one sound) and starts to shake and darken; at full wear it falls without collision (still drawn),
        then is gone, and comes back `period` frames later once nobody is in its space."""
        key = 0x8000
        state = ctypes.create_string_buffer(16384)
        blob = pack_sbb2("Crumble Tiles", [self.WORN_TILE], [], title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 1)
        events = []
        ops = self._wear_ops(events)
        on = SbFighterSnapshot(gobj=1, x=-84.0, y=0.0, grounded=True, floor_group=key, slot=0, port=0)
        away = SbFighterSnapshot(gobj=1, x=200.0, y=0.0, grounded=True, floor_group=-1, slot=0, port=0)

        def step(ft, n=1):
            for _ in range(n):
                self.lib.sb_step_frame(state, ctypes.byref(ft), 1, ctypes.byref(ops), None)

        step(on, 59)
        self.assertNotIn(("sound", 0x5A), events)
        self.assertTrue(all(e[2] == 0.0 and e[3] == 0.0 for e in events if e[0] == "off"))  # no shake yet
        tints = [e[2] for e in events if e[0] == "tint"]
        self.assertEqual(len(tints), len(set(tints)))  # sent only when it changes
        self.assertTrue(all(t >> 24 == 1 for t in tints))
        self.assertEqual(self._wear_of(events), 59)
        events.clear()
        step(on)  # 60: half wear
        self.assertEqual([e for e in events if e[0] == "sound"], [("sound", 0x5A)])
        step(on, 20)
        shake = [e[3] for e in events if e[0] == "off"]
        self.assertTrue(any(y < -0.01 for y in shake) and all(-1.2 <= y <= 0.0 for y in shake))  # down and back
        self.assertTrue(all(e[2] == 0.0 for e in events if e[0] == "off"))  # never aside
        self.assertEqual(sum(1 for e in events if e == ("sound", 0x5A)), 1)  # the crack sounds once
        step(away, 30)  # nobody on it: the wear stays
        self.assertEqual(self._wear_of(events), 80)
        events.clear()
        step(on, 39)
        self.assertNotIn(("sound", 0x56), events)
        events.clear()
        step(on)  # 120: it falls
        self.assertIn(("sound", 0x56), events)
        self.assertIn(("solid", key, False), events)
        self.assertFalse(any(e[0] in ("group", "hide") for e in events))  # still drawn
        events.clear()
        step(away, 49)
        ys = [e[3] for e in events if e[0] == "off"]
        self.assertEqual(len(ys), 49)
        self.assertTrue(all(b < a for a, b in zip(ys, ys[1:])))
        self.assertAlmostEqual(ys[0], -0.35 * 1 * 2 / 2, places=4)  # -g t (t + 1) / 2 at t = 1, the frame after
        self.assertNotIn(("hide", key, True), events)
        events.clear()
        step(away)  # 50 frames of falling: gone
        self.assertIn(("hide", key, True), events)
        events.clear()
        inside = SbFighterSnapshot(gobj=1, x=-84.0, y=-3.0, grounded=False, floor_group=-1, slot=0, port=0)
        step(inside, 600)  # past `period`, but someone is in its space
        self.assertNotIn(("hide", key, False), events)
        step(away)
        self.assertIn(("hide", key, False), events)
        self.assertIn(("solid", key, True), events)
        self.assertIn(("tint", key, 0), events)
        self.assertEqual([e for e in events if e[0] == "off"][-1][2:], (0.0, 0.0))

    def test_worn_crumble_tumbles_unfolds_and_counts_down(self):
        """A worn crumble shows the time left under it (tenths of a second of standing, rounded up, sent when it
        changes), tumbles as it falls (every other tile the other way), and unfolds from a tenth of its width over 20
        frames when it comes back, during which nothing wears it."""
        key = 0x8000
        state = ctypes.create_string_buffer(16384)
        other = (SB_BH_CRUMBLE, 0, 0x8001, 0x8001, 480, 200.0, -3.0, 24.0, 6.0, 0.0, 120.0, 3.0)
        blob = pack_sbb2("Crumble Tiles", [self.WORN_TILE, other], [], title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 2)
        events = []
        ops = self._wear_ops(events)
        ops.set_joint_rotation = SbHostOps._fields_[9][1](lambda _c, j, px, py, th: events.append(("rot", j, px, py, th)))
        ops.set_joint_scale = SbHostOps._fields_[16][1](lambda _c, j, sx: events.append(("scale", j, sx)))
        ops.set_counter = SbHostOps._fields_[17][1](lambda _c, j, v: events.append(("count", j, v)))
        on = SbFighterSnapshot(gobj=1, x=-84.0, y=0.0, grounded=True, floor_group=key, slot=0, port=0)
        on2 = SbFighterSnapshot(gobj=2, x=200.0, y=0.0, grounded=True, floor_group=0x8001, slot=2, port=1)
        away = SbFighterSnapshot(gobj=1, x=500.0, y=0.0, grounded=True, floor_group=-1, slot=0, port=0)

        def step(fts, n=1):
            arr = (SbFighterSnapshot * len(fts))(*fts)
            for _ in range(n):
                self.lib.sb_step_frame(state, arr, len(fts), ctypes.byref(ops), None)

        step([on])
        self.assertEqual([e for e in events if e[0] == "count"], [("count", key, 20)])  # 119 frames left: "2.0"
        step([on], 4)
        self.assertEqual([e for e in events if e[0] == "count"], [("count", key, 20)])  # 115 left: still 2.0, not resent
        step([on])
        self.assertEqual([e for e in events if e[0] == "count"][-1], ("count", key, 19))  # 114 left: 1.9
        step([on], 54)  # 60 worn, 60 left
        self.assertEqual([e for e in events if e[0] == "count"][-1], ("count", key, 10))
        step([on], 59)  # 1 left
        self.assertEqual([e for e in events if e[0] == "count"][-1], ("count", key, 1))
        events.clear()
        step([on, on2])  # the first falls: its countdown goes; the second starts its own
        self.assertIn(("count", key, 0), events)
        self.assertIn(("count", 0x8001, 20), events)
        events.clear()
        step([away], 10)
        rots = [e for e in events if e[0] == "rot" and e[1] == key]
        self.assertEqual(len(rots), 10)
        self.assertAlmostEqual(rots[0][4], -0.04, places=5)   # tile 0 turns clockwise, 0.04 a frame
        self.assertAlmostEqual(rots[-1][4], -0.40, places=5)
        self.assertAlmostEqual(rots[-1][2], -84.0, places=4)  # about its centre as it falls
        self.assertLess(rots[-1][3], -3.0 - 10.0)
        step([away], 40 + 480)
        events.clear()
        step([away])  # back: a sliver, solid, upright
        self.assertIn(("hide", key, False), events)
        self.assertIn(("solid", key, True), events)
        self.assertIn(("rot", key, -84.0, -3.0, 0.0),
                      [(e[0], e[1], round(e[2], 3), round(e[3], 3), e[4]) for e in events if e[0] == "rot"])
        self.assertEqual([e for e in events if e[0] == "scale" and e[1] == key], [("scale", key, ctypes.c_float(0.1).value)])
        events.clear()
        step([on], 19)  # unfolding: wider every frame, and standing on it doesn't wear it
        sc = [e[2] for e in events if e[0] == "scale" and e[1] == key]
        self.assertEqual(len(sc), 19)
        self.assertTrue(all(b > a for a, b in zip(sc, sc[1:])))
        self.assertFalse([e for e in events if e[0] == "count" and e[1] == key])
        step([on])
        self.assertEqual([e for e in events if e[0] == "scale" and e[1] == key][-1], ("scale", key, 1.0))
        step([on])
        self.assertEqual([e for e in events if e[0] == "count" and e[1] == key][-1], ("count", key, 20))  # wearing again

    def test_pool_draws_countdowns_scales_and_rails(self):
        """In playtest the live pool narrows or stretches a shape by its scale_x about its centre, draws a worn crumble's
        countdown in yellow under it (seven segments a digit and a point), and draws a bridge plank's rope rail and
        post (drawn only, turned with the plank)."""
        doc = {"name": "Pool", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": 0, "y": 0, "w": 24, "h": 6,
             "behaviour": {"type": "crumble", "wear": 120}},
            {"kind": "slab", "solidity": "above", "texture": "wood", "x": 60, "y": 0, "w": 11, "h": 3,
             "behaviour": {"type": "bridge"}},
        ]}
        path = os.path.join(self.tmp, "pooldeco.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, owners, tris, tints, texes = {}, {}, {}, {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda c, i, x, y, sx, sy, r, v: tris.__setitem__(i, (x, y, sx, sy, r, v))),
            SbLivePoolOps._fields_[4][1](lambda c, tri, i, t: texes.__setitem__((tri, i), t)),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        ops.set_slot_tint = SbLivePoolOps._fields_[10][1](lambda c, tri, i, rgb: tints.__setitem__((tri, i), rgb))
        live = SbPoolLive()

        def sync():
            for d in (boxes, owners, tris, tints, texes):
                d.clear()
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
            return nb, nt.value

        self.lib.sb_editor_set_active(ed, False) if hasattr(self.lib, "sb_editor_set_active") else None
        nb, nt_plain = sync()
        tile = [boxes[i] for i in range(nb) if owners.get(i) == 0]
        self.assertAlmostEqual(tile[0][2], 24.0, places=4)
        self.assertEqual(nt_plain, 4)  # the plank's rail and post: two rectangles of two right triangles
        live.scale_x[0] = 0.5
        live.counter[0] = 20  # "2.0"
        nb, nt = sync()
        tile = [boxes[i] for i in sorted(owners) if owners[i] == 0]
        self.assertEqual([round(b[2], 4) for b in tile], [24.0, 12.0])  # its floor whole, what is seen of it narrower
        yellow = [i for (tri, i), rgb in tints.items() if tri and rgb == 0x01FFE66E and tris[i][5]]
        self.assertEqual(len(yellow), 2 * (5 + 6 + 1))  # "2" five segments, "0" six, the point: two each
        self.assertTrue(all(tris[i][1] < -3.0 for i in yellow))  # under the tile
        live.counter[0] = 0
        live.scale_x[0] = 0.0  # 0: as drawn
        live.angle[1] = 0.5
        nb, nt = sync()
        self.assertEqual(nt, nt_plain)
        tile = [boxes[i] for i in range(nb) if owners.get(i) == 0]
        self.assertAlmostEqual(tile[0][2], 24.0, places=4)

    def test_pendulum_camera_follows_a_high_ball(self):
        """Pendulum Pit's camera: each pendulum (up to four) has a camera subject, framing a point halfway from where the
        ball rests to the ball, its radius + 10 around it, while the ball is above its pivot less a quarter length."""
        state = ctypes.create_string_buffer(16384)
        blob = pack_sbb2("Pendulum Pit", [(SB_BH_PENDULUM, 0, 0x8000, 0x8000, 0, 0.0, 38.0, 20.4, 20.4, 0.0, 0.0, 58.0),
                                          (SB_BH_PENDULUM, 0, 0x8001, 0x8001, 0, 80.0, 38.0, 20.4, 20.4, 0.0, 170.0, 58.0)],
                         [], title_card=False)
        self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 2)
        cams = {}
        ops = SbHostOps(set_camera=SbHostOps._fields_[18][1](
            lambda _c, i, act, x, y, ext: cams.__setitem__(i, (bool(act), round(x, 2), round(y, 2), round(ext, 2)))))
        self.lib.sb_step_frame(state, None, 0, ctypes.byref(ops), None)
        self.assertEqual(sorted(cams), [0, 1])
        self.assertEqual(cams[0], (False, 0.0, 38.0, 20.2))  # at rest: not framed
        act, x, y, ext = cams[1]  # started near the top: framed, halfway from its rest point (80, 38) to the ball
        self.assertTrue(act)
        bx, by = 80 + 58 * math.sin(math.radians(170)), 96 - 58 * math.cos(math.radians(170))
        self.assertAlmostEqual(x, round(80 + (bx - 80) * 0.5, 2), delta=0.5)
        self.assertAlmostEqual(y, round(38 + (by - 38) * 0.5, 2), delta=0.5)

    def test_worn_crumble_ledges_and_hits(self):
        """Two fighters on a worn crumble wear it twice as fast; hanging on its ledge facing it wears it (facing away,
        not); downward hits on its top wear it by strength x meteor, once per 20 frames per fighter; upward hits,
        the Sakurai angle and weak hits don't."""
        key = 0x8000
        blob = pack_sbb2("Crumble Tiles", [self.WORN_TILE], [], title_card=False)
        state = ctypes.create_string_buffer(16384)
        self.lib.sb_load_table(state, blob, len(blob))
        events = []
        ops = self._wear_ops(events)
        two = (SbFighterSnapshot * 2)(
            SbFighterSnapshot(gobj=1, x=-84.0, y=0.0, grounded=True, floor_group=key, slot=0, port=0),
            SbFighterSnapshot(gobj=2, x=-80.0, y=0.0, grounded=True, floor_group=key, slot=2, port=1))
        for _ in range(10):
            self.lib.sb_step_frame(state, two, 2, ctypes.byref(ops), None)
        self.assertEqual(self._wear_of(events), 20)
        for facing, expect in ((1.0, 30), (-1.0, 30)):  # left edge at -96, the fighter 8 left of it
            hang = SbFighterSnapshot(gobj=3, x=-104.0, y=-12.0, grounded=False, floor_group=-1, slot=4, port=2,
                                     on_ledge=True, facing=facing)
            for _ in range(10):
                self.lib.sb_step_frame(state, ctypes.byref(hang), 1, ctypes.byref(ops), None)
            self.assertEqual(self._wear_of(events), expect)

        state = ctypes.create_string_buffer(16384)
        self.lib.sb_load_table(state, blob, len(blob))
        events.clear()

        def hit(angle, dmg, kbg=100, bkb=30, slot=0, x=-84.0, y=2.0):
            ft = SbFighterSnapshot(gobj=5, x=-84.0, y=20.0, grounded=False, floor_group=-1, slot=slot, port=slot // 2,
                                   hitbox_count=1)
            ft.hitboxes[0] = SbHitboxSnapshot(x=x, y=y, radius=4.0, prev_x=x, prev_y=y + 5.0, damage=dmg,
                                              angle=angle, kbg=kbg, bkb=bkb, index=0)
            self.lib.sb_step_frame(state, ctypes.byref(ft), 1, ctypes.byref(ops), None)
            return self._wear_of(events)

        self.assertEqual(hit(45, 12.0), 0)  # upward
        self.assertEqual(hit(361, 12.0), 0)  # the Sakurai angle never counts
        self.assertEqual(hit(270, 2.0, kbg=0, bkb=0), 0)  # strength 2 < 8
        self.assertEqual(hit(270, 12.0, x=-50.0), 0)  # beside the tile
        self.assertEqual(hit(270, 12.0, y=30.0), 0)  # well above its top
        self.assertEqual(hit(270, 12.0), 60)  # 12 + 3 + 5 = 20, x 3
        self.assertEqual(hit(270, 12.0), 60)  # same fighter: cooldown
        for _ in range(18):
            hit(45, 12.0)
        self.assertEqual(hit(290, 2.0), 90)  # 20 frames later: 2 + 3 + 5 = 10, x 3
        self.assertNotIn(("sound", 0x56), events)
        hit(270, 2.0, slot=2)  # another fighter is not held back by the first one's cooldown: 90 + 30 = 120, it falls
        self.assertIn(("sound", 0x56), events)

    def test_worn_crumble_classic_and_fallback(self):
        """A crumble with no wear time is the classic one (hidden at 90 frames, its group off); a host without
        set_solid gets set_group_enabled when a worn crumble falls."""
        key = 0x8000
        events = []
        state = ctypes.create_string_buffer(16384)
        classic = (SB_BH_CRUMBLE, 0, key, key, 0, 0.0, -3.0, 24.0, 6.0, 0.0, 0.0, 0.0)
        blob = pack_sbb2("C", [classic], [], title_card=False)
        self.lib.sb_load_table(state, blob, len(blob))
        ops = self._wear_ops(events)
        on = SbFighterSnapshot(gobj=1, x=0.0, y=0.0, grounded=True, floor_group=key, slot=0, port=0)
        for _ in range(90):
            self.lib.sb_step_frame(state, ctypes.byref(on), 1, ctypes.byref(ops), None)
        self.assertIn(("hide", key, True), events)
        self.assertIn(("group", key, False), events)
        self.assertFalse(any(e[0] in ("tint", "sound", "solid") for e in events))

        events.clear()
        state = ctypes.create_string_buffer(16384)
        blob = pack_sbb2("C", [self.WORN_TILE], [], title_card=False)
        self.lib.sb_load_table(state, blob, len(blob))
        ops = self._wear_ops(events, solid=False)
        on.x = -84.0
        for _ in range(120):
            self.lib.sb_step_frame(state, ctypes.byref(on), 1, ctypes.byref(ops), None)
        self.assertIn(("group", key, False), events)

    def test_worn_crumble_hostile_values(self):
        """A shared stage's worn crumble numbers are clamped: no NaN or huge value breaks its offsets or tint."""
        for a, b, w, period in ((float("nan"), float("nan"), float("nan"), 0xFFFF), (1e30, -1e30, 1e30, 1),
                                (float("inf"), float("inf"), -5.0, 0), (1.0, 1e9, 0.0, 2), (3600.5, 100.0, 1e-30, 7)):
            state = ctypes.create_string_buffer(16384)
            blob = pack_sbb2("X", [(SB_BH_CRUMBLE, 0xFF, 0x8000, 0x8000, period, float("nan"), 1e38, w, w,
                                    float("inf"), a, b)], [], title_card=False)
            self.assertEqual(self.lib.sb_load_table(state, blob, len(blob)), 1)
            events = []
            ops = self._wear_ops(events)
            fts = (SbFighterSnapshot * 2)()
            fts[0] = SbFighterSnapshot(gobj=1, x=float("nan"), y=float("inf"), grounded=True, floor_group=0x8000,
                                       slot=200, port=200, hitbox_count=200, on_ledge=True, facing=float("nan"))
            fts[1] = SbFighterSnapshot(gobj=2, x=1e30, y=-1e30, grounded=False, floor_group=-1, slot=255, port=255,
                                       hitbox_count=4, on_ledge=True, facing=-1e30)
            for k in range(2):
                for h in range(4):
                    fts[k].hitboxes[h] = SbHitboxSnapshot(x=0.0, y=float("nan"), radius=float("inf"),
                                                          prev_x=float("nan"), prev_y=0.0, damage=1e30,
                                                          angle=-99999 if h else 270, kbg=2**31 - 1, bkb=-5, index=9)
            for _ in range(5000):
                self.lib.sb_step_frame(state, fts, 2, ctypes.byref(ops), None)
            for e in events:
                if e[0] == "off":
                    self.assertTrue(math.isfinite(e[2]) and math.isfinite(e[3]), e)
                elif e[0] == "tint":
                    self.assertTrue(e[2] == 0 or e[2] >> 24 == 1, e)

    def test_worn_crumble_in_the_editor(self):
        """A worn crumble loads and saves (wear, meteor, period), goes in the SBB2 table with them, is never drawn as
        baked, and the live pool draws a ghost (falling) shape without collision and a worn one darkened."""
        doc = {"name": "Tiles", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": -84, "y": -3, "w": 24, "h": 6,
             "ledges": True, "behaviour": {"type": "crumble", "wear": 120, "meteor": 3, "period": 480}},
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": 84, "y": -3, "w": 24, "h": 6,
             "behaviour": {"type": "crumble"}},
        ]}
        stagedoc.normalize(doc)
        rt = stagedoc.unpack(stagedoc.pack(doc))
        self.assertEqual(rt["shapes"][0]["behaviour"], {"type": "crumble", "period": 480, "wear": 120, "meteor": 3.0})
        self.assertEqual(rt["shapes"][1]["behaviour"], {"type": "crumble"})
        for bad in ({"type": "crumble", "wear": 0.5}, {"type": "crumble", "meteor": 2}, {"type": "crumble", "wear": 4000},
                    {"type": "crumble", "wear": 60, "meteor": 101}, {"type": "crumble", "wear": float("nan")}):
            with self.assertRaises(stagedoc.DocError):
                stagedoc.normalize({"name": "B", "shapes": [dict(doc["shapes"][0], behaviour=bad)]})

        path = os.path.join(self.tmp, "tiles.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "tiles_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["shapes"][0]["behaviour"], {"type": "crumble", "period": 480, "wear": 120, "meteor": 3.0})
        self.assertEqual(saved["shapes"][1]["behaviour"], {"type": "crumble"})
        bake.plan(saved, native=True)

        # hostile JSON: clamped on load
        hostile = {"name": "H", "shapes": [dict(doc["shapes"][0],
                                                behaviour={"type": "crumble", "wear": 1e9, "meteor": -4})]}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(hostile, f)
        ed2 = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed2, path.encode()), 0)
        sbb = ctypes.create_string_buffer(4096)
        self.assertGreater(self.lib.sb_editor_build_sbb2(ed2, sbb, 4096), 0)
        self.assertEqual(struct.unpack_from(">ff", sbb.raw, 36 + 28), (2000.0, 0.0))

        n = self.lib.sb_editor_build_sbb2(ed, sbb, 4096)
        self.assertGreater(n, 0)
        self.assertEqual(struct.unpack_from(">H", sbb.raw, 6)[0], 2)
        self.assertEqual(struct.unpack_from(">H", sbb.raw, 36 + 6)[0], 480)
        self.assertEqual(struct.unpack_from(">ff", sbb.raw, 36 + 28), (120.0, 3.0))
        self.assertEqual(struct.unpack_from(">ff", sbb.raw, 72 + 28), (0.0, 0.0))

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, coll, owners, tints, tris = {}, {}, {}, {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, v))),
            SbLivePoolOps._fields_[1][1](lambda c, i, en: coll.__setitem__(i, bool(en))),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda c, i, x, y, sx, sy, r, v: tris.__setitem__(i, (x, y, v))),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        ops.set_slot_tint = SbLivePoolOps._fields_[10][1](lambda c, tri, i, rgb: tints.__setitem__((bool(tri), i), rgb))
        live = SbPoolLive()

        def sync():
            boxes.clear(); coll.clear(); owners.clear(); tints.clear(); tris.clear()
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
            return nb, nt.value

        nb, _nt = sync()
        own0 = [i for i in range(nb) if owners.get(i) == 0]
        self.assertTrue(own0 and all(coll[i] and boxes[i][2] for i in own0))  # solid, drawn by the pool
        live.tint[0] = 0x01A0A0A0
        nb, _nt = sync()
        self.assertTrue(all(tints[(False, i)] == 0x01A0A0A0 for i in range(nb) if owners.get(i) == 0))
        live.ghost = 1  # shape 0 falling: drawn, collides with nothing
        live.offset[0][1] = -30.0
        nb, nt = sync()
        self.assertFalse(any(coll.get(i) for i in owners if owners[i] == 0))
        drawn = [boxes[i] for i in owners if owners[i] == 0 and boxes[i][2]]
        self.assertTrue(any(y < -30.0 for _x, y, _v in drawn))  # its fill fell with it
        self.assertTrue(any(coll[i] for i in owners if owners[i] == 1))  # the other one is still solid

    def test_spin_about_a_shared_pivot(self):
        """A spin's pivot loads and saves in world units (kept as the offset from the shape's centre), hostile values fall back to the centre, and the live pool turns the shape about the pivot, so
        shapes sharing one turn as one body (Barrel Roll)."""
        doc = {"name": "Barrel", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": 0, "y": 70, "w": 120, "h": 8,
             "behaviour": {"type": "spin", "period": 400, "pivot": [0, 160]}},
            {"kind": "slab", "solidity": "platform", "texture": "wood", "x": 46, "y": 164, "w": 34, "h": 3,
             "behaviour": {"type": "spin", "period": 400, "pivot": [0, 160]}},
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": -80, "y": 0, "w": 20, "h": 20,
             "behaviour": {"type": "spin", "period": 400, "pivot": [1e30, "x"]}},
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": 80, "y": 0, "w": 20, "h": 20,
             "behaviour": {"type": "spin", "period": 400, "clockwise": True}},
        ]}
        path = os.path.join(self.tmp, "barrel.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "barrel_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        bh = [s.get("behaviour") for s in saved["shapes"]]
        self.assertEqual(bh[0], {"type": "spin", "period": 400, "clockwise": False, "pivot": [0.0, 160.0]})
        self.assertEqual(bh[1], {"type": "spin", "period": 400, "clockwise": False, "pivot": [0.0, 160.0]})
        self.assertNotIn("pivot", bh[2])  # a broken pivot is the centre
        self.assertEqual(bh[3], {"type": "spin", "period": 400, "clockwise": True})

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, owners = {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda *a: None),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        live = SbPoolLive()

        def sync(frame):
            boxes.clear(); owners.clear()
            live.frame = frame
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
            return [b for i, b in sorted(boxes.items()) if i < nb], nb

        def of(shape, slots):
            return [b for i, b in slots if owners.get(i) == shape]

        _, nb = sync(100)  # a quarter turn, counter-clockwise, about (0, 160)
        slots = [(i, boxes[i]) for i in range(nb)]
        floor = of(0, slots)
        self.assertEqual(len(floor), 1)
        x, y, _w, _h, r, _v = floor[0]
        self.assertAlmostEqual(r, math.pi / 2, places=3)
        self.assertAlmostEqual(x, 90.0, places=2)   # the floor, 90 below the pivot, is now its right-hand wall
        self.assertAlmostEqual(y, 160.0, places=2)
        plat = of(1, slots)
        self.assertEqual(len(plat), 1)
        self.assertAlmostEqual(plat[0][0], -4.0, places=2)
        self.assertAlmostEqual(plat[0][1], 206.0, places=2)
        lone = of(2, slots)  # turns in place
        self.assertAlmostEqual(lone[0][0], -80.0, places=3)
        self.assertAlmostEqual(lone[0][1], 0.0, places=3)

        sync(400)  # a whole turn: back where it started
        slots = [(i, boxes[i]) for i in boxes]
        self.assertAlmostEqual(of(0, slots)[0][0], 0.0, places=3)
        self.assertAlmostEqual(of(0, slots)[0][1], 70.0, places=3)

    def test_spin_eases_in(self):
        """"ease" saves and loads, and an eased spin stays still for 60 frames, speeds up evenly over 240 (as Barrel
        Roll), then turns at its full speed, a quarter turn per quarter period."""
        doc = {"name": "Ease", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": 0, "y": 0, "w": 100, "h": 8,
             "behaviour": {"type": "spin", "period": 400, "ease": True}},
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": 0, "y": 80, "w": 100, "h": 8,
             "behaviour": {"type": "spin", "period": 400, "ease": True, "clockwise": True}},
        ]}
        path = os.path.join(self.tmp, "ease.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "ease_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["shapes"][0]["behaviour"], {"type": "spin", "period": 400, "clockwise": False, "ease": True})
        self.assertEqual(saved["shapes"][1]["behaviour"], {"type": "spin", "period": 400, "clockwise": True, "ease": True})

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, owners = {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda *a: None),
            SbLivePoolOps._fields_[4][1](lambda *a: None),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        live = SbPoolLive()

        def rot(frame, shape=0):
            boxes.clear(); owners.clear()
            live.frame = frame
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
            r = [boxes[i][4] for i in range(nb) if owners.get(i) == shape]
            self.assertEqual(len(r), 1)
            return math.remainder(r[0], 2 * math.pi)

        self.assertAlmostEqual(rot(0), 0.0, places=5)
        self.assertAlmostEqual(rot(60), 0.0, places=5)          # still while it waits
        turn = lambda half_frames: math.remainder(half_frames / 800.0 * 2 * math.pi, 2 * math.pi)
        self.assertAlmostEqual(rot(180), turn(120 * 120 / 240), places=4)   # halfway through the ramp
        self.assertAlmostEqual(rot(300), turn(240), places=4)   # the ramp done: half the angle full speed gives
        self.assertAlmostEqual(rot(400), turn(2 * 340 - 240), places=4)     # then full speed
        self.assertAlmostEqual(rot(400, 1), -turn(2 * 340 - 240), places=4)  # clockwise

    def test_swing_and_pendulum_in_the_editor(self):
        """Swing and pendulum shapes load and save (angle, length), Y cycles to them, a pendulum is in the SBB2 table
        and a swing is not (it is an animation), and the live pool hangs both from their pivot with a rope."""
        doc = {"name": "Hang", "shapes": [
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": 0, "y": 0, "w": 140, "h": 10},
            {"kind": "slab", "solidity": "platform", "texture": "wood", "x": -50, "y": 40, "w": 30, "h": 4,
             "behaviour": {"type": "swing", "angle": 30, "length": 50, "period": 200}},
            {"kind": "circle", "solidity": "solid", "texture": "metal", "x": 40, "y": 40, "w": 20, "h": 20,
             "behaviour": {"type": "pendulum", "angle": -20, "length": 60}},
        ]}
        path = os.path.join(self.tmp, "hang.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        ed = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.assertGreaterEqual(self.lib.sb_editor_load_json(ed, path.encode()), 0)
        out = os.path.join(self.tmp, "hang_out.json")
        self.assertEqual(self.lib.sb_editor_save_json(ed, out.encode()), 0)
        with open(out, encoding="utf-8") as f:
            saved = json.load(f)
        bh = [s.get("behaviour") for s in saved["shapes"]]
        self.assertEqual(bh[1], {"type": "swing", "period": 200, "angle": 30.0, "length": 50.0})
        self.assertEqual(bh[2], {"type": "pendulum", "angle": -20.0, "length": 60.0})
        bake.plan(saved, native=True)  # the baker reads what the game writes

        sbb = ctypes.create_string_buffer(4096)
        n = self.lib.sb_editor_build_sbb2(ed, sbb, 4096)
        self.assertEqual(struct.unpack_from(">H", sbb.raw, 6)[0], 1)  # the pendulum only
        kind, _fl, grp, jobj = struct.unpack_from(">BBHH", sbb.raw, 36)
        self.assertEqual((kind, grp, jobj), (SB_BH_PENDULUM, 0x8002, 0x8002))
        a, b = struct.unpack_from(">ff", sbb.raw, 36 + 28)
        self.assertEqual((a, b), (-20.0, 60.0))
        self.assertGreater(n, 0)

        self.lib.sb_live_pool_sync_live.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16,
                                                    ctypes.POINTER(SbLivePoolOps), ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(SbPoolLive)]
        self.lib.sb_live_pool_sync_live.restype = ctypes.c_uint16
        boxes, tris, tex, owners = {}, {}, {}, {}
        ops = SbLivePoolOps(
            SbLivePoolOps._fields_[0][1](lambda c, i, x, y, w, h, r, v: boxes.__setitem__(i, (x, y, w, h, r, v))),
            SbLivePoolOps._fields_[1][1](lambda *a: None),
            SbLivePoolOps._fields_[2][1](lambda *a: None),
            SbLivePoolOps._fields_[3][1](lambda c, i, x, y, sx, sy, r, v: tris.__setitem__(i, (x, y, sx, sy, r, v))),
            SbLivePoolOps._fields_[4][1](lambda c, tri, i, t: tex.__setitem__((bool(tri), i), t)),
            SbLivePoolOps._fields_[5][1](lambda c, i, shape: owners.__setitem__(i, shape)),
        )
        tints = {}
        ops.set_slot_tint = SbLivePoolOps._fields_[10][1](lambda c, tri, i, rgb: tints.__setitem__((bool(tri), i), rgb))
        live = SbPoolLive()
        live.angle[2] = 0.5
        live.tint[2] = 0x01DC2D2D  # the pendulum's owner colour

        def sync(frame):
            boxes.clear(); tris.clear(); tex.clear(); owners.clear(); tints.clear()
            live.frame = frame
            nt = ctypes.c_uint16(0)
            nb = self.lib.sb_live_pool_sync_live(ed, 64, 112, ctypes.byref(ops), None, ctypes.byref(nt), ctypes.byref(live))
            return nb, nt.value

        nb, nt = sync(50)  # a quarter of the swing's period: 30 degrees out, about the pivot 50 above it
        slab = [boxes[i] for i in range(nb) if owners.get(i) == 1]
        self.assertEqual(len(slab), 1)
        x, y, _w, _h, r, _v = slab[0]
        self.assertAlmostEqual(r, math.radians(30), places=4)
        self.assertAlmostEqual(x, -50 + 50 * math.sin(math.radians(30)), places=3)
        self.assertAlmostEqual(y, 90 - 50 * math.cos(math.radians(30)), places=3)
        self.assertEqual(sum(1 for i in range(nt) if tex[(True, i)] == 4), 8)  # two ropes: 2 triangles, 2 slots each
        # the owner colour is on the pendulum's slots only: not its rope, nor the other shapes
        self.assertTrue(all(tints[(False, i)] == (0x01DC2D2D if owners[i] == 2 else 0) for i in range(nb)))
        self.assertTrue(any(owners[i] == 2 for i in range(nb)))
        tinted = [i for i in range(nt) if tints[(True, i)]]
        self.assertTrue(tinted and all(tex[(True, i)] != 4 and tints[(True, i)] == 0x01DC2D2D for i in tinted))
        nb2, nt2 = sync(150)  # three quarters: the other way
        x2 = [boxes[i] for i in range(nb2) if owners.get(i) == 1][0][0]
        self.assertAlmostEqual(x2, -50 - 50 * math.sin(math.radians(30)), places=3)

        # Y on a selected shape cycles on to swing (defaults 45 degrees, length 40) and pendulum (length 58)
        ed2 = ctypes.create_string_buffer(ED_BUF_SIZE)
        self.lib.sb_editor_init(ed2, b"Cycle")
        def step(held=0, pressed=0):
            inp = SbEditorInput(0.0, 0.0, 0.0, 0.0, held, pressed)
            self.lib.sb_editor_step(ed2, ctypes.byref(inp))
        step(held=SB_BTN_L | SB_BTN_R, pressed=SB_BTN_DUP)
        step(pressed=SB_BTN_A)
        for _ in range(7):
            step(pressed=SB_BTN_Y)
        out2 = os.path.join(self.tmp, "cycle.json")
        self.lib.sb_editor_save_json(ed2, out2.encode())
        with open(out2, encoding="utf-8") as f:
            shapes = json.load(f)["shapes"]
        self.assertEqual(shapes[-1]["behaviour"], {"type": "swing", "angle": 45.0, "length": 40.0})
        step(pressed=SB_BTN_Y)
        self.lib.sb_editor_save_json(ed2, out2.encode())
        with open(out2, encoding="utf-8") as f:
            shapes = json.load(f)["shapes"]
        self.assertEqual(shapes[-1]["behaviour"], {"type": "pendulum", "angle": 0.0, "length": 58.0})

    def test_title_alpha_curve(self):
        self.assertEqual(self.lib.sb_title_alpha(0), 0)
        self.assertEqual(self.lib.sb_title_alpha(15), 255)
        self.assertEqual(self.lib.sb_title_alpha(150), 255)
        self.assertLess(self.lib.sb_title_alpha(170), 255)
        self.assertEqual(self.lib.sb_title_alpha(180), 0)

    def test_bad_table_rejected(self):
        state = ctypes.create_string_buffer(16384)
        self.assertEqual(self.lib.sb_load_table(state, b"BAD!", 4), -1)


if __name__ == "__main__":
    unittest.main()
