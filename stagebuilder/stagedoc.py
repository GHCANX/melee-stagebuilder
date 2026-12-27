#!/usr/bin/env python3
"""StageDoc: the description of a Stage Builder stage.

The JSON form (below) is what the in-game editor writes (ingame_stage.json, stage.json in a .sbstage) and what
the Melee Unlocked baker
(bake.py, mu_export.py) reads. The fixed-size (4096-byte) binary form is the layout the console edition's
in-game builder saved and exported (`.stagedoc` files next to its old `.xdelta` exports); it is still read, so
those stages can be baked for Melee Unlocked, and written, for round trips. The binary form has fixed limits
(48 shapes, 32 props, 8 polygons of 10 points, 8 item spawns); JSON baked for Melee Unlocked does not.

All values are big-endian (GameCube). Coordinates are Melee world units, y up.

  off    size  field
  0x000  4     magic 'STG1'
  0x004  2     u16 version (1)
  0x006  24    name (ASCII, NUL padded)
  0x01E  1     background (0 sky, 1 space, 2 sunset)
  0x01F  1     music: MUSIC index (0 = the slot stage's own music)
  0x020  3     light tint r, g, b: multiplies the stage lights (255,255,255 or 0,0,0 = none)
  0x023  1     reserved
  0x024  16    blast zone  left, right, top, bottom (f32)
  0x034  16    camera bounds left, right, top, bottom (f32)
  0x044  32    spawn[4] (x, y f32)
  0x064  8     respawn (x, y)
  0x06C  64    item spawns[8] (x, y)
  0x0AC  1     shape count (0..48)
  0x0AD  1     prop count (0..32)
  0x0AE  1     item spawn count (0..8)
  0x0AF  1     reserved
  0x0B0  1344  shapes[48], 28 bytes each:
                 +00 kind u8      0 box, 1 wedge (right-triangle ramp rising to the right),
                                  2 circle (16-gon), 3 slab (thin platform; collision on its top)
                 +01 solidity u8  0 decoration, 1 solid, 2 drop-through platform (top only), 3 solid from above (lands on
                                  top, passes through from below, no drop-through), 4 solid from below (blocks
                                  from beneath, passes through from above), 5 solid top and bottom (floors and
                                  ceilings, no walls)
                 +02 texture u8   0..15 (TEXTURES)
                 +03 flags u8     bit0 ledges at the ends of its floors (any solid type), bit1 mirror (wedge: ramp rises to the left)
                 +04 x, y         centre (f32)
                 +0C w, h         size (f32, > 0)
                 +14 rot s16      rotation, 1/65536 turn, counter-clockwise
                 +16 r, g, b u8   tint (255,255,255 = texture as is)
                 +19 uvscale u8   world units per texture repeat (0 = 32)
                 +1A depth u8     mesh depth in 5-unit steps (0 = 20 units); collision ignores it
                 +1B z s8         mesh centre z in 5-unit steps (+ = towards the camera, - = background)
  0x5F0  640   props[32], 20 bytes each:
                 +00 kind u8      PROP_KINDS (tree, bush, rock, crate, pipe, column, flag, torch)
                 +01 solid u8     1 = solid (collision box; rock, crate, pipe and column only)
                 +02 depth u8 (mesh depth stretch in eighths, 0 = 1x), +03 z s8 (5-unit steps, + = front)
                 +04 x, +08 y (base centre), +0C scale (f32, 0.25..8)
                 +10 rot s16 (1/65536 turn, counter-clockwise), +12 2 reserved
  0x870  576   behaviours[48] (Phase 5; one per shape slot, 12 bytes each; all zero = none, so docs from
               before Phase 5 load unchanged):
                 +00 type u8      BEHAVIOURS: 0 none, 1 move, 2 spin, 3 crumble, 4 bounce, 5 conveyor,
                                  6 breakable, 7 swing, 8 pendulum, 9 seesaw, 10 bridge, 11 cannon, 12 loop,
                                  13 topple, 14 portal, 15 vine, 16 log, 17 sand,
                                  18 crater, 19 bumper, 20 orb, 21 lava, 22 water, 23 ram
                 +01 flags u8     bit0 spin clockwise / topple falls right / portal mirrors /
                                  crater switch / bumper up, bit1 spin eases in /
                                  portal is an exit only
                 +02 period u16   frames per cycle (move, spin; 0 = 240 / 360); breakable, worn crumble: frames
                                  until it returns (0 = 240); cannon: hold | flight << 8 (frames, 0 = 20 / 40);
                                  topple: frames it lies down (0 = 1200)
                 +04 a f32        move: dx; spin: pivot x offset from the centre (0 = its centre); bounce: launch speed (0 = 4.5); conveyor: speed (+ = along +x);
                                  swing: angle either way (degrees, 0 = 45); pendulum: starting angle (degrees);
                                  seesaw: the stops, degrees either way (0 = 25); bridge: chain (0, 1);
                                  cannon: apex x offset from the centre; loop: width (+ left first);
                                  crumble: frames of wear to fall (0 = the classic 90-frame crumble);
                                  topple: damage to topple it (0 = 30); portal: pair (0..7)
                 +08 b f32        move: dy; spin: pivot y offset; cannon: apex y offset; loop: height; swing, pendulum: length (centre to pivot; 0 = 40 / 58); crumble: wear
                                  per point of downward hit strength
  0xAB0  352   polygons[8], 44 bytes each (a shape of kind 4 "polygon" names entry (flags >> 4) & 7):
                 +00 n u8         points (3..10), +01 3 reserved
                 +04 v[10][2] s16 points around the shape's centre, 16384 = w (x) or h (y); unrotated
  0xC10  144   objects[12], 12 bytes each (count at 0x023):
                 +00 kind u8      0 flipper (permanent, stage-fixed), 1 item spawner
                 +01 item u8      spawner: ITEMS index (ItemKind 0..0x22)
                 +02 period u16   frames before it is made again (0 = 600)
                 +04 x, y f32
  0xCA0  864   reserved (zero)

JSON form (what humans edit): see examples/demo.json. A shape may carry "behaviour": {"type": "move", "dx", "dy",
"period"} | {"type": "spin", "period", "clockwise", "pivot", "ease"} | {"type": "crumble"} | {"type": "bounce", "power"} |
{"type": "conveyor", "speed"} (examples/behaviours.json). A worn crumble {"type": "crumble", "wear", "meteor",
"period"} falls after "wear" frames of wear (1..2000; 0 = the classic crumble): each fighter standing on it or hanging
on its ledge wears it a frame at a time, and a downward hit on its top "meteor" frames per point of strength (0..100;
0 = none). Past half wear it shakes and darkens; it falls without collision and returns "period" frames later
(0 = 240) once nobody is in its space (Crumble Tiles; needs the native module). A "polygon" shape takes "points": 3..10 [x, y] in world
units around its "x", "y" (before "rot"); w and h come from them (at most 8 polygons; edges must not cross).
A spin turns about its centre, or about "pivot" [x, y] (world units, at most 500 from the centre either way; kept
as the offset in a and b): shapes with the same pivot and period turn as one body (Barrel Roll). "ease": true makes it
wait 60 frames, then speed up evenly over 240 frames to full speed, as Barrel Roll (flags bit1; Melee Unlocked's live
pool only: a baked spin turns at full speed from the start).
A "seesaw" shape {"type": "seesaw", "tilt"} is a plank on a pivot at its centre: fighters' weight, landings and attacks
tilt it up to "tilt" degrees either way (0..80; 0 = 25), a spring brings it back toward level, still fighters slide
downhill and one on an end that rises fast is launched straight up (Seesaw's physics; needs the native module).
"bridge" shapes {"type": "bridge", "chain"} are the planks of a rope bridge (chain 0 or 1, at most 16 planks each), left
to right, drawn at rest: where one plank's right end meets the next one's left end is a node, and the outer two ends
are pinned. Weight, landings and hits bounce it as a damped string, it launches a fighter when it whips up under them,
a plank strained too long snaps it, the halves hang from their ends as a rope for 6 s and are reeled back in (Rope
Bridge's physics; needs the native module).
A "cannon" shape {"type": "cannon", "apex": [x, y], "hold", "flight"} is a barrel: an airborne fighter whose middle
comes within its half size + 5 of its centre is caught, held 6 below it for "hold" frames, then shot on a fixed arc
(the same for every character) to "apex" (world units, at most 2000 from the centre) in "flight" frames (1..120; 0 = 20
and 40), where it is let go with its double jump back; a hit, a grab or a ledge ends the ride (Seesaw's barrels;
needs the native module).
A "loop" shape {"type": "loop", "width", "height", "period"} travels a rectangle from where it is drawn: along its top
edge by "width" (+ left first, - right first), down by "height", back along the bottom and up again, once every
"period" frames (0 = at 0.5 units a frame), as Randall does (Rope Bridge's cloud). Drawn by the native module's live
pool; baked, it stays put.
A "topple" shape {"type": "topple", "damage", "falls", "period"} is a pillar: hits damage it (strength as the
pendulum counts it) and at "damage" (1..999 whole; 0 = 30) it tips over about its bottom corner on the "falls" side
("left" or "right"; default left) until it lies a quarter turn over as a bridge, dropping fighters standing on it and
launching anyone it sweeps through. "period" frames later (0 = 1200) it swings back up once nobody stands on it. A
counter under it shows the damage left, then the seconds until it rises (Topple Towers; needs the native module).
A "portal" shape {"type": "portal", "pair", "mirror", "exit"} links to the other portal with the same "pair" (0..7).
Its mouth is the line through its centre along its width (turned by "rot"); a fighter whose feet cross it from its
front (+y side before "rot") to its back comes out behind the other portal's mouth, as far along it, with its speed
and knockback turned to match; "mirror": true on the exit flips it along the mouth, "exit": true makes a portal send
nobody. A helpless fighter comes out able to act, and a fighter waits 30 frames before another trip (Portal Gap;
needs the native module).
A "vine" shape {"type": "vine"} hangs from the middle of its top edge, as long as it is tall (4..400; "rot" is where
it starts, within 75 degrees), and swings as a pendulum. A fighter holding shield in the air (or air dodging) with a
hand near it grabs it, swings on it, pumps with the stick and lets go with the swing's speed by jumping or pressing
down, or when hit; attacks push it (Vine Swing; needs the native module).
A "log" shape {"type": "log"} is a floating drum (best a solid circle) that turns about its centre: its top carries
whoever stands on it, running on it spins it the other way, it keeps its spin and slows by friction, bobs on a swell,
dips under weight and landings, and hits change its spin by their torque (Log Roll; needs the native module).
"sand" shapes {"type": "sand", "pit"} are the segments of a quicksand pit ("pit" 0 or 1, at most 16 segments each),
left to right, drawn level, best "above" slabs: their ends are nodes, the outer two pinned. Standing on the sand
sinks it under your weight, slows you and weakens your jumps; stand on it 1.25 s and you are stuck for 2 s (mash jump
to get out sooner), and knocked down on it you are buried; then you are safe from it for 4 s. Where nobody stands it
rises back (Quicksand Pit; needs the native module).
"crater" shapes {"type": "crater"} make one field of ground, best a single wide solid box as deep as it can be dug (it is
cut into thin segments by itself), last in "shapes": jumps and landings dent its surface, downward attacks and hard
landings dig craters into it, and six items buried at random spots pop out when dug down to. A crater shape with "switch": true
is the switch: hit it and the field refills (Crater Field; needs the native module).
A "bumper" shape {"type": "bumper", "up"} is a pinball bumper, the capsule inscribed in its shape (best a circle): any
fighter touching it is hit away from it (10%, set knockback 155), or with "up": true straight up (6%, 185) as a plunger
pad; it flashes, and hits the same fighter again 20 frames later (Smash Pinball; needs the native module).
A "lava" shape {"type": "lava"} (best a deco box) burns any fighter touching it: 10%, straight up. A "water" shape
{"type": "water"} is only drawn. In the game both have a moving surface of waves, and water is see-through. A "ram"
shape {"type": "ram", "dir": "left" or "right" (default)} hits any fighter touching it that way, 20%, as a train's front
does. Lava, water and rams need the native module.
An "orb" shape {"type": "orb"} (best a deco circle; one a stage) is Gravity Flip's switch: build the stage as two
copies mirrored across the line through its centre. Hits charge it by strength; full, everyone is mirrored across
that line and the match is drawn upside down, so they fall "up" onto the other copy; the next full charge turns it
back. It then rests 10 s; its counter shows the charge, then the rest left (Gravity Flip; needs the native module).
"breakable" behaviour: {"type": "breakable", "period"} (frames until it returns; 0 = 240). A "swing" shape
{"type": "swing", "angle", "length", "period"} hangs from a pivot "length" units straight above its centre and swings
"angle" degrees either way each "period" frames (defaults 45, 40, 180). A "pendulum" shape {"type": "pendulum",
"angle", "length"} hangs the same way (length default 58) and starts "angle" degrees out: attacks push it round and,
once it moves fast enough, it hits fighters (Pendulum Pit's physics; needs the native module). "objects": up to 12
{"kind": "flipper", "x", "y"} or {"kind": "item", "item": ITEMS name or index, "respawn": seconds, "x", "y"}. Shapes take "kind"/"solidity"/"texture" by
name or number, "rot" in degrees, "tint" as [r, g, b] or "#rrggbb", "ledges"/"mirror" booleans, "depth"
(units, multiple of 5, 5..500, default 20) and "z" (units, multiple of 5, -200..200; + = in front).
Props take "kind" by name or number, "solid" (bool), "x", "y", "scale", "rot" (degrees), "depth" (stretch,
0.25..8 in eighths, default 1) and "z" (as for shapes). "music" is a
MUSIC name or index, "light" a LIGHTS preset name, [r, g, b] or "#rrggbb".

Usage:
  stagedoc.py json2bin IN.json OUT.stagedoc
  stagedoc.py bin2json IN.stagedoc [OUT.json]
  stagedoc.py check IN.json|IN.stagedoc
"""
import json
import math
import os
import re
import struct
import sys

