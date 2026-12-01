// Shared pieces for the "takeover" physics stages (Crumble Tiles, Seesaw, Portal Gap, Topple
// Towers, Barrel Roll): each one takes a vanilla slot's main map group (the one carrying the light
// set) for its whole arena, keeps the slot's pure-background groups, and empties every other group.
// The matching main.dol side (callback table rewrites, init code, stub) is engine/
// takeover.py.
using HSDRaw;
using HSDRaw.Common;
using HSDRaw.Common.Animation;
using HSDRaw.GX;
using HSDRaw.Melee.Gr;
using HSDRaw.Tools;
using OpenTK.Mathematics;

static class Takeover
{
    // One empty, hidden joint (with an empty animation tree) in place of a vanilla group's model.
    public static void EmptyGroup(SBM_Map_GOBJ mg)
    {
        var root = Kit.MakeJOBJ(0f, 0f, 0f);
        root.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.HIDDEN;
        var g = new SBM_Map_GOBJ { RootNode = root };
        var anims = new HSDNullPointerArrayAccessor<HSD_AnimJoint>();
        anims.Add(Kit.EmptyAnimTree(root));
        g.JointAnimations = anims;
        Kit.ReplaceModel(mg, g);
    }

    // Replace the main group's model and collision links; groups listed in keep stay vanilla, the rest
    // become one empty joint.
    public static void Apply(SBM_Map_Head mh, int main, SBM_Map_GOBJ arena, int[] keep)
    {
        var mgs = mh.ModelGroups.Array;
        for (int g = 0; g < mgs.Length; g++)
        {
            if (g == main) Kit.ReplaceModel(mgs[g], arena);
            else if (!keep.Contains(g)) EmptyGroup(mgs[g]);
        }
        mh.ModelGroups.Array = mgs;
    }

    // Collision links: collision group k -> joint jointOf[k] of the main group.
    public static void Links(SBM_Map_GOBJ g, IEnumerable<(int coll, int joint)> links)
    {
        if (!links.Any()) { g.CollisionLinks = null; g.CollisionLinkCount = 0; return; }
        var cl = new HSDArrayAccessor<SBM_Map_GOBJ_CollisionLink>();
        cl.Array = links.Select(l => new SBM_Map_GOBJ_CollisionLink
        { CollisionIndex = (short)l.coll, UnknownIndex = -1, JOBJIndex = (short)l.joint }).ToArray();
        g.CollisionLinks = cl;
        g.CollisionLinkCount = cl.Array.Length;
    }

    // Write the yakumono_param block: vanilla head (first tbOff bytes), the stage's parameter
    // block (filled by fill), the code at codeOff. Returns nothing; replaces the struct in place.
    public static void Yakumono(HSDRawFile file, string blobPath, int tbOff, int codeOff, int tbLimit, Action<byte[]> fill)
    {
        var yp = file["yakumono_param"].Data;
        byte[] old = yp._s.GetData();
        byte[] code = File.ReadAllBytes(blobPath);
        byte[] b = new byte[(codeOff + code.Length + 31) & ~31];
        Buffer.BlockCopy(old, 0, b, 0, Math.Min(old.Length, tbOff));
        fill(b);
        Buffer.BlockCopy(code, 0, b, codeOff, code.Length);
        yp._s = new HSDStruct(b);
        if (tbLimit > codeOff) throw new Exception("parameter block overlaps the code");
    }

    public static void Finish(HSDRawFile file, string outPath)
    {
        file.Save(outPath);
        Kit.SortRelocTable(outPath);
        Console.WriteLine($"Saved {outPath}: {new FileInfo(outPath).Length:N0} bytes");
    }

