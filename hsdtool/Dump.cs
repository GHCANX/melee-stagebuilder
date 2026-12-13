// Inspection helpers for picking and porting stage slots.
using HSDRaw;
using HSDRaw.Common;
using HSDRaw.Common.Animation;
using HSDRaw.GX;
using HSDRaw.Melee.Gr;
using HSDRaw.Tools;

static class Dump
{
    public static void Stage(string path)
    {
        var f = new HSDRawFile(path);
        var mh = f["map_head"].Data as SBM_Map_Head ?? throw new Exception("no map_head");
        var groups = mh.ModelGroups.Array;
        for (int g = 0; g < groups.Length; g++)
        {
            var mg = groups[g];
            var tl = mg.RootNode?.TreeList;
            var links = mg.CollisionLinks?.Array ?? Array.Empty<SBM_Map_GOBJ_CollisionLink>();
            Console.WriteLine($"G[{g}] joints={tl?.Count ?? 0} links={links.Length} count={mg.CollisionLinkCount} anims={(mg.JointAnimations != null)} " +
                string.Join(" ", links.Select(l => $"[coll{l.CollisionIndex}->j{l.JOBJIndex}]")));
        }
        var cd = f["coll_data"].Data as SBM_Coll_Data;
        Console.WriteLine($"coll: verts={cd!.Vertices.Length} links={cd.Links.Length} groups={cd.LineGroups.Length}");
        for (int i = 0; i < cd.LineGroups.Length; i++)
        {
            var lg = cd.LineGroups[i];
            Console.WriteLine($"  LG[{i}] T{lg.TopLineIndex}x{lg.TopLineCount} B{lg.BottomLineIndex}x{lg.BottomLineCount} R{lg.RightLineIndex}x{lg.RightLineCount} L{lg.LeftLineIndex}x{lg.LeftLineCount} D{lg.DynamicLineIndex}x{lg.DynamicLineCount} v{lg.VertexStart}+{lg.VertexCount} ({lg.XMin:F0},{lg.YMin:F0})..({lg.XMax:F0},{lg.YMax:F0})");
        }
        for (int i = 0; i < (Environment.GetEnvironmentVariable("DUMP_ALL") != null ? cd.Links.Length : Math.Min(cd.Links.Length, 6)); i++)
        {
            var l = cd.Links[i];
            Console.WriteLine($"  link{i}: v{l.VertexIndex1}->v{l.VertexIndex2} ({cd.Vertices[l.VertexIndex1].X:F1},{cd.Vertices[l.VertexIndex1].Y:F1})->({cd.Vertices[l.VertexIndex2].X:F1},{cd.Vertices[l.VertexIndex2].Y:F1}) flag={l.CollisionFlag} prop={l.Flag} mat={l.Material} next={l.NextLine} prev={l.PreviousLine} nalt={l.NextLineAltGroup} palt={l.PreviousLineAltGroup}");
        }
        var gp = mh.GeneralPoints.Array[0];
        var jl = gp.JOBJReference.TreeList;
        foreach (var p in gp.Points)
            if (p.JOBJIndex < jl.Count) Console.WriteLine($"  pt {p.Type} ({jl[p.JOBJIndex].TX:F1},{jl[p.JOBJIndex].TY:F1})");
        var yp = f["yakumono_param"];
        Console.WriteLine($"yakumono_param: {yp?.Data._s.Length} bytes");
        var grp = f["grGroundParam"].Data as SBM_GroundParam;
        Console.WriteLine($"groundParam: scale={grp?.StageScale} fov={grp?.FieldOfView} camMin={grp?.CameraDistanceMin} camMax={grp?.CameraDistanceMax}");
    }