SIZE = 4096
MAGIC = b"STG1"
VERSION = 1
MAX_SHAPES = 48
MAX_PROPS = 32
MAX_ITEMS = 8
SHAPE_OFF, SHAPE_SIZE = 0x0B0, 28
PROP_OFF, PROP_SIZE = 0x5F0, 20
BEHAV_OFF, BEHAV_SIZE = 0x870, 12
POLY_OFF, POLY_SIZE, MAX_POLY, POLY_MAXV, POLY_UNIT = 0xAB0, 44, 8, 10, 16384
END_USED = 0xCA0

KINDS = ["box", "wedge", "circle", "slab", "polygon"]
SOLIDITY = ["deco", "solid", "platform", "above", "below", "topbottom"]
TEXTURES = ["grass", "dirt", "stone", "brick", "wood", "metal", "ice", "lava",
            "sand", "checker", "white", "water", "tile", "grate", "cloud", "space"]
BACKGROUNDS = ["sky", "space", "sunset"]
PROP_KINDS = ["tree", "bush", "rock", "crate", "pipe", "column", "flag", "torch"]
SOLID_PROPS = {"rock", "crate", "pipe", "column"}
# doc.music -> track (BGM ids: hsdtool/Canvas.cs Bgm; names: builder.c S_MUS*)
MUSIC = ["mutecity", "battlefield", "finaldestination", "fountain", "yoshistory", "corneria", "bigblue",
         "brinstar", "peachcastle", "greatbay", "temple", "rainbowcruise"]
