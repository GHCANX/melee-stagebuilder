"""main.dol side of the "takeover" physics stages (Crumble Tiles, Seesaw, Portal Gap, Topple
Towers, Barrel Roll), used by build.py (the Stage Builder uses the Canvas slots).

Each of these stages takes over one vanilla slot the same way:
  - its main map group M (the one carrying the light set, callback flags 0xC0000000) holds the whole
    arena: every mesh, every moving joint, and all collision links (hsdtool/Takeover.cs)
  - M's init pointer -> init code we write into a dead function body: Ground_InitMapColl(jobj,
    map_id) (binds our collision links to our joints), then zero the stage's init flag (gp+GP_STATE;
    a Ground struct is not cleared when allocated) and any vanilla fields listed in `zero`, and set
    x10_flags.b5 (draw through the stage renderer, as most vanilla main groups do)
  - M's frame pointer -> the shared stub (build.stub_words) in the same dead body: run
    the blob as entry(M gobj, 0, 0), then Ground_UpdateMapColl(M)
  - M's destroy callback -> an empty function (vanilla ones free memory our state never allocated)
  - every other group the slot creates is emptied (init / frame / destroy -> empty function, model ->
    one hidden joint) except pure backdrops listed in `keep`
  - the stage's main.dol joint table (collision group -> joint bindings) is cut to 0 entries
Per-slot quirks (collision groups a slot's OnLoad switches off, vanilla code that reads M's Ground
struct, hazard devices) are listed with each slot below and handled in that stage's .cs / .c.

GP_STATE and YP_R13 are read from the stage's .c file so the init code and the blob always agree."""

import os
import re

FN_INITMAPCOLL = 0x801C2ED0     # Ground_InitMapColl(HSD_JObj*, map id)
FN_ICINVALIDATE = 0x803448D4    # ICInvalidateRange(addr, size)
CODE_OFF = 0x200                # blob offset in yakumono_param (same as build.CODE_OFF)
INIT_OFF = 0x80                 # init code goes this far into the dead body (after the 0x64-byte stub)
GROUP = 0x14                    # sizeof(StageCallbacks)
NOP = 0x60000000

