// Bakes a Stage Builder plan (stagebuilder/bake.py, "mu-stage-plan/1") into a host stage's .dat as plain data:
// no code, no runtime layout. Melee Unlocked's Source Port runs the retail stage code from C source and never
// runs PowerPC from a disc, so the stage has to be something the host's own code already drives.
//
// Host Battlefield (GrNBa.dat; decomp gr/grbattle.c), map gobj roles:
//   0        the static layout: one joint with every static shape's DObj, then one joint per prop. Its code only
//            starts animation set 0 (an empty tree here); collision lines that never move need no joint.
//   6        the moving shapes. Its code binds its collision links at creation (Ground_InitMapCollAndAnim) and
//            re-syncs them every frame (Ground_UpdateMapColl), so a looping joint animation moves both the mesh
//            and the collision. Each mover is a joint pair: parent T = pivot (animated: translation for move,
//            rotation z for spin), child T = -pivot holding the mesh (world-space vertices) and the collision
//            link. At frame 0 the pair is the identity, so the lines start exactly where the file has them
//            (no first-frame sweep that could carry a fighter off its spawn). Lights and fog stay vanilla.
//   1, 2, 4  backgrounds (the host's code cycles them); 5 the single-player background; 3 (the transition
//            effect, whose animation the code tests) stays vanilla.
// coll_data, the general points (spawns, respawns, item spawns, camera and blast zone) and grGroundParam (music,
// item rates, camera distance) are rewritten from the plan.
using System.Text.Json;
using HSDRaw;
using HSDRaw.Common;
using HSDRaw.Common.Animation;
using HSDRaw.GX;
using HSDRaw.Melee.Gr;
using HSDRaw.Tools;

static class Bake
{
    sealed record HostRoles(int Static, int Movers, int[] Backgrounds, int SinglePlayerBg, int Groups);
    static readonly Dictionary<string, HostRoles> Hosts = new()
    {
        ["battlefield"] = new(0, 6, new[] { 1, 2, 4 }, 5, 7),
    };

    public static void Run(string baseDat, string planPath, string outPath)
    {
        using var json = JsonDocument.Parse(File.ReadAllText(planPath));
        var plan = json.RootElement;
        if (plan.GetProperty("format").GetString() != "mu-stage-plan/1") throw new Exception("not a mu-stage-plan/1 file");
        string host = plan.GetProperty("host").GetString()!;
        var roles = Hosts[host];
        Console.WriteLine($"Baking \"{plan.GetProperty("name").GetString()}\" into {Path.GetFileName(baseDat)} ({host})...");

        var file = new HSDRawFile(baseDat);
        var mh = file["map_head"]?.Data as SBM_Map_Head ?? throw new Exception("no map_head: not a stage file");
        var mgs = mh.ModelGroups.Array;
        if (mgs.Length < roles.Groups) throw new Exception($"{mgs.Length} map groups; the {host} host has {roles.Groups}");

        var gen = new POBJ_Generator { UseTriangleStrips = true, Tolerance = 0.0005f, CullMode = GenCullMode.Front };
        var bank = Textures.Bank();

        Kit.ReplaceModel(mgs[roles.Static], StaticGroup(gen, bank, plan));
        var movers = MoverGroup(gen, bank, plan, out int moverCount);
        Kit.ReplaceModel(mgs[roles.Movers], movers);
        SetAnimLoops(mgs[roles.Movers], moverCount > 0);

        var bgs = plan.GetProperty("backgrounds").EnumerateArray().Select(e => e.GetString()!).ToArray();
        for (int i = 0; i < roles.Backgrounds.Length; i++) SetBackground(gen, mgs[roles.Backgrounds[i]], bgs[i % bgs.Length]);
        SetBackground(gen, mgs[roles.SinglePlayerBg], bgs[0]);
        mh.ModelGroups.Array = mgs;

        file["coll_data"].Data = Collision(plan.GetProperty("collision"));
        Points(mh, plan.GetProperty("points"));
        Tint(mh, mgs, plan.GetProperty("light"));
        if (file["grGroundParam"]?.Data is SBM_GroundParam gp) GroundParam(gp, plan);
        else Console.WriteLine("warning: no grGroundParam; music, item rates and camera distance left as they are");

        gen.SaveChanges();
        file.Save(outPath);
        Kit.SortRelocTable(outPath);
        var st = plan.GetProperty("stats");
        Console.WriteLine($"Saved {outPath}: {new FileInfo(outPath).Length:N0} bytes, {st.GetProperty("lines").GetInt32()} collision lines, " +
                          $"{moverCount} moving shapes");
    }