# Light presets (builder.c SbK.lights)
LIGHTS = dict(day=[255, 255, 255], morning=[255, 236, 200], dusk=[255, 170, 125], night=[100, 118, 190],
              cave=[150, 138, 120], ice=[185, 220, 255], toxic=[160, 240, 135], inferno=[255, 120, 90])
FLAG_LEDGES, FLAG_MIRROR = 1, 2
BEHAVIOURS = ["none", "move", "spin", "crumble", "bounce", "conveyor", "breakable", "swing", "pendulum", "seesaw", "bridge",
              "cannon", "loop", "topple", "portal", "vine", "log", "sand", "crater", "bumper", "orb",
              "lava", "water", "ram"]
# Behaviours only the native module runs (a .sbstage using one needs it).
NATIVE_ONLY = {"pendulum", "seesaw", "bridge", "cannon", "loop", "topple", "portal", "vine", "log", "sand", "crater", "bumper", "orb",
               "lava", "water", "ram"}
MAX_PORTAL_PAIR = 7        # gr_stagebuilder.h SB_PORTAL_MAX_PAIRS - 1
MAX_TOPPLE_DAMAGE = 999.0  # gr_stagebuilder.h SB_TOPPLE_MAX_DAMAGE
MAX_LOOP = 1000.0
MAX_CANNON_FRAMES = 120
HANG_BEHAVIOURS = (7, 8)   # swing, pendulum: "angle" (degrees) in a, "length" in b
MAX_HANG_LENGTH = 300.0    # gr_stagebuilder.h SB_PEND_MAX_LENGTH
MAX_WEAR = 2000.0          # gr_stagebuilder.h SB_WEAR_MAX_FRAMES
MAX_PIVOT_OFFSET = 500.0   # gr_stagebuilder.h SB_SPIN_PIVOT_MAX: a spin pivot's distance from the shape's centre, each axis
MAX_TILT = 80.0            # gr_stagebuilder.h SB_SEESAW_MAX_TILT
MAX_METEOR = 100.0         # gr_stagebuilder.h SB_WEAR_METEOR_MAX
OBJ_OFF, OBJ_SIZE, MAX_OBJ = 0xC10, 12, 12
OBJ_KINDS = ["flipper", "item"]
# Common items an item spawner can make (ItemKind 0..0x22, builder.c S_IT*)
ITEMS = ["capsule", "crate", "barrel", "egg", "party_ball", "barrel_cannon", "bob_omb", "mr_saturn", "heart",
         "tomato", "starman", "bat", "beam_sword", "parasol", "green_shell", "red_shell", "ray_gun", "freezie", "food",
         "mine", "flipper", "super_scope", "star_rod", "lips_stick", "fan", "fire_flower", "mushroom",
         "poison_mushroom", "hammer", "warp_star", "screw_attack", "bunny_hood", "metal_box", "cloaking_device",
         "poke_ball"]
