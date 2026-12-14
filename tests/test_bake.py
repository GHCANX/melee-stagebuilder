#!/usr/bin/env python3
"""Unit tests for the Melee Unlocked baker (no game data needed).

  python3 -m unittest discover -s tests          (or: python3 tests/test_bake.py)

The C# side has its own round trip on a synthetic host file: tests/test_hsdtool.py (needs the .NET 10 SDK)."""
import glob
import math
import json
import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
import bake  # noqa: E402
import stagedoc  # noqa: E402

BASE = dict(name="T", spawns=[[-20, 1], [20, 1], [-10, 1], [10, 1]])


def doc(**kw):
    d = dict(BASE)
    d.update(kw)
    return d


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def area(p):
    return abs(bake._signed_area(p))


class CollisionLayout(unittest.TestCase):
    def check_layout(self, plan):
        c = plan["collision"]
        lines, groups, nv = c["lines"], c["groups"], len(c["vertices"])
        names = ["top", "bottom", "right", "left", "dynamic"]
        bit = dict(top=bake.TOP, bottom=bake.BOTTOM, right=bake.RIGHT, left=bake.LEFT)
        pos = 0
        for n in names:
            start, count = c["sections"][n]
            self.assertEqual(start, pos, f"section {n} starts where the previous ends")
            for ln in lines[start:start + count]:
                if n == "dynamic":
                    self.assertTrue(ln["phys"] & bake.DYN)
                else:
                    self.assertEqual(ln["phys"], bit[n])
            pos += count
        self.assertEqual(pos, len(lines))
        for ln in lines:
            self.assertTrue(0 <= ln["v1"] < nv and 0 <= ln["v2"] < nv)
            for k in ("next", "prev"):
                self.assertTrue(-1 <= ln[k] < len(lines))
        owned = []
        for g in groups:
            v0, vn = g["verts"]
            for n in names:
                s, cnt = g[n]
                for li in range(s, s + cnt) if cnt else []:
                    owned.append(li)
                    self.assertTrue(v0 <= lines[li]["v1"] < v0 + vn, "a group's lines use its own vertices")
        self.assertEqual(sorted(owned), list(range(len(lines))), "every line belongs to exactly one group")

    def test_slot_map_parts_cover_slots(self):
        """Every stage slot has its retail map part count, which a slot bake is padded to (mu_export.export)."""
        self.assertEqual(set(bake.SLOT_MAP_PARTS), set(bake.SLOTS))
        self.assertEqual((bake.SLOT_MAP_PARTS["GrNBa"], bake.SLOT_MAP_PARTS["GrNLa"]), (7, 10))

    def test_examples(self):
        for path in sorted(glob.glob(os.path.join(REPO, "examples", "*.json"))):
            with self.subTest(path=os.path.basename(path)):
                plan, warn = bake.plan(load(path))
                self.check_layout(plan)
                self.assertLessEqual(plan["stats"]["lines"], bake.MAX_LINES)

    def test_box_lines(self):
        plan, _ = bake.plan(doc(shapes=[dict(kind="box", x=0, y=-10, w=100, h=20, ledges=True)]))
        lines = plan["collision"]["lines"]
        box = [ln for ln in lines if plan["collision"]["vertices"][ln["v1"]][1] > -1000 and not ln["phys"] & bake.DYN]
        self.assertEqual(len(box), 4)
        self.assertEqual(sorted(ln["phys"] for ln in box), sorted([bake.TOP, bake.BOTTOM, bake.LEFT, bake.RIGHT]))
        top = next(ln for ln in box if ln["phys"] == bake.TOP)
        self.assertEqual(top["prop"], bake.P_LEDGE)
        a, b = plan["collision"]["vertices"][top["v1"]], plan["collision"]["vertices"][top["v2"]]
        self.assertEqual((a, b), ([-50.0, 0.0], [50.0, 0.0]), "the top runs left to right")
        self.check_layout(plan)

    def test_polygon_spike_is_pruned(self):
        """A polygon outline that doubles back over its own first edge (as an older editor could save) bakes with
        no overlapping wall lines at the joining corner."""
        sq = [[-50, 0], [50, 0], [50, -40], [-50, -40]]
        spiked = sq + [[-50, 0.0006], [-50, 5.0055]]  # back up past the start, then the closing edge comes down
        self.assertEqual(bake.prune_spikes([tuple(p) for p in spiked]), [tuple(p) for p in sq])
        clean, _ = bake.plan(doc(shapes=[dict(kind="polygon", x=0, y=0, points=sq)]))
        plan, _ = bake.plan(doc(shapes=[dict(kind="polygon", x=0, y=0, points=spiked)]))
        static = lambda pl: [ln for ln in pl["collision"]["lines"] if not ln["phys"] & bake.DYN]
        self.assertLessEqual(len(static(plan)), len(static(clean)) + 1)
        self.check_layout(plan)

    def test_static_platform_is_floor_only(self):
        plan, _ = bake.plan(doc(shapes=[dict(kind="box", solidity="platform", x=0, y=20, w=60, h=10),
                                        dict(kind="box", x=0, y=-10, w=100, h=20)]))
        g = plan["collision"]["groups"][0]
        self.assertEqual(g["top"][1], 1)
        self.assertEqual(sum(g[n][1] for n in ("bottom", "right", "left", "dynamic")), 0)
        top = plan["collision"]["lines"][g["top"][0]]
        self.assertEqual(top["prop"], bake.P_DROP)

    def test_one_way_solidity(self):
        """Solid from above: floor-facing edges only, no drop-through. Solid from below: ceiling-facing edges only."""
        plan, warn = bake.plan(doc(shapes=[dict(kind="box", solidity="above", x=0, y=20, w=60, h=10),
                                           dict(kind="circle", solidity="below", x=0, y=60, w=40, h=20),
                                           dict(kind="box", x=0, y=-10, w=100, h=20)]))
        self.assertEqual(warn, [])
        lines, groups = plan["collision"]["lines"], plan["collision"]["groups"]
        above, below = groups[0], groups[1]
        self.assertEqual(above["top"][1], 1)
        self.assertEqual(sum(above[n][1] for n in ("bottom", "right", "left", "dynamic")), 0)
        self.assertEqual(lines[above["top"][0]]["prop"], 0)
        self.assertGreater(below["bottom"][1], 0)
        self.assertEqual(sum(below[n][1] for n in ("top", "right", "left", "dynamic")), 0)
        self.assertTrue(all(lines[below["bottom"][0] + k]["prop"] == 0 for k in range(below["bottom"][1])))
        self.check_layout(plan)

    def test_one_way_slabs_and_movers(self):
        plan, warn = bake.plan(doc(shapes=[
            dict(kind="box", x=0, y=-10, w=100, h=20),
            dict(kind="slab", solidity="above", x=0, y=30, w=40, h=4),
            dict(kind="slab", solidity="below", x=0, y=60, w=40, h=4),
            dict(kind="box", solidity="above", x=50, y=40, w=30, h=6, behaviour=dict(type="move", dy=10)),
            dict(kind="wedge", solidity="below", x=-50, y=40, w=30, h=10, behaviour=dict(type="spin"))]))
        self.assertEqual(warn, [])
        lines, groups = plan["collision"]["lines"], plan["collision"]["groups"]
        self.assertEqual((groups[1]["top"][1], groups[1]["bottom"][1]), (1, 0))
        self.assertEqual(lines[groups[1]["top"][0]]["prop"], 0)
        self.assertEqual((groups[2]["top"][1], groups[2]["bottom"][1]), (0, 1))
        for mv, kind in zip(plan["movers"], (bake.TOP, bake.BOTTOM)):
            g = groups[mv["groups"][0]]
            dyn = [lines[g["dynamic"][0] + k] for k in range(g["dynamic"][1])]
            self.assertEqual([ln["phys"] for ln in dyn], [kind | bake.DYN])
            self.assertEqual(dyn[0]["prop"], 0)  # no drop-through, and not floor-only (the game would force drop)
        self.check_layout(plan)

    def test_one_way_without_a_matching_edge_warns(self):
        # a tall wedge turned upside down: a flat top and two walls, no ceiling
        _, warn = bake.plan(doc(shapes=[dict(kind="box", x=0, y=-10, w=100, h=20),
                                        dict(kind="wedge", solidity="below", x=0, y=40, w=10, h=40, rot=180)]))
        self.assertEqual(warn, ["shapes[1]: no ceiling-facing edge; no collision"])
        _, warn = bake.plan(doc(shapes=[dict(kind="box", x=0, y=-10, w=100, h=20),
                                        dict(kind="wedge", solidity="above", x=0, y=40, w=10, h=40, rot=180)]))
        self.assertEqual(warn, [])

    def test_top_and_bottom(self):
        """Solid top and bottom: floors and ceilings, no walls; a slab is a top line and an underside."""
        plan, warn = bake.plan(doc(shapes=[dict(kind="box", solidity="topbottom", x=0, y=20, w=60, h=10),
                                           dict(kind="slab", solidity="topbottom", x=0, y=50, w=40, h=4),
                                           dict(kind="box", x=0, y=-10, w=100, h=20)]))
        self.assertEqual(warn, [])
        g, slab = plan["collision"]["groups"][:2]
        self.assertEqual((g["top"][1], g["bottom"][1], g["right"][1], g["left"][1]), (1, 1, 0, 0))
        self.assertEqual((slab["top"][1], slab["bottom"][1]), (1, 1))
        self.check_layout(plan)

    def test_ledges_on_one_way_shapes(self):
        """Ledges go on platforms, from-above and top-and-bottom floors; a from-below shape gets a short
        drop-through floor carrying the ledge at each end of its top."""
        plan, warn = bake.plan(doc(shapes=[
            dict(kind="box", x=0, y=-10, w=100, h=20),
            dict(kind="box", solidity="platform", x=0, y=20, w=60, h=10, ledges=True),
            dict(kind="slab", solidity="above", x=0, y=40, w=40, h=4, ledges=True),
            dict(kind="box", solidity="topbottom", x=0, y=60, w=40, h=10, ledges=True),
            dict(kind="box", solidity="below", x=0, y=90, w=40, h=10, ledges=True),
            dict(kind="slab", solidity="below", x=80, y=90, w=40, h=4, ledges=True),
            dict(kind="box", solidity="below", x=-80, y=90, w=40, h=10, ledges=True, behaviour=dict(type="spin")),
            dict(kind="box", solidity="below", x=-80, y=40, w=40, h=10)]))
        self.assertEqual(warn, [])
        lines, groups, v = plan["collision"]["lines"], plan["collision"]["groups"], plan["collision"]["vertices"]
        of = lambda g, sec: [lines[g[sec][0] + k] for k in range(g[sec][1])]
        self.assertEqual([ln["prop"] for ln in of(groups[1], "top")], [bake.P_DROP | bake.P_LEDGE])
        self.assertEqual([ln["prop"] for ln in of(groups[2], "top")], [bake.P_LEDGE])
        self.assertEqual([ln["prop"] for ln in of(groups[3], "top")], [bake.P_LEDGE])
        self.assertEqual([ln["prop"] for ln in of(groups[3], "bottom")], [bake.P_LEDGE])
        for gi, top_y, xs in ((4, 95.0, (-20.0, 20.0)), (5, 92.0, (60.0, 100.0))):
            g = groups[gi]
            self.assertEqual(g["bottom"][1], 1)
            stubs = of(g, "top")
            self.assertEqual([ln["prop"] for ln in stubs], [bake.P_LEDGE | bake.P_DROP] * 2)
            ends = sorted((v[ln["v1"]], v[ln["v2"]]) for ln in stubs)
            self.assertEqual([(round(a[0], 4), round(b[0], 4)) for a, b in ends], [(xs[0], xs[0] + 1), (xs[1] - 1, xs[1])])
            self.assertTrue(all(abs(p[1] - top_y) < 1e-4 for e in ends for p in e))
        spin = groups[plan["movers"][0]["groups"][0]]
        self.assertEqual(sorted(ln["phys"] for ln in of(spin, "dynamic")), [bake.TOP | bake.DYN] * 2 + [bake.BOTTOM | bake.DYN])
        self.assertEqual(groups[7]["top"][1], 0)  # no ledges: no stubs
        self.check_layout(plan)

    def test_one_way_round_trips(self):
        d = doc(shapes=[dict(kind="box", solidity="above", w=10, h=10), dict(kind="box", solidity="below", w=10, h=10)])
        back = stagedoc.unpack(stagedoc.pack(d))
        self.assertEqual([s["solidity"] for s in back["shapes"]], ["above", "below"])

    def test_slab(self):
        plan, _ = bake.plan(doc(shapes=[dict(kind="slab", solidity="solid", x=0, y=0, w=40, h=4, rot=20),
                                        dict(kind="slab", solidity="platform", x=0, y=40, w=40, h=4)]))
        g0, g1 = plan["collision"]["groups"][:2]
        self.assertEqual(sum(g0[n][1] for n in ("top", "bottom", "right", "left")), 2)
        self.assertEqual(g1["top"][1], 1)
        top = plan["collision"]["lines"][g0["top"][0]]
        v = plan["collision"]["vertices"]
        self.assertLess(v[top["v1"]][0], v[top["v2"]][0], "a rotated slab's top still runs left to right")
        self.check_layout(plan)

    def test_spin_about_a_shared_pivot(self):
        """A spin's pivot becomes its mover's pivot and round-trips through the binary doc as an offset."""
        d = doc(shapes=[
            dict(kind="box", x=0, y=-10, w=100, h=20),
            dict(kind="box", x=0, y=70, w=120, h=8, behaviour=dict(type="spin", period=1500, pivot=[0, 160])),
            dict(kind="box", x=40, y=50, w=30, h=6, behaviour=dict(type="spin"))])
        plan, warn = bake.plan(d)
        self.assertEqual(warn, [])
        self.assertEqual(plan["movers"][0]["pivot"], [0.0, 160.0])
        self.assertEqual(plan["movers"][1]["pivot"], [40.0, 50.0])
        n = stagedoc.normalize(d)
        self.assertEqual(n["shapes"][1]["behaviour"][3:], (0.0, 90.0))
        back = stagedoc.unpack(stagedoc.pack(d))
        self.assertEqual(back["shapes"][1]["behaviour"]["pivot"], [0.0, 160.0])
        self.assertNotIn("pivot", back["shapes"][2]["behaviour"])
        with self.assertRaises(stagedoc.DocError):
            stagedoc.normalize(doc(shapes=[dict(kind="box", x=0, y=0, w=10, h=10,
                                                behaviour=dict(type="spin", pivot=[0, 900]))]))

    def test_movers(self):
        plan, warn = bake.plan(doc(shapes=[
            dict(kind="box", x=0, y=-10, w=100, h=20),
            dict(kind="slab", solidity="platform", x=0, y=30, w=40, h=4, behaviour=dict(type="move", dy=20, period=120)),
            dict(kind="box", x=40, y=50, w=30, h=6, behaviour=dict(type="spin", clockwise=True))]))
        self.assertEqual(warn, [])
        self.assertEqual(len(plan["movers"]), 2)
        self.assertEqual(plan["movers"][0]["anim"], dict(type="move", period=120, dx=0.0, dy=20.0))
        self.assertEqual(plan["movers"][1]["anim"], dict(type="spin", period=360, clockwise=True))
        for mv in plan["movers"]:
            g = plan["collision"]["groups"][mv["groups"][0]]
            self.assertGreater(g["dynamic"][1], 0)
            self.assertEqual(sum(g[n][1] for n in ("top", "bottom", "right", "left")), 0)
        plat = plan["collision"]["lines"][plan["collision"]["groups"][plan["movers"][0]["groups"][0]]["dynamic"][0]]
        self.assertEqual(plat["prop"], bake.P_DROP | bake.P_FLOOR_ONLY)
        self.assertEqual(len(plan["static"]), 1)
        self.check_layout(plan)

    def test_swing_and_pendulum(self):
        """A swing bakes as a looping animation about a pivot above it, with its rope; a pendulum needs the native
        module (static at rest without it); both round-trip through the binary layout and reject bad numbers."""
        shapes = [dict(kind="box", x=0, y=-10, w=100, h=20),
                  dict(kind="slab", solidity="platform", x=-30, y=40, w=30, h=4,
                       behaviour=dict(type="swing", angle=30, length=50, period=200)),
                  dict(kind="circle", x=30, y=38, w=20, h=20, behaviour=dict(type="pendulum", angle=-20))]
        plan, warn = bake.plan(doc(shapes=shapes))
        self.assertEqual(len(plan["movers"]), 1)
        mv = plan["movers"][0]
        self.assertEqual(mv["pivot"], [-30.0, 90.0])
        self.assertEqual(mv["anim"]["type"], "swing")
        self.assertEqual(mv["anim"]["period"], 200)
        self.assertAlmostEqual(mv["anim"]["angle"], math.radians(30))
        self.assertEqual(len(mv["meshes"]), 2)  # the rope, then the slab
        self.assertEqual(mv["meshes"][0]["texture"], bake.ROPE_TEXTURE)
        code = [w for w in warn if "needs stage code" in w]
        self.assertEqual(len(code), 1)
        self.assertIn("'pendulum'", code[0])
        plan_n, warn_n = bake.plan(doc(shapes=shapes), native=True)
        self.assertEqual([w for w in warn_n if "needs stage code" in w], [])
        self.assertEqual(plan_n["stats"]["native_behaviours"], 0)  # drawn live by the module, not from the table
        self.assertEqual(len(plan_n["static"]), 2)  # floor, pendulum at rest
        defaults, _ = bake.plan(doc(shapes=[dict(kind="box", x=0, y=0, w=10, h=10, behaviour="swing")]))
        self.assertEqual(defaults["movers"][0]["pivot"], [0.0, 40.0])
        self.assertEqual(defaults["movers"][0]["anim"]["period"], 180)
        self.assertAlmostEqual(defaults["movers"][0]["anim"]["angle"], math.radians(45))

        d = doc(shapes=shapes)
        back = stagedoc.unpack(stagedoc.pack(d))
        self.assertEqual(back["shapes"][1]["behaviour"], dict(type="swing", period=200, angle=30.0, length=50.0))
        self.assertEqual(back["shapes"][2]["behaviour"], dict(type="pendulum", angle=-20.0, length=0.0))
        for bad in (dict(type="swing", angle=200), dict(type="pendulum", length=301), dict(type="pendulum", angle="nan"),
                    dict(type="swing", length=-1)):
            with self.subTest(bad=bad), self.assertRaises((stagedoc.DocError, ValueError)):
                bake.plan(doc(shapes=[dict(kind="box", x=0, y=0, w=10, h=10, behaviour=bad)]))

    def test_code_behaviours_warn(self):
        plan, warn = bake.plan(load(os.path.join(REPO, "examples", "behaviours.json")))
        bad = [w for w in warn if "needs stage code" in w]
        self.assertEqual(len(bad), 3)
        self.assertEqual(len(plan["movers"]), 3)

    def test_line_budget(self):
        shapes = [dict(kind="circle", x=(i % 30) * 30, y=(i // 30) * 30, w=20, h=20) for i in range(100)]
        with self.assertRaises(stagedoc.DocError):
            bake.plan(doc(shapes=shapes))

    def test_no_fixed_limits(self):
        shapes = [dict(kind="box", x=i * 12, y=0, w=10, h=10) for i in range(200)]
        plan, _ = bake.plan(doc(shapes=shapes, items=[[i, 10] for i in range(20)]))
        self.assertEqual(plan["stats"]["shapes"], 200)
        self.assertEqual(len(plan["points"]["items"]), 20)


class Geometry(unittest.TestCase):
    def test_triangulate_concave(self):
        p = [(-10, 10), (0, 2), (10, 10), (10, -10), (-10, -10)]       # clockwise, notch in the top
        p = p if bake._signed_area(p) < 0 else p[::-1]
        tris = bake.triangulate(p)
        self.assertEqual(len(tris), len(p) - 2)
        self.assertAlmostEqual(sum(area([p[a], p[b], p[c]]) for a, b, c in tris), area(p))

    def test_outline_clockwise(self):
        for kind in ("box", "wedge", "circle", "slab"):
            s = stagedoc.normalize(doc(shapes=[dict(kind=kind, w=20, h=10, mirror=True)]))["shapes"][0]
            self.assertLess(bake._signed_area(bake.local_outline(s)), 0, kind)

    def test_polygon_points(self):
        pts = [[-30, 0], [30, 0], [30, 10], [0, 30], [-30, 10]]
        plan, _ = bake.plan(doc(shapes=[dict(kind="polygon", x=0, y=0, points=pts)]))
        self.assertEqual(len(plan["static"][0]["outline"]), 5)
        self.assertAlmostEqual(area(plan["static"][0]["outline"]), area(pts), places=0)

    def test_depth_order(self):
        plan, _ = bake.plan(doc(shapes=[dict(kind="box", solidity="deco", w=10, h=10), dict(kind="box", w=10, h=10)]))
        deco, solid = plan["static"]
        self.assertLess(deco["z"], -20)
        self.assertGreater(solid["z"], deco["z"])


class Format(unittest.TestCase):
    def test_binary_stagedoc_round_trip(self):
        d = load(os.path.join(REPO, "examples", "demo.json"))
        unpacked = stagedoc.unpack(stagedoc.pack(d))
        p1, _ = bake.plan(d)
        p2, _ = bake.plan(unpacked)
        self.assertEqual(p1["stats"], p2["stats"])
        self.assertEqual(len(p1["collision"]["lines"]), len(p2["collision"]["lines"]))

    def test_settings(self):
        plan, _ = bake.plan(doc(music="finaldestination", light="night", backgrounds=["space", "sunset"],
                                item_rates={"tomato": 0, "bob_omb": 12}, camera_distance=[150, 900]))
        self.assertEqual(plan["music"], 92)
        self.assertEqual(plan["light"], [100, 118, 190])
        self.assertEqual(plan["backgrounds"], ["space", "sunset"])
        self.assertEqual(plan["item_rates"], [[stagedoc.ITEMS.index("bob_omb"), 12], [stagedoc.ITEMS.index("tomato"), 0]])
        self.assertEqual(plan["camera_distance"], [150, 900])
        self.assertIsNone(bake.plan(doc())[0]["music"])

    def test_bad_input(self):
        for bad in (dict(host="pokemonstadium"), dict(backgrounds=["sky"] * 4), dict(item_rates={"nope": 1}),
                    dict(camera_distance=[900, 100])):
            with self.subTest(bad=bad), self.assertRaises(stagedoc.DocError):
                bake.plan(doc(**bad))

    def test_duplicate_polygon_vertices_deduplicated(self):
        pts = [[-30, 0], [30, 0], [30, 20], [30, 20], [-30, 20]]
        plan, _ = bake.plan(doc(shapes=[dict(kind="polygon", x=0, y=0, points=pts)]))
        # 4 unique edges + 1 dummy floor
        self.assertEqual(plan["stats"]["stage_lines"], 5)
        self.assertEqual(plan["stats"]["pool_lines"], bake.LIVE_POOL_LINES)

    def test_mover_period_clamped_to_at_least_two(self):
        plan, _ = bake.plan(doc(shapes=[
            dict(kind="box", x=0, y=-10, w=80, h=20),
            dict(kind="slab", solidity="platform", x=0, y=20, w=40, h=4, behaviour=dict(type="move", dx=10, period=1)),
        ]))
        self.assertEqual(plan["movers"][0]["anim"]["period"], 2)

    def test_compressed_iso_rejected(self):
        import tempfile
        import iso
        for magic in (b"CISO\x00\x00\x00\x00", b"RVZ\x01\x00\x00\x00\x00"):
            with tempfile.NamedTemporaryFile(delete=False) as tf:
                tf.write(magic)
                path = tf.name
            try:
                with self.assertRaises(iso.IsoError) as ctx:
                    iso.check_vanilla(path)
                self.assertIn("uncompressed .iso", str(ctx.exception))
            finally:
                os.remove(path)

    def test_resolve_melee_exe_os_agnostic(self):
        import tempfile
        import mu_export
        with tempfile.TemporaryDirectory() as d:
            linux_bin = os.path.join(d, "melee_source")
            with open(linux_bin, "wb") as f:
                f.write(b"")
            self.assertEqual(mu_export.resolve_melee_exe(d), os.path.abspath(linux_bin))
            self.assertEqual(mu_export.resolve_melee_exe(linux_bin), os.path.abspath(linux_bin))
        with tempfile.TemporaryDirectory() as d:
            win_bin = os.path.join(d, "melee_source.exe")
            with open(win_bin, "wb") as f:
                f.write(b"")
            self.assertEqual(mu_export.resolve_melee_exe(d), os.path.abspath(win_bin))

    def test_resolve_melee_exe_from_launcher(self):
        import tempfile
        import mu_export
        with tempfile.TemporaryDirectory() as d:
            game = os.path.join(d, "melee_source.exe" if os.name == "nt" else "melee_source")
            launcher = os.path.join(d, "MeleeUnlocked.exe" if os.name == "nt" else "MeleeUnlocked")
            for path in (game, launcher):
                with open(path, "wb") as f:
                    f.write(b"")
            self.assertEqual(mu_export.resolve_melee_exe(launcher), os.path.abspath(game))

    def test_launch_command_boots_into_match(self):
        import mu_export
        cmd, env = mu_export.launch_command("/mu/melee_source", "melee.iso", "out/files", "finaldestination",
                                            env={})
        self.assertEqual(cmd[:5], ["/mu/melee_source", "--iso", os.path.abspath("melee.iso"),
                                   "--mod-dir", os.path.abspath("out/files")])
        self.assertEqual(cmd[cmd.index("--match") + 1], "32:2:2")
        self.assertTrue(os.path.isfile(cmd[cmd.index("--script") + 1]))
        self.assertEqual(env, {"MELEE_TEST_GOTO_MAJOR": "120:2", "MELEE_TEST_CSS_CHAR": "2",
                               "MELEE_TEST_VS_STAGE": "32"})
        cmd, env = mu_export.launch_command("/mu/melee_source", "melee.iso", "out/files", boot=False,
                                            game_dll="/b/melee_game.so", env={})
        self.assertNotIn("--match", cmd)
        self.assertNotIn("--script", cmd)
        self.assertEqual(env, {"MELEE_GAME_DLL": os.path.abspath("/b/melee_game.so")})
        cmd, env = mu_export.launch_command("/mu/melee_source", "melee.iso", "out/files", game_dll="/b/g.so", env={})
        self.assertEqual(cmd[cmd.index("--script") + 1], mu_export.BOOT_EDITOR_SCRIPT)
        self.assertEqual(cmd[cmd.index("--match") + 1], "31:2:2")  # a stock match needs two entrants
        self.assertEqual(env, {"MELEE_GAME_DLL": os.path.abspath("/b/g.so")})  # the library boots by itself

    def test_boot_script_syntax(self):
        import re
        import mu_export
        tok = r"(A|B|X|Y|Z|L|R|START|DU|DD|DL|DR|p=[1-6]|[sc][xy]=-?\d+|[lr]=\d+)"
        for path, release in ((mu_export.BOOT_SCRIPT, "@release 30"), (mu_export.BOOT_EDITOR_SCRIPT, "@release 60")):
            with open(path) as f:
                lines = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
            for ln in lines:  # tokens are space-separated: Melee Unlocked does not parse '+'
                self.assertRegex(ln, rf"^(@(release|scene|loop) [\d:]+|@(match|matchrt)|\d+( {tok})*)$")
            self.assertIn(release, lines)
        with open(mu_export.BOOT_EDITOR_SCRIPT) as f:
            self.assertIn("L R DU", f.read())

    def test_mu_version(self):
        import tempfile
        import mu_export
        # The updater writes new releases over the old folder, so the folder name is not the version.
        with tempfile.TemporaryDirectory(suffix="MeleeUnlocked-1.0.51") as d:
            self.assertIsNone(mu_export.mu_version(d))
            with open(os.path.join(d, "melee_port.log"), "w") as f:
                f.write("Melee Unlocked 1.0.57, /x/melee_source\nmemory: ...\n")
            self.assertEqual(mu_export.mu_version(d), "1.0.57")
            with open(os.path.join(d, "README.txt"), "w") as f:
                f.write("Melee Unlocked 1.0.58 for Linux\n\nMelee Unlocked runs ...\n")
            exe = os.path.join(d, "melee_source")
            with open(exe, "wb") as f:
                f.write(b"")
            self.assertEqual(mu_export.mu_version(exe), "1.0.58")
        self.assertEqual(mu_export.mu_notes(None), [])
        self.assertEqual(len(mu_export.mu_notes("1.0.57")), 1)
        self.assertEqual(len(mu_export.mu_notes("1.0.62")), 1)
        major, minor, patch = mu_export.version_tuple(mu_export.TESTED_MU_VERSION)
        self.assertEqual(len(mu_export.mu_notes(mu_export.TESTED_MU_VERSION)), 1)
        self.assertIn("newer than", mu_export.mu_notes(f"{major}.{minor}.{patch + 1}")[0])


if __name__ == "__main__":
    unittest.main()