    // ── Geometry ──

    static (float x, float y)[] Pts(JsonElement arr) =>
        arr.EnumerateArray().Select(p => (p[0].GetSingle(), p[1].GetSingle())).ToArray();

    // A prism from a clockwise outline and its cap triangulation (clockwise index triples), centred on z, depth deep.
    // Same face conventions as Parts.PPrism (CULLFRONT): caps planar-mapped, sides mapped along the edge.
    static List<GX_Vertex> Prism((float x, float y)[] p, int[][] tris, float z, float depth, float tile)
    {
        var t = new List<GX_Vertex>();
        float z1 = z + depth / 2, z0 = z - depth / 2;
        GX_Vertex Cap(float x, float y, float zz, float nz) => Kit.MakeV(x, y, zz, 0, 0, nz, x / tile, -y / tile);
        foreach (var tr in tris)
        {
            var a = p[tr[0]]; var b = p[tr[1]]; var c = p[tr[2]];
            t.Add(Cap(a.x, a.y, z1, 1)); t.Add(Cap(b.x, b.y, z1, 1)); t.Add(Cap(c.x, c.y, z1, 1));
            t.Add(Cap(a.x, a.y, z0, -1)); t.Add(Cap(c.x, c.y, z0, -1)); t.Add(Cap(b.x, b.y, z0, -1));
        }
        int n = p.Length;
        for (int i = 0; i < n; i++)
        {
            var a = p[i]; var c = p[(i + 1) % n];
            float dx = c.x - a.x, dy = c.y - a.y, len = MathF.Sqrt(dx * dx + dy * dy);
            if (len < 1e-4f) continue;
            float nx = dy / len, ny = -dx / len, ua = (a.x * dx + a.y * dy) / len / tile, uc = ua + len / tile;
            GX_Vertex S(float x, float y, float zz, float u) => Kit.MakeV(x, y, zz, nx, ny, 0, u, zz / tile);
            var v0 = S(a.x, a.y, z1, ua); var v1 = S(c.x, c.y, z1, uc); var v2 = S(c.x, c.y, z0, uc); var v3 = S(a.x, a.y, z0, ua);
            t.Add(v0); t.Add(v2); t.Add(v1);
            t.Add(v0); t.Add(v3); t.Add(v2);
        }
        return t;
    }

    static HSD_DOBJ MeshDobj(POBJ_Generator gen, HSD_TOBJ[] bank, JsonElement m)
    {
        var outline = Pts(m.GetProperty("outline"));
        var tris = m.GetProperty("tris").EnumerateArray().Select(t => t.EnumerateArray().Select(i => i.GetInt32()).ToArray()).ToArray();
        float uv = m.GetProperty("uv").GetSingle();
        var tex = m.GetProperty("texture").GetInt32();
        var tint = m.GetProperty("tint").EnumerateArray().Select(c => c.GetInt32()).ToArray();
        var mobj = Parts.Mobj(bank[Math.Clamp(tex, 0, bank.Length - 1)]);
        mobj.Material.DiffuseColor = System.Drawing.Color.FromArgb(255, tint[0], tint[1], tint[2]);
        mobj.Material.AmbientColor = System.Drawing.Color.FromArgb(255, tint[0] * 3 / 4, tint[1] * 3 / 4, tint[2] * 3 / 4);
        var pobj = Parts.Mesh(gen, Prism(outline, tris, m.GetProperty("z").GetSingle(), m.GetProperty("depth").GetSingle(), uv));
        return new HSD_DOBJ { Mobj = mobj, Pobj = pobj };
    }

    static HSD_JOBJ Joint(float x, float y, float z = 0f)
    {
        var j = Kit.MakeJOBJ(x, y, z);
        j.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA;
        return j;
    }

    static void Chain(HSD_JOBJ parent, IEnumerable<HSD_JOBJ> kids)
    {
        HSD_JOBJ? prev = null;
        foreach (var k in kids)
        {
            if (prev == null) parent.Child = k; else prev.Next = k;
            prev = k;
        }
    }

    static void ChainDobjs(HSD_JOBJ j, IEnumerable<HSD_DOBJ> dobjs)
    {
        HSD_DOBJ? prev = null;
        foreach (var d in dobjs)
        {
            if (prev == null) j.Dobj = d; else prev.Next = d;
            prev = d;
        }
    }