BHF_CW = 1
BHF_EASE = 2   # spin: wait 60 frames, then speed up evenly over 240 (Barrel Roll)

# Field offsets of the binary layout (the console edition's engine/canvas_doc.h mirrored them).
OFFSETS = dict(name=0x006, background=0x01E, music=0x01F, tint=0x020, blast=0x024, camera=0x034,
               spawn=0x044, respawn=0x064, items=0x06C, shape_count=0x0AC, prop_count=0x0AD,
               item_count=0x0AE, shapes=SHAPE_OFF, props=PROP_OFF, behav=BEHAV_OFF)

DEFAULTS = dict(name="Canvas", background="sky", music=0, light=[255, 255, 255],
                blast=[-240.0, 240.0, 200.0, -140.0], camera=[-170.0, 170.0, 130.0, -70.0],
                spawns=[[-60.0, 10.0], [60.0, 10.0], [-20.0, 10.0], [20.0, 10.0]],
                respawn=[0.0, 80.0], items=[], shapes=[], props=[])


class DocError(ValueError):
    pass


def _enum(v, names, what):
    if isinstance(v, str):
        if v not in names:
            raise DocError(f"{what}: unknown name {v!r} (one of {', '.join(names)})")
        return names.index(v)
    v = int(v)
    if not 0 <= v < len(names):
        raise DocError(f"{what}: {v} out of range 0..{len(names) - 1}")
    return v


def _tint(v):
    if isinstance(v, str):
        m = re.fullmatch(r"#?([0-9a-fA-F]{6})", v)
        if not m:
            raise DocError(f"tint {v!r}: use '#rrggbb' or [r, g, b]")
        return [int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)]
    if len(v) != 3 or not all(0 <= int(c) <= 255 for c in v):
        raise DocError(f"tint {v!r}: three values 0..255")
    return [int(c) for c in v]


def _xy(v, what):
    if len(v) != 2:
        raise DocError(f"{what}: [x, y]")
    x, y = float(v[0]), float(v[1])
    if not (math.isfinite(x) and math.isfinite(y)) or abs(x) > 20000 or abs(y) > 20000:
        raise DocError(f"{what}: {v} is not a finite coordinate within +-20000")
    return x, y


def _rot16(deg):
    return int(round(float(deg) / 360.0 * 65536.0)) & 0xFFFF