# Vanilla callback tables are copied from GALE01 1.02 (read back with tools; every word is checked
# before it is patched). rows[g] = (init, cb1, frame, destroy).
SLOTS = {
    # Kongo Jungle 64 (grOldKongo). OnLoad creates 0 (backdrop anim, no meshes), 3 (main), 1 (barrel
    # cannon), 2 (birds). OnStart registers the barrel's capture device on group 1; it only captures
    # while that group's taru.xC6 == 0, so group 1's init becomes a 3-word stub setting it to 5.
    "GrOk.dat": dict(
        yp_r13=-0x4C10, table=0x803E658C, main=3, keep=[0], empty=0x8020F64C, dead=0x8020F888, dead_size=0x7D0,
        joint_count=(0x803E6618, 2),
        rows={0: (0x8020F618, 0x8020F644, 0x8020F64C, 0x8020F650),
              1: (0x8020F6E4, 0x8020F880, 0x8020F888, 0x80210058),
              2: (0x8021005C, 0x802100F4, 0x802100FC, 0x80210450),
              3: (0x8020F654, 0x8020F6B4, 0x8020F6BC, 0x8020F6E0)},
        extra_init={1: [(0xC6, 5, "h")]},
    ),
    # Green Greens. OnLoad creates 0 (anim, no meshes), 2 (far backdrop), 6 (main: the 30 blocks),
    # 5 (Whispy: wind device + apples), 4 (anim, no meshes).
    "GrGr.dat": dict(
        yp_r13=-0x4BF8, table=0x803E7638, main=6, keep=[0, 2, 4], empty=0x802138B4, dead=0x80213C10, dead_size=0xA44,
        joint_count=None,
        rows={0: (0x8021360C, 0x802138AC, 0x802138B4, 0x802138B8),
              1: (0x80213910, 0x8021393C, 0x80213944, 0x80213948),
              2: (0x802138BC, 0x80213900, 0x80213908, 0x8021390C),
              3: (0x8021394C, 0x80213978, 0x80213980, 0x80213984),
              4: (0x80213988, 0x802139B4, 0x802139BC, 0x802139C0),
              5: (0x802139C4, 0x80213AAC, 0x80213C10, 0x80214654),
              6: (0x80214674, 0x80214794, 0x8021479C, 0x80214804)},
    ),
    # Venom. OnLoad creates 4 (sky billboard; its init hands joints 1..6 to the camera), 0 (anim, no
    # meshes), 5 (main: Great Fox), 9, 7 (scenery + Arwing spawner), writes gp+0xC4 of group 5
    # (target_gobj) and switches collision groups 3 and 4 off (they must be dummies). The stage's
    # shadow callback reads group 5's gp+0xCC/0xD0 (upper/lower jobj), zeroed by our init.
    "GrVe.dat": dict(
        yp_r13=-0x4C70, table=0x803E538C, main=5, keep=[0, 4], empty=0x80203FCC, dead=0x8020454C, dead_size=0x638,
        joint_count=(0x803E54FC, 5),
        rows={0: (0x80203F98, 0x80203FC4, 0x80203FCC, 0x80203FD0),
              1: (0x80206B94, 0x80206BBC, 0x80206BC4, 0x80206BEC),
              2: (0x80204F20, 0x802052D8, 0x802053B0, 0x802056AC),
              3: (0x80205AD4, 0x80205DF0, 0x80205F30, 0x80206870),
              4: (0x80203FD4, 0x802040A4, 0x802040AC, 0x802040B0),
              5: (0x802040F0, 0x8020427C, 0x80204284, 0x80204424),
              6: (0x80206874, 0x80206B68, 0x80206B70, 0x80206B90),
              7: (0x80204428, 0x80204544, 0x8020454C, 0x80204B84),
              8: (0x80204CE0, 0x80204CE4, 0x80204CEC, 0x80204DB0),
              9: (0x80204DD4, 0x80204EF4, 0x80204EFC, 0x80204F1C),
              **{g: (0x802056B0, 0x80205750, 0x80205758, 0x80205AD0) for g in range(10, 16)}},
        zero=[0xC8, 0xCC, 0xD0],
        stage_id=22, sss=("IconDoubleMatAnimJoint", 1, 1, 8, 13), name="Venom",
    ),
    # Mushroom Kingdom. OnLoad creates 0 (anim, no meshes) and 3 (main, which spawns the blocks and
    # lifts itself). Collision joints 20 and 21 get lift treatment in fighter code
    # (grInishie1_801FCAAC), so stages here keep below 20 collision groups.
    "GrI1.dat": dict(
        yp_r13=-0x4CA8, table=0x803E48F4, main=3, keep=[0], empty=0x801FAAD4, dead=0x801FB3F0, dead_size=0x644,
        joint_count=(0x803E4980, 7),
        rows={0: (0x801FAAA0, 0x801FAACC, 0x801FAAD4, 0x801FAAD8),
              1: (0x801FABB4, 0x801FABF4, 0x801FABFC, 0x801FAC00),
              2: (0x801FAC04, 0x801FAC50, 0x801FAC58, 0x801FAD80),
              3: (0x801FAADC, 0x801FAB60, 0x801FAB68, 0x801FABB0)},
    ),
    # Princess Peach's Castle. OnLoad creates 0 (no callbacks), 4 (far backdrop), 3 (main), 6 (switch
    # blocks) and switches collision groups 0-2 and 6-14 off (they must be dummies).
    "GrCs.dat": dict(
        stage_id=4, sss=("IconDoubleMatAnimJoint", 2, 1, 2, 0), name="Princess Peach's Castle",
        yp_r13=-0x4D30, table=0x803E0FF4, main=3, keep=[0, 4], empty=0x801CD608, dead=0x801CDC44, dead_size=0x30C,
        joint_count=(0x803E11D4, 2),
        rows={1: (0x801CE8E8, 0x801CE9E0, 0x801CE9E8, 0x801CEAC8),
              2: (0x801CE7E8, 0x801CE858, 0x801CE860, 0x801CE8E4),
              3: (0x801CD658, 0x801CD8A0, 0x801CD8A8, 0x801CD960),
              4: (0x801CD5BC, 0x801CD600, 0x801CD608, 0x801CD60C),
              5: (0x801CEACC, 0x801CEEFC, 0x801CEF04, 0x801CF0F0),
              6: (0x801CDA0C, 0x801CDC3C, 0x801CDC44, 0x801CDF50),
              7: (0x801CEACC, 0x801CEEFC, 0x801CEF04, 0x801CF0F0),
              **{g: (0x801CE260, 0x801CE3A4, 0x801CE578, 0x801CE7E4) for g in range(8, 17)},
              17: (0x801CEACC, 0x801CEEFC, 0x801CEF04, 0x801CF0F0),
              **{g: (0x801CF0F4, 0x801CF300, 0x801CF308, 0x801CF74C) for g in range(18, 21)}},
    ),
    # Mute City (grMuteCity, doldecomp src/melee/gr/grmutecity.c). Table grMc_StageCallbacks has 39 rows;
    # only 2 (F-Zero cars: grFZeroCar spawner), 29 (the moving platforms; collision 6-8 via the joint
    # table), 30 (main: the city / track, light set, flags 0xC0000000) and 36/37 (map-anim only) have
    # callbacks. OnLoad creates 0 (no callbacks: animation-only joints, no meshes), computes the camera
    # range / blast zones from the points, then creates 30; group 30's init creates 29 and 2, so with our
    # init neither ever exists. OnLoad also loads map group 38 as the "car coming" HUD model
    # (un_802FD8C4), so the .dat keeps groups 0 and 38 (Canvas.cs). Dead body: grMuteCity_801F04B8
    # (0x490 bytes, the per-frame car / camera script; only called from group 30's vanilla frame
    # callback 801F0120, which we replace). The stage's shadow callback grMuteCity_801F2C10 compares
    # the main group's gp+0xFC..0x10C with a jobj, zeroed here; its touch-line callback only acts while
    # grMc_804D69D4 == 1, which only the (dead) car script sets.
    "GrMc.dat": dict(
        yp_r13=-0x4CD0, table=0x803E30C4, main=30, keep=[], empty=0x801F01B0, dead=0x801F04B8, dead_size=0x490,
        joint_count=(0x803E340C, 3),
        rows={2: (0x801F044C, 0x801F04A8, 0x801F04B0, 0x801F04B4),
              29: (0x801F01B4, 0x801F0288, 0x801F0290, 0x801F040C),
              30: (0x801EFDF8, 0x801F0118, 0x801F0120, 0x801F01B0),
              36: (0x801F0410, 0x801F043C, 0x801F0444, 0x801F0448),
              37: (0x801F0410, 0x801F043C, 0x801F0444, 0x801F0448)},
        zero=[0xFC, 0x100, 0x104, 0x108, 0x10C],
    ),
    # Flat Zone (grFlatzone, doldecomp src/melee/gr/grflatzone.c). grFz_StageCallbacks has 9 rows; row 2 is the
    # main group (Ground_InitMapColl + animation, the platform-layout timer; light set and fog: flags 0xC0000000).
    # OnLoad (grFlatzone_80216E78) creates 0-6 and 8, then: grFlatzone_80218060(1) picks group 5's platform layout
    # and plays map animation 9 on it (grAnime_801C8138 does not range-check the index: on an emptied group it
    # would read past the one-entry animation list) -> nop; camera near / far 1.0 / 1000 (Camera_800311DC /
    # 800311CC: a far plane of 1000 would clip the Canvas backdrops at z -1300) -> nop; blast zone bottom moved 50
    # below the points' (Ground_801C3990) -> nop, so the doc's blast zone stands. Nothing reads group 2's Ground
    # struct once the other groups' callbacks are empty (only their frame callbacks write its xC7); the stage
    # callbacks 802182B4 / 802182BC return NULL / 1. No joint table. Dead body: group 2's own frame callback
    # (grFlatzone_802171D4, 0x1FC bytes, only referenced from the table). Fighter code flattens every fighter on
    # Flat Zone (Fighter_80068E64: scale.z = ftCommonData x7E4 when grkind == Gr_Kind_Flatzone; ftCo_8009DD94
    # squashes the bone dynamics the same way): those three grkind tests are turned into plain branches, so
    # fighters on the custom stage keep their normal depth.
    "GrFz.dat": dict(
        yp_r13=-0x4BF0, table=0x803E7940, main=2, keep=[], empty=0x80217064, dead=0x802171D4, dead_size=0x1FC,
        joint_count=None,
        rows={0: (0x80217030, 0x8021705C, 0x80217064, 0x80217068),
              1: (0x802173D4, 0x80217430, 0x80217438, 0x8021743C),
              2: (0x8021707C, 0x802171CC, 0x802171D4, 0x802173D0),
              3: (0x80217648, 0x802176B4, 0x802176BC, 0x80217CD0),
              4: (0x80217CD4, 0x80217D28, 0x80217D30, 0x80217DA4),
              5: (0x80217450, 0x802174E4, 0x802174EC, 0x80217644),
              6: (0x80217DA8, 0x80217DFC, 0x80217E04, 0x80217E78),
              7: (0x80217E7C, 0x80217E80, 0x80217E88, 0x80217E8C),
              8: (0x80217E90, 0x80217EE8, 0x80217EF0, 0x8021805C)},
        words=[(0x80216EFC, 0x48001165, NOP),            # OnLoad: bl grFlatzone_80218060 (li r3, 1)
               (0x80216F0C, 0x4BE1A2D1, NOP),            # OnLoad: bl Camera_800311DC (near 1.0)
               (0x80216F14, 0x4BE1A2B9, NOP),            # OnLoad: bl Camera_800311CC (far 1000)
               (0x80216F24, 0x4BFACA6D, NOP),            # OnLoad: bl Ground_801C3990 (blast bottom - 50)
               (0x80068E78, 0x40820014, 0x48000014),     # Fighter_80068E64: never the flat scale.z
               (0x8009DDD4, 0x4082005C, 0x4800005C),     # ftCo_8009DD94: no flat bone dynamics (enter)
               (0x8009DFBC, 0x408200D4, 0x480000D4)],    # ftCo_8009DD94: (leave)
        stage_id=27, sss=("IconLargeMatAnimJoint", 1, 1, 3, 23), name="Flat Zone",
    ),
    # Poke Floats (grPura, doldecomp src/melee/gr/grpura.c). stage_callbacks has 28 rows: row 4 is the main group
    # (the floats; fog desc: flags 0x40000000), row 27 only carries the light set (flags 0x80000000; never created:
    # Ground_801C466C reads its desc from the archive, and Takeover.EmptyGroup keeps it), rows 2, 3, 5-26 the
    # Pokemon floats group 4's init spawns. OnLoad (grPura_80211D00) creates 0, 1 (sky colour cycle) and 4, computes
    # the camera range from the points, then scales the camera bounds by 0.8 around the camera offset
    # (Ground_801C3880 / 3890 / 38A0 / 38AC) -> nop, so the doc's camera bounds stand. OnStart starts a zako
    # generator with no spawn table (it never spawns). The stage callbacks 802130C0 / 802130C8 return NULL / 1;
    # mpPruneEmptyLines is skipped on this stage (harmless: Canvas has no zero-length lines). No joint table.
    # Dead body: grPura_802125F0 (0x6E4 bytes, the float spawner; only called from group 4's init, replaced).
    "GrPu.dat": dict(
        yp_r13=-0x4C00, table=0x803E6800, main=4, keep=[], empty=0x80211F24, dead=0x802125F0, dead_size=0x6E4,
        joint_count=None,
        rows={0: (0x80211EF0, 0x80211F1C, 0x80211F24, 0x80211F28),
              1: (0x80212024, 0x802120D8, 0x802120E0, 0x8021228C),
              **{g: (0x80212290, 0x80212314, 0x8021231C, 0x802125EC) for g in [2, 3] + list(range(5, 27))},
              4: (0x80211F68, 0x80211FD0, 0x80211FD8, 0x80212020),
              27: (0x80211F2C, 0x80211F58, 0x80211F60, 0x80211F64)},
        words=[(0x80211D7C, 0x4BFB1B05, NOP),            # OnLoad: bl Ground_801C3880 (camera top x 0.8)
               (0x80211D94, 0x4BFB1AFD, NOP),            # bl Ground_801C3890 (bottom)
               (0x80211DAC, 0x4BFB1AF5, NOP),            # bl Ground_801C38A0 (left)
               (0x80211DC4, 0x4BFB1AE9, NOP)],           # bl Ground_801C38AC (right)
        stage_id=23, sss=("IconDoubleMatAnimJoint", 1, 1, 9, 15), name="Poke Floats",
    ),
}
# Mute City's stage-select entries (the other slots carry theirs in SLOTS).
SLOTS["GrMc.dat"].update(stage_id=10, sss=("IconDoubleMatAnimJoint", 2, 1, 10, 16), name="Mute City")


