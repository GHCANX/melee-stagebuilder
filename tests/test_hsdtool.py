#!/usr/bin/env python3
"""Round trip of the C# baker on a synthetic host file (no game data): build hsdtool, write a stand-in host .dat with
Battlefield's layout (hsdtool synth-base), bake every example into it, reload each result and check it against its
plan (hsdtool verify), and run the whole export (zip, files pack, preview) once.

  python3 tests/test_hsdtool.py          (needs the .NET 10 SDK)

This proves the files are well formed and hold what the plan says. It does not prove the stage plays: that needs
Melee Unlocked and your own ISO (docs/stage_builder.md, "Testing in Melee Unlocked")."""
import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
import mu_export  # noqa: E402


def map_parts(b):
    """map_head's parts and whether each has a model joint (relocated pointer), as Melee Unlocked reads them."""
    import struct
    w = lambda a: struct.unpack(">I", b[a:a + 4])[0]
    data, relocs, roots, refs = w(4), w(8), w(12), w(16)
    table = 0x20 + data + relocs * 4
    strings = table + (roots + refs) * 8
    head = next(w(table + i * 8) for i in range(roots)
                if b[strings + w(table + i * 8 + 4):].split(b"\0", 1)[0] == b"map_head")
    entries, count = w(0x20 + head + 8), w(0x20 + head + 12)
    relocated = {w(0x20 + data + i * 4) for i in range(relocs)}
    return [entries + i * 0x34 in relocated for i in range(count)]


class HsdtoolRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Skip, not abort: mu_export.dotnet() raises SystemExit, which unittest does not catch in setUpClass,
        # so without .NET it ended the whole suite with no summary.
        if not mu_export.prereqs.find_dotnet():
            raise unittest.SkipTest("needs the .NET 10 SDK (python3 stagebuilder/prereqs.py installs it)")
        cls.dotnet = mu_export.dotnet()
        subprocess.run([cls.dotnet, "build", "-c", "Release", mu_export.HSDTOOL_DIR], check=True, stdout=subprocess.DEVNULL)
        cls.tmp = tempfile.mkdtemp(prefix="sb_test_")
        cls.base = os.path.join(cls.tmp, "GrNBa.dat")
        mu_export.hsdtool("synth-base", cls.base)

    def test_examples(self):
        for path in sorted(glob.glob(os.path.join(REPO, "examples", "*.json"))):
            with self.subTest(path=os.path.basename(path)):
                r = mu_export.export(mu_export.load_doc(path), os.path.join(self.tmp, "out"), host_dat=self.base)
                plan_path = os.path.join(r["out"], mu_export.slugify(r["plan"]["name"]) + ".plan.json")
                res = subprocess.run([self.dotnet, mu_export.HSDTOOL_DLL, "verify", r["baked"], plan_path],
                                     capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                with zipfile.ZipFile(r["zip"]) as z:
                    names = z.namelist()
                self.assertTrue(any(n.endswith("(GrNBa).dat") for n in names), names)
                self.assertIn("screenshot_0.png", names)
                self.assertTrue(os.path.exists(os.path.join(r["files"], "GrNBa.dat")))

    def test_any_stage_slot(self):
        """--slot installs a stage as another slot's file (the fork plays it there): file and zip names, the session
        stage, the boot stage, and the sb_stage_<host> marker root hsdtool verify checks."""
        doc = mu_export.load_doc(os.path.join(REPO, "examples", "starter.json"))
        r = mu_export.export(doc, os.path.join(self.tmp, "out_slot"), host_dat=self.base, slot="grop")
        self.assertEqual(os.path.basename(r["baked"]), "GrOp.dat")
        self.assertEqual((r["slot"], r["stage_id"]), ("GrOp", 28))
        with zipfile.ZipFile(r["zip"]) as z:
            self.assertTrue(any(n.endswith("(GrOp).dat") for n in z.namelist()), z.namelist())
        plan_path = os.path.join(r["out"], mu_export.slugify(r["plan"]["name"]) + ".plan.json")
        res = subprocess.run([self.dotnet, mu_export.HSDTOOL_DLL, "verify", r["baked"], plan_path],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        with open(r["baked"], "rb") as f:
            self.assertIn(b"sb_stage_battlefield\x00", f.read())
        cmd, _env = mu_export.launch_command("melee_source", "melee.iso", r["files"], stage_id=r["stage_id"])
        self.assertIn("28:2:2", cmd)
        import ingame
        self.assertEqual(ingame.session_stage(dict(doc, slot="GrOp")), 28)
        self.assertEqual(ingame.session_stage(doc), 31)
        with self.assertRaises(SystemExit):
            mu_export.slot_file(doc, "GrCn")  # Corneria is not offered

    def test_slot_map_parts(self):
        """Melee Unlocked keeps the game's stage when a replacement has fewer map parts than the slot's own file
        (source_host.cpp stage_map_parts): a slot bake is padded to the slot's count, each part with a joint."""
        doc = mu_export.load_doc(os.path.join(REPO, "examples", "starter.json"))
        for slot in ("GrOp", "GrBb", "GrYt"):
            with self.subTest(slot=slot):
                r = mu_export.export(doc, os.path.join(self.tmp, "out_parts_" + slot), host_dat=self.base, slot=slot)
                with open(r["baked"], "rb") as f:
                    parts = map_parts(f.read())
                self.assertGreaterEqual(len(parts), mu_export.bake.SLOT_MAP_PARTS[slot])
                self.assertTrue(all(parts), parts)

    def test_cli_install_remembers_stage(self):
        """mu_export.py --install, as Bake & Launch: the in-game editor gets the stage (base_stage.json), so its Export
        holds this stage and not the editor's default, and Stage Builder sessions play its slot."""
        mu = os.path.join(self.tmp, "mu_cli")
        os.makedirs(mu)
        stage = os.path.join(REPO, "examples", "starter.json")
        out = os.path.join(self.tmp, "out_cli")
        self.assertEqual(mu_export.main([stage, "--host-dat", self.base, "-o", out, "--slot", "GrOp", "--install", mu]), 0)
        self.assertTrue(os.path.isfile(os.path.join(mu, "Mods", "Files", "GrOp.dat")))
        with open(os.path.join(mu, "Mods", "StageBuilder", "base_stage.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["name"], "MY STAGE")
        with open(os.path.join(mu, "Mods", "StageBuilder", "session_stage.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), "28")

    def test_mex_and_install(self):
        path = os.path.join(REPO, "examples", "behaviours.json")
        r = mu_export.export(mu_export.load_doc(path), os.path.join(self.tmp, "out2"), host_dat=self.base, mex=True)
        self.assertTrue(os.path.exists(os.path.join(r["out"], "mex", "stage.json")))
        mu = os.path.join(self.tmp, "MeleeUnlocked")
        dst = mu_export.install(r["baked"], mu)
        self.assertTrue(os.path.exists(dst))
        self.assertTrue(mu_export.same_file(dst, r["baked"]))

    def test_ground_param_settings(self):
        doc = {
            "name": "Param Test",
            "music": "finaldestination",
            "item_rates": {"bob_omb": 15, "poke_ball": 8, "tomato": 0},
            "camera_distance": [160, 950],
            "shapes": [{"kind": "box", "x": 0, "y": -10, "w": 120, "h": 20, "ledges": True}],
        }
        r = mu_export.export(doc, os.path.join(self.tmp, "out3"), host_dat=self.base)
        plan_path = os.path.join(r["out"], mu_export.slugify(r["plan"]["name"]) + ".plan.json")
        res = subprocess.run([self.dotnet, mu_export.HSDTOOL_DLL, "verify", r["baked"], plan_path],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_native_mode_sbb2_round_trip(self):
        doc = mu_export.load_doc(os.path.join(REPO, "examples", "behaviours.json"))
        doc["objects"] = [
            {"kind": "flipper", "x": -30, "y": 40},
            {"kind": "item", "item": "bob_omb", "respawn": 8, "x": 30, "y": 40},
        ]
        r = mu_export.export(doc, os.path.join(self.tmp, "out_native"), host_dat=self.base, mex=True, native=True)
        self.assertEqual(r["warnings"], [])
        self.assertEqual(r["plan"]["stats"]["native_behaviours"], 3)
        self.assertEqual(r["plan"]["stats"]["native_objects"], 2)
        plan_path = os.path.join(r["out"], mu_export.slugify(r["plan"]["name"]) + ".plan.json")
        res = subprocess.run([self.dotnet, mu_export.HSDTOOL_DLL, "verify", r["baked"], plan_path],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_final_destination_host(self):
        fd_base = os.path.join(self.tmp, "GrNLa.dat")
        mu_export.hsdtool("synth-base", fd_base, "finaldestination")
        doc = {
            "name": "FD Arena",
            "host": "finaldestination",
            "backgrounds": ["space"],
            "shapes": [
                {"kind": "box", "x": 0, "y": -15, "w": 160, "h": 30, "ledges": True},
                {"kind": "slab", "solidity": "platform", "x": 0, "y": 40, "w": 50, "h": 4,
                 "behaviour": {"type": "move", "dx": 30, "dy": 0, "period": 180}},
            ],
        }
        r = mu_export.export(doc, os.path.join(self.tmp, "out_fd"), host_dat=fd_base, mex=True)
        self.assertTrue(r["baked"].endswith("GrNLa.dat"))
        plan_path = os.path.join(r["out"], mu_export.slugify(r["plan"]["name"]) + ".plan.json")
        res = subprocess.run([self.dotnet, mu_export.HSDTOOL_DLL, "verify", r["baked"], plan_path],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_bridge_server_bake(self):
        import json
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        import serve

        out_dir = os.path.join(self.tmp, "out_srv")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler(host_dat=self.base, out_dir=out_dir))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status") as resp:
                st = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(st["ok"] and st["has_iso"])

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/stages") as resp:
                lib = json.loads(resp.read().decode("utf-8"))
            self.assertIn("starter.json", lib["examples"])

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/stage?name=starter.json") as resp:
                st_doc = json.loads(resp.read().decode("utf-8"))
            self.assertIn("shapes", st_doc)

            payload = json.dumps({
                "doc": {"name": "Bridge Stage", "shapes": [{"kind": "box", "x": 0, "y": -15, "w": 140, "h": 30}]},
                "native": False,
            }).encode("utf-8")
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/bake", data=payload,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(res["ok"])
            self.assertEqual(res["slug"], "bridge_stage")
            self.assertTrue(os.path.exists(res["zip"]))

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/download?slug=bridge_stage") as resp:
                zip_bytes = resp.read()
            self.assertTrue(zip_bytes.startswith(b"PK"))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_old_plan_format_is_a_clear_error(self):
        """A plan from an older bake.py (a stale editor server) must fail with a message, not an unhandled
        exception (SIGABRT on Linux)."""
        import bake
        self.assertIn(bake.PLAN_FORMAT, open(os.path.join(mu_export.HSDTOOL_DIR, "Bake.cs")).read())
        plan_path = os.path.join(self.tmp, "old.plan.json")
        with open(plan_path, "w") as f:
            json.dump({"format": "mu-stage-plan/1", "name": "Old"}, f)
        res = subprocess.run([self.dotnet, mu_export.HSDTOOL_DLL, "bake", self.base, plan_path,
                              os.path.join(self.tmp, "old.dat")], capture_output=True, text=True)
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("hsdtool: the plan is mu-stage-plan/1", res.stderr)
        with self.assertRaisesRegex(RuntimeError, "restart it and bake again"):
            mu_export.hsdtool("bake", self.base, plan_path, os.path.join(self.tmp, "old.dat"))

    def test_base_overlay(self):
        """hsdtool base-overlay (the Melee Unlocked fork joins it onto the retail stage in game): it holds no game data
        (made on the stand-in host), carries its instructions, and refuses plans the join cannot reproduce. The fork's
        CI compares its join with a direct bake of the same plan."""
        import base_plan
        plans = base_plan.write(os.path.join(self.tmp, "plans"))
        for path in plans:
            host = "finaldestination" if "finaldestination" in path else "battlefield"
            out = os.path.join(self.tmp, f"overlay_{host}.dat")
            with self.subTest(host=host):
                mu_export.hsdtool("base-overlay", path, out)
                b = open(out, "rb").read()
                self.assertIn(b"sb_base_overlay\0", b)
                self.assertIn(b"sb_stage_" + host.encode() + b"\0", b)
                self.assertLess(len(b), 512 * 1024)
                self.assertFalse(os.path.exists(out + ".synth.tmp"))
        plan = json.load(open(plans[0]))
        plan["music"] = 5
        bad = os.path.join(self.tmp, "not_base.plan.json")
        json.dump(plan, open(bad, "w"))
        res = subprocess.run([self.dotnet, mu_export.HSDTOOL_DLL, "base-overlay", bad, os.path.join(self.tmp, "x.dat")],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 1)
        self.assertIn("base stage plans only", res.stderr)

    def test_rich_stand_in_host_bakes(self):
        """synth-base ... rich (meshes on every group, nested points, more point types) bakes and verifies."""
        import base_plan
        rich = os.path.join(self.tmp, "rich.dat")
        mu_export.hsdtool("synth-base", rich, "battlefield", "rich")
        path = base_plan.write(os.path.join(self.tmp, "plans_rich"))[0]
        out = os.path.join(self.tmp, "rich_baked.dat")
        mu_export.hsdtool("bake", rich, path, out)
        res = subprocess.run([self.dotnet, mu_export.HSDTOOL_DLL, "verify", out, path], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