    // Collision line helper (same link conventions as RopeBridge.cs: NextLine/NextLineAltGroup = the
    // line ending where this one starts, PreviousLine/PreviousLineAltGroup = the line starting where
    // it ends; the AltGroup pair is only followed while that line has collision).
    public static SBM_CollLine Line(int a, int c, CollPhysics p, CollProperty prop, CollMaterial m,
                                    int next = -1, int prev = -1, int nextAlt = -1, int prevAlt = -1) => new SBM_CollLine
    {
        VertexIndex1 = (short)a, VertexIndex2 = (short)c, CollisionFlag = p, Flag = prop, Material = m,
        NextLine = (short)next, PreviousLine = (short)prev, NextLineAltGroup = (short)nextAlt, PreviousLineAltGroup = (short)prevAlt,
    };

    // Flat, evenly lit mesh (ambient 3/4 of diffuse) - for glowing pieces the physics tints.
    public static HSD_JOBJ Flat(POBJ_Generator gen, List<GX_Vertex> tris, HSD_TOBJ tex, byte r, byte g, byte b)
    {
        var j = Kit.MakeMeshJOBJ(gen, tris, tex, 1f, 1f, specular: false);
        var m = j.Dobj.Mobj.Material;
        m.AmbientColor = System.Drawing.Color.FromArgb(255, r * 3 / 4, g * 3 / 4, b * 3 / 4);
        m.DiffuseColor = System.Drawing.Color.FromArgb(255, r, g, b);
        return j;
    }

    public static HSD_TOBJ White() => Kit.MakeCheckerTexture(8, 8, 255, 255, 255, 255, 255, 255);

    // Annulus facing the camera (+z) around (0,0), split into n segments with gaps between them.
    public static void Ring(List<GX_Vertex> tris, float rin, float rout, float z, int n, float gapDeg, int skipEvery = 0)
    {
        double step = 2 * Math.PI / n, gap = gapDeg * Math.PI / 180;
        for (int i = 0; i < n; i++)
        {
            if (skipEvery > 0 && i % skipEvery == skipEvery - 1) continue;
            double a0 = Math.PI / 2 - i * step - gap / 2, a1 = Math.PI / 2 - (i + 1) * step + gap / 2;
            (float, float, float) P(double a, float r) => ((float)(r * Math.Cos(a)), (float)(r * Math.Sin(a)), z);
            Kit.AddQuad(tris, P(a0, rin), P(a1, rin), P(a1, rout), P(a0, rout), (0, 0, 1));
        }
    }

    // A far backdrop: one big camera-facing quad with a vertical gradient, plus optional dark
    // silhouette boxes along its bottom edge.
    public static HSD_JOBJ Backdrop(POBJ_Generator gen, float x0, float x1, float y0, float y1, float z,
                                    byte r1, byte g1, byte b1, byte r2, byte g2, byte b2)
    {
        var tris = new List<GX_Vertex>();
        Kit.AddQuad(tris, (x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z), (0, 0, 1));
        return Flat(gen, tris, Kit.MakeGradientTexture(32, 128, r1, g1, b1, r2, g2, b2), 255, 255, 255);
    }

    // Seven-segment masks for 0..9 (bit 0..6 = segments a..g); stages copy these into their parameter
    // block for showCounter (takeover.h).
    public static readonly byte[] Seg7 = { 0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F };