def c_define(src, name):
    m = re.search(rf"^#define\s+{name}\s+\(?\s*(-?0x[0-9A-Fa-f]+|-?\d+)\s*\)?", src, re.M)
    if not m:
        raise RuntimeError(f"#define {name} not found")
    return int(m.group(1), 0)


def bl(src, dst):
    return 0x48000001 | ((dst - src) & 0x03FFFFFC)


def init_code(va, state_off, zero, init_call=None):
    """M's init: Ground_InitMapColl(gobj->hsd_obj, gp->map_id); then clear the init flag and `zero`.
    With init_call (the slot's yakumono_param r13 offset, for stages whose .c has #define INIT_CALL 1)
    it then also runs the blob once as entry(gobj, 1, 0): at load time, before the fighters are placed
    (Canvas moves the spawn / camera / blast-zone points there)."""
    w = [0x7C0802A6, 0x90010004, 0x9421FFF0, 0x93E1000C, 0x7C7F1B78,   # prologue, r31 = gobj
         0x8083002C,                                                    # lwz r4, 0x2C(r3)  gp
         0x80840014,                                                    # lwz r4, 0x14(r4)  map_id
         0x80630028,                                                    # lwz r3, 0x28(r3)  jobj
         None,                                                          # bl Ground_InitMapColl
         0x809F002C,                                                    # lwz r4, 0x2C(r31)
         0x38000000]                                                    # li r0, 0
    w[8] = bl(va + 8 * 4, FN_INITMAPCOLL)
    for off in [state_off] + list(zero):
        w.append(0x90040000 | off)                                      # stw r0, off(r4)
    # x10_flags.b5: draw through the stage renderer (grDisplay_801C5B90), as the vanilla main
    # groups of Kongo Jungle 64, Venom and Peach's Castle set in their init.
    w += [0x88040010, 0x60000004, 0x98040010]                          # lbz r0,0x10(r4); ori r0,r0,4; stb
    if init_call is not None:
        d = init_call & 0xFFFF
        call = [0x806D0000 | d,                                         # lwz r3, yp(r13)
                0x2C030000,                                             # cmpwi r3, 0
                None,                                                   # beq skip
                0x38630000 | CODE_OFF,                                  # addi r3, r3, CODE_OFF
                0x3C800001,                                             # lis r4, 1: 64 KB (covers any blob)
                None,                                                   # bl ICInvalidateRange
                0x818D0000 | d,                                         # lwz r12, yp(r13)
                0x398C0000 | CODE_OFF, 0x7D8903A6,                      # addi r12, r12, CODE_OFF; mtctr r12
                0x7FE3FB78, 0x38800001, 0x38A00000, 0x4E800421]         # mr r3, r31; li r4, 1; li r5, 0; bctrl
        call[2] = 0x41820000 | ((len(call) - 2) * 4)                    # skip: past the bctrl
        call[5] = bl(va + 4 * (len(w) + 5), FN_ICINVALIDATE)
        w += call
    w += [0x80010014, 0x83E1000C, 0x38210010, 0x7C0803A6, 0x4E800020]   # epilogue
    return w