    // The stage as text, reading arrays by their count fields (as the game does), for comparing two bakes.
    public static void Deep(string path)
    {
        var f = new HSDRawFile(path);
        foreach (var r in f.Roots.OrderBy(r => r.Name)) Console.WriteLine($"root {r.Name}");
        var mh = (SBM_Map_Head)f["map_head"].Data;
        int ng = mh._s.GetInt32(0x0C);
        var groups = mh.ModelGroups.Array;
        string V(float x) => x.ToString("R");
        for (int g = 0; g < ng; g++)
        {
            var mg = groups[g];
            Console.WriteLine($"G[{g}] mat={mg.MaterialAnimations != null} shape={mg.ShapeAnimations != null} anims={mg.JointAnimations?.Array.Length} " +
                $"lights={mg.Lights?.Array.Length} cam={mg.Camera != null} fog={mg.Fog != null} loops={mg._s.GetReference<HSDAccessor>(0x28) != null} links={mg.CollisionLinkCount}");
            var links = mg.CollisionLinks?.Array ?? Array.Empty<SBM_Map_GOBJ_CollisionLink>();
            for (int k = 0; k < mg.CollisionLinkCount && k < links.Length; k++)
                Console.WriteLine($"  link {links[k].CollisionIndex}->{links[k].JOBJIndex}");
            if (mg.RootNode == null) continue;
            int ji = 0;
            foreach (var j in mg.RootNode.TreeList)
            {
                int nd = 0; string mats = "";
                for (var d = j.Dobj; d != null; d = d.Next, nd++)
                    mats += $" [{d.Mobj?.RenderFlags} {d.Mobj?.Textures?.ImageData?.Width} {d.Pobj != null}]";
                Console.WriteLine($"  j{ji++} {j.Flags} t=({V(j.TX)},{V(j.TY)},{V(j.TZ)}) r=({V(j.RX)},{V(j.RY)},{V(j.RZ)}) s=({V(j.SX)},{V(j.SY)},{V(j.SZ)}) dobjs={nd}{mats}");
            }
        }
        var gp = mh.GeneralPoints.Array[0];
        var jl = gp.JOBJReference.TreeList;
        int np = gp._s.GetInt32(0x08);
        Console.WriteLine($"points {np} joints {jl.Count}");
        for (int i = 0; i < np; i++)
        {
            var p = gp.Points[i];
            var j = jl[p.JOBJIndex];
            Console.WriteLine($"  pt {p.Type} j{p.JOBJIndex} ({V(j.TX)},{V(j.TY)},{V(j.TZ)})");
        }
        var cd = (SBM_Coll_Data)f["coll_data"].Data;
        Console.WriteLine($"coll verts={cd.Vertices.Length} lines={cd.Links.Length} groups={cd.LineGroups.Length}");
        foreach (var v in cd.Vertices) Console.WriteLine($"  v {V(v.X)} {V(v.Y)}");
        foreach (var l in cd.Links) Console.WriteLine($"  l {l.VertexIndex1} {l.VertexIndex2} {l.NextLine} {l.PreviousLine} {l.CollisionFlag} {l.Flag} {l.Material}");
        foreach (var lg in cd.LineGroups) Console.WriteLine($"  g {lg.TopLineIndex} {lg.TopLineCount} {lg.DynamicLineIndex} {lg.DynamicLineCount} {lg.VertexStart} {lg.VertexCount} {V(lg.XMin)} {V(lg.YMax)}");
        var bh = f["sb_behaviours"]?.Data._s.GetData();
        Console.WriteLine($"sb_behaviours {(bh == null ? "none" : Convert.ToHexString(bh.Take(36).ToArray()))}");
    }

    // Export every stage-select icon and stage-name image so their indices can be identified.
    public static void Sss(string usd, string outDir)
    {
        Directory.CreateDirectory(outDir);
        var f = new HSDRawFile(usd);
        var dt = f["MnSelectStageDataTable"].Data;
        foreach (var prop in new[] { "IconDoubleMatAnimJoint", "IconSpecialMatAnimJoint", "IconLargeMatAnimJoint" })
        {
            var root = (HSD_MatAnimJoint)dt.GetType().GetProperty(prop)!.GetValue(dt)!;
            int ji = 0;
            foreach (var j in root.TreeList)
            {
                int mi = 0;
                for (var ma = j.MaterialAnimation; ma != null; ma = ma.Next, mi++)
                {
                    var ta = ma.TextureAnimation;
                    if (ta == null) continue;
                    var tluts = ta.TlutBuffers;
                    for (int i = 0; i < ta.ImageCount; i++)
                    {
                        var t = new HSD_TOBJ { ImageData = ta.ImageBuffers[i].Data, TlutData = tluts != null && i < tluts.Length ? tluts[i].Data : null };
                        Save(t, Path.Combine(outDir, $"{prop.Substring(4, 3)}_j{ji:D2}_m{mi}_{i:D2}_{t.ImageData.Width}x{t.ImageData.Height}.png"));
                    }
                }
                ji++;
            }
        }
        var pName = (HSD_MatAnimJoint)dt.GetType().GetProperty("StageNameMatAnimJoint")!.GetValue(dt)!;
        var tn = pName.Child.Child.MaterialAnimation.TextureAnimation;
        for (int i = 0; i < tn.ImageCount; i++)
            Save(new HSD_TOBJ { ImageData = tn.ImageBuffers[i].Data }, Path.Combine(outDir, $"name_{i:D2}.png"));
    }