    // A seven-segment number display facing the camera, centred on (x, y, z): one joint whose children
    // are nDigits digits (most significant first, segments a top, b upper right, c lower right,
    // d bottom, e lower left, f upper left, g middle), then - if dotAfter >= 0 - a decimal point after
    // digit dotAfter. Every segment is its own joint so the physics (showCounter) can hide it.
    public static HSD_JOBJ Counter(POBJ_Generator gen, float x, float y, float z, int nDigits, int dotAfter,
                                   float h, float w, float t, byte r, byte g, byte b, CounterMeshes? meshes = null)
    {
        if (meshes != null) return CounterShared(meshes, x, y, z, nDigits, dotAfter);
        var white = White();
        float hw = w / 2, hh = h / 2, ht = t / 2, gap = w * 0.4f, dotW = t * 1.4f;
        float total = nDigits * w + (nDigits - 1) * gap + (dotAfter >= 0 ? dotW + gap : 0f);
        var kids = new List<HSD_JOBJ>();
        void Bar(List<GX_Vertex> tr, float x0, float y0, float x1, float y1) =>
            Kit.AddQuad(tr, (x0, y0, 0f), (x1, y0, 0f), (x1, y1, 0f), (x0, y1, 0f), (0, 0, 1));
        float cur = -total / 2;
        var segs = new (float x0, float y0, float x1, float y1)[]
        {
            (-hw + ht, hh - ht, hw - ht, hh + ht), (hw - ht, ht, hw + ht, hh - ht), (hw - ht, -hh + ht, hw + ht, -ht),
            (-hw + ht, -hh - ht, hw - ht, -hh + ht), (-hw - ht, -hh + ht, -hw + ht, -ht), (-hw - ht, ht, -hw + ht, hh - ht),
            (-hw + ht, -ht, hw - ht, ht),
        };
        float dotX = 0f;
        for (int d = 0; d < nDigits; d++)
        {
            float cx = cur + hw;
            foreach (var sg in segs)
            {
                var tr = new List<GX_Vertex>();
                Bar(tr, cx + sg.x0, sg.y0, cx + sg.x1, sg.y1);
                kids.Add(Flat(gen, tr, white, r, g, b));
            }
            cur += w + gap;
            if (d == dotAfter) { dotX = cur + dotW / 2; cur += dotW + gap; }
        }
        if (dotAfter >= 0)
        {
            var tr = new List<GX_Vertex>();
            Bar(tr, dotX - dotW / 2, -hh - ht, dotX + dotW / 2, -hh - ht + dotW);
            kids.Add(Flat(gen, tr, white, r, g, b));
        }
        var root = Kit.MakeJOBJ(x, y, z);
        // The stage renderer (0x801C5B90) only descends into joints flagged ROOT_OPA - so must be any
        // joint a caller puts the counter under.
        root.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.ROOT_OPA;
        for (int i = 0; i < kids.Count; i++)
        {
            if (i == 0) root.Child = kids[0]; else kids[i - 1].Next = kids[i];
        }
        return root;
    }

    // Compact counters: every segment joint of every counter built with the same CounterMeshes shares one
    // of three meshes (horizontal bar, vertical bar, dot) and is placed by its own translation, so a
    // segment costs a JOBJ instead of a whole mesh. The material is shared too, so tintCounter on one
    // counter may tint them all - use it only for counters that keep a single colour.
    public sealed class CounterMeshes
    {
        public float H, W, T;
        public HSD_DOBJ Hor = null!, Ver = null!, Dot = null!;
        public JOBJ_FLAG Flags;
    }

    public static CounterMeshes CounterParts(POBJ_Generator gen, float h, float w, float t, byte r, byte g, byte b)
    {
        var white = White();
        float dotW = t * 1.4f;
        HSD_JOBJ Bar(float bw, float bh)
        {
            var tr = new List<GX_Vertex>();
            Kit.AddQuad(tr, (-bw / 2, -bh / 2, 0f), (bw / 2, -bh / 2, 0f), (bw / 2, bh / 2, 0f), (-bw / 2, bh / 2, 0f), (0, 0, 1));
            return Flat(gen, tr, white, r, g, b);
        }
        var hor = Bar(w - t, t);
        return new CounterMeshes
        {
            H = h, W = w, T = t, Hor = hor.Dobj, Ver = Bar(t, h / 2 - t).Dobj, Dot = Bar(dotW, dotW).Dobj, Flags = hor.Flags,
        };
    }

