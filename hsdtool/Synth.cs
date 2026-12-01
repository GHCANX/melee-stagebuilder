// Test support for the baker without game data. `synth-base` writes a stand-in host .dat with the shape the
// baker relies on (map_head with Battlefield's 7 map groups, a light on group 6, general points, coll_data,
// grGroundParam with one music row). It is not a playable stage and holds nothing from the game. `verify` reloads
// a baked file and checks it against its plan: collision arrays, mover joints and links, animation loops,
// points, music.
using System.Text.Json;
using HSDRaw;
using HSDRaw.Common;
using HSDRaw.Common.Animation;
using HSDRaw.Melee.Gr;

static class Synth
{
    public static void Base(string outPath)
    {
        var file = new HSDRawFile();
        var groups = new List<SBM_Map_GOBJ>();
        for (int g = 0; g < 7; g++)
        {
            var root = Kit.MakeJOBJ(0, 0, 0);
            var mg = new SBM_Map_GOBJ { RootNode = root };
            var anims = new HSDNullPointerArrayAccessor<HSD_AnimJoint>();
            anims.Add(Kit.EmptyAnimTree(root));
            mg.JointAnimations = anims;
            if (g == 6)
            {
                var lights = new HSDNullPointerArrayAccessor<HSD_Light>();
                lights.Add(new HSD_Light { LightObject = new HSD_LOBJ { LightColor = System.Drawing.Color.FromArgb(255, 200, 200, 200) } });
                mg.Lights = lights;
            }
            groups.Add(mg);
        }
        var pointsRoot = Kit.MakeJOBJ(0, 0, 0);
        var pts = new List<SBM_GeneralPointInfo>();
        HSD_JOBJ? prev = null;
        foreach (var t in new[] { PointType.Player1Spawn, PointType.Player2Spawn, PointType.ItemSpawn1, PointType.ItemSpawn2,
                                  PointType.ItemSpawn3, PointType.TopLeftBlastZone, PointType.BottomRightBlastZone })
        {
            var j = Kit.MakeJOBJ(99, 99, 0);
            if (prev == null) pointsRoot.Child = j; else prev.Next = j;
            prev = j;
            pts.Add(new SBM_GeneralPointInfo { JOBJIndex = (short)pointsRoot.TreeList.IndexOf(j), Type = t });
        }
        var gpi = new SBM_GeneralPoints { JOBJReference = pointsRoot, Points = pts.ToArray() };
        gpi._s.SetInt32(0x08, pts.Count);
        var mh = new SBM_Map_Head();
        mh.GeneralPoints = new HSDArrayAccessor<SBM_GeneralPoints> { Array = new[] { gpi } };
        mh.ModelGroups = new HSDArrayAccessor<SBM_Map_GOBJ> { Array = groups.ToArray() };
        file.Roots.Add(new HSDRootNode { Name = "map_head", Data = mh });
        file.Roots.Add(new HSDRootNode { Name = "coll_data", Data = new SBM_Coll_Data() });
        var gp = new SBM_GroundParam();
        gp.BGMData = new[] { new SBM_GroundBGM { GrKind = 1, MainMusic = 1, AltMusic = 1 } };
        file.Roots.Add(new HSDRootNode { Name = "grGroundParam", Data = gp });
        file.Save(outPath);
        Console.WriteLine($"synthetic host written: {outPath}");
    }

