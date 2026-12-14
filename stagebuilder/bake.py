#!/usr/bin/env python3
"""Bake a StageDoc into a data-only stage plan for Melee Unlocked.

Melee Unlocked's Source Port runs the game from C source. It never runs PowerPC code from a disc
or a stage file, so a stage for it has to be plain data that a retail stage's own code can drive.
This module turns a StageDoc (JSON, see stagedoc.py) into a *bake plan*: every shape and prop as
world-space geometry, the complete collision data (vertices, typed lines, line groups), the moving
shapes as animated joints, and the stage settings. hsdtool's `bake` command writes the plan into the
host stage's .dat (hsdtool/Bake.cs); mu_export.py drives the whole thing.

Host: Battlefield (GrNBa.dat). Its retail code (decomp gr/grbattle.c) is generic enough to carry any
layout without changes:
  map gobj 0      created with its animation set 0 and no collision binding: the static layout
                  (static collision lines need no joint)
  map gobj 6      Ground_InitMapCollAndAnim at creation and Ground_UpdateMapColl every frame: the
                  moving shapes (move / spin), as looping joint animations with their collision
                  groups bound to the joints. It also carries the stage's lights and fog.
  map gobj 1/2/4  the backgrounds: the stage code switches between them every 40-60 s (BG gobj 3
                  plays the transition), so a doc can give up to three
  map gobj 5      the background in the single-player modes
This is the same approach m-ex stages without code of their own use (their MxDt row names
Battlefield's callbacks), and the rows Melee Unlocked's Source Port loads natively for them.

What needs stage code cannot be data: crumble, bounce, conveyor and breakable behaviours, the
flipper / item spawner objects and the title card are reported as warnings and baked as static.

Usage:
  bake.py plan IN.json OUT.plan.json     write the plan (and print the warnings)
  bake.py check IN.json                  validate only
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stagedoc  # noqa: E402

PLAN_FORMAT = "mu-stage-plan/2"  # bump with every plan layout change hsdtool depends on (/2: live_pool outlines)

# Hosts the baker can write into ("stage": the external stage id). Battlefield and Final Destination get the Stage
# Builder's sky; the backdrop hosts keep their own backdrop and the hazards that need no platform (hsdtool Bake.cs
# HostRoles), and are played by the native module's live pool in the game only (base_plan.py): mu_export.py does
# not bake them into a file.
HOSTS = {
    "battlefield": dict(file="GrNBa.dat", static=0, movers=6, backgrounds=[1, 2, 4], single_player_bg=5,
                        label="Battlefield", stage=31),
    "finaldestination": dict(file="GrNLa.dat", static=0, movers=3, backgrounds=[1], single_player_bg=1,
                             label="Final Destination", stage=32),
    "dreamland": dict(file="GrOp.dat", static=-1, movers=0, backgrounds=[], single_player_bg=-1,
                      label="Dream Land", stage=28, backdrop=True),
    "yoshistory": dict(file="GrSt.dat", static=-1, movers=0, backgrounds=[], single_player_bg=-1,
                       label="Yoshi's Story", stage=8, backdrop=True),
    "fountain": dict(file="GrIz.dat", static=-1, movers=0, backgrounds=[], single_player_bg=-1,
                     label="Fountain of Dreams", stage=2, backdrop=True),
}

# Stage slots a baked stage can be installed in (file stem: external stage id, the stage select's). The Melee
# Unlocked Stage Builder fork plays a Stage Builder file in any of these with its host's code, offline (it looks for
# the "sb_stage_<host>" root hsdtool writes). Plain Melee Unlocked plays it only in its host's own slot. Corneria
# (its file name has no .dat) and the unused slots are left out.
SLOTS = {
    "GrIz": 2, "GrPs": 3, "GrCs": 4, "GrKg": 5, "GrZe": 6, "GrSt": 8, "GrOt": 9, "GrMc": 10, "GrRc": 11,
    "GrGd": 12, "GrGb": 13, "GrSh": 14, "GrKr": 15, "GrYt": 16, "GrGr": 17, "GrFs": 18, "GrI1": 19, "GrI2": 20,
    "GrVe": 22, "GrPu": 23, "GrBb": 24, "GrIm": 25, "GrFz": 27, "GrOp": 28, "GrOy": 29, "GrOk": 30,
    "GrNBa": 31, "GrNLa": 32,
}

# The map parts (map_head model groups) of each slot's retail file. Melee Unlocked keeps the game's own stage when a
# replacement file has fewer (its stage code makes an object per part), so a stage baked for a slot is padded to this
# many (hsdtool Bake.cs PadMapParts). Read from a vanilla NTSC 1.02 disc.
SLOT_MAP_PARTS = {
    "GrIz": 5, "GrPs": 10, "GrCs": 21, "GrKg": 11, "GrZe": 10, "GrSt": 4, "GrOt": 6, "GrMc": 39, "GrRc": 7,
    "GrGd": 7, "GrGb": 10, "GrSh": 3, "GrKr": 5, "GrYt": 2, "GrGr": 7, "GrFs": 7, "GrI1": 4, "GrI2": 5,
    "GrVe": 8, "GrPu": 28, "GrBb": 41, "GrIm": 9, "GrFz": 8, "GrOp": 8, "GrOy": 6, "GrOk": 4,
    "GrNBa": 7, "GrNLa": 10,
}

# Melee's collision budget: mpIsland's visited[0x600] caps a stage at 1535 lines.
MAX_LINES = 1535
# The in-game editor's live pool (hsdtool/Bake.cs, native/stagebuilder/mu_gr_stagebuilder.c): box slots (unit cubes,
# each with a 4-line dynamic collision square) and triangle slots (unit right-triangle prisms, drawn only).
LIVE_POOL_BOX_SLOTS = 64
LIVE_POOL_TRI_SLOTS = 112
LIVE_POOL_OUTLINES = 6        # collision outlines for solid circles, wedges and polygons placed in a match
LIVE_POOL_OUTLINE_VERTS = 16   # corners per outline (a polygon has at most 16; fewer are filled by splitting edges)
LIVE_POOL_LINES = 4 * LIVE_POOL_BOX_SLOTS + LIVE_POOL_OUTLINES * LIVE_POOL_OUTLINE_VERTS
MAX_ITEM_SPAWNS = 20

# CollPhysics bits (HSDRaw): Top 1, Bottom 2, Right 4, Left 8; 0x10 = dynamic (re-sorted every frame from the
# line's current direction, needed for anything that rotates).
TOP, BOTTOM, RIGHT, LEFT, DYN = 1, 2, 4, 8, 0x10
# CollProperty bits: 1 drop-through, 2 ledge grab, 4 enabled only while the line is a floor.
P_DROP, P_LEDGE, P_FLOOR_ONLY = 1, 2, 4
# CollMaterial per texture (stagedoc.TEXTURES order): footstep sounds, ice is slippery.
TEX_MATERIAL = [2, 3, 1, 1, 4, 6, 15, 1, 3, 0, 0, 10, 1, 5, 7, 0]
# Prop collision boxes (cx, cy, w, h at scale 1) and materials, stagedoc.PROP_KINDS order (hsdtool/Parts.cs).
PROP_BOX = [(0, 16, 28, 32), (0, 7, 26, 14), (0, 5.5, 17, 11), (0, 6, 12, 12), (0, 8.5, 13, 17), (0, 15, 13, 30),
            (6, 16, 16, 32), (0, 11.5, 8, 23)]
PROP_MATERIAL = [4, 2, 1, 4, 5, 1, 0, 0]
# doc.music -> BGM id (lbAudioAx hps_files index); index 0 keeps the host's own music.
BGM = [None, 85, 92, 49, 96, 6, 3, 97, 4, 34, 75, 66]
BACKGROUNDS = ["sky", "space", "sunset", "night", "host"]
# Data-only behaviours (the rest need stage code).
DATA_BEHAVIOURS = {"none", "move", "spin", "swing"}
# Swing and pendulum: how far the pivot is above the shape's centre when its length is 0 (gr_stagebuilder.h).
HANG_DEFAULT_LENGTH = {"swing": 40.0, "pendulum": 58.0}
ROPE_WIDTH = 1.5        # sb_live_pool.h SB_POOL_ROPE_WIDTH
ROPE_TEXTURE = 4        # wood (SB_POOL_ROPE_TEXTURE)


def hang_length(bty, b):
    """A swing or pendulum's length (its behaviour's b) as the game reads it (gr_stagebuilder.h sb_hang_length)."""
    if not b:
        return HANG_DEFAULT_LENGTH[bty]
    return min(max(float(b), 5.0), stagedoc.MAX_HANG_LENGTH)


def _rope_mesh(s, index, pivot, origin=(0.0, 0.0)):
    """The rope of a swing or pendulum: a thin strip from its pivot down to its centre, in its own plane."""
    hw = ROPE_WIDTH / 2
    (px, py), (cx, cy) = pivot, (s["x"], s["y"])
    outline = [(px - hw, py), (px + hw, py), (cx + hw, cy), (cx - hw, cy)]
    rope = dict(s, solidity=1, texture=ROPE_TEXTURE, tint=[255, 255, 255], uvscale=0)
    return _mesh(rope, outline, index, origin)

# The MU edition has no fixed-size buffer: limits come from the collision budget instead.
LIMITS = dict(max_shapes=512, max_props=256, max_items=MAX_ITEM_SPAWNS, max_poly=512, max_poly_points=64, max_objects=32)


def _rot(px, py, c, s):
    return px * c - py * s, px * s + py * c


def _signed_area(p):
    return 0.5 * sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p)))


def local_outline(s):
    """A normalized shape -> its outline around its centre (unrotated, world units), clockwise."""
    k, w, h = s["kind"], s["w"], s["h"]
    if k == 0 or k == 3:                                   # box; slab (a thin box with a top line)
        p = [(-w / 2, h / 2), (w / 2, h / 2), (w / 2, -h / 2), (-w / 2, -h / 2)]
    elif k == 1:                                           # wedge rising to the right (mirror: to the left)
        p = [(-w / 2, -h / 2), (w / 2, h / 2), (w / 2, -h / 2)]
        if s["flags"] & stagedoc.FLAG_MIRROR:
            p = [(w / 2, -h / 2), (-w / 2, -h / 2), (-w / 2, h / 2)]
    elif k == 2:                                           # 16-gon with a flat top
        p = [(w / 2 * math.cos(a), h / 2 * math.sin(a))
             for a in (math.pi / 2 + math.pi / 16 - i * math.pi / 8 for i in range(16))]
    else:                                                  # polygon
        p = [(vx / stagedoc.POLY_UNIT * w, vy / stagedoc.POLY_UNIT * h) for vx, vy in s["points"]]
    if _signed_area(p) > 0:                                # counter-clockwise -> clockwise
        p = p[::-1]
    return p


def world_outline(s):
    a = s["rot"] / 65536.0 * 2 * math.pi
    c, sn = math.cos(a), math.sin(a)
    return [(s["x"] + x, s["y"] + y) for x, y in (_rot(px, py, c, sn) for px, py in local_outline(s))]


def triangulate(p):
    """Ear clipping of a simple clockwise polygon -> index triples, each clockwise."""
    idx = list(range(len(p)))
    tris = []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def inside(q, a, b, c):
        d1, d2, d3 = cross(a, b, q), cross(b, c, q), cross(c, a, q)
        return (d1 <= 0 and d2 <= 0 and d3 <= 0) or (d1 >= 0 and d2 >= 0 and d3 >= 0)

    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        n = len(idx)
        for i in range(n):
            a, b, c = idx[(i - 1) % n], idx[i], idx[(i + 1) % n]
            if cross(p[a], p[b], p[c]) >= 0:               # not convex for a clockwise outline
                continue
            if any(inside(p[j], p[a], p[b], p[c]) for j in idx if j not in (a, b, c)):
                continue
            tris.append((a, b, c))
            del idx[i]
            break
        else:                                              # degenerate: fan the rest
            break
    for i in range(1, len(idx) - 1):
        tris.append((idx[0], idx[i], idx[i + 1]))
    return tris


def line_kind(dx, dy):
    """Direction of a clockwise outline's edge -> CollPhysics (the Canvas engine's thresholds)."""
    tan30, tan60 = 0.577350295784245, 1.7320508368950045
    if dx > 0:
        return LEFT if dy / dx > tan60 else RIGHT if dy / dx < -tan60 else TOP
    if dx < 0:
        return RIGHT if dy / dx > tan30 else LEFT if dy / dx < -tan30 else BOTTOM
    return LEFT if dy > 0 else RIGHT


def prune_spikes(pts):
    """Drops corners where the outline doubles back on itself (a zero-area spike, as a polygon closed by walking
    back over its first edge). A spike leaves two lines on top of each other, which catch fighters walking over
    the corner. Repeats until none is left, so a spike several corners long goes too."""
    pts = list(pts)
    changed = True
    while changed and len(pts) >= 3:
        changed = False
        for i in range(len(pts)):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]
            lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
            if lu < 1e-4 or lv < 1e-4 or (abs(ux * vy - uy * vx) <= 1e-3 * lu * lv and ux * vx + uy * vy < 0):
                del pts[i]
                changed = True
                break
    return pts


class Collision:
    """Collects per-group closed loops / chains, then lays the lines out the way coll_data wants them:
    sections by type (top, bottom, right, left, dynamic), each group's lines contiguous in each section."""

    def __init__(self):
        self.groups = []                                   # each: dict(verts=[(x, y)], lines=[(a, b, kind, prop, mat, next, prev)])

    def add_loop(self, pts, prop, mat, dynamic, only_floor=False, only_kind=None):
        """A closed clockwise loop (or, with only_kind a mask of TOP and/or BOTTOM, the chains of its floor-facing
        and/or ceiling-facing edges; only_floor is only_kind=TOP). A dynamic chain keeps the rest pose's edges."""
        if only_floor:
            only_kind = TOP
        clean = []
        for pt in pts:
            if not clean or math.hypot(pt[0] - clean[-1][0], pt[1] - clean[-1][1]) >= 1e-4:
                clean.append(pt)
        if len(clean) >= 2 and math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) < 1e-4:
            clean.pop()
        clean = prune_spikes(clean)
        if len(clean) < 3:
            return None
        pts = clean
        n = len(pts)
        kinds = [line_kind(pts[(i + 1) % n][0] - pts[i][0], pts[(i + 1) % n][1] - pts[i][1]) for i in range(n)]
        lines = []
        if only_kind is not None:
            keep = [i for i in range(n) if kinds[i] & only_kind]
            if not keep:
                return None
            for i in keep:
                prv = (i - 1) % n if (i - 1) % n in keep else None
                nxt = (i + 1) % n if (i + 1) % n in keep else None
                lines.append([i, (i + 1) % n, kinds[i] | (DYN if dynamic else 0), prop, mat, prv, nxt])
            remap = {i: j for j, i in enumerate(keep)}
            for ln in lines:
                ln[5] = remap.get(ln[5]) if ln[5] is not None else None
                ln[6] = remap.get(ln[6]) if ln[6] is not None else None
        else:
            for i in range(n):
                k = kinds[i] | (DYN if dynamic else 0)
                # next = the line ending where this one starts, prev = the line starting where it ends
                lines.append([i, (i + 1) % n, k, prop, mat, (i - 1) % n, (i + 1) % n])
        self.groups.append(dict(verts=list(pts), lines=lines, dynamic=dynamic))
        return len(self.groups) - 1

    def add_slab(self, a, b, prop_top, prop_bottom, mat, dynamic):
        """A slab: its top line a -> b, plus (if prop_bottom is not None) the underside b -> a, linked."""
        k = line_kind(b[0] - a[0], b[1] - a[1])
        lines = [[0, 1, k | (DYN if dynamic else 0), prop_top, mat, None, None]]
        if prop_bottom is not None:
            kb = line_kind(a[0] - b[0], a[1] - b[1])
            lines[0][5] = lines[0][6] = 1
            lines.append([1, 0, kb | (DYN if dynamic else 0), prop_bottom, mat, 0, 0])
        self.groups.append(dict(verts=[a, b], lines=lines, dynamic=dynamic))
        return len(self.groups) - 1

    def add_segments(self, group, segs, kind, prop, mat, dynamic):
        """Unlinked lines a -> b added to an existing group (so they move with it)."""
        g = self.groups[group]
        for a, b in segs:
            v = len(g["verts"])
            g["verts"].extend([a, b])
            g["lines"].append([v, v + 1, kind | (DYN if dynamic else 0), prop, mat, None, None])

    def line_count(self):
        return sum(len(g["lines"]) for g in self.groups)

    def build(self):
        verts, lines, groups = [], [], []
        # global line index of (group, local line), assigned section by section
        where = {}
        sections = []
        order = [("top", TOP), ("bottom", BOTTOM), ("right", RIGHT), ("left", LEFT), ("dynamic", DYN)]
        for name, bit in order:
            start = len(lines)
            for gi, g in enumerate(self.groups):
                for li, ln in enumerate(g["lines"]):
                    sec = "dynamic" if ln[2] & DYN else {TOP: "top", BOTTOM: "bottom", RIGHT: "right", LEFT: "left"}[ln[2]]
                    if sec == name:
                        where[(gi, li)] = len(lines)
                        lines.append((gi, li))
            sections.append((name, start, len(lines) - start))
        vstart = []
        for g in self.groups:
            vstart.append(len(verts))
            verts.extend(g["verts"])
        out_lines = []
        for gi, li in lines:
            a, b, k, prop, mat, nxt, prv = self.groups[gi]["lines"][li]
            v0 = vstart[gi]
            out_lines.append(dict(v1=v0 + a, v2=v0 + b, phys=k, prop=prop, mat=mat,
                                  next=where[(gi, nxt)] if nxt is not None else -1,
                                  prev=where[(gi, prv)] if prv is not None else -1))
        for gi, g in enumerate(self.groups):
            rec = dict(verts=[vstart[gi], len(g["verts"])])
            for name, _ in order:
                idx = sorted(where[(gi, li)] for li in range(len(g["lines"]))
                             if (sec := ("dynamic" if g["lines"][li][2] & DYN else
                                         {TOP: "top", BOTTOM: "bottom", RIGHT: "right", LEFT: "left"}[g["lines"][li][2]])) == name)
                rec[name] = [idx[0], len(idx)] if idx else [-1, 0]
                if idx and idx[-1] - idx[0] + 1 != len(idx):
                    raise AssertionError("group lines not contiguous")
            xs, ys = [v[0] for v in g["verts"]], [v[1] for v in g["verts"]]
            rec["bbox"] = [min(xs) - 0.5, min(ys) - 0.5, max(xs) + 0.5, max(ys) + 0.5]
            groups.append(rec)
        return dict(vertices=[[round(x, 4), round(y, 4)] for x, y in verts], lines=out_lines, groups=groups,
                    sections={name: [start, count] for name, start, count in sections})


