// Bakes a Stage Builder plan (stagebuilder/bake.py, "mu-stage-plan/2") into a host stage's .dat as plain data:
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
//            effect, whose animation the code tests) keeps its joints and joint animation but no mesh
//            (StripLeftovers), as every other group a role does not use.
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
    // The plan layout this baker reads; stagebuilder/bake.py PLAN_FORMAT must match.
    const string PlanFormat = "mu-stage-plan/2";

    // Static (-1: none): the static layout's group; Movers: the moving shapes' and live pool's group; Backgrounds
    // and SinglePlayerBg (-1: none): the groups that get the Stage Builder's sky; Groups: the host's map group count.
    // Keep (backdrop hosts): the host's own backdrop groups, kept as they are (meshes, animations) but for the
    // joints StripJoints names (group, joint index in TreeList order), which lose their meshes (platform parts
    // that share a group with the backdrop). Every other group but the roles' loses its meshes, and on these hosts
    // every kept or stripped group also loses its collision links, which name the host's collision groups (gone:
    // coll_data is the stage's own).
    internal sealed record HostRoles(int Static, int Movers, int[] Backgrounds, int SinglePlayerBg, int Groups,
                                     int[]? Keep = null, (int Group, int Joint)[]? StripJoints = null)
    {
        public bool Backdrop => Keep != null;
    }
    internal static HostRoles RolesOf(string host) => Hosts.TryGetValue(host, out var r) ? r
        : throw new Exception($"unknown host {host} (one of {string.Join(", ", Hosts.Keys)})");
    internal static IEnumerable<string> HostNames => Hosts.Keys;
    static readonly Dictionary<string, HostRoles> Hosts = new()
    {
        ["battlefield"] = new(0, 6, new[] { 1, 2, 4 }, 5, 7),
        ["finaldestination"] = new(0, 3, new[] { 1 }, 1, 10),
        // Backdrop hosts. Map groups read with `hsdtool roles` and `roles-joints` from a vanilla NTSC 1.02 disc, and
        // what their code does from the decomp (gr/groldpupupu.c, grstory.c, grizumi.c). Group 0 holds only joints
        // (camera, lights) on every one: the live pool goes there (the Melee Unlocked fork binds and re-syncs its
        // collision, sb_attach_runtime_host). The stage's floor, platforms and the parts that stand on them lose
        // their meshes; the sky, scenery and animated backdrop stay.
        //
        // Dream Land (GrOp.dat): 1 Whispy's animation, 2 birds and Dedede, 3 the sky, 5 Whispy, the trees and
        // their apples (but 1 and 12, the stage's back walls, and 2, the shade on its floor), 7 Whispy's face and
        // the bushes (but 11, 12, 14, 15, the fences behind the floor). Gone: 4 the floor and the three platforms
        // with the ground in front, 6 the fences in front.
        ["dreamland"] = new(-1, 0, Array.Empty<int>(), -1, 8, new[] { 1, 2, 3, 5, 7 },
                            new[] { (5, 1), (5, 2), (5, 12), (7, 11), (7, 12), (7, 14), (7, 15) }),
        // Yoshi's Story (GrSt.dat): 1 the papercraft room, 3 the sea, the far islands and the sun (but 1 and 2, the
        // platforms, 3, the trees on the stage, and 4, the stage itself). Gone: 2 Randall (the fork does not
        // create it on a base stage). The Shy Guys still fly by (gobj 3's code).
        ["yoshistory"] = new(-1, 0, Array.Empty<int>(), -1, 4, new[] { 1, 3 },
                             new[] { (3, 1), (3, 2), (3, 3), (3, 4) }),
        // Fountain of Dreams (GrIz.dat): 1 the sky, aurora, stars and woods, 2 the mirror and the fountain's top
        // (but 1 to 3, the platforms' copies), 3 the pillars, the statues and the fountain with its streams (but
        // 1 to 3, the platforms, 7 to 9, the stage and its pond, 14 to 34, the falls off its edge, 35, its column),
        // 4 the fountain's spray.
        ["fountain"] = new(-1, 0, Array.Empty<int>(), -1, 5, new[] { 1, 2, 3, 4 },
                           new[] { (2, 1), (2, 2), (2, 3), (3, 1), (3, 2), (3, 3), (3, 7), (3, 8), (3, 9) }
                               .Concat(Enumerable.Range(14, 22).Where(j => j != 20 && j != 28).Select(j => (3, j)))
                               .ToArray()),
    };

    public static void Run(string baseDat, string planPath, string outPath)
    {
        using var json = JsonDocument.Parse(File.ReadAllText(planPath));
        var plan = json.RootElement;
        string format = plan.TryGetProperty("format", out var fe) ? fe.GetString() ?? "" : "";
        if (format != PlanFormat)
            throw new Exception(format.StartsWith("mu-stage-plan/")
                ? $"the plan is {format} but this hsdtool bakes {PlanFormat}: the plan was made by an older or newer "
                  + "stagebuilder/bake.py than hsdtool. Update both from the same commit (rebuild hsdtool) and bake again"
                : $"not a {PlanFormat} file");
        string host = plan.GetProperty("host").GetString()!;
        var roles = RolesOf(host);
        Console.WriteLine($"Baking \"{plan.GetProperty("name").GetString()}\" into {Path.GetFileName(baseDat)} ({host})...");

        var file = new HSDRawFile(baseDat);
        var mh = file["map_head"]?.Data as SBM_Map_Head ?? throw new Exception("no map_head: not a stage file");
        var mgs = mh.ModelGroups.Array;
        if (mgs.Length < roles.Groups) throw new Exception($"{mgs.Length} map groups; the {host} host has {roles.Groups}");

        var gen = new POBJ_Generator { UseTriangleStrips = true, Tolerance = 0.0005f, CullMode = GenCullMode.Front };
        var bank = Textures.Bank();

        if (roles.Static >= 0) Kit.ReplaceModel(mgs[roles.Static], StaticGroup(gen, bank, plan));
        else if (plan.GetProperty("static").GetArrayLength() != 0 || plan.GetProperty("props").GetArrayLength() != 0)
            throw new Exception($"the {host} host has no static layout group: its stages are drawn by the live pool");
        var movers = MoverGroup(gen, bank, plan, out int moverCount, out bool hasAnim, out int[] objJoints);
        Kit.ReplaceModel(mgs[roles.Movers], movers);
        SetAnimLoops(mgs[roles.Movers], hasAnim);

        var bgs = plan.GetProperty("backgrounds").EnumerateArray().Select(e => e.GetString()!).ToArray();
        var bgTex = new Dictionary<string, (HSD_TOBJ tex, float tu, float tv)>();
        for (int i = 0; i < roles.Backgrounds.Length; i++) SetBackground(gen, mgs[roles.Backgrounds[i]], bgs[i % bgs.Length], bgTex);
        if (roles.SinglePlayerBg >= 0) SetBackground(gen, mgs[roles.SinglePlayerBg], bgs[0], bgTex);
        StripLeftovers(mgs, roles);
        FlagLighting(mgs);
        mh.ModelGroups.Array = mgs;

        file["coll_data"].Data = Collision(plan.GetProperty("collision"));
        Points(mh, plan.GetProperty("points"));
        Tint(mh, mgs, plan.GetProperty("light"));
        if (file["grGroundParam"]?.Data is SBM_GroundParam gp) GroundParam(gp, plan);
        else Console.WriteLine("warning: no grGroundParam; music, item rates and camera distance left as they are");
        if (plan.TryGetProperty("native", out var nat) && nat.ValueKind == JsonValueKind.Object)
            WriteNativeBehaviours(file, plan.GetProperty("name").GetString() ?? "Stage", nat, objJoints);

        WriteStageMarker(file, host);
        if (plan.TryGetProperty("map_parts", out var mp) && mp.ValueKind == JsonValueKind.Number)
            PadMapParts(mh, mp.GetInt32());

        gen.SaveChanges();
        file.Save(outPath);
        Kit.SortRelocTable(outPath);
        var st = plan.GetProperty("stats");
        Console.WriteLine($"Saved {outPath}: {new FileInfo(outPath).Length:N0} bytes, {st.GetProperty("lines").GetInt32()} collision lines, " +
                          $"{moverCount} moving/jointed shapes");
    }

    // The host's other map groups (Battlefield's 3, the background-change grid; Final Destination's effect groups)
    // keep their joints and joint animations, which the host's code creates, steps and tests, but lose their meshes
    // and material/shape animations: otherwise the retail model shows over the custom stage (a floating grid).
    internal static void StripLeftovers(SBM_Map_GOBJ[] mgs, HostRoles roles)
    {
        var used = new HashSet<int>(roles.Backgrounds) { roles.Static, roles.Movers, roles.SinglePlayerBg };
        var keep = new HashSet<int>(roles.Keep ?? Array.Empty<int>());
        for (int i = 0; i < roles.Groups && i < mgs.Length; i++)
        {
            if (used.Contains(i) || mgs[i].RootNode == null) continue;
            if (roles.Backdrop)
            {
                mgs[i].CollisionLinks = null;
                mgs[i].CollisionLinkCount = 0;
            }
            if (keep.Contains(i))
            {
                var tl = mgs[i].RootNode.TreeList;
                foreach (var (g, k) in roles.StripJoints ?? Array.Empty<(int, int)>())
                    if (g == i && k < tl.Count) tl[k].Dobj = null;
                continue;
            }
            foreach (var j in mgs[i].RootNode.TreeList) j.Dobj = null;
            mgs[i].MaterialAnimations = null;
            mgs[i].ShapeAnimations = null;
        }
    }

    // Every joint that holds a lit material (DIFFUSE or SPECULAR) gets JOBJ_LIGHTING, as retail stage joints have.
    // HSD loads a joint's normal matrix only when that flag is set (pobj.c SetupRigidModelMtx); without it a lit
    // mesh is shaded with whatever normal matrix the last drawn model left behind (a fighter bone, a dust cloud
    // from the previous frame), so the whole stage darkens and recovers as effects come and go.
    internal static int FlagLighting(SBM_Map_GOBJ[] mgs)
    {
        int n = 0;
        foreach (var mg in mgs)
        {
            if (mg.RootNode == null) continue;
            foreach (var j in mg.RootNode.TreeList)
            {
                bool lit = false;
                for (var d = j.Dobj; d != null && !lit; d = d.Next)
                    lit = d.Mobj != null && (d.Mobj.RenderFlags & (RENDER_MODE.DIFFUSE | RENDER_MODE.SPECULAR)) != 0;
                if (lit && (j.Flags & JOBJ_FLAG.LIGHTING) == 0) { j.Flags |= JOBJ_FLAG.LIGHTING; n++; }
            }
        }
        return n;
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
        j.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA | JOBJ_FLAG.ROOT_OPA;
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

    const float PoolParkY = -9500f;

    // A right-triangle prism: corner at the origin, legs of length 1 along +x and +y, z from z0 to z1.
    static List<GX_Vertex> UnitRightPrism(float z0, float z1)
    {
        var t = new List<GX_Vertex>();
        float d = (float)Math.Sqrt(0.5);
        void Tri((float x, float y, float z) a, (float x, float y, float z) b, (float x, float y, float z) c, (float, float, float) n)
        {
            // CW winding for CULLFRONT, as in Kit.AddQuad
            t.Add(Kit.MakeV(a.x, a.y, a.z, n.Item1, n.Item2, n.Item3, 0f, 1f));
            t.Add(Kit.MakeV(c.x, c.y, c.z, n.Item1, n.Item2, n.Item3, 0f, 0f));
            t.Add(Kit.MakeV(b.x, b.y, b.z, n.Item1, n.Item2, n.Item3, 1f, 1f));
        }
        Tri((0, 0, z1), (1, 0, z1), (0, 1, z1), (0, 0, 1));
        Tri((1, 0, z0), (0, 0, z0), (0, 1, z0), (0, 0, -1));
        Kit.AddQuad(t, (0, 0, z0), (1, 0, z0), (1, 0, z1), (0, 0, z1), (0, -1, 0));
        Kit.AddQuad(t, (0, 0, z0), (0, 0, z1), (0, 1, z1), (0, 1, z0), (-1, 0, 0));
        Kit.AddQuad(t, (1, 0, z1), (1, 0, z0), (0, 1, z0), (0, 1, z1), (d, d, 0));
        return t;
    }

    // Movers: root -> (parent_i -> child_i)* -> (obj_anchor_j)*.
    // DFS joint index of parent_i = 1 + 2i, child_i = 2 + 2i; object anchors follow after 2 * count.
    static SBM_Map_GOBJ MoverGroup(POBJ_Generator gen, HSD_TOBJ[] bank, JsonElement plan,
                                   out int count, out bool hasAnim, out int[] objJoints)
    {
        var root = Joint(0, 0);
        var rootAnim = new HSD_AnimJoint();
        var parents = new List<HSD_JOBJ>();
        var parentAnims = new List<HSD_AnimJoint>();
        var links = new List<(int, int)>();
        int i = 0;
        hasAnim = false;
        foreach (var mv in plan.GetProperty("movers").EnumerateArray())
        {
            var pv = mv.GetProperty("pivot");
            float px = pv[0].GetSingle(), py = pv[1].GetSingle();
            var parent = Joint(px, py);
            var child = Joint(-px, -py);
            ChainDobjs(child, mv.GetProperty("meshes").EnumerateArray().Select(m => MeshDobj(gen, bank, m)));
            parent.Child = child;
            parents.Add(parent);
            var animEl = mv.GetProperty("anim");
            if (animEl.GetProperty("type").GetString() == "static")
            {
                parentAnims.Add(new HSD_AnimJoint { Child = new HSD_AnimJoint() });
            }
            else
            {
                hasAnim = true;
                parentAnims.Add(new HSD_AnimJoint { AOBJ = MoverAnim(animEl, px, py), Child = new HSD_AnimJoint() });
            }
            foreach (var g in mv.GetProperty("groups").EnumerateArray()) links.Add((g.GetInt32(), 2 + 2 * i));
            i++;
        }
        count = i;
        var objJointList = new List<int>();
        if (plan.TryGetProperty("native", out var nat) && nat.ValueKind == JsonValueKind.Object &&
            nat.TryGetProperty("objects", out var objs))
        {
            foreach (var ob in objs.EnumerateArray())
            {
                var anchor = Joint(ob.GetProperty("x").GetSingle(), ob.GetProperty("y").GetSingle());
                anchor.Flags |= JOBJ_FLAG.HIDDEN;
                objJointList.Add(1 + 2 * count + objJointList.Count);
                parents.Add(anchor);
                parentAnims.Add(new HSD_AnimJoint());
            }
        }
        objJoints = objJointList.ToArray();
        // The in-game editor's live pool, from plan.live_pool (stagebuilder/bake.py), after the object anchors:
        //   box slots   unit cubes (1 x 1 x 12), each linked to its plan collision group (a dynamic unit square)
        //   tri slots   unit right-triangle prisms (corner at the origin, legs along +x and +y), drawn only
        //   cursor      a bright unlit yellow marker
        //   palette     a hidden joint holding one DObj per bank texture (stagedoc TEXTURES order): the native
        //               module copies a texture's image into a slot's own TObj when a shape's texture changes
        //   outlines    an empty, visible joint at the origin that the outline collision groups are linked to
        //               (each a closed loop of dynamic lines; the native module writes their corners)
        //   info        an empty hidden joint whose translation is (box slots, tri slots, 4) and scale (box slot
        //               0's collision group, outline count, corners per outline); the box and outline groups are
        //               consecutive: the native module finds the pool by counting back from it and maps a
        //               fighter's floor to a placed shape for its effect (native/stagebuilder/mu_gr_stagebuilder.c).
        //               Older layouts: z = 3 without the outlines joint, 2 without the group, 1 without the palette.
        // Every slot has its own MObj and TObj (sharing the bank image data), so the native module can give each
        // slot its own texture and tile it by the slot's size.
        // Pool joints start 9500 units below the stage, so their collision is out of play until the editor moves
        // them (and stays there on a Melee Unlocked without the native module).
        var pool = plan.GetProperty("live_pool");
        int boxSlots = pool.GetProperty("box_slots").GetInt32(), triSlots = pool.GetProperty("tri_slots").GetInt32();
        var poolGroups = pool.GetProperty("groups").EnumerateArray().Select(g => g.GetInt32()).ToArray();
        if (poolGroups.Length != boxSlots) throw new Exception("live pool groups");
        for (int g = 1; g < poolGroups.Length; g++)
            if (poolGroups[g] != poolGroups[0] + g) throw new Exception("live pool groups must be consecutive");
        int poolBase = 1 + 2 * count + objJoints.Length;
        var unitTris = new List<GX_Vertex>();
        Kit.AddBox(unitTris, -0.5f, 0.5f, -0.5f, 0.5f, -6f, 6f);
        var unitPobj = Parts.Mesh(gen, unitTris);
        HSD_MOBJ SlotMobj() => Parts.Mobj(Textures.Share(bank[9])); // checker until the native module sets it
        for (int s = 0; s < boxSlots; s++)
        {
            var pj = Joint(0, PoolParkY, 0);
            pj.Flags |= JOBJ_FLAG.HIDDEN;
            pj.Dobj = new HSD_DOBJ { Mobj = SlotMobj(), Pobj = unitPobj };
            parents.Add(pj);
            parentAnims.Add(new HSD_AnimJoint());
            links.Add((poolGroups[s], poolBase + s));
        }
        var triPobj = Parts.Mesh(gen, UnitRightPrism(-6f, 6f));
        for (int s = 0; s < triSlots; s++)
        {
            var tj = Joint(0, PoolParkY, 0);
            tj.Flags |= JOBJ_FLAG.HIDDEN;
            tj.Dobj = new HSD_DOBJ { Mobj = SlotMobj(), Pobj = triPobj };
            parents.Add(tj);
            parentAnims.Add(new HSD_AnimJoint());
        }
        var curTris = new List<GX_Vertex>();
        Kit.AddBox(curTris, -2.5f, 2.5f, -2.5f, 2.5f, -7f, 7f);
        var curMobj = Parts.Mobj(bank[10]); // white texture, unlit bright yellow
        curMobj.RenderFlags = RENDER_MODE.CONSTANT | RENDER_MODE.TEX0;
        curMobj.Material.DiffuseColor = System.Drawing.Color.FromArgb(255, 255, 235, 40);
        curMobj.Material.AmbientColor = System.Drawing.Color.FromArgb(255, 255, 235, 40);
        var curJ = Joint(0, 0, 2f);
        curJ.Flags |= JOBJ_FLAG.HIDDEN;
        curJ.Dobj = new HSD_DOBJ { Mobj = curMobj, Pobj = Parts.Mesh(gen, curTris) };
        parents.Add(curJ);
        parentAnims.Add(new HSD_AnimJoint());
        var palette = Joint(0, PoolParkY, 0);
        palette.Flags |= JOBJ_FLAG.HIDDEN;
        ChainDobjs(palette, bank.Select(t => new HSD_DOBJ { Mobj = Parts.Mobj(t), Pobj = triPobj }));
        parents.Add(palette);
        parentAnims.Add(new HSD_AnimJoint());
        var outlineGroups = pool.GetProperty("outline_groups").EnumerateArray().Select(g => g.GetInt32()).ToArray();
        int outlineVerts = pool.GetProperty("outline_verts").GetInt32();
        for (int g = 0; g < outlineGroups.Length; g++)
            if (outlineGroups[g] != poolGroups[0] + boxSlots + g) throw new Exception("live pool outline groups must follow the box groups");
        var outlineJ = Joint(0, 0, 0);
        parents.Add(outlineJ);
        parentAnims.Add(new HSD_AnimJoint());
        int outlineJoint = poolBase + boxSlots + triSlots + 2; // after the cursor and the palette
        foreach (var g in outlineGroups) links.Add((g, outlineJoint));
        var info = Joint(boxSlots, triSlots, 4f);
        info.SX = poolGroups.Length > 0 ? poolGroups[0] : 0;
        info.SY = outlineGroups.Length;
        info.SZ = outlineVerts;
        info.Flags |= JOBJ_FLAG.HIDDEN;
        parents.Add(info);
        parentAnims.Add(new HSD_AnimJoint());

        Chain(root, parents);
        for (int k = 0; k < parentAnims.Count - 1; k++) parentAnims[k].Next = parentAnims[k + 1];
        rootAnim.Child = parentAnims[0];
        var group = Group(root, rootAnim, links);
        int expected = poolBase + boxSlots + triSlots + 4;
        if (root.TreeList.Count != expected) throw new Exception("mover joint layout");
        return group;
    }

    // Write big-endian SBB2 table into root symbol "sb_behaviours" for native/stagebuilder/gr_stagebuilder.c.
    static void WriteNativeBehaviours(HSDRawFile file, string stageName, JsonElement nat, int[] objJoints)
    {
        var bhs = nat.GetProperty("behaviours").EnumerateArray().ToArray();
        var objs = nat.GetProperty("objects").EnumerateArray().ToArray();
        bool titleCard = nat.GetProperty("title_card").GetBoolean();
        int total = 36 + bhs.Length * 36 + objs.Length * 16;
        var buf = new byte[total];
        buf[0] = (byte)'S'; buf[1] = (byte)'B'; buf[2] = (byte)'B'; buf[3] = (byte)'2';
        WriteBE16(buf, 4, 2);
        WriteBE16(buf, 6, bhs.Length);
        WriteBE16(buf, 8, objs.Length);
        WriteBE16(buf, 10, titleCard ? 1 : 0);
        var nameBytes = System.Text.Encoding.ASCII.GetBytes(stageName);
        Array.Copy(nameBytes, 0, buf, 12, Math.Min(nameBytes.Length, 23));

        int off = 36;
        foreach (var bh in bhs)
        {
            buf[off + 0] = (byte)bh.GetProperty("kind").GetInt32();
            buf[off + 1] = (byte)bh.GetProperty("flags").GetInt32();
            int grp = bh.GetProperty("group").GetInt32();
            WriteBE16(buf, off + 2, grp < 0 ? 0xFFFF : grp);
            WriteBE16(buf, off + 4, bh.GetProperty("jobj").GetInt32());
            WriteBE16(buf, off + 6, bh.GetProperty("period").GetInt32());
            Kit.WriteF(buf, off + 8, bh.GetProperty("x").GetSingle());
            Kit.WriteF(buf, off + 12, bh.GetProperty("y").GetSingle());
            Kit.WriteF(buf, off + 16, bh.GetProperty("w").GetSingle());
            Kit.WriteF(buf, off + 20, bh.GetProperty("h").GetSingle());
            Kit.WriteF(buf, off + 24, bh.GetProperty("rot").GetSingle());
            Kit.WriteF(buf, off + 28, bh.GetProperty("param_a").GetSingle());
            Kit.WriteF(buf, off + 32, bh.GetProperty("param_b").GetSingle());
            off += 36;
        }
        for (int j = 0; j < objs.Length; j++)
        {
            var ob = objs[j];
            buf[off + 0] = (byte)ob.GetProperty("kind").GetInt32();
            buf[off + 1] = (byte)ob.GetProperty("item").GetInt32();
            WriteBE16(buf, off + 2, j < objJoints.Length ? objJoints[j] : 0xFFFF);
            WriteBE16(buf, off + 4, ob.GetProperty("period").GetInt32());
            WriteBE16(buf, off + 6, 0);
            Kit.WriteF(buf, off + 8, ob.GetProperty("x").GetSingle());
            Kit.WriteF(buf, off + 12, ob.GetProperty("y").GetSingle());
            off += 16;
        }

        var acc = new HSDAccessor { _s = new HSDStruct(buf) };
        var existing = file.Roots.FirstOrDefault(r => r.Name == "sb_behaviours");
        if (existing != null) existing.Data = acc;
        else file.Roots.Add(new HSDRootNode { Name = "sb_behaviours", Data = acc });
    }

    // Root symbol "sb_stage_<host>" marks a Stage Builder stage. The Melee Unlocked Stage Builder fork looks for it in
    // whatever stage slot a file is installed in, and plays that slot with the host's code (offline). Data: "SBST",
    // then the marker version (big-endian u32).
    public const int StageMarkerVersion = 1;
    static void WriteStageMarker(HSDRawFile file, string host)
    {
        var buf = new byte[8] { (byte)'S', (byte)'B', (byte)'S', (byte)'T', 0, 0, 0, (byte)StageMarkerVersion };
        string name = "sb_stage_" + host;
        file.Roots.RemoveAll(r => r.Name.StartsWith("sb_stage_"));
        file.Roots.Add(new HSDRootNode { Name = name, Data = new HSDAccessor { _s = new HSDStruct(buf) } });
    }

    // A stage installed in another slot (mu_export.py --slot) must have at least as many map parts as that slot's own
    // file: Melee Unlocked keeps the game's stage when a replacement lacks one (source_host.cpp, stage_map_parts:
    // that stage's code makes an object per part by number). The host's code (Battlefield's 7, Final Destination's
    // 10) only makes its own, so the extra parts are empty hidden joints that nothing reads.
    static void PadMapParts(SBM_Map_Head mh, int parts)
    {
        var mgs = mh.ModelGroups.Array.ToList();
        if (parts <= mgs.Count) return;
        while (mgs.Count < parts)
        {
            var root = Kit.MakeJOBJ(0, 0, 0);
            root.Flags |= JOBJ_FLAG.HIDDEN;
            mgs.Add(new SBM_Map_GOBJ { RootNode = root });
        }
        mh.ModelGroups.Array = mgs.ToArray();
        mh._s.SetInt32(0x0C, mgs.Count);   // map_head's part count (HSDRaw has no property for it)
        Console.WriteLine($"map parts padded to {parts} for the stage slot");
    }

    static void WriteBE16(byte[] buf, int off, int val)
    {
        buf[off] = (byte)((val >> 8) & 0xFF);
        buf[off + 1] = (byte)(val & 0xFF);
    }

    // move: translation pivot -> pivot + (dx, dy) -> pivot over the period, eased (spline keys with flat tangents);
    // spin: rotation z 0 -> +-2 pi, linear; swing: rotation z swings either way (below). All loop (the map gobj's
    // anim_loops, SetAnimLoops).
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
        var type = a.GetProperty("type").GetString();
        if (type == "swing")
        {
            // swing: rotation z = angle * sin(2 pi t / period) about the pivot (the parent's translation), as the live
            // pool draws it (gr_stagebuilder.h sb_swing_angle): spline keys at the quarter periods, sine slopes.
            float amp = a.GetProperty("angle").GetSingle();
            float slope = amp * 2f * MathF.PI / period;
            FOBJKey K(float f, float v, float tan) =>
                new FOBJKey { Frame = f, Value = v, Tan = tan, InterpolationType = GXInterpolationType.HSD_A_OP_SPL };
            aobj.AddTrack((byte)JointTrackType.HSD_A_J_ROTZ, new List<FOBJKey>
            {
                K(0, 0, slope), K(period / 4, amp, 0), K(period / 2, 0, -slope), K(period * 3 / 4, -amp, 0), K(period, 0, slope),
            });
        }
        else if (type == "move")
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

    static void SetBackground(POBJ_Generator gen, SBM_Map_GOBJ g, string name,
                              Dictionary<string, (HSD_TOBJ tex, float tu, float tv)> cache)
    {
        if (name == "host") return;
        if (!cache.TryGetValue(name, out var entry))
        {
            HSD_TOBJ tex; float tu = 1f, tv = 1f;
            switch (name)
            {
                case "space": tex = Textures.Stars(); tu = 24f; tv = 14f; break;
                case "sunset": tex = Kit.MakeGradientTexture(32, 128, 70, 40, 100, 250, 150, 70); break;
                case "night": tex = Kit.MakeGradientTexture(32, 128, 8, 12, 36, 40, 52, 105); break;
                default: tex = Kit.MakeGradientTexture(32, 128, 70, 130, 230, 200, 225, 250); break;
            }
            entry = (tex, tu, tv);
            cache[name] = entry;
        }
        const float X0 = -3000f, X1 = 3000f, Y0 = -1400f, Y1 = 1800f, Z = -1300f;
        var tris = new List<GX_Vertex>();
        Kit.AddQuad(tris, (X0, Y0, Z), (X1, Y0, Z), (X1, Y1, Z), (X0, Y1, Z), (0, 0, 1));
        var j = Kit.MakeMeshJOBJ(gen, tris, entry.tex, entry.tu, entry.tv, specular: false);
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
        var existingItems = gps.Points
            .Where(p => p.Type >= PointType.ItemSpawn1 && p.Type <= PointType.ItemSpawn20)
            .ToDictionary(p => p.Type, p => p);
        var list = gps.Points.Where(p => p.Type < PointType.ItemSpawn1 || p.Type > PointType.ItemSpawn20).ToList();
        void Set(PointType t, float x, float y)
        {
            var p = list.FirstOrDefault(q => q.Type == t);
            if (p == null && existingItems.TryGetValue(t, out var reused))
            {
                p = reused;
                list.Add(p);
            }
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
        var seen = new HashSet<HSD_LOBJ>(ReferenceEqualityComparer.Instance);
        void One(HSD_LOBJ? l)
        {
            for (; l != null; l = l.Next)
            {
                if (!seen.Add(l)) continue;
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

    // Explicit SBM_GroundParam property names matching stagedoc.ITEMS (ItemKind 0..34).
    public static readonly string[] ItemSpawnProperties =
    {
        "ItSpawn_Capsule", "ItSpawn_Box", "ItSpawn_Barrel", "ItSpawn_Egg", "ItSpawn_PartyBall",
        "ItSpawn_BarrelCannon", "ItSpawn_Bobomb", "ItSpawn_MrSaturn", "ItSpawn_HeartContainer", "ItSpawn_MaxTomato",
        "ItSpawn_SuperStar", "ItSpawn_HomeRunBat", "ItSpawn_BeamSword", "ItSpawn_Parasol", "ItSpawn_GreenShell",
        "ItSpawn_RedShell", "ItSpawn_Raygun", "ItSpawn_Freezie", "ItSpawn_Food", "ItSpawn_ProximetyMine",
        "ItSpawn_Flipper", "ItSpawn_SuperScope", "ItSpawn_StarRod", "ItSpawn_LipStick", "ItSpawn_Fan",
        "ItSpawn_FireFlower", "ItSpawn_SuperMushroom", "ItSpawn_Unk1", "ItSpawn_Unk2", "ItSpawn_WarpStar",
        "ItSpawn_ScrewAttack", "ItSpawn_BunnyHood", "ItSpawn_MetalBox", "ItSpawn_CloakingDevice", "ItSpawn_Pokeball",
    };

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
        foreach (var kv in plan.GetProperty("item_rates").EnumerateArray())
        {
            int idx = kv[0].GetInt32();
            if (idx >= 0 && idx < ItemSpawnProperties.Length)
                typeof(SBM_GroundParam).GetProperty(ItemSpawnProperties[idx])?.SetValue(gp, (short)kv[1].GetInt32());
        }
        if (plan.GetProperty("camera_distance").ValueKind == JsonValueKind.Array)
        {
            var cd = plan.GetProperty("camera_distance");
            gp.CameraDistanceMin = cd[0].GetInt32(); gp.CameraDistanceMax = cd[1].GetInt32();
        }
    }
}