def store_code(stores):
    """A group init that only writes constants into its Ground struct: [(offset, value, 'w'|'h')]."""
    w = [0x8083002C]                                                    # lwz r4, 0x2C(r3)
    for off, val, kind in stores:
        w.append(0x38000000 | (val & 0xFFFF))                           # li r0, val
        w.append((0x90040000 if kind == "w" else 0xB0040000) | off)    # stw / sth r0, off(r4)
    return w + [0x4E800020]


def patches(slot, c_path, defines=None):
    """(stub_va, yp_r13, dol_words, dol_code) for a takeover stage on `slot`. defines: the -D values the blob
    is compiled with (they override the .c file's #ifndef defaults)."""
    s = SLOTS[slot]
    src = open(c_path).read()
    defines = defines or {}
    state_off = defines.get("GP_STATE", None)
    state_off = c_define(src, "GP_STATE") if state_off is None else state_off
    yp_r13 = defines.get("YP_R13", None)
    yp_r13 = c_define(src, "YP_R13") if yp_r13 is None else yp_r13
    if yp_r13 != s["yp_r13"]:
        raise RuntimeError(f"{c_path}: YP_R13 {yp_r13:#x} does not match {slot}'s {s['yp_r13']:#x}")
    dead, m = s["dead"], s["main"]
    init_va = dead + INIT_OFF
    init_call = yp_r13 if re.search(r"^#define\s+INIT_CALL\s+1\b", src, re.M) else None
    code = [(init_va, init_code(init_va, state_off, s.get("zero", []), init_call))]
    nxt = init_va + 4 * len(code[0][1])
    extra = {}
    for g, stores in s.get("extra_init", {}).items():
        nxt = (nxt + 15) & ~15
        words = store_code(stores)
        code.append((nxt, words))
        extra[g] = nxt
        nxt += 4 * len(words)
    if nxt > dead + s["dead_size"]:
        raise RuntimeError(f"{slot}: takeover code overflows the dead body")

    words = []
    def put(g, idx, new):
        va = s["table"] + GROUP * g + 4 * idx
        old = s["rows"][g][idx]
        if old != new:
            words.append((va, old, new))
    for g in s["rows"]:
        if g == m:
            put(g, 0, init_va)
            put(g, 2, dead)
            put(g, 3, s["empty"])
        elif g in s["keep"]:
            continue
        else:
            put(g, 0, extra.get(g, s["empty"]))
            put(g, 2, s["empty"])
            put(g, 3, s["empty"])
    if s["joint_count"]:
        va, n = s["joint_count"]
        words.append((va, n, 0))
    words += list(s.get("words", []))
    return dead, yp_r13, words, code


