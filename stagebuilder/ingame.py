#!/usr/bin/env python3
"""The in-game editor's files, for the command-line tools.

The native in-game editor (native/stagebuilder/) keeps its own layer of shapes on top of the baked stage. It
writes it, as StageDoc JSON, to Mods/StageBuilder/ingame_stage.json in the Melee Unlocked folder (the game's
working folder) while edit mode is open, whenever the stage changes, and reads it again at the next match. When
mu_export.py --install puts a stage into a Melee Unlocked folder, this module:

  - remembers the installed stage, with where each shape was baked, in Mods/StageBuilder/base_stage.json, so the
    in-game editor can edit its shapes (remember_launch);
  - takes out of the layer what that stage now bakes, so nothing is drawn and collided with twice (drop_baked);
  - points Stage Builder sessions (the fork's VS Mode row) at the stage's slot (session_stage.txt).

merge() gives the stage with a layer added (what the game's own Export writes into a .sbstage).

  python3 stagebuilder/ingame.py show --melee MU_DIR    print the in-game layer's shapes
"""
import argparse
import json
import math
import os
import sys

REL_DIR = os.path.join("Mods", "StageBuilder")
INGAME = "ingame_stage.json"
BASE = "base_stage.json"
# The stage a Stage Builder session plays on (the fork's VS Mode > Stage Builder row): an external stage id.
SESSION = "session_stage.txt"
SESSION_STAGE = {"battlefield": 31, "finaldestination": 32, "dreamland": 28, "yoshistory": 8, "fountain": 2}
# What the in-game editor places, and so what moves between the layer and the stage.
PLACED = ("shapes", "props", "objects", "items")
TOL = 0.011  # the in-game editor writes two decimals


def mu_dir_of(melee_exe):
    """The game's working folder: mu_export.launch starts the game binary in its own folder."""
    return os.path.dirname(os.path.abspath(melee_exe)) if melee_exe else None


def path(mu_dir, name):
    return os.path.join(mu_dir, REL_DIR, name)