    public static int Verify(string datPath, string planPath)
    {
        using var json = JsonDocument.Parse(File.ReadAllText(planPath));
        var plan = json.RootElement;
        var f = new HSDRawFile(datPath);
        var errors = new List<string>();
        void Check(bool ok, string what) { if (!ok) errors.Add(what); }

        var cd = f["coll_data"].Data as SBM_Coll_Data;
        var c = plan.GetProperty("collision");
        Check(cd != null, "coll_data present");
        if (cd != null)
        {
            int nv = c.GetProperty("vertices").GetArrayLength();
            Check(cd.Vertices.Length >= nv && cd.Vertices.Length <= nv + 3, "vertex count");
            // HSDRaw reads the line array back padded to 32 bytes (one extra zero line for an odd count); the game only
            // reads lines through the section and group ranges.
            int nl = c.GetProperty("lines").GetArrayLength();
            Check(cd.Links.Length == nl || (cd.Links.Length == nl + 1 && nl % 2 == 1), "line count");
            Check(cd.LineGroups.Length == c.GetProperty("groups").GetArrayLength(), "group count");
            int k = 0;
            foreach (var l in c.GetProperty("lines").EnumerateArray())
            {
                var cl = cd.Links[k++];
                Check(cl.VertexIndex1 == l.GetProperty("v1").GetInt32() && cl.VertexIndex2 == l.GetProperty("v2").GetInt32(), $"line {k - 1} vertices");
                Check((int)cl.CollisionFlag == l.GetProperty("phys").GetInt32(), $"line {k - 1} type");
                Check((int)cl.Flag == l.GetProperty("prop").GetInt32(), $"line {k - 1} property");
                Check(cl.NextLine == l.GetProperty("next").GetInt32() && cl.PreviousLine == l.GetProperty("prev").GetInt32(), $"line {k - 1} links");
            }
            var dyn = c.GetProperty("sections").GetProperty("dynamic");
            Check(cd.DynamicLinksOffset == dyn[0].GetInt32() && cd.DynamicLinksCount == dyn[1].GetInt32(), "dynamic section");
        }

        var mh = (SBM_Map_Head)f["map_head"].Data;
        var mgs = mh.ModelGroups.Array;
        int movers = plan.GetProperty("movers").GetArrayLength();
        var mg6 = mgs[6];
        var links = mg6.CollisionLinks?.Array ?? Array.Empty<SBM_Map_GOBJ_CollisionLink>();
        int expectLinks = plan.GetProperty("movers").EnumerateArray().Sum(m => m.GetProperty("groups").GetArrayLength());
        Check(links.Length == expectLinks && mg6.CollisionLinkCount == expectLinks, $"mover links {links.Length} (want {expectLinks})");
        var tl = mg6.RootNode.TreeList;
        foreach (var l in links) Check(l.JOBJIndex < tl.Count && (l.JOBJIndex % 2) == 0, $"link joint {l.JOBJIndex}");
        Check(mg6.Lights != null && mg6.Lights.Array.Length == 1, "group 6 keeps its lights");
        var loops = mg6._s.GetReference<HSDAccessor>(0x28);
        Check((movers > 0) == (loops != null && loops._s.GetByte(0) == 1), "anim_loops");
        if (movers > 0)
        {
            var aj = mg6.JointAnimations.Array[0];
            Check(aj.Child?.AOBJ != null && aj.Child.AOBJ.EndFrame > 0, "first mover animation");
        }

        var gps = mh.GeneralPoints.Array[0];
        var jl = gps.JOBJReference.TreeList;
        Check(gps._s.GetInt32(0x08) == gps.Points.Length, "point count field");
        var sp = plan.GetProperty("points").GetProperty("spawns");
        for (int i = 0; i < 4; i++)
        {
            var p = gps.Points.FirstOrDefault(q => q.Type == PointType.Player1Spawn + i);
            Check(p != null && Math.Abs(jl[p.JOBJIndex].TX - sp[i][0].GetSingle()) < 1e-3, $"spawn {i + 1}");
        }
        int items = plan.GetProperty("points").GetProperty("items").GetArrayLength();
        Check(gps.Points.Count(q => q.Type >= PointType.ItemSpawn1 && q.Type <= PointType.ItemSpawn20) == Math.Min(items, 20), "item spawn points");

        if (plan.GetProperty("music").ValueKind == JsonValueKind.Number && f["grGroundParam"]?.Data is SBM_GroundParam gp)
            Check(gp.BGMData.All(r => r.MainMusic == plan.GetProperty("music").GetInt32()), "music");

        foreach (var e in errors) Console.WriteLine("FAIL: " + e);
        Console.WriteLine(errors.Count == 0 ? $"verify OK: {datPath}" : $"verify: {errors.Count} problem(s)");
        return errors.Count == 0 ? 0 : 1;
    }
}