    static HSD_JOBJ CounterShared(CounterMeshes m, float x, float y, float z, int nDigits, int dotAfter)
    {
        float hw = m.W / 2, hh = m.H / 2, ht = m.T / 2, gap = m.W * 0.4f, dotW = m.T * 1.4f;
        float total = nDigits * m.W + (nDigits - 1) * gap + (dotAfter >= 0 ? dotW + gap : 0f);
        float vy = hh / 2;                                           // vertical bars span ht..hh-ht
        // a, b, c, d, e, f, g (same order and placement as Counter's bars)
        var segs = new (bool hor, float cx, float cy)[]
        {
            (true, 0f, hh), (false, hw, vy), (false, hw, -vy), (true, 0f, -hh), (false, -hw, -vy), (false, -hw, vy), (true, 0f, 0f),
        };
        var kids = new List<HSD_JOBJ>();
        HSD_JOBJ Seg(HSD_DOBJ d, float sx, float sy)
        {
            var j = Kit.MakeJOBJ(sx, sy, 0f);
            j.Dobj = d; j.Flags = m.Flags;
            return j;
        }
        float cur = -total / 2, dotX = 0f;
        for (int d = 0; d < nDigits; d++)
        {
            float cx = cur + hw;
            foreach (var sg in segs) kids.Add(Seg(sg.hor ? m.Hor : m.Ver, cx + sg.cx, sg.cy));
            cur += m.W + gap;
            if (d == dotAfter) { dotX = cur + dotW / 2; cur += dotW + gap; }
        }
        if (dotAfter >= 0) kids.Add(Seg(m.Dot, dotX, -hh - ht + dotW / 2));
        var root = Kit.MakeJOBJ(x, y, z);
        root.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.ROOT_OPA;     // see Counter
        for (int i = 0; i < kids.Count; i++)
        {
            if (i == 0) root.Child = kids[0]; else kids[i - 1].Next = kids[i];
        }
        return root;
    }

    // Chain joints as siblings under root (in order); returns root.
    public static HSD_JOBJ Root(params HSD_JOBJ[] kids)
    {
        var root = Kit.MakeJOBJ(0f, 0f, 0f);
        root.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.ROOT_OPA;
        for (int i = 0; i < kids.Length; i++)
        {
            if (i == 0) root.Child = kids[0]; else kids[i - 1].Next = kids[i];
        }
        return root;
    }

    public static SBM_Map_GOBJ Group(HSD_JOBJ root, IEnumerable<(int coll, int joint)> links)
    {
        var g = new SBM_Map_GOBJ { RootNode = root };
        var anims = new HSDNullPointerArrayAccessor<HSD_AnimJoint>();
        anims.Add(Kit.EmptyAnimTree(root));
        g.JointAnimations = anims;
        Links(g, links);
        return g;
    }

    // Inspection: per map group, joint count, callbacks-relevant info and the world-space bounding box
    // of its meshes (approximate: SRT hierarchy only), to tell backdrops from foreground pieces.
    public static void Bounds(string path)
    {
        var f = new HSDRawFile(path);
        var mh = f["map_head"].Data as SBM_Map_Head ?? throw new Exception("no map_head");
        var groups = mh.ModelGroups.Array;
        for (int g = 0; g < groups.Length; g++)
        {
            var root = groups[g].RootNode;
            float[] lo = { float.MaxValue, float.MaxValue, float.MaxValue }, hi = { float.MinValue, float.MinValue, float.MinValue };
            int verts = 0, dobjs = 0;
            void Walk(HSD_JOBJ? j, Matrix4 parent)
            {
                for (; j != null; j = j.Next)
                {
                    var local = Matrix4.CreateScale(j.SX, j.SY, j.SZ) * Matrix4.CreateRotationX(j.RX) * Matrix4.CreateRotationY(j.RY)
                              * Matrix4.CreateRotationZ(j.RZ) * Matrix4.CreateTranslation(j.TX, j.TY, j.TZ);
                    var world = local * parent;
                    if (j.Dobj != null)
                        foreach (var d in j.Dobj.List)
                        {
                            dobjs++;
                            if (d.Pobj == null) continue;
                            foreach (var p in d.Pobj.List)
                            {
                                GX_Vertex[] vs;
                                try { vs = GX_VertexAccessor.GetDecodedVertices(p.ToDisplayList(), p); } catch { continue; }
                                foreach (var v in vs)
                                {
                                    var w = new Vector4(v.POS.X, v.POS.Y, v.POS.Z, 1f) * world;
                                    float[] c = { w.X, w.Y, w.Z };
                                    for (int i = 0; i < 3; i++) { lo[i] = Math.Min(lo[i], c[i]); hi[i] = Math.Max(hi[i], c[i]); }
                                    verts++;
                                }
                            }
                        }
                    Walk(j.Child, world);
                }
            }
            Walk(root, Matrix4.Identity);
            string box = verts > 0 ? $"x {lo[0]:F0}..{hi[0]:F0} y {lo[1]:F0}..{hi[1]:F0} z {lo[2]:F0}..{hi[2]:F0}" : "no meshes";
            Console.WriteLine($"G[{g}] joints={root?.TreeList.Count ?? 0} dobjs={dobjs} verts={verts} {box} links={groups[g].CollisionLinkCount} rootFlags={root?.Flags}");
        }
    }
}

