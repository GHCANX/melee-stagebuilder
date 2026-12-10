#!/usr/bin/env python3
"""Tests for stagebuilder/ingame.py: what the in-game layer adds to a stage, and an install (mu_export.py --install)
taking what it bakes off the in-game layer and letting the game edit the baked shapes."""
import json
import os
import shutil
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
import ingame  # noqa: E402

# What the in-game editor writes (sb_editor_save_json): its starter floor, then a box placed in the game.
LAYER = {
    "name": "Stage Builder", "host": "battlefield", "music": "battlefield", "light": "day", "backgrounds": ["sky"],
    "title_card": True, "blast": [-240.0, 240.0, 200.0, -140.0], "camera": [-170.0, 170.0, 130.0, -70.0],
    "spawns": [[-60.0, 10.0], [60.0, 10.0], [-20.0, 10.0], [20.0, 10.0]], "respawn": [0.0, 80.0],
    "items": [[10.0, 40.0]],
    "shapes": [
        {"kind": "box", "solidity": "solid", "texture": "grass", "x": 0.0, "y": -15.0, "w": 180.0, "h": 30.0,
         "rot": 0.0, "ledges": True},
        {"kind": "box", "solidity": "solid", "texture": "stone", "x": -120.0, "y": 55.0, "w": 40.0, "h": 20.0,
         "rot": -30.0, "ledges": True},
        {"kind": "polygon", "solidity": "solid", "texture": "stone", "x": 50.0, "y": 60.0,
         "points": [[-10.0, -5.0], [10.0, -5.0], [0.0, 5.0]], "rot": 0.0,
         "behaviour": {"type": "bounce", "power": 4.5}},
    ],
    "props": [],
    "objects": [{"kind": "flipper", "x": 30.0, "y": 20.0}],
}
# A stage baked from the command line: the same floor (written with whole numbers).
BASE = {
    "name": "My Stage", "host": "battlefield", "backgrounds": ["sky"], "music": "battlefield", "light": "day",
    "blast": [-240, 240, 200, -140], "camera": [-170, 170, 130, -70],
    "spawns": [[-60, 10], [60, 10], [-20, 10], [20, 10]], "respawn": [0, 80], "items": [[0, 20]],
    "shapes": [{"kind": "box", "solidity": "solid", "texture": "grass", "x": 0, "y": -15, "w": 180, "h": 30,
                "ledges": True}],
    "props": [],
}