    // Print a map group's joint animation keys (translation / rotation tracks) to port a vanilla path.
    public static void Anim(string path, int group)
    {
        var f = new HSDRawFile(path);
        var mh = f["map_head"].Data as SBM_Map_Head ?? throw new Exception("no map_head");
        var mg = mh.ModelGroups.Array[group];
        var anims = mg.JointAnimations?.Array ?? Array.Empty<HSD_AnimJoint>();
        for (int a = 0; a < anims.Length; a++)
        {
            int ji = 0;
            foreach (var aj in anims[a].TreeList)
            {
                var jo = mg.RootNode.TreeList[ji];
                if (jo.Spline != null)
                {
                    var sp = jo.Spline;
                    foreach (var pr in sp.GetType().GetProperties())
                    {
                        object? v = null; try { v = pr.GetValue(sp); } catch { }
                        if (v is System.Collections.IEnumerable en && v is not string)
                            Console.WriteLine($"  {pr.Name}: " + string.Join(" ", en.Cast<object>().Select(o => o is HSD_Vector3 q ? $"({q.X:F1},{q.Y:F1},{q.Z:F1})" : o?.ToString())));
                        else Console.WriteLine($"  {pr.Name}: {v}");
                    }
                    Console.WriteLine($"  jobj at ({jo.TX:F1},{jo.TY:F1}) flags={jo.Flags}");
                }
                if (aj.AOBJ != null)
                {
                    Console.WriteLine($"anim{a} j{ji}: endFrame={aj.AOBJ.EndFrame} flags={aj.AOBJ.Flags}");
                    foreach (var fd in aj.AOBJ.FObjDesc.List)
                    {
                        var keys = fd.GetDecodedKeys();
                        Console.WriteLine($"  {fd.JointTrackType}: " + string.Join(" ", keys.Select(k => $"{k.Frame:F0}:{k.Value:F1}({k.InterpolationType})")));
                    }
                }
                ji++;
            }
        }
    }

    static void Save(HSD_TOBJ t, string path)
    {
        var bgra = t.GetDecodedImageData();
        int w = t.ImageData.Width, h = t.ImageData.Height;
        // write PPM-ish raw for python to convert: header w h then BGRA
        using var fs = File.Create(path + ".bgra");
        fs.Write(BitConverter.GetBytes(w)); fs.Write(BitConverter.GetBytes(h)); fs.Write(bgra);
    }
}

// roles <stage.dat>: what each map group of a retail stage holds, as numbers only (no game data is printed), to
// tell a stage's backdrop from its platforms when adding a Stage Builder host: joints, meshes (DObjs), the world
// box of the meshes' vertices (joint transforms applied, animations at rest), textures and their size, collision
// links (and those collision groups' boxes), and the animation kinds. Also the collision groups and the points.
static class Roles
{
    static System.Numerics.Matrix4x4 Local(HSD_JOBJ j) =>
        System.Numerics.Matrix4x4.CreateScale(j.SX, j.SY, j.SZ) *
        System.Numerics.Matrix4x4.CreateRotationX(j.RX) * System.Numerics.Matrix4x4.CreateRotationY(j.RY) *
        System.Numerics.Matrix4x4.CreateRotationZ(j.RZ) *
        System.Numerics.Matrix4x4.CreateTranslation(j.TX, j.TY, j.TZ);