    static SBM_Map_GOBJ Group(HSD_JOBJ root, HSD_AnimJoint anim, IEnumerable<(int coll, int joint)> links)
    {
        var g = new SBM_Map_GOBJ { RootNode = root };
        var anims = new HSDNullPointerArrayAccessor<HSD_AnimJoint>();
        anims.Add(anim);
        g.JointAnimations = anims;
        var l = links.ToArray();
        if (l.Length > 0)
        {
            var cl = new HSDArrayAccessor<SBM_Map_GOBJ_CollisionLink>();
            cl.Array = l.Select(x => new SBM_Map_GOBJ_CollisionLink
            { CollisionIndex = (short)x.coll, UnknownIndex = -1, JOBJIndex = (short)x.joint }).ToArray();
            g.CollisionLinks = cl;
            g.CollisionLinkCount = l.Length;
        }
        return g;
    }

    static SBM_Map_GOBJ StaticGroup(POBJ_Generator gen, HSD_TOBJ[] bank, JsonElement plan)
    {
        var root = Joint(0, 0);
        var kids = new List<HSD_JOBJ>();
        var layout = Joint(0, 0);
        var meshes = plan.GetProperty("static").EnumerateArray().ToList();
        if (meshes.Count > 0) ChainDobjs(layout, meshes.Select(m => MeshDobj(gen, bank, m)));
        else layout.Flags |= JOBJ_FLAG.HIDDEN;
        kids.Add(layout);
        foreach (var p in plan.GetProperty("props").EnumerateArray()) kids.Add(Prop(gen, bank, p));
        Chain(root, kids);
        return Group(root, Kit.EmptyAnimTree(root), Array.Empty<(int, int)>());
    }

    static HSD_JOBJ Prop(POBJ_Generator gen, HSD_TOBJ[] bank, JsonElement p)
    {
        var kind = Parts.PropKinds[p.GetProperty("kind").GetInt32()];
        float sc = p.GetProperty("scale").GetSingle(), dz = p.GetProperty("depth").GetSingle();
        var j = Joint(p.GetProperty("x").GetSingle(), p.GetProperty("y").GetSingle(), p.GetProperty("z").GetSingle());
        j.RZ = p.GetProperty("rot").GetSingle() * MathF.PI / 180f;
        j.SX = sc; j.SY = sc; j.SZ = sc * dz;
        ChainDobjs(j, kind.Parts.Select(pp =>
        {
            var m = Parts.Mobj(bank[pp.Tex]);
            m.Material.DiffuseColor = System.Drawing.Color.FromArgb(255, pp.R, pp.G, pp.B);
            m.Material.AmbientColor = System.Drawing.Color.FromArgb(255, pp.R * 3 / 4, pp.G * 3 / 4, pp.B * 3 / 4);
            if (pp.Unlit) m.RenderFlags = RENDER_MODE.CONSTANT | RENDER_MODE.TEX0;
            return new HSD_DOBJ { Mobj = m, Pobj = Parts.Mesh(gen, pp.Mesh()) };
        }));
        return j;
    }

    // Movers: root -> (parent_i -> child_i)*. DFS joint index of child i = 2 + 2i (root 0, parent_i 1 + 2i).
    static SBM_Map_GOBJ MoverGroup(POBJ_Generator gen, HSD_TOBJ[] bank, JsonElement plan, out int count)
    {
        var root = Joint(0, 0);
        var rootAnim = new HSD_AnimJoint();
        var parents = new List<HSD_JOBJ>();
        var parentAnims = new List<HSD_AnimJoint>();
        var links = new List<(int, int)>();
        int i = 0;
        foreach (var mv in plan.GetProperty("movers").EnumerateArray())
        {
            var pv = mv.GetProperty("pivot");
            float px = pv[0].GetSingle(), py = pv[1].GetSingle();
            var parent = Joint(px, py);
            var child = Joint(-px, -py);
            ChainDobjs(child, mv.GetProperty("meshes").EnumerateArray().Select(m => MeshDobj(gen, bank, m)));
            parent.Child = child;
            parents.Add(parent);
            parentAnims.Add(new HSD_AnimJoint { AOBJ = MoverAnim(mv.GetProperty("anim"), px, py), Child = new HSD_AnimJoint() });
            foreach (var g in mv.GetProperty("groups").EnumerateArray()) links.Add((g.GetInt32(), 2 + 2 * i));
            i++;
        }
        count = i;
        if (count == 0)
        {
            var empty = Joint(0, 0);
            empty.Flags |= JOBJ_FLAG.HIDDEN;
            parents.Add(empty);
            parentAnims.Add(new HSD_AnimJoint());
        }
        Chain(root, parents);
        for (int k = 0; k < parentAnims.Count - 1; k++) parentAnims[k].Next = parentAnims[k + 1];
        rootAnim.Child = parentAnims[0];
        var group = Group(root, rootAnim, links);
        if (root.TreeList.Count != 1 + (count == 0 ? 1 : 2 * count)) throw new Exception("mover joint layout");
        return group;
    }