def normalize(doc):
    """A JSON StageDoc (dict) -> the normalized doc with the MU edition's extra fields."""
    d = stagedoc.normalize(doc, **LIMITS)
    host = str(doc.get("host", "battlefield")).lower()
    if host not in HOSTS:
        raise stagedoc.DocError(f"host: one of {', '.join(HOSTS)}")
    d["host"] = host
    bgs = doc.get("backgrounds")
    if bgs is None:
        bgs = [stagedoc.BACKGROUNDS[d["background"]]]
    if isinstance(bgs, str):
        bgs = [bgs]
    if not 1 <= len(bgs) <= 3:
        raise stagedoc.DocError("backgrounds: 1 to 3 names (the host cycles through them)")
    for b in bgs:
        if b not in BACKGROUNDS:
            raise stagedoc.DocError(f"backgrounds: unknown {b!r} (one of {', '.join(BACKGROUNDS)})")
    d["backgrounds"] = list(bgs)
    rates = doc.get("item_rates", {})
    for k, v in rates.items():
        if k not in stagedoc.ITEMS:
            raise stagedoc.DocError(f"item_rates: unknown item {k!r}")
        if not 0 <= int(v) <= 32767:
            raise stagedoc.DocError(f"item_rates.{k}: 0..32767")
    d["item_rates"] = {k: int(v) for k, v in rates.items()}
    cam = doc.get("camera_distance")
    if cam is not None:
        if len(cam) != 2 or not 20 <= float(cam[0]) < float(cam[1]) <= 20000:
            raise stagedoc.DocError("camera_distance: [min, max] with 20 <= min < max <= 20000")
        cam = [int(cam[0]), int(cam[1])]
    d["camera_distance"] = cam
    return d