    public static void Run(string path)
    {
        var f = new HSDRawFile(path);
        Console.WriteLine($"file {Path.GetFileName(path)}: roots {string.Join(", ", f.Roots.Select(r => r.Name))}");
        var mh = f["map_head"].Data as SBM_Map_Head ?? throw new Exception("no map_head");
        var cd = f["coll_data"]?.Data as SBM_Coll_Data;
        int ng = mh._s.GetInt32(0x0C);
        var groups = mh.ModelGroups.Array;
        for (int g = 0; g < ng && g < groups.Length; g++)
        {
            var mg = groups[g];
            if (mg.RootNode == null) { Console.WriteLine($"G[{g}] no joint"); continue; }
            int joints = 0, dobjs = 0, pobjs = 0, verts = 0, texBytes = 0, hidden = 0;
            var texSizes = new HashSet<string>();
            float x0 = float.MaxValue, y0 = float.MaxValue, z0 = float.MaxValue, x1 = float.MinValue, y1 = float.MinValue, z1 = float.MinValue;
            void Walk(HSD_JOBJ j, System.Numerics.Matrix4x4 parent)
            {
                for (; j != null; j = j.Next)
                {
                    joints++;
                    if ((j.Flags & JOBJ_FLAG.HIDDEN) != 0) hidden++;
                    var world = Local(j) * parent;
                    if ((j.Flags & (JOBJ_FLAG.PTCL | JOBJ_FLAG.SPLINE)) == 0)
                    {
                        for (var d = j.Dobj; d != null; d = d.Next)
                        {
                            dobjs++;
                            var t = d.Mobj?.Textures;
                            for (; t != null; t = t.Next)
                            {
                                if (t.ImageData != null && texSizes.Add($"{t.ImageData.Width}x{t.ImageData.Height}"))
                                    texBytes += t.ImageData.ImageData?.Length ?? 0;
                            }
                            for (var p = d.Pobj; p != null; p = p.Next)
                            {
                                pobjs++;
                                try
                                {
                                    foreach (var v in GX_VertexAccessor.GetDecodedVertices(p.ToDisplayList(), p))
                                    {
                                        var w = System.Numerics.Vector3.Transform(new System.Numerics.Vector3(v.POS.X, v.POS.Y, v.POS.Z), world);
                                        verts++;
                                        x0 = Math.Min(x0, w.X); y0 = Math.Min(y0, w.Y); z0 = Math.Min(z0, w.Z);
                                        x1 = Math.Max(x1, w.X); y1 = Math.Max(y1, w.Y); z1 = Math.Max(z1, w.Z);
                                    }
                                }
                                catch (Exception) { /* skinned or unusual POBJ: counted, not boxed */ }
                            }
                        }
                    }
                    if (j.Child != null) Walk(j.Child, world);
                }
            }
            Walk(mg.RootNode, System.Numerics.Matrix4x4.Identity);
            var links = mg.CollisionLinks?.Array ?? Array.Empty<SBM_Map_GOBJ_CollisionLink>();
            int nl = Math.Min(mg.CollisionLinkCount, links.Length);
            string box = verts > 0 ? $"x {x0:F0}..{x1:F0} y {y0:F0}..{y1:F0} z {z0:F0}..{z1:F0}" : "no vertices";
            Console.WriteLine($"G[{g}] joints={joints} hidden={hidden} dobjs={dobjs} pobjs={pobjs} verts={verts} {box}");
            Console.WriteLine($"      textures={texSizes.Count} ({string.Join(" ", texSizes.Take(8))}{(texSizes.Count > 8 ? " ..." : "")}) {texBytes / 1024} KB" +
                $" jointanims={mg.JointAnimations?.Array.Length ?? 0} matanims={mg.MaterialAnimations != null} shapeanims={mg.ShapeAnimations != null}" +
                $" lights={mg.Lights?.Array.Length ?? 0} camera={mg.Camera != null} fog={mg.Fog != null}");
            if (nl > 0)
                Console.WriteLine($"      links {nl}: " + string.Join(" ", links.Take(Math.Min(nl, 8)).Select(l =>
                {
                    string b = "";
                    if (cd?.LineGroups != null && l.CollisionIndex < cd.LineGroups.Length)
                    {
                        var lg = cd.LineGroups[l.CollisionIndex];
                        b = $"({lg.XMin:F0},{lg.YMin:F0})..({lg.XMax:F0},{lg.YMax:F0})";
                    }
                    return $"coll{l.CollisionIndex}->j{l.JOBJIndex}{b}";
                })) + (nl > 8 ? " ..." : ""));
        }
        if (cd != null)
        {
            Console.WriteLine($"coll: verts={cd.Vertices?.Length ?? 0} lines={cd.Links?.Length ?? 0} groups={cd.LineGroups?.Length ?? 0} " +
                $"top {cd._s.GetInt16(0x10)}+{cd._s.GetInt16(0x12)} bottom {cd._s.GetInt16(0x14)}+{cd._s.GetInt16(0x16)} " +
                $"right {cd._s.GetInt16(0x18)}+{cd._s.GetInt16(0x1A)} left {cd._s.GetInt16(0x1C)}+{cd._s.GetInt16(0x1E)} " +
                $"dynamic {cd._s.GetInt16(0x20)}+{cd._s.GetInt16(0x22)}");
            for (int i = 0; i < (cd.LineGroups?.Length ?? 0); i++)
            {
                var lg = cd.LineGroups[i];
                Console.WriteLine($"  LG[{i}] T{lg.TopLineCount} B{lg.BottomLineCount} R{lg.RightLineCount} L{lg.LeftLineCount} D{lg.DynamicLineCount} ({lg.XMin:F0},{lg.YMin:F0})..({lg.XMax:F0},{lg.YMax:F0})");
            }
        }
        foreach (var gp in mh.GeneralPoints?.Array ?? Array.Empty<SBM_GeneralPoints>())
        {
            var jl = gp.JOBJReference?.TreeList;
            if (jl == null || gp.Points == null) continue;
            foreach (var p in gp.Points)
                if (p.JOBJIndex < jl.Count) Console.WriteLine($"  pt {p.Type} ({jl[p.JOBJIndex].TX:F1},{jl[p.JOBJIndex].TY:F1})");
        }
    }