    // move: translation pivot -> pivot + (dx, dy) -> pivot over the period, eased (spline keys with flat tangents);
    // spin: rotation z 0 -> +-2 pi, linear. Both loop (the map gobj's anim_loops, SetAnimLoops).
    static HSD_AOBJ MoverAnim(JsonElement a, float px, float py)
    {
        float period = a.GetProperty("period").GetSingle();
        var aobj = new HSD_AOBJ { EndFrame = period, Flags = AOBJ_Flags.ANIM_LOOP };
        List<FOBJKey> Ease(float v0, float v1) => new()
        {
            new FOBJKey { Frame = 0, Value = v0, Tan = 0, InterpolationType = GXInterpolationType.HSD_A_OP_SPL },
            new FOBJKey { Frame = period / 2, Value = v1, Tan = 0, InterpolationType = GXInterpolationType.HSD_A_OP_SPL },
            new FOBJKey { Frame = period, Value = v0, Tan = 0, InterpolationType = GXInterpolationType.HSD_A_OP_SPL },
        };
        if (a.GetProperty("type").GetString() == "move")
        {
            aobj.AddTrack((byte)JointTrackType.HSD_A_J_TRAX, Ease(px, px + a.GetProperty("dx").GetSingle()));
            aobj.AddTrack((byte)JointTrackType.HSD_A_J_TRAY, Ease(py, py + a.GetProperty("dy").GetSingle()));
        }
        else
        {
            float turn = (a.GetProperty("clockwise").GetBoolean() ? -2f : 2f) * MathF.PI;
            aobj.AddTrack((byte)JointTrackType.HSD_A_J_ROTZ, new List<FOBJKey>
            {
                new FOBJKey { Frame = 0, Value = 0, InterpolationType = GXInterpolationType.HSD_A_OP_LIN },
                new FOBJKey { Frame = period, Value = turn, InterpolationType = GXInterpolationType.HSD_A_OP_LIN },
            });
        }
        return aobj;
    }

    // UnkStageDat_x8_t +0x28 anim_loops (decomp gr/types.h): per animation set, nonzero = loop (grAnime_801C8138
    // sets the loop flag on every AObj). HSDRaw does not name the field.
    static void SetAnimLoops(SBM_Map_GOBJ g, bool loop)
    {
        if (g._s.Length < 0x34) g._s.Resize(0x34);
        if (loop) g._s.SetReferenceStruct(0x28, new HSDStruct(new byte[] { 1, 0, 0, 0 }));
        else g._s.SetReference(0x28, null);
    }

    // ── Backgrounds ──

    static void SetBackground(POBJ_Generator gen, SBM_Map_GOBJ g, string name)
    {
        if (name == "host") return;
        HSD_TOBJ tex; float tu = 1f, tv = 1f;
        switch (name)
        {
            case "space": tex = Textures.Stars(); tu = 24f; tv = 14f; break;
            case "sunset": tex = Kit.MakeGradientTexture(32, 128, 70, 40, 100, 250, 150, 70); break;
            case "night": tex = Kit.MakeGradientTexture(32, 128, 8, 12, 36, 40, 52, 105); break;
            default: tex = Kit.MakeGradientTexture(32, 128, 70, 130, 230, 200, 225, 250); break;
        }
        const float X0 = -3000f, X1 = 3000f, Y0 = -1400f, Y1 = 1800f, Z = -1300f;
        var tris = new List<GX_Vertex>();
        Kit.AddQuad(tris, (X0, Y0, Z), (X1, Y0, Z), (X1, Y1, Z), (X0, Y1, Z), (0, 0, 1));
        var j = Kit.MakeMeshJOBJ(gen, tris, tex, tu, tv, specular: false);
        var m = j.Dobj.Mobj.Material;
        m.AmbientColor = System.Drawing.Color.FromArgb(255, 191, 191, 191);
        m.DiffuseColor = System.Drawing.Color.FromArgb(255, 255, 255, 255);
        var root = Joint(0, 0);
        root.Child = j;
        Kit.ReplaceModel(g, Group(root, Kit.EmptyAnimTree(root), Array.Empty<(int, int)>()));
    }