// Collision assembled per group, then sorted the way the engine wants it: lines by type (top, bottom,
// right wall, left wall) and, within a type, by group, so each group's lines of one type are
// contiguous; vertices by group. Line links are given as LDef references and remapped.
class CollBuilder
{
    public class LDef
    {
        public int G, V1, V2; public CollPhysics P; public CollProperty Prop; public CollMaterial M;
        public LDef? Next, Prev, NextAlt, PrevAlt;   // Next* = line ending where this starts, Prev* = line starting where this ends
    }
    readonly List<(int g, float x, float y)> verts = new();
    readonly List<LDef> lines = new();
    int groups;

    public int Group() => groups++;
    public int Groups => groups;
    public int V(int g, float x, float y) { verts.Add((g, x, y)); return verts.Count - 1; }
    public LDef L(int g, int v1, int v2, CollPhysics p, CollProperty prop = CollProperty.None, CollMaterial m = CollMaterial.Basic)
    {
        var l = new LDef { G = g, V1 = v1, V2 = v2, P = p, Prop = prop, M = m };
        lines.Add(l);
        return l;
    }

    public record BoxLines(LDef Top, LDef Right, LDef Bottom, LDef Left);

    // A solid box: top (x0->x1), right wall, bottom, left wall, linked round the outline.
    public BoxLines Box(int g, float x0, float x1, float y0, float y1, CollProperty topProp, CollMaterial topMat, CollMaterial sideMat)
    {
        int tl = V(g, x0, y1), tr = V(g, x1, y1), br = V(g, x1, y0), bl = V(g, x0, y0);
        var top = L(g, tl, tr, CollPhysics.Top, topProp, topMat);
        var right = L(g, tr, br, CollPhysics.Right, CollProperty.None, sideMat);
        var bottom = L(g, br, bl, CollPhysics.Bottom, CollProperty.None, sideMat);
        var left = L(g, bl, tl, CollPhysics.Left, CollProperty.None, sideMat);
        top.Next = left; top.Prev = right;
        right.Next = top; right.Prev = bottom;
        bottom.Next = right; bottom.Prev = left;
        left.Next = bottom; left.Prev = top;
        return new BoxLines(top, right, bottom, left);
    }

    // A dummy group: one tiny floor far below every blast zone (for collision group indices a slot's
    // vanilla code switches off by number).
    public int Dummy()
    {
        int g = Group();
        L(g, V(g, -1f, -9000f - 10f * g), V(g, 1f, -9000f - 10f * g), CollPhysics.Top);
        return g;
    }