# Depth rules of the console edition's engine (canvas_core.h), kept so stages look the same: decoration sits behind
# the fighters' plane, and every shape is nudged forward a little more than the one before it (later shapes draw in
# front, and coplanar faces never z-fight).
DECO_Z = -26.0
Z_STEP = 0.02


def _mesh(s, outline, index, origin=(0.0, 0.0)):
    z = s["z"] * 5.0 + (DECO_Z if s["solidity"] == 0 else 0.0) + Z_STEP * index
    depth = (s["depth"] * 5.0) if s["depth"] else 20.0
    ox, oy = origin
    return dict(outline=[[round(x - ox, 4), round(y - oy, 4)] for x, y in outline], tris=triangulate(outline),
                z=z, depth=depth, texture=s["texture"], tint=list(s["tint"]), uv=float(s["uvscale"] or 32))


NATIVE_JOINT_BEHAVIOURS = {"crumble", "breakable"}
NATIVE_GROUP_BEHAVIOURS = {"bounce", "conveyor"}


def plan(doc, native=False):
    """JSON StageDoc -> (plan dict, warnings).

    When native=True, crumble/bounce/conveyor/breakable shapes, flipper/item-spawner objects, and the
    in-match title card are baked into the plan's `native` table (written as the `sb_behaviours` SBB2
    root symbol by hsdtool) for Melee Unlocked's native Stage Builder module (native/stagebuilder/)."""
    d = normalize(doc)
    host = HOSTS[d["host"]]
    warn = []
    coll = Collision()
    static_meshes, movers = [], []
    native_behaviours, native_objects = [], []
    # Where each shape lands, for the in-game editor (stagebuilder/ingame.py keeps it with the launched stage):
    # [collision group or -1, DObj index on map gobj 0's layout joint or -1, mover index on map gobj 6 or -1].
    shape_map = []
    for i, s in enumerate(d["shapes"]):
        bty = stagedoc.BEHAVIOURS[s["behaviour"][0]]
        orig_bty = bty
        if bty not in DATA_BEHAVIOURS and not native:
            warn.append(f"shapes[{i}]: behaviour '{bty}' needs stage code, which Melee Unlocked's Source Port does not "
                        f"run; baked as a static shape (pass --native to bake for the native Stage Builder module)")
            bty = "none"
        if bty == "loop":
            warn.append(f"shapes[{i}]: a loop moves only in Melee Unlocked's live pool; baked, it stays put")
        outline = world_outline(s)
        solid = s["solidity"]                  # 0 deco, 1 solid, 2 platform, 3 from above, 4 from below, 5 top and bottom
        mat = TEX_MATERIAL[s["texture"]]
        # Animated movers (move/spin) AND native crumble/breakable shapes get a joint pair under map gobj 6.
        needs_joint = bty in ("move", "spin", "swing") or (native and bty in NATIVE_JOINT_BEHAVIOURS)
        dynamic = needs_joint
        # Ledges on any solid type: the game grabs at the ends of a floor chain whose lines carry the ledge bit.
        ledges = bool(solid and s["flags"] & stagedoc.FLAG_LEDGES)
        prop = P_LEDGE if ledges else 0
        group = None
        if solid:
            if s["kind"] == 3:                             # slab: collision on its top edge
                a, b = _slab_top(outline)
                if solid == 2:
                    group = coll.add_slab(a, b, prop | P_DROP | (P_FLOOR_ONLY if dynamic else 0), None, mat, dynamic)
                elif solid == 3:                           # the top line alone, no drop-through
                    group = coll.add_slab(a, b, prop, None, mat, dynamic)
                elif solid == 4:                           # the underside alone: a ceiling
                    group = coll.add_slab(b, a, 0, None, mat, dynamic)
                    if ledges:
                        coll.add_segments(group, ledge_stubs([(a, b)]), TOP, P_LEDGE | P_DROP, mat, dynamic)
                else:                                      # solid, or solid top and bottom: top line and underside
                    group = coll.add_slab(a, b, prop, 0, mat, dynamic)
            elif solid == 2:
                if dynamic:                                # rotating/moving: whole loop, solid only while a floor
                    group = coll.add_loop(outline, prop | P_DROP | P_FLOOR_ONLY, mat, True)
                else:
                    group = coll.add_loop(outline, prop | P_DROP, mat, False, only_floor=True)
                    if group is None:
                        warn.append(f"shapes[{i}]: platform has no floor-facing edge; no collision")
            elif solid == 5:                               # solid top and bottom: floors and ceilings, no walls
                group = coll.add_loop(outline, prop, mat, dynamic, only_kind=TOP | BOTTOM)
                if group is None:
                    warn.append(f"shapes[{i}]: no floor- or ceiling-facing edge; no collision")
            elif solid in (3, 4):
                # One-way: only the floor-facing (from above) or ceiling-facing (from below) edges. Melee only
                # lands on a floor when falling and only bumps a ceiling when rising, so each is passable from
                # the other side. No drop-through flag (the game forces it on floor-only dynamic lines, so a
                # mover keeps its rest pose's edges instead; on a spinning shape the one-way side turns with it).
                group = coll.add_loop(outline, prop if solid == 3 else 0, mat, dynamic,
                                      only_kind=TOP if solid == 3 else BOTTOM)
                if group is None:
                    warn.append(f"shapes[{i}]: no {'floor' if solid == 3 else 'ceiling'}-facing edge; no collision")
                elif solid == 4 and ledges:
                    # A ledge is the end of a floor, and this shape has none: a short drop-through floor at each
                    # end of its top (where its floors would be) carries the ledge.
                    stubs = ledge_stubs(floor_chains(outline))
                    if stubs:
                        coll.add_segments(group, stubs, TOP, P_LEDGE | P_DROP, mat, dynamic)
            else:
                group = coll.add_loop(outline, prop, mat, dynamic)
        b = s["behaviour"]
        if needs_joint:
            mover_idx = len(movers)
            pivot = [s["x"], s["y"]]
            meshes = [_mesh(s, outline, i)]
            if bty in ("move", "spin", "swing"):
                period = max(2, b[2]) if b[2] else {"move": 240, "spin": 360, "swing": 180}[bty]
                anim = dict(type=bty, period=period)
                if bty == "move":
                    anim.update(dx=b[3], dy=b[4])
                elif bty == "swing":
                    # the shape hangs from a pivot straight above it and turns about it, rope and all
                    angle = b[3] if b[3] else 45.0
                    anim.update(angle=math.radians(max(-180.0, min(180.0, angle))))
                    pivot = [s["x"], s["y"] + hang_length("swing", b[4])]
                    meshes.insert(0, _rope_mesh(s, i, pivot))
                else:
                    anim.update(clockwise=bool(b[1] & stagedoc.BHF_CW))
                    if b[1] & stagedoc.BHF_EASE:
                        warn.append(f"shapes[{i}]: a spin's ease-in plays only in Melee Unlocked's live pool; "
                                        "baked, it turns at full speed from the start")
                    # a shared pivot (offset from the centre in a, b): the joint pair turns about it instead
                    pivot = [s["x"] + b[3], s["y"] + b[4]]
            else:
                anim = dict(type="static")
            shape_map.append([group if group is not None else -1, -1, mover_idx])
            movers.append(dict(pivot=pivot, anim=anim, meshes=meshes,
                               groups=[group] if group is not None else []))
            if native and orig_bty in NATIVE_JOINT_BEHAVIOURS:
                # parent joint = 1 + 2 * mover_idx (for shake/fall), child joint = 2 + 2 * mover_idx (mesh+coll)
                native_behaviours.append(dict(
                    kind=b[0], name=orig_bty, flags=b[1],
                    group=group if group is not None else -1,
                    jobj=1 + 2 * mover_idx,
                    period=b[2], x=s["x"], y=s["y"], w=s["w"], h=s["h"],
                    rot=s["rot"] / 65536.0 * 2 * math.pi,
                    param_a=b[3], param_b=b[4],
                ))
        else:
            shape_map.append([group if group is not None else -1, len(static_meshes), -1])
            # A pendulum is baked at rest, without its rope: in a match the native module hides it and draws it
            # from the live pool (the in-game editor never treats a baked pendulum as left as baked), rope and all.
            static_meshes.append(_mesh(s, outline, i))
            if native and orig_bty in NATIVE_GROUP_BEHAVIOURS and group is not None:
                native_behaviours.append(dict(
                    kind=b[0], name=orig_bty, flags=b[1],
                    group=group, jobj=0xFFFF,
                    period=b[2], x=s["x"], y=s["y"], w=s["w"], h=s["h"],
                    rot=s["rot"] / 65536.0 * 2 * math.pi,
                    param_a=b[3], param_b=b[4],
                ))
    props = []
    for i, p in enumerate(d["props"]):
        kind = stagedoc.PROP_KINDS[p["kind"]]
        solid_prop = bool(p["solid"]) and kind in stagedoc.SOLID_PROPS
        props.append(dict(kind=p["kind"], name=kind, x=p["x"], y=p["y"], z=p["z"] * 5.0 + (0.0 if solid_prop else DECO_Z),
                          scale=p["scale"],
                          rot=p["rot"] / 65536.0 * 360.0, depth=(p["depth"] / 8.0) if p["depth"] else 1.0))
        if p["solid"]:
            if kind not in stagedoc.SOLID_PROPS:
                warn.append(f"props[{i}] ({kind}) can't be solid: drawn as decoration")
                continue
            cx, cy, w, h = PROP_BOX[p["kind"]]
            sc = p["scale"]
            a = p["rot"] / 65536.0 * 2 * math.pi
            c, sn = math.cos(a), math.sin(a)
            box = [(cx - w / 2, cy + h / 2), (cx + w / 2, cy + h / 2), (cx + w / 2, cy - h / 2), (cx - w / 2, cy - h / 2)]
            pts = [(p["x"] + x, p["y"] + y) for x, y in (_rot(bx * sc, by * sc, c, sn) for bx, by in box)]
            coll.add_loop(pts, 0, PROP_MATERIAL[p["kind"]], False)
    if d.get("objects"):
        if native:
            for ob in d["objects"]:
                native_objects.append(dict(
                    kind=ob["kind"], name=stagedoc.OBJ_KINDS[ob["kind"]],
                    item=ob["item"], period=ob["period"], x=ob["x"], y=ob["y"],
                ))
        else:
            warn.append(f"{len(d['objects'])} object(s) (flippers / item spawners) need stage code; left out "
                        "(pass --native for the native Stage Builder module). Item spawn points and item_rates work as data")
    if not coll.groups:
        warn.append("no solid or platform shape: fighters will fall")
    # a dummy floor far below the blast zone keeps the collision data valid even for an empty stage
    coll.add_slab((-1.0, -9500.0), (1.0, -9500.0), 0, None, 0, False)
    stage_groups = len(coll.groups)
    stage_lines = coll.line_count()
    if stage_lines > MAX_LINES - LIVE_POOL_LINES:
        raise stagedoc.DocError(f"{stage_lines} collision lines: Melee allows at most {MAX_LINES}, and the in-game "
                                f"editor keeps {LIVE_POOL_LINES} for shapes placed in a match. Use fewer or simpler "
                                "solid shapes (a circle is 16 lines, a box 4)")
    # The in-game editor's live pool: one dynamic unit square per box slot, linked to that slot's joint (hsdtool
    # puts the joints far below the blast zone; the native module scales, rotates and moves them in a match).
    pool_groups = []
    for _ in range(LIVE_POOL_BOX_SLOTS):
        pool_groups.append(coll.add_loop([(-0.5, 0.5), (0.5, 0.5), (0.5, -0.5), (-0.5, -0.5)], 0, 1, True))
    # Outlines: a closed, linked loop of 16 dynamic lines each, linked to one fixed joint; the native module writes
    # their corners, so a shape's edges join like a baked shape's (no seams between separate collision boxes).
    outline_groups = []
    for _ in range(LIVE_POOL_OUTLINES):
        ring = [(math.cos(-2 * math.pi * k / LIVE_POOL_OUTLINE_VERTS), -9500.0 + math.sin(-2 * math.pi * k / LIVE_POOL_OUTLINE_VERTS))
                for k in range(LIVE_POOL_OUTLINE_VERTS)]  # clockwise
        outline_groups.append(coll.add_loop(ring, 0, 1, True))
    n = coll.line_count()
    bgm = BGM[d["music"]]
    items = [list(p) for p in d["items"]]
    for i, (x, y) in enumerate(d["spawns"]):
        if not any(_above(x, y, g) for g in coll.groups[:stage_groups - 1]):
            warn.append(f"spawn {i + 1} ({x:g}, {y:g}) is not above any solid shape")
    out = dict(
        format=PLAN_FORMAT, host=d["host"], host_file=host["file"], name=d["name"],
        music=bgm, light=list(d["light"]), backgrounds=d["backgrounds"],
        points=dict(spawns=[list(p) for p in d["spawns"]], respawn=list(d["respawn"]), items=items,
                    camera=d["camera"], blast=d["blast"]),
        camera_distance=d["camera_distance"],
        item_rates=[[stagedoc.ITEMS.index(k), v] for k, v in sorted(d["item_rates"].items())],
        static=static_meshes, movers=movers, props=props, collision=coll.build(), shape_map=shape_map,
        live_pool=dict(box_slots=LIVE_POOL_BOX_SLOTS, tri_slots=LIVE_POOL_TRI_SLOTS, groups=pool_groups,
                       outline_groups=outline_groups, outline_verts=LIVE_POOL_OUTLINE_VERTS),
        stats=dict(lines=n, stage_lines=stage_lines, pool_lines=n - stage_lines, shapes=len(d["shapes"]), movers=len(movers), props=len(props),
                   native_behaviours=len(native_behaviours), native_objects=len(native_objects)))
    if native:
        out["native"] = dict(
            behaviours=native_behaviours,
            objects=native_objects,
            title_card=bool(doc.get("title_card", True)),
        )
    return out, warn