class IngameTests(unittest.TestCase):
    def setUp(self):
        self.mu = tempfile.mkdtemp(prefix="sb_mu_")
        self.addCleanup(shutil.rmtree, self.mu, True)

    def write_layer(self, layer=LAYER):
        ingame.write_json(ingame.path(self.mu, ingame.INGAME), layer)

    def test_new_shapes_boxes_included(self):
        n = ingame.new_in(LAYER, BASE)
        # the starter floor is already in the stage; the box, the polygon, the flipper and the item point are not
        self.assertEqual([s["kind"] for s in n["shapes"]], ["box", "polygon"])
        self.assertEqual(n["shapes"][0]["x"], -120.0)
        self.assertEqual(len(n["objects"]), 1)
        self.assertEqual(n["items"], [[10.0, 40.0]])
        moved = json.loads(json.dumps(LAYER))
        moved["shapes"][0]["rot"] = 360.0  # a full turn is the same shape
        self.assertEqual(len(ingame.new_in(moved, BASE)["shapes"]), 2)
        moved["shapes"][0]["w"] = 185.0
        self.assertEqual(len(ingame.new_in(moved, BASE)["shapes"]), 3)

    def test_merge_keeps_the_stage_settings(self):
        m = ingame.merge(BASE, LAYER)
        self.assertEqual(m["name"], "My Stage")
        self.assertEqual(len(m["shapes"]), 3)
        self.assertEqual(m["items"], [[0, 20], [10.0, 40.0]])
        self.assertEqual(m["objects"], LAYER["objects"])
        self.assertEqual(len(BASE["shapes"]), 1)  # base untouched
        self.assertEqual(ingame.merge(None, LAYER)["shapes"], LAYER["shapes"])
        import bake
        plan, _ = bake.plan(m, native=True)
        self.assertEqual(plan["stats"]["shapes"], 3)

    def test_launch_takes_baked_shapes_off_the_layer(self):
        self.write_layer()
        merged = ingame.merge(BASE, LAYER)
        merged["shapes"][1]["solidity"] = "platform"  # edited after adding: still the same shape
        gone = ingame.remember_launch(self.mu, merged)
        self.assertEqual(gone, 5)
        layer = ingame.read_layer(self.mu)
        self.assertEqual(layer["shapes"], [])
        self.assertEqual(layer["name"], "Stage Builder")
        self.assertEqual(ingame.read_json(ingame.path(self.mu, ingame.BASE))["name"], "My Stage")
        with open(ingame.path(self.mu, ingame.SESSION), encoding="utf-8") as f:  # sessions play on its host's slot
            self.assertEqual(f.read().strip(), "32" if merged.get("host") == "finaldestination" else "31")
        # a launch of a stage without them leaves the layer alone
        self.write_layer()
        self.assertEqual(ingame.drop_baked(self.mu, BASE), 1)
        self.assertEqual(len(ingame.read_layer(self.mu)["shapes"]), 2)

    def test_layer_file_keeps_the_in_game_editors_layout(self):
        """sb_editor_load_json has no real JSON parser: shapes come before props and objects, one per line."""
        self.write_layer()
        with open(ingame.path(self.mu, ingame.INGAME), encoding="utf-8") as f:
            text = f.read()
        self.assertLess(text.index('"shapes"'), text.index('"props"'))
        self.assertLess(text.index('"props"'), text.index('"objects"'))
        for line in text.splitlines():
            if line.lstrip().startswith('{"kind"'):
                self.assertLess(len(line), 768)
        self.assertEqual(json.loads(text), LAYER)

    def test_launch_lets_the_game_edit_baked_shapes(self):
        """An install keeps where each shape was baked in base_stage.json (shapes in the in-game editor's own
        form); a layer the game wrote for that launch is the whole stage for exports (edits and deletions of baked
        shapes included, what the game does not write kept from the stage); the next launch drops it."""
        sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
        import bake
        doc = json.loads(json.dumps(BASE))
        doc["shapes"].append({"kind": 0, "solidity": 2, "texture": 5, "x": 50, "y": 40, "tint": "#ff0000"})
        doc["objects"] = [{"kind": 1, "item": 0, "x": 1, "y": 2}]
        plan, _ = bake.plan(doc, native=True)
        self.write_layer()
        ingame.remember_launch(self.mu, doc, plan)
        base = ingame.read_json(ingame.path(self.mu, ingame.BASE))
        self.assertEqual(len(base["bake_map"]), 2)
        self.assertTrue(base["bake_id"])
        self.assertEqual({k: base["shapes"][1][k] for k in ("kind", "solidity", "texture", "w", "h", "rot")},
                         {"kind": "box", "solidity": "platform", "texture": "metal", "w": 10, "h": 10, "rot": 0})
        self.assertEqual((base["objects"][0]["kind"], base["objects"][0]["item"]), ("item", "capsule"))
        # what the game writes for that launch: the floor kept, the platform moved, the flipper deleted, one new box
        layer = ingame.read_layer(self.mu)
        whole = dict(layer, bake_id=base["bake_id"], objects=[], shapes=[
            dict(base["shapes"][0], baked=0),
            {"kind": "box", "solidity": "platform", "texture": "metal", "x": 70.0, "y": 40.0, "w": 10.0, "h": 10.0,
             "rot": 0.0, "baked": 1},
            {"kind": "box", "solidity": "solid", "texture": "stone", "x": -120.0, "y": 55.0, "w": 40.0, "h": 20.0,
             "rot": -30.0}])
        self.assertTrue(ingame.is_whole(whole, base))
        merged = ingame.merge(base, whole)
        self.assertEqual([sh["x"] for sh in merged["shapes"]], [0, 70.0, -120.0])
        self.assertEqual(merged["shapes"][1]["tint"], "#ff0000")  # kept from the stage
        self.assertNotIn("baked", json.dumps(merged))
        self.assertNotIn("bake_id", merged)
        self.assertEqual(merged["objects"], [])
        # the next launch bakes it all: the layer keeps only what that stage lacks, with no tags
        ingame.write_json(ingame.path(self.mu, ingame.INGAME), whole)
        ingame.remember_launch(self.mu, merged, None)
        left = ingame.read_layer(self.mu)
        self.assertEqual(left["shapes"], [])
        self.assertNotIn("bake_id", left)
        self.assertNotIn("bake_id", ingame.read_json(ingame.path(self.mu, ingame.BASE)))  # no plan, no map

if __name__ == "__main__":
    unittest.main()