    public SBM_Coll_Data Build(float margin = 4f)
    {
        CollPhysics[] order = { CollPhysics.Top, CollPhysics.Bottom, CollPhysics.Right, CollPhysics.Left };
        var vOrder = Enumerable.Range(0, verts.Count).OrderBy(i => verts[i].g).ThenBy(i => i).ToList();
        var vMap = new int[verts.Count];
        for (int i = 0; i < vOrder.Count; i++) vMap[vOrder[i]] = i;
        var lOrder = lines.Select((l, i) => (l, i)).OrderBy(t => Array.IndexOf(order, t.l.P)).ThenBy(t => t.l.G).ThenBy(t => t.i)
                          .Select(t => t.l).ToList();
        var lMap = new Dictionary<LDef, int>();
        for (int i = 0; i < lOrder.Count; i++) lMap[lOrder[i]] = i;
        short Ix(LDef? l) => l == null ? (short)-1 : (short)lMap[l];
        var outLines = lOrder.Select(l => new SBM_CollLine
        {
            VertexIndex1 = (short)vMap[l.V1], VertexIndex2 = (short)vMap[l.V2], CollisionFlag = l.P, Flag = l.Prop, Material = l.M,
            NextLine = Ix(l.Next), PreviousLine = Ix(l.Prev), NextLineAltGroup = Ix(l.NextAlt), PreviousLineAltGroup = Ix(l.PrevAlt),
        }).ToArray();
        foreach (var l in lines)
            if (verts[l.V1].g != l.G || verts[l.V2].g != l.G) throw new Exception("line uses another group's vertex");

        var outGroups = new List<SBM_CollLineGroup>();
        for (int g = 0; g < groups; g++)
        {
            var grp = new SBM_CollLineGroup { DynamicLineIndex = -1 };
            (short idx, short cnt) Range(CollPhysics p)
            {
                var ix = lOrder.Select((l, i) => (l, i)).Where(t => t.l.G == g && t.l.P == p).Select(t => t.i).ToList();
                return ix.Count == 0 ? ((short)0, (short)0) : ((short)ix[0], (short)ix.Count);
            }
            (grp.TopLineIndex, grp.TopLineCount) = Range(CollPhysics.Top);
            (grp.BottomLineIndex, grp.BottomLineCount) = Range(CollPhysics.Bottom);
            (grp.RightLineIndex, grp.RightLineCount) = Range(CollPhysics.Right);
            (grp.LeftLineIndex, grp.LeftLineCount) = Range(CollPhysics.Left);
            var gv = vOrder.Select((vi, i) => (vi, i)).Where(t => verts[t.vi].g == g).ToList();
            if (gv.Count == 0) throw new Exception($"collision group {g} has no vertices");
            grp.VertexStart = (short)gv[0].i; grp.VertexCount = (short)gv.Count;
            grp.XMin = gv.Min(t => verts[t.vi].x) - margin; grp.XMax = gv.Max(t => verts[t.vi].x) + margin;
            grp.YMin = gv.Min(t => verts[t.vi].y) - margin; grp.YMax = gv.Max(t => verts[t.vi].y) + margin;
            outGroups.Add(grp);
        }
        int Count(CollPhysics p) => lOrder.Count(l => l.P == p);
        int Off(CollPhysics p) { int i = lOrder.FindIndex(l => l.P == p); return i; }
        short O(CollPhysics p) => (short)(Count(p) == 0 ? -1 : Off(p));
        return new SBM_Coll_Data
        {
            Vertices = vOrder.Select(i => new SBM_CollVertex { X = verts[i].x, Y = verts[i].y }).ToArray(),
            Links = outLines,
            LineGroups = outGroups.ToArray(),
            TopLinksOffset = O(CollPhysics.Top), TopLinksCount = (short)Count(CollPhysics.Top),
            BottomLinksOffset = O(CollPhysics.Bottom), BottomLinksCount = (short)Count(CollPhysics.Bottom),
            RightLinksOffset = O(CollPhysics.Right), RightLinksCount = (short)Count(CollPhysics.Right),
            LeftLinksOffset = O(CollPhysics.Left), LeftLinksCount = (short)Count(CollPhysics.Left),
            DynamicLinksOffset = -1, DynamicLinksCount = 0,
        };
    }
}
