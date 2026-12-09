#!/usr/bin/env python3
"""The plans for the in-game editor's base stages: the host stage with the editor's live pool and nothing else.

The Melee Unlocked fork (GHCANX/melee-unlocked-stagebuilder) turns these into overlays at release time
(hsdtool base-overlay <plan> <out>: what the base stage adds, baked into a stand-in host, no game data) and the game
joins an overlay onto the stage file from the player's own disc itself, then draws every stage in the editor with
the live pool, imported ones included: nobody runs a command and no program ships. The plans hold no game data.

    python3 stagebuilder/base_plan.py OUT_DIR    writes base_battlefield.plan.json, base_finaldestination.plan.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bake  # noqa: E402

HOSTS = ("battlefield", "finaldestination")


def base_plan(host):
    """The plan: no shapes, the live pool (native), the host's file."""
    plan, _warnings = bake.plan({"name": "Stage Builder", "host": host, "shapes": []}, native=True)
    return plan


def write(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for host in HOSTS:
        path = os.path.join(out_dir, f"base_{host}.plan.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(base_plan(host), f, indent=1)
        paths.append(path)
    return paths


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    for p in write(sys.argv[1]):
        print(p)
