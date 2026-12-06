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