def read_json(p):
    try:
        with open(p, "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def write_json(p, doc):
    """Writes doc the way the in-game editor does: a key per line, each list entry on one line. Its reader
    (sb_editor_load_json) has no real JSON parser and takes at most 768 bytes per shape."""
    os.makedirs(os.path.dirname(p), exist_ok=True)
    one = lambda v: json.dumps(v, separators=(", ", ": "))
    lines = []
    for k, v in doc.items():
        if isinstance(v, list) and v and all(isinstance(e, dict) for e in v):
            body = ",\n".join("    " + one(e) for e in v)
            lines.append(f"  {json.dumps(k)}: [\n{body}\n  ]")
        else:
            lines.append(f"  {json.dumps(k)}: {one(v)}")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("{\n" + ",\n".join(lines) + "\n}\n")
    os.replace(tmp, p)


def _num(v, default=0.0):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def _close(a, b):
    return abs(_num(a) - _num(b)) <= TOL


def _pts_close(a, b):
    a, b = a or [], b or []
    return len(a) == len(b) and all(_close(p[0], q[0]) and _close(p[1], q[1]) for p, q in zip(a, b))


def same_item(kind, a, b):
    """Whether two placed things are the same one (as the in-game editor saves it, to two decimals)."""
    if kind == "items":
        return _pts_close([a], [b])
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return False
    dflt = "box" if kind == "shapes" else None
    if a.get("kind", dflt) != b.get("kind", dflt):
        return False
    if not (_close(a.get("x", 0), b.get("x", 0)) and _close(a.get("y", 0), b.get("y", 0))):
        return False
    if kind == "shapes":
        turn = (_num(a.get("rot", 0)) - _num(b.get("rot", 0))) % 360.0
        if min(turn, 360.0 - turn) > TOL:
            return False
        if a.get("kind", "box") == "polygon":
            return _pts_close(a.get("points"), b.get("points"))
        return _close(a.get("w", 10), b.get("w", 10)) and _close(a.get("h", 10), b.get("h", 10))
    if kind == "props":
        return _close(a.get("scale", 1), b.get("scale", 1))
    return True


def new_in(layer, doc):
    """What the in-game layer has that doc does not: {"shapes": [...], "props": [...], ...}."""
    out = {}
    doc = doc or {}
    for kind in PLACED:
        have = list(doc.get(kind) or [])
        out[kind] = [it for it in (layer or {}).get(kind) or [] if not any(same_item(kind, it, h) for h in have)]
    return out


# What the in-game editor writes for a shape (sb_editor_save_json): a baked shape it edited keeps the base's other
# keys (tint, uvscale, z...), and loses the ones of these it no longer writes.
GAME_SHAPE_KEYS = ("kind", "solidity", "texture", "x", "y", "w", "h", "points", "rot", "depth", "ledges", "mirror",
                   "behaviour")
# Kept with the launched stage (base_stage.json) and in a layer that holds the whole stage.
BAKE_KEYS = ("bake_id", "bake_map", "bake_static", "bake_movers")


def is_whole(layer, base):
    """Whether the layer holds the launched stage's shapes and objects as well (the in-game editor edits baked
    shapes: it writes the launch's bake_id and tags each baked shape with "baked": its index in base)."""
    return bool(isinstance(layer, dict) and isinstance(base, dict) and base.get("bake_id")
                and layer.get("bake_id") == base.get("bake_id"))


def _untag(it):
    if isinstance(it, dict) and "baked" in it:
        it = {k: v for k, v in it.items() if k != "baked"}
    return it


def merge(base, layer):
    """The stage with the in-game layer added: base's settings, base's things, then the layer's new things.
    With no base, the layer is the whole stage. A layer that holds the whole stage (is_whole) gives the shapes
    and objects as they are now: baked shapes deleted or changed in the game are deleted or changed here."""
    if not base:
        return {k: ([_untag(e) for e in v] if k in PLACED else v) for k, v in (layer or {}).items()
                if k not in BAKE_KEYS}
    out = {k: v for k, v in json.loads(json.dumps(base)).items() if k not in BAKE_KEYS}
    if is_whole(layer, base):
        shapes = []
        bshapes = base.get("shapes") or []
        for it in layer.get("shapes") or []:
            b = it.get("baked") if isinstance(it, dict) else None
            if isinstance(b, int) and 0 <= b < len(bshapes) and isinstance(bshapes[b], dict):
                sh = {k: v for k, v in bshapes[b].items() if k not in GAME_SHAPE_KEYS}
                sh.update({k: v for k, v in it.items() if k in GAME_SHAPE_KEYS})
                shapes.append(sh)
            else:
                shapes.append(_untag(it))
        out["shapes"] = shapes
        out["objects"] = [_untag(o) for o in layer.get("objects") or []]
        rest = ("props", "items")
    else:
        rest = PLACED
    add = new_in(layer, base)
    for kind in rest:
        if add[kind]:
            out[kind] = list(out.get(kind) or []) + [_untag(e) for e in add[kind]]
    return out


def read_layer(mu_dir):
    return read_json(path(mu_dir, INGAME)) if mu_dir else None


def drop_baked(mu_dir, doc):
    """Takes out of the in-game layer whatever doc (the stage just launched) bakes. Returns how many went."""
    p = path(mu_dir, INGAME)
    layer = read_json(p)
    if not isinstance(layer, dict):
        return 0
    keep = new_in(layer, doc)
    gone = sum(len(layer.get(k) or []) - len(keep[k]) for k in PLACED)
    whole = any(k in layer for k in BAKE_KEYS)
    if gone or whole:
        for k in PLACED:
            if k in layer:
                layer[k] = [_untag(e) for e in keep[k]]
        for k in BAKE_KEYS:  # the new launch's stage is baked again: the game takes it from base_stage.json
            layer.pop(k, None)
        write_json(p, layer)
    return gone


def bake_info(doc, plan):
    """What the in-game editor needs to edit the launched stage's shapes: where each one was baked (plan's
    shape_map, stagebuilder/bake.py) and an id for this launch. None if the plan does not say."""
    sm = (plan or {}).get("shape_map")
    if not isinstance(sm, list) or len(sm) != len(doc.get("shapes") or []):
        return None
    import time
    return {"bake_id": str(time.time_ns()), "bake_map": sm,
            "bake_static": len(plan.get("static") or []), "bake_movers": len(plan.get("movers") or [])}


def _name(v, names, default):
    if isinstance(v, bool):
        return default
    if isinstance(v, (int, float)) and 0 <= int(v) < len(names):
        return names[int(v)]
    return v if isinstance(v, str) else default


def explicit_shape(s):
    """A shape as the in-game editor reads it (sb_editor_load_json takes names and has its own defaults): the
    stage's defaults filled in, numbers turned into names. Every other key, and x, y and the corners, stay as
    they are, so the shape still matches the stage's copy."""
    import stagedoc
    if not isinstance(s, dict):
        return s
    o = dict(s)
    o["kind"] = _name(s.get("kind", "box"), stagedoc.KINDS, "box")
    o["solidity"] = _name(s.get("solidity", "solid"), stagedoc.SOLIDITY, "solid")
    o["texture"] = _name(s.get("texture", "white"), stagedoc.TEXTURES, "white")
    o.setdefault("x", 0)
    o.setdefault("y", 0)
    if o["kind"] != "polygon":
        o.setdefault("w", 10)
        o.setdefault("h", 10)
    if "rot16" in o:
        o["rot"] = (int(o.pop("rot16")) & 0xFFFF) * 360.0 / 65536.0
    o.setdefault("rot", 0)
    b = s.get("behaviour")
    if isinstance(b, (str, int)) and not isinstance(b, bool):
        b = {"type": b}
    if isinstance(b, dict) and "type" in b:
        b = dict(b, type=_name(b["type"], stagedoc.BEHAVIOURS, "none"))
        if b["type"] == "none":
            o.pop("behaviour", None)
        else:
            o["behaviour"] = b
    return o


def explicit_object(o):
    """A flipper or item spawner as the in-game editor reads it: names, not numbers."""
    import stagedoc
    if not isinstance(o, dict):
        return o
    o = dict(o)
    o["kind"] = _name(o.get("kind", "flipper"), stagedoc.OBJ_KINDS, "flipper")
    if "item" in o:
        o["item"] = _name(o["item"], stagedoc.ITEMS, o["item"])
    return o


def session_stage(doc):
    """The external stage id a session plays the stage on: its slot's (bake.SLOTS), else its host's."""
    import bake
    slot = os.path.splitext(os.path.basename(str(doc.get("slot") or "")))[0]
    match = next((v for k, v in bake.SLOTS.items() if k.lower() == slot.lower()), None)
    return match or SESSION_STAGE.get(doc.get("host", "battlefield"), 31)


def remember_launch(mu_dir, doc, plan=None):
    """Keeps the installed stage, for the in-game editor to edit its shapes, and takes it out of the layer. Also points Stage Builder sessions (the fork's VS Mode row) at its
    host's slot."""
    base = {k: v for k, v in doc.items() if k not in BAKE_KEYS}
    info = bake_info(doc, plan)
    if info:
        base["shapes"] = [explicit_shape(sh) for sh in doc.get("shapes") or []]
        base["objects"] = [explicit_object(ob) for ob in doc.get("objects") or []]
        base.update(info)
    write_json(path(mu_dir, BASE), base)
    with open(path(mu_dir, SESSION), "w", encoding="utf-8") as f:
        f.write(f"{session_stage(doc)}\n")
    return drop_baked(mu_dir, doc)


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    import mu_export
    ap = argparse.ArgumentParser(description="The native in-game editor's shapes")
    ap.add_argument("cmd", choices=("show",))
    ap.add_argument("--melee", default=os.environ.get("MELEE_UNLOCKED"), required=os.environ.get("MELEE_UNLOCKED") is None,
                    help="Melee Unlocked install folder or game binary ($MELEE_UNLOCKED)")
    a = ap.parse_args(argv)
    mu_dir = mu_dir_of(mu_export.resolve_melee_exe(a.melee))
    layer = read_layer(mu_dir)
    if layer is None:
        print(f"no in-game stage at {path(mu_dir, INGAME)}")
        return 1
    json.dump({k: layer.get(k, []) for k in PLACED}, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
