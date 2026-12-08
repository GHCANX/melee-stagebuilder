#!/usr/bin/env python3
"""Tests for stagebuilder/ingame.py and the editor server's in-game routes: the in-game editor's shapes reach the
browser editor, a launch takes what it bakes off the in-game layer, and an export asked for in the game bakes."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock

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
# The browser editor's starter stage: the same floor (written with whole numbers).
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
        merged["shapes"][1]["solidity"] = "platform"  # edited in the browser after adding: still the same shape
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

    def test_export_request_bakes_stage_and_layer(self):
        ingame.write_json(ingame.path(self.mu, ingame.BASE), BASE)
        self.assertIsNone(ingame.export_pending(self.mu, None, "out"))
        ingame.write_json(ingame.path(self.mu, ingame.REQUEST), LAYER)
        baked = []

        def fake_bake(doc, out):
            baked.append(doc)
            return {"zip": os.path.join(out, "my_stage", "my_stage.zip"), "warnings": []}

        res = ingame.export_pending(self.mu, fake_bake, "out")
        self.assertTrue(res["ok"])
        self.assertEqual(len(baked[0]["shapes"]), 3)
        self.assertEqual(res["added"]["shapes"], 2)
        self.assertFalse(os.path.exists(ingame.path(self.mu, ingame.REQUEST)))
        with open(ingame.path(self.mu, ingame.STATUS), encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("ok ") and res["zip"].endswith("my_stage.zip"))
        # a failed bake goes back to the game as one line, without the characters its text drops
        ingame.write_json(ingame.path(self.mu, ingame.REQUEST), LAYER)

        def bad_bake(doc, out):
            raise ValueError("shapes[2]: [bad]\nmore")

        res = ingame.export_pending(self.mu, bad_bake, "out")
        self.assertFalse(res["ok"])
        with open(ingame.path(self.mu, ingame.STATUS), encoding="utf-8") as f:
            line = f.read()
        self.assertTrue(line.startswith("error shapes"), line)
        self.assertEqual(line.count("\n"), 1)
        self.assertFalse(re.search(r"[\[\]+]", line))

    def test_server_routes(self):
        from http.server import ThreadingHTTPServer
        import serve
        exe = os.path.join(self.mu, "melee_source")
        open(exe, "w").close()
        out = os.path.join(self.mu, "exported")
        watch = serve.IngameWatch(self.mu, iso_path="x.iso", out_dir=out)
        handler = serve.make_handler(iso_path="x.iso", melee_exe=exe, out_dir=out, watch=watch)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            get = lambda p: json.loads(urllib.request.urlopen(base + p).read())
            d = get("/api/ingame")
            self.assertTrue(d["available"])
            self.assertFalse(d["exists"])
            self.assertEqual(d["layer"]["shapes"], [])
            p = ingame.path(self.mu, ingame.INGAME)
            os.makedirs(os.path.dirname(p))
            with open(p, "w") as f:
                f.write('{"shapes": [')  # the game half way through writing it
            d = get("/api/ingame")
            self.assertEqual((d["exists"], d["readable"], d["layer"]), (True, False, None))
            self.write_layer()
            d = get("/api/ingame")
            self.assertTrue(d["exists"])
            self.assertEqual(len(d["layer"]["shapes"]), 3)
            # Bake & Launch: the launched stage is kept for exports and taken off the layer
            fake = {"plan": {"name": "My Stage", "host": "battlefield"}, "files": out, "zip": "z", "warnings": []}
            with mock.patch.object(serve, "export_fresh", return_value=fake), \
                    mock.patch.object(serve.mu_export, "launch") as launch:
                body = json.dumps({"doc": ingame.merge(BASE, LAYER)}).encode()
                req = urllib.request.Request(base + "/api/launch", body, {"Content-Type": "application/json"})
                self.assertTrue(json.loads(urllib.request.urlopen(req).read())["launched"])
                launch.assert_called_once()
            self.assertEqual(get("/api/ingame")["layer"]["shapes"], [])
            # an export from the game: the watch bakes it and the browser sees the result
            ingame.write_json(ingame.path(self.mu, ingame.REQUEST), LAYER)
            fake2 = dict(fake, zip=os.path.join(out, "my_stage", "my_stage.zip"))
            with mock.patch.object(serve, "export_fresh", return_value=fake2) as ex:
                watch.poll()
                self.assertTrue(ex.call_args.kwargs["native"])
            e = get("/api/ingame")["export"]
            self.assertTrue(e["ok"])
            self.assertEqual(e["slug"], "my_stage")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_browser_matches_shapes_like_ingame_py(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        probe = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1], "utf8").match(/<script>([\s\S]*?)<\/script>/)[1];
const start = src.indexOf("const PLACED"), end = src.indexOf("function ingameCount");
let doc = JSON.parse(process.argv[2]);
const ingame = {layer: JSON.parse(process.argv[3])};
const f = new Function("doc", "ingame", src.slice(start, end).replace("let ingame = null,", "let ") + "\nreturn ingameNew();");
process.stdout.write(JSON.stringify(f(doc, ingame)));
"""
        res = subprocess.run([node, "-e", probe, os.path.join(REPO, "editor", "index.html"), json.dumps(BASE),
                              json.dumps(LAYER)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), ingame.new_in(LAYER, BASE))

    def test_browser_mirrors_the_game_layer(self):
        """The browser editor brings in what the game adds, moves, deletes and changes (ledges included), leaves
        alone what was changed in the browser, and a launch taking shapes off the layer deletes nothing."""
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        probe = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1], "utf8").match(/<script>([\s\S]*?)<\/script>/)[1];
const start = src.indexOf("const PLACED"), end = src.indexOf("// Dashed and cyan");
const store = {}, localStorage = {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }};
const clone = o => JSON.parse(JSON.stringify(o));
let doc = JSON.parse(process.argv[2]), commits = 0;
const api = new Function("localStorage", "clone", "getDoc", "setDoc", "onCommit",
  "let sel = null; const multiSel = new Set(); const persist = () => {}; const commit = onCommit;\n" +
  src.slice(start, end).replace("let ingame = null,", "let ").replace(/\bdoc\b/g, "D()") +
  "\nfunction D() { return getDoc(); }\nreturn {syncIngame, ingameLaunched};");