def _behaviour(v, what, centre=(0.0, 0.0)):
    """JSON behaviour (None, a type name, or a dict) -> (type, flags, period, a, b).

    centre is the shape's [x, y]: a spin's "pivot" (world units) is kept as its offset from there."""
    if v is None:
        return (0, 0, 0, 0.0, 0.0)
    if isinstance(v, (str, int)):
        v = {"type": v}
    ty = _enum(v.get("type", "none"), BEHAVIOURS, what + ".type")
    period = int(v.get("period", 0))
    if not 0 <= period <= 65535:
        raise DocError(f"{what}: period 0..65535 frames")
    flags = BHF_CW if v.get("clockwise") else 0
    if ty == 2 and v.get("ease"):
        flags |= BHF_EASE
    a = b = 0.0
    if ty == 1:
        a, b = float(v.get("dx", 0)), float(v.get("dy", 0))
    elif ty == 2 and v.get("pivot") is not None:
        px, py = _xy(v["pivot"], what + ".pivot")
        a, b = px - centre[0], py - centre[1]
        if not (math.isfinite(a) and math.isfinite(b) and abs(a) <= MAX_PIVOT_OFFSET and abs(b) <= MAX_PIVOT_OFFSET):
            raise DocError(f"{what}: pivot at most {MAX_PIVOT_OFFSET:g} units from the shape's centre either way")
    elif ty == 4:
        a = float(v.get("power", 0))
    elif ty == 5:
        a = float(v.get("speed", 0))
    elif ty == 3:
        a, b = float(v.get("wear", 0)), float(v.get("meteor", 0))
        if not (math.isfinite(a) and 0.0 <= a <= MAX_WEAR and a == int(a)):
            raise DocError(f"{what}: wear 0..{MAX_WEAR:g} whole frames (0 = the classic crumble)")
        if not (math.isfinite(b) and 0.0 <= b <= MAX_METEOR):
            raise DocError(f"{what}: meteor 0..{MAX_METEOR:g} wear per point of hit strength")
        if a == 0.0 and b != 0.0:
            raise DocError(f"{what}: meteor needs a wear time")
    elif ty == 13:
        a = v.get("damage", 0)
        if not (isinstance(a, (int, float)) and math.isfinite(a) and a == int(a) and 0 <= a <= MAX_TOPPLE_DAMAGE):
            raise DocError(f"{what}: damage 0..{MAX_TOPPLE_DAMAGE:g} whole points (0 = 30)")
        a = float(a)
        falls = v.get("falls", "left")
        if falls not in ("left", "right"):
            raise DocError(f"{what}: falls 'left' or 'right'")
        if v.get("clockwise"):
            raise DocError(f"{what}: a topple takes falls, not clockwise")
        flags = BHF_CW if falls == "right" else 0
    elif ty == 17:
        a = float(v.get("pit", 0))
        if a not in (0.0, 1.0):
            raise DocError(f"{what}: pit 0 or 1")
        if v.get("clockwise"):
            raise DocError(f"{what}: sand takes no clockwise")
    elif ty == 19:
        if v.get("clockwise"):
            raise DocError(f"{what}: a bumper takes up, not clockwise")
        flags = BHF_CW if v.get("up") else 0
    elif ty == 18:
        if v.get("clockwise"):
            raise DocError(f"{what}: a crater takes switch, not clockwise")
        flags = BHF_CW if v.get("switch") else 0
    elif ty == 23:
        if v.get("dir", "right") not in ("left", "right"):
            raise DocError(f"{what}: dir 'left' or 'right'")
        if v.get("clockwise"):
            raise DocError(f"{what}: a ram takes dir, not clockwise")
        flags = BHF_CW if v.get("dir") == "left" else 0
    elif ty in (15, 16, 20, 21, 22):
        if v.get("clockwise"):
            raise DocError(f"{what}: a {BEHAVIOURS[ty]} takes no clockwise")
        flags = 0
    elif ty == 14:
        a = v.get("pair", 0)
        if not (isinstance(a, (int, float)) and math.isfinite(a) and a == int(a) and 0 <= a <= MAX_PORTAL_PAIR):
            raise DocError(f"{what}: pair 0..{MAX_PORTAL_PAIR}")
        a = float(a)
        if v.get("clockwise"):
            raise DocError(f"{what}: a portal takes mirror and exit, not clockwise")
        flags = (BHF_CW if v.get("mirror") else 0) | (BHF_EASE if v.get("exit") else 0)
    elif ty == 12:
        a, b = float(v.get("width", 0)), float(v.get("height", 0))
        if not (math.isfinite(a) and math.isfinite(b) and abs(a) <= MAX_LOOP and abs(b) <= MAX_LOOP):
            raise DocError(f"{what}: width and height -{MAX_LOOP:g}..{MAX_LOOP:g} units")
    elif ty == 11:
        if v.get("apex") is None:
            raise DocError(f"{what}: a cannon needs an apex [x, y]")
        px, py = _xy(v["apex"], what + ".apex")
        a, b = px - centre[0], py - centre[1]
        hold, flight = v.get("hold", 0), v.get("flight", 0)
        for name, n in (("hold", hold), ("flight", flight)):
            if not (isinstance(n, (int, float)) and n == int(n) and 0 <= n <= MAX_CANNON_FRAMES):
                raise DocError(f"{what}: {name} 0..{MAX_CANNON_FRAMES} whole frames (0 = default)")
        if period:
            raise DocError(f"{what}: a cannon takes hold and flight, not period")
        period = int(hold) | int(flight) << 8
    elif ty == 10:
        a = float(v.get("chain", 0))
        if a not in (0.0, 1.0):
            raise DocError(f"{what}: chain 0 or 1")
    elif ty == 9:
        a = float(v.get("tilt", 0))
        if not (math.isfinite(a) and 0.0 <= a <= MAX_TILT):
            raise DocError(f"{what}: tilt 0..{MAX_TILT:g} degrees (0 = 25)")
    elif ty in HANG_BEHAVIOURS:
        a, b = float(v.get("angle", 0)), float(v.get("length", 0))
        if not (math.isfinite(a) and -180.0 <= a <= 180.0):
            raise DocError(f"{what}: angle -180..180 degrees")
        if not (math.isfinite(b) and 0.0 <= b <= MAX_HANG_LENGTH):
            raise DocError(f"{what}: length 0..{MAX_HANG_LENGTH:g} units (0 = default)")
    if not (math.isfinite(a) and math.isfinite(b)) or abs(a) > 2000 or abs(b) > 2000:
        raise DocError(f"{what}: values out of range")
    return (ty, flags, period, a, b)