LEDGE_STUB = 1.0  # length of the ledge-only floor at each top corner of a "solid from below" shape


def floor_chains(outline):
    """A clockwise outline's runs of floor-facing edges -> [(left end, right end)] (first and last corner)."""
    n = len(outline)
    top = [line_kind(outline[(i + 1) % n][0] - outline[i][0], outline[(i + 1) % n][1] - outline[i][1]) == TOP
           and math.hypot(outline[(i + 1) % n][0] - outline[i][0], outline[(i + 1) % n][1] - outline[i][1]) >= 1e-4
           for i in range(n)]
    if all(top) or not any(top):
        return []
    start = next(i for i in range(n) if top[i] and not top[i - 1])
    chains = []
    for k in range(n):
        i = (start + k) % n
        if top[i] and not top[i - 1]:
            chains.append([i, i])
        elif top[i]:
            chains[-1][1] = i
    return [(outline[a], outline[(b + 1) % n]) for a, b in chains]


def ledge_stubs(chains):
    """Ledge-only floor lines at both ends of each chain: from its left end inward, and inward to its right end.
    Each runs along the chain's straight line from end to end, at most LEDGE_STUB long."""
    segs = []
    for a, b in chains:
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = math.hypot(dx, dy)
        if d < 1e-3:
            continue
        L = min(LEDGE_STUB, d / 2)
        ux, uy = dx / d * L, dy / d * L
        segs.append((a, (a[0] + ux, a[1] + uy)))
        segs.append(((b[0] - ux, b[1] - uy), b))
    return segs