    // roles-joints <stage.dat> <group>: one line per joint of a map group: its index (as collision links and the
    // game count them), flags, DObjs, the world box of its own meshes, and its textures' public symbol names.
    public static void Joints(string path, int group)
    {
        var f = new HSDRawFile(path);
        var names = new Dictionary<HSDStruct, string>();
        foreach (var r in f.Roots)
            if (r.Data?._s != null && !names.ContainsKey(r.Data._s)) names[r.Data._s] = r.Name;
        var mh = f["map_head"].Data as SBM_Map_Head ?? throw new Exception("no map_head");
        var mg = mh.ModelGroups.Array[group];
        int index = 0;
        void Walk(HSD_JOBJ j, System.Numerics.Matrix4x4 parent, int depth)
        {
            for (; j != null; j = j.Next)
            {
                var world = Local(j) * parent;
                int dobjs = 0, verts = 0;
                float x0 = float.MaxValue, y0 = float.MaxValue, z0 = float.MaxValue, x1 = float.MinValue, y1 = float.MinValue, z1 = float.MinValue;
                var tex = new SortedSet<string>();
                if ((j.Flags & (JOBJ_FLAG.PTCL | JOBJ_FLAG.SPLINE)) == 0)
                    for (var d = j.Dobj; d != null; d = d.Next)
                    {
                        dobjs++;
                        for (var t = d.Mobj?.Textures; t != null; t = t.Next)
                        {
                            var raw = t.ImageData?._s.GetReference<HSDAccessor>(0x00)?._s;
                            string n = raw != null && names.TryGetValue(raw, out var nm) ? nm : "?";
                            tex.Add(n.Replace("_image", ""));
                        }
                        for (var p = d.Pobj; p != null; p = p.Next)
                        {
                            try
                            {
                                foreach (var v in GX_VertexAccessor.GetDecodedVertices(p.ToDisplayList(), p))
                                {
                                    var w = System.Numerics.Vector3.Transform(new System.Numerics.Vector3(v.POS.X, v.POS.Y, v.POS.Z), world);
                                    verts++;
                                    x0 = Math.Min(x0, w.X); y0 = Math.Min(y0, w.Y); z0 = Math.Min(z0, w.Z);
                                    x1 = Math.Max(x1, w.X); y1 = Math.Max(y1, w.Y); z1 = Math.Max(z1, w.Z);
                                }
                            }
                            catch (Exception) { }
                        }
                    }
                string box = verts > 0 ? $"x {x0:F0}..{x1:F0} y {y0:F0}..{y1:F0} z {z0:F0}..{z1:F0}" : "";
                Console.WriteLine($"{new string(' ', depth)}j{index} {((j.Flags & JOBJ_FLAG.HIDDEN) != 0 ? "hidden " : "")}t=({j.TX:F0},{j.TY:F0},{j.TZ:F0})" +
                    (dobjs > 0 ? $" dobjs={dobjs} verts={verts} {box} tex {string.Join(" ", tex)}" : ""));
                index++;
                if (j.Child != null) Walk(j.Child, world, depth + 1);
            }
        }
        if (mg.RootNode != null) Walk(mg.RootNode, System.Numerics.Matrix4x4.Identity, 0);
    }
}