def normalize(doc, max_shapes=MAX_SHAPES, max_props=MAX_PROPS, max_items=MAX_ITEMS, max_poly=MAX_POLY,
              max_poly_points=POLY_MAXV, max_objects=MAX_OBJ):
    """JSON dict -> fully specified dict (numbers only); raises DocError on bad input.

    The limits default to the 4096-byte binary layout's; the Melee Unlocked baker (bake.py) passes larger ones,
    since its only real limit is Melee's collision line budget."""
    d = dict(DEFAULTS)
    d.update(doc)
    out = {}
    name = str(d["name"])
    if len(name.encode("ascii", "replace")) > 23:
        raise DocError("name: at most 23 ASCII characters")
    out["name"] = name
    out["background"] = _enum(d["background"], BACKGROUNDS, "background")
    out["music"] = _enum(d["music"], MUSIC, "music")
    lt = d["light"]
    out["light"] = LIGHTS[lt] if isinstance(lt, str) and lt in LIGHTS else _tint(lt)
    for key in ("blast", "camera"):
        v = [float(x) for x in d[key]]
        if len(v) != 4:
            raise DocError(f"{key}: [left, right, top, bottom]")
        if not (v[0] < v[1] and v[3] < v[2]):
            raise DocError(f"{key}: need left < right and bottom < top")
        out[key] = v
    b, c = out["blast"], out["camera"]
    if not (b[0] <= c[0] and c[1] <= b[1] and c[2] <= b[2] and b[3] <= c[3]):
        raise DocError("camera bounds must lie inside the blast zone")
    if not 4 <= len(d["spawns"]) <= 6:
        raise DocError("spawns: 4 to 6 [x, y] points")
    out["spawns"] = [_xy(p, f"spawns[{i}]") for i, p in enumerate(d["spawns"])]
    out["respawn"] = _xy(d["respawn"], "respawn")
    if len(d["items"]) > max_items:
        raise DocError(f"items: at most {max_items}")
    out["items"] = [_xy(p, f"items[{i}]") for i, p in enumerate(d["items"])]
    if len(d["shapes"]) > max_shapes:
        raise DocError(f"shapes: at most {max_shapes}")
    shapes = []
    for i, s in enumerate(d["shapes"]):
        pts = None
        if _enum(s.get("kind", "box"), KINDS, f"shapes[{i}].kind") == 4:
            s, pts = _polygon(s, f"shapes[{i}]", max_poly_points)
        w, h = float(s.get("w", 10)), float(s.get("h", 10))
        if not (0.5 <= w <= 4000 and 0.5 <= h <= 4000):
            raise DocError(f"shapes[{i}]: w and h must be within 0.5..4000")
        x, y = _xy([s.get("x", 0), s.get("y", 0)], f"shapes[{i}]")
        flags = int(s.get("flags", 0))
        if s.get("ledges"):
            flags |= FLAG_LEDGES
        if s.get("mirror"):
            flags |= FLAG_MIRROR
        shapes.append(dict(
            kind=_enum(s.get("kind", "box"), KINDS, f"shapes[{i}].kind"),
            solidity=_enum(s.get("solidity", "solid"), SOLIDITY, f"shapes[{i}].solidity"),
            texture=_enum(s.get("texture", "white"), TEXTURES, f"shapes[{i}].texture"),
            flags=flags & 0xFF, x=x, y=y, w=w, h=h,
            rot=_rot16(s.get("rot", 0)) if "rot16" not in s else int(s["rot16"]) & 0xFFFF,
            tint=_tint(s.get("tint", [255, 255, 255])), uvscale=int(s.get("uvscale", 0)) & 0xFF,
            depth=_depth(s.get("depth"), 5, 20, 1, 100, f"shapes[{i}].depth"), z=_zstep(s.get("z", 0), f"shapes[{i}].z"),
            behaviour=_behaviour(s.get("behaviour"), f"shapes[{i}].behaviour", (x, y)), points=pts))
    if sum(1 for q in shapes if q["points"]) > max_poly:
        raise DocError(f"at most {max_poly} polygons")
    out["shapes"] = shapes
    objs = d.get("objects", [])
    if len(objs) > max_objects:
        raise DocError(f"objects: at most {max_objects}")
    out["objects"] = []
    for i, o in enumerate(objs):
        x, y = _xy([o.get("x", 0), o.get("y", 0)], f"objects[{i}]")
        per = round(float(o.get("respawn", 0)) * 60)
        if not 0 <= per <= 65535:
            raise DocError(f"objects[{i}]: respawn 0..1092 seconds")
        out["objects"].append(dict(kind=_enum(o.get("kind", "item"), OBJ_KINDS, f"objects[{i}].kind"),
                                   item=_enum(o.get("item", "tomato"), ITEMS, f"objects[{i}].item"), period=per, x=x, y=y))
    if len(d["props"]) > max_props:
        raise DocError(f"props: at most {max_props}")
    props = []
    for i, p in enumerate(d["props"]):
        kind = _enum(p.get("kind", "crate"), PROP_KINDS, f"props[{i}].kind")
        x, y = _xy([p.get("x", 0), p.get("y", 0)], f"props[{i}]")
        sc = float(p.get("scale", 1))
        if not 0.25 <= sc <= 8:
            raise DocError(f"props[{i}]: scale must be within 0.25..8")
        props.append(dict(kind=kind, solid=int(bool(p.get("solid", 0))), x=x, y=y, scale=sc,
                          depth=_depth(p.get("depth"), 0.125, 1, 2, 64, f"props[{i}].depth"),
                          z=_zstep(p.get("z", 0), f"props[{i}].z"),
                          rot=_rot16(p.get("rot", 0)) if "rot16" not in p else int(p["rot16"]) & 0xFFFF))
    out["props"] = props
    return out


def _cross(a, b, c, d):
    o = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return o(c, d, a) * o(c, d, b) < 0 and o(a, b, c) * o(a, b, d) < 0


def _polygon(s, what, max_points=POLY_MAXV):
    """Polygon shape: points (world units around x, y) -> the shape re-centred on their box, w x h = the box."""
    pts = [_xy(p, f"{what}.points[{j}]") for j, p in enumerate(s.get("points", []))]
    n = len(pts)
    if not 3 <= n <= max_points:
        raise DocError(f"{what}: a polygon has 3..{max_points} points")
    for a in range(n):
        for b in range(a + 1, n):
            if (b - a) % n in (1, n - 1):
                continue
            if _cross(pts[a], pts[(a + 1) % n], pts[b], pts[(b + 1) % n]):
                raise DocError(f"{what}: polygon edges cross")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    w, h = max(max(xs) - min(xs), 1.0), max(max(ys) - min(ys), 1.0)
    s = dict(s, x=float(s.get("x", 0)) + cx, y=float(s.get("y", 0)) + cy, w=w, h=h)
    return s, [(round((p[0] - cx) / w * POLY_UNIT), round((p[1] - cy) / h * POLY_UNIT)) for p in pts]