def stage_cfg(key, title, slot, source, entry, stage_id, iso, xdelta, sss, draw_icon, defines=None):
    """A STAGES entry for build.py (dol_words / dol_code are computed at build time). defines:
    {name: int} passed to the blob as -D flags (slot-parameterised blobs: Canvas)."""
    c_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), source)
    def words():
        return patches(slot, c_path, defines)[2]
    def code():
        return patches(slot, c_path, defines)[3]
    s = SLOTS[slot]
    return dict(source=source, entry=entry, builder_mode=key, stage_id=stage_id, yp_r13=s["yp_r13"],
                iso=iso, xdelta=xdelta, sss=sss, subtitle="PHYSICS STAGE", stub_va=s["dead"],
                dol_words=words, dol_code=code, icon=draw_icon, defines=dict(defines or {}))


# ── Stage-select icons (PIL) ──

def _sky(d, w, h, top, bot):
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)) + (255,))


def icon_crumble(w, h):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h)); d = ImageDraw.Draw(im)
    _sky(d, w, h, (250, 150, 70), (120, 50, 90))
    y = h * 0.55
    d.rectangle([0, y, w * 0.14, h], fill=(90, 70, 60, 255))
    d.rectangle([w * 0.86, y, w, h], fill=(90, 70, 60, 255))
    n = 6
    tw = (w * 0.72) / n
    for k in range(n):
        x0 = w * 0.14 + k * tw
        dy = (h * 0.25 if k == 2 else 0) + (h * 0.05 if k == 3 else 0)
        col = (150, 120, 95, 255) if k != 3 else (110, 85, 70, 255)
        d.rectangle([x0 + 1, y + dy, x0 + tw - 1, y + dy + h * 0.08], fill=col)
    return im