def _slab_top(outline):
    """A slab's top edge. Clockwise, the top edge runs left to right: the most rightward edge."""
    n = len(outline)

    def rightward(i):
        a, b = outline[i], outline[(i + 1) % n]
        return (b[0] - a[0]) / (math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0)

    i = max(range(n), key=rightward)
    return outline[i], outline[(i + 1) % n]


def _above(x, y, g):
    xs, ys = [v[0] for v in g["verts"]], [v[1] for v in g["verts"]]
    return min(xs) - 1 <= x <= max(xs) + 1 and min(ys) - 1 <= y <= max(ys) + 60


def main(argv):
    native = "--native" in argv
    argv = [a for a in argv if a != "--native"]
    if len(argv) < 2 or argv[0] not in ("plan", "check"):
        print(__doc__)
        return 1
    with open(argv[1], encoding="utf-8") as f:
        doc = json.load(f)
    try:
        p, warn = plan(doc, native=native)
    except stagedoc.DocError as e:
        print("error:", e)
        return 2
    for w in warn:
        print("warning:", w)
    st = p["stats"]
    extra = (f", {st['native_behaviours']} native behaviours, {st['native_objects']} objects" if native else "")
    print(f"OK: {st['shapes']} shapes ({st['movers']} moving/jointed), {st['props']} props, {st['lines']} of {MAX_LINES} "
          f"collision lines{extra}, host {HOSTS[p['host']]['label']} ({p['host_file']})")
    if argv[0] == "plan":
        if len(argv) < 3:
            print("plan: give an output path")
            return 1
        with open(argv[2], "w", encoding="utf-8") as f:
            json.dump(p, f, indent=1)
        print(f"wrote {argv[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