def _depth(v, unit, default, lo, hi, what):
    """Depth in the given unit -> stored steps (0 = the default)."""
    if v is None:
        return 0
    n = round(float(v) / unit)
    if not lo <= n <= hi:
        raise DocError(f"{what}: must be within {lo * unit:g}..{hi * unit:g}")
    return 0 if n == round(default / unit) else n


def _zstep(v, what):
    n = round(float(v) / 5)
    if not -40 <= n <= 40:
        raise DocError(f"{what}: must be within -200..200")
    return n


def pack(doc):
    """JSON-style dict -> 4096 bytes."""
    d = normalize(doc)                     # the binary layout's own limits
    b = bytearray(SIZE)
    b[0:4] = MAGIC
    struct.pack_into(">H", b, 4, VERSION)
    b[6:6 + 24] = d["name"].encode("ascii", "replace").ljust(24, b"\0")[:24]
    b[0x1E] = d["background"]
    b[0x1F] = d["music"]
    b[0x20:0x23] = bytes(d["light"])
    struct.pack_into(">4f", b, 0x24, *d["blast"])
    struct.pack_into(">4f", b, 0x34, *d["camera"])
    for i, (x, y) in enumerate(d["spawns"][:4]):  # the console form holds four
        struct.pack_into(">2f", b, 0x44 + 8 * i, x, y)
    struct.pack_into(">2f", b, 0x64, *d["respawn"])
    for i, (x, y) in enumerate(d["items"]):
        struct.pack_into(">2f", b, 0x6C + 8 * i, x, y)
    b[0xAC], b[0xAD], b[0xAE] = len(d["shapes"]), len(d["props"]), len(d["items"])
    pool = 0
    for i, s in enumerate(d["shapes"]):
        o = SHAPE_OFF + SHAPE_SIZE * i
        if s["points"]:
            s = dict(s, flags=(s["flags"] & 0x0F) | (pool << 4))
            po = POLY_OFF + POLY_SIZE * pool
            b[po] = len(s["points"])
            for j, (vx, vy) in enumerate(s["points"]):
                struct.pack_into(">2h", b, po + 4 + 4 * j, vx, vy)
            pool += 1
        struct.pack_into(">4B4fH4BBb", b, o, s["kind"], s["solidity"], s["texture"], s["flags"],
                         s["x"], s["y"], s["w"], s["h"], s["rot"], *s["tint"], s["uvscale"], s["depth"], s["z"])
        struct.pack_into(">BBHff", b, BEHAV_OFF + BEHAV_SIZE * i, *s["behaviour"])
    b[0x23] = len(d["objects"])
    for i, ob in enumerate(d["objects"]):
        struct.pack_into(">BBH2f", b, OBJ_OFF + OBJ_SIZE * i, ob["kind"], ob["item"], ob["period"], ob["x"], ob["y"])
    for i, p in enumerate(d["props"]):
        o = PROP_OFF + PROP_SIZE * i
        struct.pack_into(">2BBb3fH", b, o, p["kind"], p["solid"], p["depth"], p["z"], p["x"], p["y"], p["scale"], p["rot"])
    return bytes(b)