def icon_seesaw(w, h):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h)); d = ImageDraw.Draw(im)
    _sky(d, w, h, (120, 190, 250), (200, 235, 255))
    cx, cy = w / 2, h * 0.62
    d.polygon([(cx, cy), (cx - w * 0.1, h * 0.95), (cx + w * 0.1, h * 0.95)], fill=(120, 90, 60, 255))
    import math
    a = math.radians(14)
    dx, dy = math.cos(a) * w * 0.44, math.sin(a) * w * 0.44
    d.line([(cx - dx, cy - dy), (cx + dx, cy + dy)], fill=(170, 110, 60, 255), width=max(3, h // 10))
    return im


def icon_portal(w, h):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h)); d = ImageDraw.Draw(im)
    _sky(d, w, h, (20, 10, 40), (60, 30, 90))
    d.rectangle([w * 0.25, h * 0.6, w * 0.75, h * 0.7], fill=(150, 150, 170, 255))
    d.ellipse([w * 0.03, h * 0.25, w * 0.2, h * 0.6], outline=(80, 200, 255, 255), width=2)
    d.ellipse([w * 0.8, h * 0.25, w * 0.97, h * 0.6], outline=(255, 150, 60, 255), width=2)
    d.ellipse([w * 0.38, h * 0.05, w * 0.62, h * 0.2], outline=(255, 150, 60, 255), width=2)
    return im