    // ── Collision (laid out by bake.py: sections top, bottom, right, left, dynamic; groups contiguous in each) ──

    static SBM_Coll_Data Collision(JsonElement c)
    {
        var verts = c.GetProperty("vertices").EnumerateArray().Select(v => new SBM_CollVertex { X = v[0].GetSingle(), Y = v[1].GetSingle() }).ToArray();
        var lines = c.GetProperty("lines").EnumerateArray().Select(l => new SBM_CollLine
        {
            VertexIndex1 = (short)l.GetProperty("v1").GetInt32(), VertexIndex2 = (short)l.GetProperty("v2").GetInt32(),
            NextLine = (short)l.GetProperty("next").GetInt32(), PreviousLine = (short)l.GetProperty("prev").GetInt32(),
            NextLineAltGroup = -1, PreviousLineAltGroup = -1,
            CollisionFlag = (CollPhysics)l.GetProperty("phys").GetInt32(),
            Flag = (CollProperty)l.GetProperty("prop").GetInt32(),
            Material = (CollMaterial)l.GetProperty("mat").GetInt32(),
        }).ToArray();
        (short, short) R(JsonElement g, string k) { var a = g.GetProperty(k); return ((short)Math.Max(a[0].GetInt32(), 0), (short)a[1].GetInt32()); }
        var groups = c.GetProperty("groups").EnumerateArray().Select(g =>
        {
            var (t0, tn) = R(g, "top"); var (b0, bn) = R(g, "bottom"); var (r0, rn) = R(g, "right");
            var (l0, ln) = R(g, "left"); var (d0, dn) = R(g, "dynamic");
            var v = g.GetProperty("verts"); var bb = g.GetProperty("bbox");
            return new SBM_CollLineGroup
            {
                TopLineIndex = t0, TopLineCount = tn, BottomLineIndex = b0, BottomLineCount = bn,
                RightLineIndex = r0, RightLineCount = rn, LeftLineIndex = l0, LeftLineCount = ln,
                DynamicLineIndex = d0, DynamicLineCount = dn,
                VertexStart = (short)v[0].GetInt32(), VertexCount = (short)v[1].GetInt32(),
                XMin = bb[0].GetSingle(), YMin = bb[1].GetSingle(), XMax = bb[2].GetSingle(), YMax = bb[3].GetSingle(),
            };
        }).ToArray();
        var s = c.GetProperty("sections");
        (short, short) S(string k) => ((short)s.GetProperty(k)[0].GetInt32(), (short)s.GetProperty(k)[1].GetInt32());
        var (ts, tc) = S("top"); var (bs, bc) = S("bottom"); var (rs, rc) = S("right"); var (ls, lc) = S("left"); var (ds, dc) = S("dynamic");
        if (lines.Length > 1535) throw new Exception($"{lines.Length} collision lines: over Melee's 1535");
        return new SBM_Coll_Data
        {
            Vertices = verts, Links = lines, LineGroups = groups,
            TopLinksOffset = ts, TopLinksCount = tc, BottomLinksOffset = bs, BottomLinksCount = bc,
            RightLinksOffset = rs, RightLinksCount = rc, LeftLinksOffset = ls, LeftLinksCount = lc,
            DynamicLinksOffset = ds, DynamicLinksCount = dc,
        };
    }

    // ── Points: spawns, respawns, item spawns (as many as the doc has; the host's others are dropped),
    // camera bounds and blast zone. A point type the host lacks gets a new joint under the points root. ──