def unpack(b):
    """4096 bytes -> JSON-style dict (names where they exist)."""
    if len(b) != SIZE:
        raise DocError(f"a StageDoc is {SIZE} bytes, got {len(b)}")
    if b[0:4] != MAGIC:
        raise DocError("bad magic (not a StageDoc)")
    ver = struct.unpack_from(">H", b, 4)[0]
    if ver != VERSION:
        raise DocError(f"unsupported version {ver}")
    nshape, nprop, nitem = b[0xAC], b[0xAD], b[0xAE]
    if nshape > MAX_SHAPES or nprop > MAX_PROPS or nitem > MAX_ITEMS:
        raise DocError("counts out of range")
    r4 = lambda v: [round(x, 4) for x in v]
    d = dict(name=b[6:30].split(b"\0")[0].decode("ascii", "replace"),
             background=BACKGROUNDS[b[0x1E]] if b[0x1E] < len(BACKGROUNDS) else b[0x1E],
             music=MUSIC[b[0x1F]] if b[0x1F] < len(MUSIC) else b[0x1F],
             light=next((k for k, v in LIGHTS.items() if v == list(b[0x20:0x23])), list(b[0x20:0x23])),
             blast=r4(struct.unpack_from(">4f", b, 0x24)), camera=r4(struct.unpack_from(">4f", b, 0x34)),
             spawns=[r4(struct.unpack_from(">2f", b, 0x44 + 8 * i)) for i in range(4)],
             respawn=r4(struct.unpack_from(">2f", b, 0x64)),
             items=[r4(struct.unpack_from(">2f", b, 0x6C + 8 * i)) for i in range(nitem)], shapes=[], props=[])
    for i in range(nshape):
        k, so, t, f, x, y, w, h, rot, r, g, bl, uv, dp, zz = struct.unpack_from(">4B4fH4BBb", b, SHAPE_OFF + SHAPE_SIZE * i)
        s = dict(kind=KINDS[k] if k < len(KINDS) else k, solidity=SOLIDITY[so] if so < len(SOLIDITY) else so,
                 texture=TEXTURES[t] if t < len(TEXTURES) else t, x=round(x, 4), y=round(y, 4),
                 w=round(w, 4), h=round(h, 4), rot=round(rot / 65536.0 * 360.0, 4), tint=[r, g, bl])
        if f & FLAG_LEDGES:
            s["ledges"] = True
        if f & FLAG_MIRROR:
            s["mirror"] = True
        if k == 4:                                     # polygon: its points, in world units around x, y
            po = POLY_OFF + POLY_SIZE * ((f >> 4) & 7)
            pn = min(b[po], POLY_MAXV)
            s["points"] = [[round(vx / POLY_UNIT * w, 4), round(vy / POLY_UNIT * h, 4)]
                           for vx, vy in (struct.unpack_from(">2h", b, po + 4 + 4 * j) for j in range(pn))]
            del s["w"], s["h"]
            f &= 0x0F
        if f & ~3:
            s["flags"] = f & ~3
        if uv:
            s["uvscale"] = uv
        if dp:
            s["depth"] = dp * 5
        if zz:
            s["z"] = zz * 5
        ty, fl, per, ba, bb = struct.unpack_from(">BBHff", b, BEHAV_OFF + BEHAV_SIZE * i)
        if ty:
            bh = dict(type=BEHAVIOURS[ty] if ty < len(BEHAVIOURS) else ty)
            if per:
                bh["period"] = per
            if ty == 1:
                bh["dx"], bh["dy"] = round(ba, 4), round(bb, 4)
            elif ty == 2:
                bh["clockwise"] = bool(fl & BHF_CW)
                if fl & BHF_EASE:
                    bh["ease"] = True
                if ba or bb:
                    bh["pivot"] = [round(x + ba, 4), round(y + bb, 4)]
            elif ty == 4:
                bh["power"] = round(ba, 4)
            elif ty == 5:
                bh["speed"] = round(ba, 4)
            elif ty == 3 and ba >= 1.0:
                bh["wear"], bh["meteor"] = round(ba), round(bb, 4)
            elif ty in HANG_BEHAVIOURS:
                bh["angle"], bh["length"] = round(ba, 4), round(bb, 4)
            elif ty == 9 and ba:
                bh["tilt"] = round(ba, 4)
            elif ty == 10 and ba:
                bh["chain"] = int(round(ba))
            elif ty == 12:
                bh["width"], bh["height"] = round(ba, 4), round(bb, 4)
            elif ty == 17 and ba:
                bh["pit"] = int(round(ba))
            elif ty == 18 and fl & BHF_CW:
                bh["switch"] = True
            elif ty == 19 and fl & BHF_CW:
                bh["up"] = True
            if BEHAVIOURS[ty] == "ram" and fl & BHF_CW:
                bh["dir"] = "left"
            elif ty == 14:
                bh["pair"] = int(round(ba))
                if fl & BHF_CW:
                    bh["mirror"] = True
                if fl & BHF_EASE:
                    bh["exit"] = True
            elif ty == 13:
                if ba:
                    bh["damage"] = int(round(ba))
                if fl & BHF_CW:
                    bh["falls"] = "right"
            elif ty == 11:
                bh.pop("period", None)
                bh["apex"] = [round(x + ba, 4), round(y + bb, 4)]
                if per & 0xFF:
                    bh["hold"] = per & 0xFF
                if per >> 8:
                    bh["flight"] = per >> 8
            s["behaviour"] = bh
        d["shapes"].append(s)
    for i in range(nprop):
        k, so, dp, zz, x, y, sc, rot = struct.unpack_from(">2BBb3fH", b, PROP_OFF + PROP_SIZE * i)
        p = dict(kind=PROP_KINDS[k] if k < len(PROP_KINDS) else k, solid=bool(so), x=round(x, 4),
                 y=round(y, 4), scale=round(sc, 4), rot=round(rot / 65536.0 * 360.0, 4))
        if dp:
            p["depth"] = dp / 8
        if zz:
            p["z"] = zz * 5
        d["props"].append(p)
    no = min(b[0x23], MAX_OBJ)
    if no:
        d["objects"] = []
    for i in range(no):
        k, it, per, x, y = struct.unpack_from(">BBH2f", b, OBJ_OFF + OBJ_SIZE * i)
        ob = dict(kind=OBJ_KINDS[k] if k < len(OBJ_KINDS) else k, x=round(x, 4), y=round(y, 4))
        if k == 1:
            ob["item"] = ITEMS[it] if it < len(ITEMS) else it
        if per:
            ob["respawn"] = round(per / 60, 4)
        d["objects"].append(ob)
    return d


def validate(b):
    """Warnings (list of str) for a packed doc that would still load, plus DocError if it would not."""
    d = normalize(unpack(b))
    warn = []
    floors = [s for s in d["shapes"] if s["solidity"] in (1, 2, 3, 5)]
    if not floors:
        warn.append("no solid or platform shape: fighters will fall")
    for i, p in enumerate(d["props"]):
        if p["solid"] and PROP_KINDS[p["kind"]] not in SOLID_PROPS:
            warn.append(f"props[{i}] ({PROP_KINDS[p['kind']]}) can't be solid: drawn as decoration")
    for i, (x, y) in enumerate(d["spawns"]):
        if not any(abs(x - s["x"]) <= s["w"] / 2 + 1 and s["y"] - s["h"] / 2 - 1 <= y <= s["y"] + s["h"] / 2 + 60
                   for s in floors):
            warn.append(f"spawn {i + 1} ({x}, {y}) is not above any solid shape")
    return warn


def load(path):
    """A .json or binary .stagedoc file -> 4096 bytes."""
    raw = open(path, "rb").read()
    if raw[:4] == MAGIC:
        unpack(raw)
        return raw
    return pack(json.loads(raw.decode("utf-8")))


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    cmd = argv[0]
    if cmd == "json2bin":
        b = pack(json.load(open(argv[1])))
        open(argv[2], "wb").write(b)
        for w in validate(b):
            print("warning:", w)
        print(f"{argv[2]}: {len(b)} bytes")
    elif cmd == "bin2json":
        d = unpack(open(argv[1], "rb").read())
        txt = json.dumps(d, indent=2)
        if len(argv) > 2:
            open(argv[2], "w").write(txt + "\n")
        else:
            print(txt)
    elif cmd == "check":
        b = load(argv[1])
        w = validate(b)
        for x in w:
            print("warning:", x)
        print(f"OK: {b[0xAC]} shapes, {b[0xAD]} props, {b[0xAE]} item spawns" + (f", {len(w)} warnings" if w else ""))
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