// doc is reassigned inside (doc[k] = doc[k].concat(...)): route it through getDoc
const f = api(localStorage, clone, () => doc, d => { doc = d; }, () => { commits++; });
const steps = JSON.parse(process.argv[3]), out = [];
for (const st of steps) {
  if (st.tint) doc.shapes[0].tint = "#123456";
  else if (st.launch) f.ingameLaunched();
  else out.push([f.syncIngame(st.layer), clone(doc)]);
}
process.stdout.write(JSON.stringify(out));
"""
        box = {"kind": "box", "solidity": "solid", "texture": "stone", "x": -120.0, "y": 55.0, "w": 40.0, "h": 20.0,
               "rot": 0.0}
        moved = dict(box, x=-100.0)
        ledged = dict(moved, ledges=True)
        wedge = {"kind": "wedge", "solidity": "solid", "texture": "stone", "x": 10.0, "y": 5.0, "w": 40.0, "h": 20.0,
                 "rot": 0.0}
        lay = lambda *shapes, items=(): {"shapes": list(shapes), "props": [], "objects": [], "items": list(items)}
        floor = {"kind": "box", "solidity": "solid", "texture": "grass", "x": 0.0, "y": -15.0, "w": 180.0, "h": 30.0,
                 "rot": 0.0, "ledges": True}
        steps = [
            {"layer": lay(box, items=[[1.0, 2.0]])},  # placed in the game: added
            {"layer": lay(box, items=[[1.0, 2.0]])},  # nothing new
            {"layer": lay(moved)},                    # moved in the game, item point deleted
            {"layer": lay(ledged)},                   # ledges turned on in the game
            {"layer": lay(ledged, wedge)},            # a wedge placed
            {"launch": True},                         # Bake & Launch: the server takes both off the layer
            {"layer": lay()},
            # the game edits baked shapes: the starter floor, tagged, then moved (this stage's tint stays)
            {"tint": True},
            {"layer": lay(dict(floor, baked=0))},
            {"layer": lay(dict(floor, x=5.0, baked=0))},
        ]
        res = subprocess.run([node, "-e", probe, os.path.join(REPO, "editor", "index.html"), json.dumps(BASE),
                              json.dumps(steps)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        shapes = lambda i: out[i][1]["shapes"][1:]  # after the starter floor
        self.assertEqual((out[0][0], shapes(0), out[0][1]["items"]), (True, [box], [[0, 20], [1.0, 2.0]]))
        self.assertFalse(out[1][0])
        self.assertEqual((shapes(2), out[2][1]["items"]), ([moved], [[0, 20]]))
        self.assertEqual(shapes(3), [ledged])
        self.assertEqual(shapes(4), [ledged, wedge])
        self.assertEqual((out[5][0], shapes(5)), (False, [ledged, wedge]))  # nothing deleted after the launch
        self.assertFalse(out[6][0])  # the floor, as baked: already here
        self.assertTrue(out[7][0])
        self.assertEqual(out[7][1]["shapes"][0], dict(BASE["shapes"][0], x=5.0, tint="#123456"))
        self.assertEqual(len(out[7][1]["shapes"]), 3)

    def test_launch_lets_the_game_edit_baked_shapes(self):
        """Bake & Launch keeps where each shape was baked in base_stage.json (shapes in the in-game editor's own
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

    def test_layer_half_written_and_old_game_library(self):
        p = ingame.path(self.mu, ingame.INGAME)
        os.makedirs(os.path.dirname(p))
        with open(p, "w") as f:
            f.write('{\n  "name": "Stage", "shapes": [\n')
        self.assertIsNone(ingame.read_layer_settled(self.mu, wait=0))
        old = os.path.join(self.mu, "old.so")
        with open(old, "wb") as f:
            f.write(b"\x7fELF...Mods/StageBuilder/ingame_stage.json\0")
        new = os.path.join(self.mu, "new.so")
        with open(new, "wb") as f:
            f.write(b"\x7fELF...SB_NATIVE_FEATURES:livesave,ledges,export,oneway,editbaked,topbottom\0more")
        self.assertFalse(ingame.game_dll_current(old))
        self.assertTrue(ingame.game_dll_current(new))
        self.assertEqual(ingame.game_dll_features(new), ["livesave", "ledges", "export", "oneway", "editbaked",
                                                            "topbottom"])
        before = os.path.join(self.mu, "before_oneway.so")  # PR 24's library: no one-way pool lines yet
        with open(before, "wb") as f:
            f.write(b"\x7fELF...SB_NATIVE_FEATURES:livesave,ledges,export\0more")
        self.assertFalse(ingame.game_dll_current(before))
        with open(before, "wb") as f:  # PR 25's: the baked stage's shapes cannot be edited in the game
            f.write(b"\x7fELF...SB_NATIVE_FEATURES:livesave,ledges,export,oneway\0more")
        self.assertFalse(ingame.game_dll_current(before))
        with open(before, "wb") as f:  # PR 26's: no top-and-bottom type, ledges on Solid shapes only
            f.write(b"\x7fELF...SB_NATIVE_FEATURES:livesave,ledges,export,oneway,editbaked\0more")
        self.assertFalse(ingame.game_dll_current(before))
        self.assertTrue(ingame.game_dll_current(os.path.join(self.mu, "missing.so")))


if __name__ == "__main__":
    unittest.main()