    static void Points(SBM_Map_Head mh, JsonElement pts)
    {
        var gpsArr = mh.GeneralPoints.Array;
        var gps = gpsArr[0];
        var root = gps.JOBJReference;
        var list = gps.Points.Where(p => p.Type < PointType.ItemSpawn1 || p.Type > PointType.ItemSpawn20).ToList();
        void Set(PointType t, float x, float y)
        {
            var p = list.FirstOrDefault(q => q.Type == t);
            if (p == null)
            {
                var j = Kit.MakeJOBJ(0f, 0f, 0f);
                HSD_JOBJ? last = root.Child;
                if (last == null) root.Child = j;
                else { while (last.Next != null) last = last.Next; last.Next = j; }
                p = new SBM_GeneralPointInfo { JOBJIndex = (short)root.TreeList.IndexOf(j), Type = t };
                list.Add(p);
            }
            var jl = root.TreeList;
            jl[p.JOBJIndex].TX = x; jl[p.JOBJIndex].TY = y; jl[p.JOBJIndex].TZ = 0f;
        }
        var spawns = Pts(pts.GetProperty("spawns"));
        for (int i = 0; i < 4; i++) Set(PointType.Player1Spawn + i, spawns[i].x, spawns[i].y);
        var re = pts.GetProperty("respawn");
        for (int i = 0; i < 4; i++) Set(PointType.Player1Respawn + i, re[0].GetSingle(), re[1].GetSingle());
        var items = Pts(pts.GetProperty("items"));
        for (int i = 0; i < items.Length && i < 20; i++) Set(PointType.ItemSpawn1 + i, items[i].x, items[i].y);
        var cam = pts.GetProperty("camera"); var blast = pts.GetProperty("blast");   // [left, right, top, bottom]
        Set(PointType.TopLeftBoundary, cam[0].GetSingle(), cam[2].GetSingle());
        Set(PointType.BottomRightBoundary, cam[1].GetSingle(), cam[3].GetSingle());
        Set(PointType.TopLeftBlastZone, blast[0].GetSingle(), blast[2].GetSingle());
        Set(PointType.BottomRightBlastZone, blast[1].GetSingle(), blast[3].GetSingle());
        gps.Points = list.ToArray();
        gps._s.SetInt32(0x08, list.Count);           // the point count the game reads (HSDRaw leaves it)
        mh.GeneralPoints.Array = gpsArr;
    }

    // ── Light tint: every light colour of the stage x tint / 255 (fighters are lit by them too). ──

    static void Tint(SBM_Map_Head mh, SBM_Map_GOBJ[] mgs, JsonElement light)
    {
        int r = light[0].GetInt32(), g = light[1].GetInt32(), b = light[2].GetInt32();
        if ((r == 255 && g == 255 && b == 255) || (r == 0 && g == 0 && b == 0)) return;
        int n = 0;
        void One(HSD_LOBJ? l)
        {
            for (; l != null; l = l.Next)
            {
                var c = l.LightColor;
                l.LightColor = System.Drawing.Color.FromArgb(c.A, c.R * r / 255, c.G * g / 255, c.B * b / 255);
                n++;
            }
        }
        foreach (var mg in mgs)
            if (mg.Lights != null)
                foreach (var l in mg.Lights.Array) One(l?.LightObject);
        if (mh.Lights != null)
            foreach (var l in mh.Lights.Array) One(l?.LightObject);
        Console.WriteLine($"light tint {r},{g},{b} on {n} lights");
    }

    // ── grGroundParam: music (every row and variation), item frequencies, camera distance. ──

    static void GroundParam(SBM_GroundParam gp, JsonElement plan)
    {
        if (plan.GetProperty("music").ValueKind == JsonValueKind.Number)
        {
            int bgm = plan.GetProperty("music").GetInt32();
            var rows = gp.BGMData;
            foreach (var row in rows)
            {
                row.MainMusic = bgm; row.AltMusic = bgm; row.SuddenDeathMainMusic = bgm; row.SuddenDeathAltMusic = bgm;
            }
            gp.BGMData = rows;
        }
        var props = typeof(SBM_GroundParam).GetProperties().Where(p => p.Name.StartsWith("ItSpawn_")).ToArray();
        foreach (var kv in plan.GetProperty("item_rates").EnumerateArray())
        {
            int idx = kv[0].GetInt32();
            if (idx >= 0 && idx < props.Length) props[idx].SetValue(gp, (short)kv[1].GetInt32());
        }
        if (plan.GetProperty("camera_distance").ValueKind == JsonValueKind.Array)
        {
            var cd = plan.GetProperty("camera_distance");
            gp.CameraDistanceMin = cd[0].GetInt32(); gp.CameraDistanceMax = cd[1].GetInt32();
        }
    }
}
