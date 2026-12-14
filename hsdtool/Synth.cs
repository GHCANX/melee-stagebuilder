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
    // rich: closer to a retail file for the base stage join test (mexstages/stagebuilder_fork/sb_base_merge.c in the
    // Melee Unlocked fork): meshes and material animations on every group, respawn and camera points, an extra point
    // type, item spawns, points joints nested one level down.
    public static void Base(string outPath, string host = "battlefield", bool rich = false)
    {
        var roles = Bake.RolesOf(host);
        int groupCount = roles.Groups;
        int moverGroup = roles.Movers;
        var file = new HSDRawFile();
        var groups = new List<SBM_Map_GOBJ>();
        for (int g = 0; g < groupCount; g++)
        {
            var root = Kit.MakeJOBJ(0, 0, 0);
            var mg = new SBM_Map_GOBJ { RootNode = root };
            var anims = new HSDNullPointerArrayAccessor<HSD_AnimJoint>();
            anims.Add(Kit.EmptyAnimTree(root));
            mg.JointAnimations = anims;
            if (rich)
            {
                var tris = new List<HSDRaw.GX.GX_Vertex>();
                Kit.AddQuad(tris, (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 1));
                var gen = new HSDRaw.Tools.POBJ_Generator();
                var mesh = Kit.MakeMeshJOBJ(gen, tris, Kit.MakeGradientTexture(8, 8, 1, 2, 3, 4, 5, 6), 1f, 1f);
                mesh.Next = Kit.MakeJOBJ(5, 5, 0);
                root.Child = mesh;
                gen.SaveChanges();
                var mats = new HSDNullPointerArrayAccessor<HSD_MatAnimJoint>();
                mats.Add(new HSD_MatAnimJoint { Child = new HSD_MatAnimJoint() });
                mg.MaterialAnimations = mats;
                anims.Array = new[] { Kit.EmptyAnimTree(root) };
                // a collision link, as retail groups with moving parts have (a backdrop host's join drops it)
                mg.CollisionLinks = new HSDArrayAccessor<SBM_Map_GOBJ_CollisionLink>
                    { Array = new[] { new SBM_Map_GOBJ_CollisionLink { CollisionIndex = 0, JOBJIndex = 1 },
                                     new SBM_Map_GOBJ_CollisionLink { CollisionIndex = 0, JOBJIndex = 2 } } };
                mg.CollisionLinkCount = 2;
            }
            if (g == moverGroup)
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
        var types = rich
            ? new[] { PointType.Player1Spawn, PointType.Player2Spawn, PointType.Player3Spawn, PointType.Player4Spawn,
                      PointType.Player1Respawn, PointType.Player2Respawn, PointType.ItemSpawn1, PointType.ItemSpawn2,
                      PointType.DeltaAngleCamera, PointType.TopLeftBoundary, PointType.BottomRightBoundary,
                      PointType.TopLeftBlastZone, PointType.BottomRightBlastZone }
            : new[] { PointType.Player1Spawn, PointType.Player2Spawn, PointType.ItemSpawn1, PointType.ItemSpawn2,
                      PointType.ItemSpawn3, PointType.TopLeftBlastZone, PointType.BottomRightBlastZone };
        var holder = pointsRoot;
        if (rich)
        {
            holder = Kit.MakeJOBJ(0, 0, 0);
            pointsRoot.Child = holder;
        }
        foreach (var t in types)
        {
            var j = Kit.MakeJOBJ(99, 99, 7);
            if (prev == null) holder.Child = j; else prev.Next = j;
            prev = j;
            pts.Add(new SBM_GeneralPointInfo { JOBJIndex = (short)pointsRoot.TreeList.IndexOf(j), Type = t });
        }
        var gpi = new SBM_GeneralPoints { JOBJReference = pointsRoot, Points = pts.ToArray() };
        gpi._s.SetInt32(0x08, pts.Count);
        var mh = new SBM_Map_Head();
        mh.GeneralPoints = new HSDArrayAccessor<SBM_GeneralPoints> { Array = new[] { gpi } };
        mh.ModelGroups = new HSDArrayAccessor<SBM_Map_GOBJ> { Array = groups.ToArray() };
        if (rich) Bake.FlagLighting(groups.ToArray()); // as retail files are: a backdrop host keeps these meshes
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

        if (f["map_head"]?.Data is SBM_Map_Head lmh)
            Check(Bake.FlagLighting(lmh.ModelGroups.Array) == 0, "every lit joint has JOBJ_LIGHTING");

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
        bool hasAnimMover = plan.GetProperty("movers").EnumerateArray().Any(m => m.GetProperty("anim").GetProperty("type").GetString() != "static");
        int moverIdx = Bake.RolesOf(plan.GetProperty("host").GetString()!).Movers;
        var mg6 = mgs[moverIdx];
        var links = mg6.CollisionLinks?.Array ?? Array.Empty<SBM_Map_GOBJ_CollisionLink>();
        int moverLinks = plan.GetProperty("movers").EnumerateArray().Sum(m => m.GetProperty("groups").GetArrayLength());
        var pool = plan.GetProperty("live_pool");
        var poolGroups = pool.GetProperty("groups").EnumerateArray().Select(g => g.GetInt32()).ToArray();
        int boxSlots = pool.GetProperty("box_slots").GetInt32(), triSlots = pool.GetProperty("tri_slots").GetInt32();
        var outlineGroups = pool.GetProperty("outline_groups").EnumerateArray().Select(g => g.GetInt32()).ToArray();
        int expectLinks = moverLinks + poolGroups.Length + outlineGroups.Length;
        // HSDRaw sizes the array from the gap to the next struct, so it can read back longer: trust the count
        Check(mg6.CollisionLinkCount == expectLinks && links.Length >= expectLinks,
              $"mover links {mg6.CollisionLinkCount}/{links.Length} (want {expectLinks})");
        var tl = mg6.RootNode.TreeList;
        for (int k = 0; k < moverLinks && k < links.Length; k++)
            Check(links[k].JOBJIndex < tl.Count && (links[k].JOBJIndex % 2) == 0, $"link joint {links[k].JOBJIndex}");
        // live pool: [box slots][tri slots][cursor][palette][outlines][info]; info's translation names the slot counts
        var infoJ = tl[tl.Count - 1];
        Check((int)infoJ.TX == boxSlots && (int)infoJ.TY == triSlots && (int)infoJ.TZ == 4 &&
              (poolGroups.Length == 0 || (int)infoJ.SX == poolGroups[0]) && (int)infoJ.SY == outlineGroups.Length,
              "live pool info joint");
        int palDobjs = 0;
        for (var d = tl[tl.Count - 3].Dobj; d != null; d = d.Next) palDobjs++;
        Check(palDobjs == 16, "live pool texture palette");
        Check(tl[tl.Count - 2].Dobj == null && (tl[tl.Count - 2].Flags & JOBJ_FLAG.HIDDEN) == 0, "live pool outlines joint");
        for (int o = 0; o < outlineGroups.Length; o++)
        {
            int li = moverLinks + poolGroups.Length + o;
            if (li >= links.Length) break;
            Check(links[li].CollisionIndex == outlineGroups[o] && links[li].JOBJIndex == tl.Count - 2, $"live pool outline link {o}");
        }
        int poolBase = tl.Count - 4 - triSlots - boxSlots;
        for (int s2 = 0; s2 < poolGroups.Length && moverLinks + s2 < links.Length; s2++)
        {
            var l = links[moverLinks + s2];
            Check(l.CollisionIndex == poolGroups[s2] && l.JOBJIndex == poolBase + s2, $"live pool link {s2}");
        }
        Check(mg6.Lights != null && mg6.Lights.Array.Length == 1, "group 6 keeps its lights");
        var loops = mg6._s.GetReference<HSDAccessor>(0x28);
        Check(hasAnimMover == (loops != null && loops._s.GetByte(0) == 1), "anim_loops");
        if (hasAnimMover)
        {
            var aj = mg6.JointAnimations.Array[0];
            bool anyAobj = false;
            for (var cur = aj.Child; cur != null; cur = cur.Next)
                if (cur.AOBJ != null && cur.AOBJ.EndFrame > 0) anyAobj = true;
            Check(anyAobj, "animated mover has AOBJ");
        }

        var marker = f["sb_stage_" + plan.GetProperty("host").GetString()]?.Data;
        Check(marker != null && marker._s.GetData().Length >= 8 && marker._s.GetData()[0] == (byte)'S' &&
              marker._s.GetData()[3] == (byte)'T', "sb_stage_<host> marker root");

        if (plan.TryGetProperty("native", out var nat) && nat.ValueKind == JsonValueKind.Object)
        {
            var sb = f["sb_behaviours"]?.Data;
            Check(sb != null, "sb_behaviours root present");
            if (sb != null)
            {
                var raw = sb._s.GetData();
                Check(raw.Length >= 36 && raw[0] == 'S' && raw[1] == 'B' && raw[2] == 'B' && raw[3] == '2', "SBB2 magic");
                int ver = (raw[4] << 8) | raw[5];
                int nbh = (raw[6] << 8) | raw[7];
                int nob = (raw[8] << 8) | raw[9];
                Check(ver == 2, $"SBB2 version {ver}");
                Check(nbh == nat.GetProperty("behaviours").GetArrayLength(), $"SBB2 behav count {nbh}");
                Check(nob == nat.GetProperty("objects").GetArrayLength(), $"SBB2 object count {nob}");
            }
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

        if (f["grGroundParam"]?.Data is SBM_GroundParam gp)
        {
            if (plan.GetProperty("music").ValueKind == JsonValueKind.Number)
                Check(gp.BGMData.All(r => r.MainMusic == plan.GetProperty("music").GetInt32()), "music");
            foreach (var kv in plan.GetProperty("item_rates").EnumerateArray())
            {
                int idx = kv[0].GetInt32();
                short want = (short)kv[1].GetInt32();
                if (idx >= 0 && idx < Bake.ItemSpawnProperties.Length)
                {
                    var prop = typeof(SBM_GroundParam).GetProperty(Bake.ItemSpawnProperties[idx]);
                    Check(prop != null && (short)prop.GetValue(gp)! == want, $"item_rate[{idx}]");
                }
            }
            if (plan.GetProperty("camera_distance").ValueKind == JsonValueKind.Array)
            {
                var camDist = plan.GetProperty("camera_distance");
                Check(gp.CameraDistanceMin == camDist[0].GetInt32() && gp.CameraDistanceMax == camDist[1].GetInt32(), "camera_distance");
            }
        }

        foreach (var e in errors) Console.WriteLine("FAIL: " + e);
        Console.WriteLine(errors.Count == 0 ? $"verify OK: {datPath}" : $"verify: {errors.Count} problem(s)");
        return errors.Count == 0 ? 0 : 1;
    }

    public static int DumpSbb2(string datPath, string outBin)
    {
        var f = new HSDRawFile(datPath);
        var sb = f["sb_behaviours"]?.Data;
        if (sb == null) { Console.WriteLine("no sb_behaviours root"); return 1; }
        File.WriteAllBytes(outBin, sb._s.GetData());
        return 0;
    }
}