def icon_topple(w, h):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h)); d = ImageDraw.Draw(im)
    _sky(d, w, h, (100, 170, 255), (180, 220, 255))
    y = h * 0.6
    d.rectangle([0, y, w * 0.25, h], fill=(150, 90, 50, 255))
    d.rectangle([w * 0.75, y, w, h], fill=(150, 90, 50, 255))
    d.rectangle([w * 0.25, y - h * 0.08, w * 0.5, y], fill=(200, 160, 110, 255))
    d.polygon([(w * 0.75, y), (w * 0.67, y - h * 0.45), (w * 0.6, y - h * 0.42), (w * 0.69, y)], fill=(200, 160, 110, 255))
    return im


def icon_barrel(w, h):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h)); d = ImageDraw.Draw(im)
    _sky(d, w, h, (250, 200, 230), (150, 180, 255))
    # A hollow square with a gap at each corner (one colour per side) and a tilted platform, turned.
    base = Image.new("RGBA", (w, h)); bd = ImageDraw.Draw(base)
    cx, cy, s = w / 2, h / 2, min(w, h) * 0.36
    t, e = max(2, s * 0.14), s * 0.62
    bd.rectangle([cx - e, cy + s - t, cx + e, cy + s], fill=(220, 200, 160, 255))
    bd.rectangle([cx + s - t, cy - e, cx + s, cy + e], fill=(200, 90, 90, 255))
    bd.rectangle([cx - e, cy - s, cx + e, cy - s + t], fill=(110, 150, 220, 255))
    bd.rectangle([cx - s, cy - e, cx - s + t, cy + e], fill=(110, 190, 110, 255))
    bd.rectangle([cx - s * 0.3, cy + s * 0.4, cx + s * 0.3, cy + s * 0.4 + max(1, t * 0.5)], fill=(235, 205, 125, 255))
    base = base.rotate(-25, resample=Image.BICUBIC, center=(cx, cy))
    im.alpha_composite(base)
    d.arc([w * 0.04, h * 0.04, w * 0.96, h * 0.96], 200, 320, fill=(255, 255, 255, 255), width=2)
    return im


def icon_canvas(w, h):
    """Stage Builder Canvas: a few tinted blocks, a ramp and a disc on a sky gradient."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h)); d = ImageDraw.Draw(im)
    _sky(d, w, h, (80, 140, 235), (200, 228, 250))
    g = h * 0.68
    d.rectangle([w * 0.08, g, w * 0.92, h * 0.86], fill=(96, 170, 80, 255))
    d.rectangle([w * 0.08, h * 0.80, w * 0.92, h], fill=(130, 92, 60, 255))
    d.polygon([(w * 0.08, g), (w * 0.3, g), (w * 0.3, g - h * 0.18)], fill=(200, 200, 210, 255))
    d.rectangle([w * 0.42, h * 0.38, w * 0.66, h * 0.43], fill=(235, 205, 125, 255))
    d.ellipse([w * 0.70, g - h * 0.26, w * 0.86, g - h * 0.04], fill=(220, 90, 90, 255))
    for i in range(1, 4):
        x = w * i / 4
        d.line([(x, 0), (x, h)], fill=(255, 255, 255, 60))
    return im


def icon_builder(w, h):
    """Stage Builder ISO: grid paper with a few blocks being placed and a cursor crosshair."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h)); d = ImageDraw.Draw(im)
    _sky(d, w, h, (40, 70, 140), (70, 110, 190))
    for i in range(0, w, max(4, w // 8)):
        d.line([(i, 0), (i, h)], fill=(140, 180, 255, 255))
    for i in range(0, h, max(4, w // 8)):
        d.line([(0, i), (w, i)], fill=(140, 180, 255, 255))
    g = h * 0.72
    d.rectangle([w * 0.1, g, w * 0.9, h * 0.86], fill=(96, 170, 80, 255), outline=(255, 255, 255, 255))
    d.polygon([(w * 0.1, g), (w * 0.32, g), (w * 0.32, g - h * 0.2)], fill=(200, 200, 210, 255), outline=(255, 255, 255, 255))
    d.rectangle([w * 0.5, h * 0.36, w * 0.78, h * 0.42], fill=(235, 205, 125, 255), outline=(255, 230, 80, 255))
    cx, cy, r = w * 0.64, h * 0.39, h * 0.16
    d.line([(cx - r, cy), (cx + r, cy)], fill=(255, 255, 255, 255), width=2)
    d.line([(cx, cy - r), (cx, cy + r)], fill=(255, 255, 255, 255), width=2)
    return im
