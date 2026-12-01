// Stage Builder "Canvas" engine on the Mute City slot (GrMc.dat), a takeover stage (Takeover.cs,
// engine/takeover.py): main group G[30] (vanilla: the city, the track and its cars'
// splines) is the whole canvas; G[0] (animation-only joints) and G[38] (the "car coming" HUD model,
// loaded by Mute City's OnLoad through un_802FD8C4) stay vanilla; every other group becomes one empty
// joint. Plan: docs/stage_builder.md. Runtime: engine/canvas.c.
//
// Nothing in this file depends on the stage being built: the layout comes from a StageDoc
// (stagebuilder/stagedoc.py, 4096 bytes) copied verbatim into yakumono_param at DocOff, and the
// blob lays out the pools from it every frame. So two builds differing only in their doc differ only
// in those 4096 bytes (what the export template relies on).
//
// Main group joints (DFS index; index 0 is the root):
//   1 + 5s          shape slot s (s = 0..47): four DObjs, one per kind (box, wedge, 16-gon, slab); the
//                   blob hides all but the slot's kind (DOBJ_HIDDEN) and writes the joint's user matrix
//                   (translate, rotate, scale w x h); each DObj has its own MObj/TObj (tint, texture)
//   2 + 5s + k      kind k's collision joint of slot s (no mesh): collision group 4s + k is linked to it;
//                   shown with the slot's matrix only while the slot is kind k and not decoration
//   241             texture bank (hidden): 16 DObjs whose TObjs hold the 16 tiling textures; the blob
//                   copies their image descriptors into the shape TObjs
//   242..244        backdrops (sky, space, sunset); the blob shows the doc's one
//   245 + 2p        prop slot p (p = 0..31): every prop kind's part DObjs (PropKinds; hidden, the blob
//                   shows the doc's kind) and the user matrix T R S(scale)
//   246 + 2p        its collision joint: group PROP_GROUP0 + p (193 + p, a unit box) is linked to it; on
//                   only for solid props, scaled to the kind's box
//   309 + 2g        polygon slot g (g = 0..7): a rewritable POBJ (PolyMesh); child 310 + 2g = collision group
//                   POLY_GROUP0 + g (a MAXV-line loop)
//   325..336        object anchors (NOBJ): small unlit boxes, hidden (builder.c shows them in Build); the
//                   stage-fixed flipper of a flipper object is spawned at its joint
//   337..368        builder ISO only (Builder != null): NMARK marker joints (a unit box each, own MObj, unlit,
//                   hidden): the editor's cursor crosshair, spawn / respawn markers and the camera / blast
//                   zone frames (builder.c)
// Collision: group 4s + k = a closed unit outline of kind k (box 4 lines, wedge 3, 16-gon 16, slab one
// top line + one underside line on the same two vertices), every line in the dynamic range (0x10, like
// Barrel Roll) so any rotation sorts it into floor / wall / ceiling. Group 192 is one static dummy floor
// far below the blast zones (not linked). Groups 193..224: prop slots' boxes (4 dynamic lines each); 1329
// lines in all (mpIsland's visited[0x600] caps a stage at 1535).
// yakumono_param: Tb at TB_OFF (TbP, the Phase 4 block, at Tb + TBP_OFF), code at CODE_OFF, the doc, the
// per-match StX state (0x100 bytes), then in builder mode the starter doc, editor state, script, template.
using HSDRaw;
using HSDRaw.Common;
using HSDRaw.GX;
using HSDRaw.Melee.Gr;
using HSDRaw.Tools;

static class Canvas
{
    public const int NSLOT = 48, NKIND = 4, NTEX = 16, NMARK = 32, NPROP = 32, NPKIND = 8;
    // Polygon pool (stagedoc.POLY_*): NPOLY slots after the props, each a mesh joint whose vertex arrays and display
    // list the blob rewrites (canvas_core.h polyMesh) and a child collision joint with a MAXV-line loop whose base
    // vertices it moves; a shape of kind polygon (4) names its pool entry in flags bits 4-6.
    public const int NPOLY = 8, MAXV = 10;
    // Group of prop slot p's collision box (after the shapes' 192 groups and the static dummy floor).
    public const int PROP_GROUP0 = NSLOT * NKIND + 1;
    public const int POLY_GROUP0 = PROP_GROUP0 + NPROP;
    // Phase 4 parameter block (canvas_core.h TbP) at Tb + TBP_OFF and per-match state (StX, zeroed by the
    // blob) right after the doc.
    public const int TBP_OFF = 0xE0, TBP_SIZE = 0xC8, STX_SIZE = 0x1A0;
    // Objects (canvas_core.h objStep): NOBJ anchor joints after the polygon slots; a small unlit box each that the
    // builder shows in Build (the stage-fixed flipper is spawned at its joint).
    public const int NOBJ = 12;
    // Phase 5 behaviour parameters (canvas_core.h TbB) at Tb + TBB_OFF, right after TbP, up to the code.
    public const int TBB_OFF = 0x1A8, TBB_SIZE = 0x18;
    // doc.music -> BGM id (lbAudioAx hps_files index); 0 keeps the stage's own music (id 56 is only used
    // when the builder switches back to it). Names: stagedoc.MUSIC, builder.c S_MUS*.
    public static readonly byte[] Bgm = { 56, 85, 92, 49, 96, 6, 3, 97, 4, 34, 75, 66 };
    // Builder ISO extras (engine/builder.c TbX at Tb + 0xC0; ED_SIZE bytes of editor state).
    public const int TBX_OFF = 0xC0, ED_SIZE = 0x800;
    public sealed class BuilderExtra
    {
        public byte[] Starter = Array.Empty<byte>();     // StageDoc for "New" and the first match without a save
        public byte[]? Script;                           // debug only: scripted pad states (SB_SCRIPT builds)
        // (Phase 5: the export templates are no longer embedded here; they are a template pack in the builder
        // ISO's GrTe.dat, read from the disc at export time: builder.c startRead.)
    }
    public const int TB_OFF = 0x40, CODE_OFF = 0x200, TB_SIZE = 0xC0, DOC_SIZE = 4096;
    const float ZH = 10f;                                   // half depth of every shape mesh
    const CollPhysics DYN = (CollPhysics)0x10;              // dynamic line (mpJointUpdateDynamics sorts it)
    static readonly string[] TexNames = { "grass", "dirt", "stone", "brick", "wood", "metal", "ice", "lava",
                                          "sand", "checker", "white", "water", "tile", "grate", "cloud", "space" };
    // Collision material per texture (footstep sounds; ice is slippery).
    static readonly CollMaterial[] TexMat = { CollMaterial.Grass, CollMaterial.Dirt, CollMaterial.Rock, CollMaterial.Rock,
        CollMaterial.Wood, CollMaterial.HeavyMetal, CollMaterial.Ice, CollMaterial.Rock, CollMaterial.Dirt, CollMaterial.Basic,
        CollMaterial.Basic, CollMaterial.Water, CollMaterial.Rock, CollMaterial.LightMetal, CollMaterial.Cloth, CollMaterial.Basic };

    public static void Enums()
    {
        foreach (var t in new[] { typeof(PointType), typeof(CollMaterial), typeof(CollProperty), typeof(CollPhysics) })
            Console.WriteLine(t.Name + ": " + string.Join(", ", Enum.GetValues(t).Cast<object>().Select(v => $"{v}={Convert.ToInt64(v)}")));
    }

    // Builder ISO: Canvas plus the editor (builder.c): args base out blob starter.stagedoc [script.bin]. The starter
    // doc is also the doc baked in at Tb.docOff.
    public static void BuildBuilder(string[] a)
    {
        var bx = new BuilderExtra
        {
            Starter = File.ReadAllBytes(a[3]), Script = a.Length > 4 ? File.ReadAllBytes(a[4]) : null,
        };
        if (bx.Starter.Length != DOC_SIZE) throw new Exception("starter doc must be 4096 bytes");
        Build(a[0], a[1], a[2], a[3], bx);
    }

    // Target slots (engine/takeover.py SLOTS): main map group (the arena) and the groups whose
    // vanilla model stays in the .dat (every other group becomes one empty joint). Nothing else differs.
    public static readonly Dictionary<string, (int main, int[] keep)> Slots = new()
    {
        ["GrMc"] = (30, new[] { 0, 38 }),   // Mute City: 38 = the "car coming" HUD model its OnLoad loads
        ["GrFz"] = (2, Array.Empty<int>()), // Flat Zone
        ["GrPu"] = (4, Array.Empty<int>()), // Poke Floats (lights: group 27's desc, kept by EmptyGroup)
        ["GrVe"] = (5, new[] { 0, 4 }),     // Venom: 4 = the sky billboard (its init hands joints to the camera)
        ["GrCs"] = (3, new[] { 0 }),        // Princess Peach's Castle (its far backdrop, group 4, has a water plane over the floor: emptied)
    };

    public static void Build(string baseDat, string outPath, string blobPath, string? docPath, BuilderExtra? bx = null, string slot = "GrMc")
    {
        if (!Slots.TryGetValue(slot, out var sl)) throw new Exception("unknown Canvas slot " + slot);
        Console.WriteLine(bx == null ? $"Building Canvas on {slot}.dat..." : $"Building Stage Builder on {slot}.dat...");
        var doc = docPath != null ? File.ReadAllBytes(docPath) : new byte[DOC_SIZE];
        if (doc.Length != DOC_SIZE) throw new Exception($"StageDoc must be {DOC_SIZE} bytes, got {doc.Length}");
        var file = new HSDRawFile(baseDat);
        file["coll_data"].Data = BuildColl();

        if (file["grGroundParam"].Data is SBM_GroundParam gp)
        {
            gp.StageScale = 1.0f; gp.FieldOfView = 30; gp.CameraDistanceMin = 160; gp.CameraDistanceMax = 1000;
            // Debug only (screenshots of the whole layout): CANVAS_CAM_MIN raises the closest zoom.
            if (int.TryParse(Environment.GetEnvironmentVariable("CANVAS_CAM_MIN"), out int camMin)) gp.CameraDistanceMin = camMin;
        }

        // yakumono_param: vanilla head, parameter block at TB_OFF, code at CODE_OFF, then the doc.
        var yp = file["yakumono_param"].Data;
        byte[] old = yp._s.GetData();
        byte[] code = File.ReadAllBytes(blobPath);
        int docOff = (CODE_OFF + code.Length + 31) & ~31;
        int stxOff = docOff + DOC_SIZE;                 // per-match state (canvas_core.h StX), zero
        int end = stxOff + STX_SIZE;
        int starterOff = 0, edOff = 0, scriptOff = 0;
        if (bx != null)
        {
            starterOff = end; edOff = starterOff + DOC_SIZE; end = edOff + ED_SIZE;
            if (bx.Script != null) { scriptOff = end; end = (end + bx.Script.Length + 31) & ~31; }
        }
        byte[] b = new byte[end];
        Buffer.BlockCopy(old, 0, b, 0, Math.Min(old.Length, TB_OFF));
        void F(int off, float v) => Kit.WriteF(b, TB_OFF + off, v);
        void I(int off, int v) => Kit.WriteBE32(b, TB_OFF + off, v);
        F(0x00, 0f); F(0x04, 1f); F(0x08, 0.5f);
        Kit.WriteBE32(b, TB_OFF + 0x10, 0x43300000); Kit.WriteBE32(b, TB_OFF + 0x14, unchecked((int)0x80000000));
        F(0x18, (float)(2 * Math.PI / 65536));    // rot16 -> radians
        F(0x1C, 0.5f); F(0x20, 4000f);           // shape size clamp
        F(0x24, 20000f);                         // coordinate clamp
        F(0x28, 0.02f);                          // z step per slot (later shapes in front; no z-fighting)
        F(0x2C, 1.001f);                         // z scale that keeps mpLib off its uniform-scale fast path
        F(0x30, 32f);                            // default world units per texture repeat
        I(0x34, docOff);
        Ascii(b, TB_OFF + 0x38, "CV a=%d b=%d c=%d d=%d\n", 24);
        for (int t = 0; t < NTEX; t++) b[TB_OFF + 0x50 + t] = (byte)TexMat[t];
        Ascii(b, TB_OFF + 0x60, "CV v %d %d %d %d %d %d\n", 32);
        F(0x80, 100f);                           // debug: floats are printed as x100 integers
        F(0x84, 1f / 256f);                      // tint byte -> 0..1 (unused by the blob for now)
        F(0x88, -2f * ZH - 6f);                  // decoration: pushed behind the fighters' plane
        Ascii(b, TB_OFF + 0x8C, "CV t %d %d %d %d\n", 24);
        Ascii(b, TB_OFF + 0xA4, "CV p %d %d %d %d\n", 24);
        // TbP (canvas_core.h): state offset, title card, props, music
        I(TBP_OFF + 0x00, stxOff);
        F(TBP_OFF + 0x04, 320f); F(TBP_OFF + 0x08, 108f); F(TBP_OFF + 0x0C, 1.0f);   // title card: centre (px, under the timer), scale
        for (int k = 0; k < NPKIND; k++)
        {
            var pk = PropKinds[k];
            F(TBP_OFF + 0x10 + 16 * k, pk.Box.cx); F(TBP_OFF + 0x14 + 16 * k, pk.Box.cy);
            F(TBP_OFF + 0x18 + 16 * k, pk.Box.w); F(TBP_OFF + 0x1C + 16 * k, pk.Box.h);
            b[TB_OFF + TBP_OFF + 0x90 + k] = (byte)pk.Mat;
            b[TB_OFF + TBP_OFF + 0x98 + k] = (byte)(pk.Solid ? 1 : 0);
        }
        int nd = 0;
        for (int k = 0; k < NPKIND; k++)
            foreach (var _ in PropKinds[k].Parts) b[TB_OFF + TBP_OFF + 0xA0 + nd++] = (byte)k;
        if (nd > 16) throw new Exception("too many prop parts");
        b[TB_OFF + TBP_OFF + 0xB0] = (byte)nd;
        b[TB_OFF + TBP_OFF + 0xB1] = (byte)Bgm.Length;
        Buffer.BlockCopy(Bgm, 0, b, TB_OFF + TBP_OFF + 0xB4, Bgm.Length);       // up to 12
        if (Bgm.Length > 12) throw new Exception("too many music tracks");
        F(TBP_OFF + 0xC0, 0.25f); F(TBP_OFF + 0xC4, 8f);                         // prop scale clamp
        // TbB (canvas_core.h, Phase 5 behaviours): crumble shake / fall, default bounce speed, regrow clearance,
        // default conveyor speed, bounce / conveyor speed clamp
        F(TBB_OFF + 0x00, 0.8f); F(TBB_OFF + 0x04, 0.06f); F(TBB_OFF + 0x08, 4.5f); F(TBB_OFF + 0x0C, 8f);
        F(TBB_OFF + 0x10, 0.6f); F(TBB_OFF + 0x14, 12f);
        if (TB_OFF + TBB_OFF + TBB_SIZE > CODE_OFF) throw new Exception("behaviour parameters overlap the code");
        if (TB_OFF + TBP_OFF + TBP_SIZE > CODE_OFF) throw new Exception("parameter block overlaps the code");
        if (TB_OFF + TB_SIZE > CODE_OFF) throw new Exception("parameter block overlaps the code");
        Buffer.BlockCopy(code, 0, b, CODE_OFF, code.Length);
        Buffer.BlockCopy(doc, 0, b, docOff, DOC_SIZE);
        // StX: the blob zeroes it at load, so its file bytes are free. A fixed pseudo-random fill keeps xdelta3
        // from encoding the doc's last bytes together with a run of zeros as one COPY from the vanilla ISO
        // (the export template needs the doc as one literal run; doc2xdelta.make_template checks it).
        uint lcg = 0x2545F491u;
        for (int i = 0; i < STX_SIZE; i++) { lcg = lcg * 1664525u + 1013904223u; b[stxOff + i] = (byte)(lcg >> 24); }
        if (bx != null)
        {
            // TbX: starterOff, (unused since Phase 5: tmplOff, tmplLen, markerOff), edOff, scriptOff, scriptLen
            int[] tbx = { starterOff, 0, 0, 0, edOff, scriptOff, bx.Script?.Length ?? 0 };
            for (int i = 0; i < tbx.Length; i++) I(TBX_OFF + 4 * i, tbx[i]);
            if (TBX_OFF + 4 * tbx.Length > TBP_OFF) throw new Exception("builder parameters overlap TbP");
            Buffer.BlockCopy(bx.Starter, 0, b, starterOff, DOC_SIZE);
            if (bx.Script != null) Buffer.BlockCopy(bx.Script, 0, b, scriptOff, bx.Script.Length);
            Console.WriteLine($"builder: starter +{starterOff:X}, editor state +{edOff:X}, script {bx.Script?.Length ?? 0} bytes");
        }
        yp._s = new HSDStruct(b);
        Console.WriteLine($"StageDoc at yakumono_param+{docOff:X} ({DOC_SIZE} bytes), blob {code.Length} bytes");

        var mh = file["map_head"].Data as SBM_Map_Head ?? throw new Exception("map_head");
        Points(mh);

        var gen = new POBJ_Generator { UseTriangleStrips = true, Tolerance = 0.0005f, CullMode = GenCullMode.Front };
        Takeover.Apply(mh, sl.main, Arena(gen, bx != null), sl.keep);
        gen.SaveChanges();
        Takeover.Finish(file, outPath);
    }

    static void Ascii(byte[] b, int off, string s, int max)
    {
        var t = System.Text.Encoding.ASCII.GetBytes(s + "\0");
        if (t.Length > max) throw new Exception("string too long: " + s);
        Buffer.BlockCopy(t, 0, b, off, t.Length);
    }

    // Default points only: the blob moves the spawn / respawn / item / camera / blast-zone point joints
    // to the doc's values when the stage loads (canvas.c), so nothing here depends on the doc. Mute City
    // has ItemSpawn1..5; 6..8 are added so the doc's eight item spawns all have a joint.
    static void Points(SBM_Map_Head mh)
    {
        var gpsArr = mh.GeneralPoints.Array;           // a copy: written back below
        var gps = gpsArr[0];
        var root = gps.JOBJReference;
        var have = gps.Points.Select(p => p.Type).ToHashSet();
        var add = new List<SBM_GeneralPointInfo>();
        foreach (var t in new[] { PointType.ItemSpawn6, PointType.ItemSpawn7, PointType.ItemSpawn8 })
        {
            if (have.Contains(t)) continue;
            var j = Kit.MakeJOBJ(0f, 0f, 0f);
            int idx = root.TreeList.Count;
            HSD_JOBJ last = root.Child;
            if (last == null) root.Child = j;
            else { while (last.Next != null) last = last.Next; last.Next = j; }
            if (root.TreeList.IndexOf(j) != idx) throw new Exception("point joint index");
            add.Add(new SBM_GeneralPointInfo { JOBJIndex = (short)idx, Type = t });
        }
        if (add.Count > 0)
        {
            gps.Points = gps.Points.Concat(add).ToArray();
            gps._s.SetInt32(0x08, gps.Points.Length);   // the point count the game reads (HSDRaw leaves it)
            mh.GeneralPoints.Array = gpsArr;
        }
        Kit.SetPoint(mh, PointType.DeltaAngleCamera, 0f, 0f);
        Kit.SetPoint(mh, PointType.TopLeftBoundary, -170f, 130f);
        Kit.SetPoint(mh, PointType.BottomRightBoundary, 170f, -70f);
        Kit.SetPoint(mh, PointType.TopLeftBlastZone, -240f, 200f);
        Kit.SetPoint(mh, PointType.BottomRightBlastZone, 240f, -140f);
        Kit.SetPoint(mh, PointType.Player1Spawn, -60f, 10f);
        Kit.SetPoint(mh, PointType.Player2Spawn, 60f, 10f);
        Kit.SetPoint(mh, PointType.Player3Spawn, -20f, 10f);
        Kit.SetPoint(mh, PointType.Player4Spawn, 20f, 10f);
        Kit.SetPoint(mh, PointType.Player1Respawn, 0f, 80f);
        PointType[] it = { PointType.ItemSpawn1, PointType.ItemSpawn2, PointType.ItemSpawn3, PointType.ItemSpawn4,
                           PointType.ItemSpawn5, PointType.ItemSpawn6, PointType.ItemSpawn7, PointType.ItemSpawn8 };
        for (int i = 0; i < it.Length; i++) Kit.SetPoint(mh, it[i], -70f + 20f * i, 40f);
    }

    // ── Unit shapes (centred on the origin, 1 x 1; the joint matrix scales them to w x h) ──

    public static (float x, float y)[] Outline(int kind)
    {
        switch (kind)
        {
            case 0: return new[] { (-0.5f, 0.5f), (0.5f, 0.5f), (0.5f, -0.5f), (-0.5f, -0.5f) };      // clockwise from top left
            case 1: return new[] { (-0.5f, -0.5f), (0.5f, 0.5f), (0.5f, -0.5f) };                     // ramp up to the right
            case 2:
                return Enumerable.Range(0, 16).Select(i =>
                {
                    double a = Math.PI / 2 + Math.PI / 16 - i * Math.PI / 8;                          // flat top, clockwise
                    return ((float)(0.5 * Math.Cos(a)), (float)(0.5 * Math.Sin(a)));
                }).ToArray();
            default: return new[] { (-0.5f, 0.5f), (0.5f, 0.5f) };                                     // slab: its top edge
        }
    }

    static GX_Vertex V(float x, float y, float z, (float x, float y, float z) n, float u, float v) => Kit.MakeV(x, y, z, n.x, n.y, n.z, u, v);

    // Prism of a convex outline given clockwise (front/back caps with planar UVs, one quad per edge).
    static List<GX_Vertex> Prism((float x, float y)[] p)
    {
        var tris = new List<GX_Vertex>();
        int n = p.Length;
        float cx = p.Average(q => q.x), cy = p.Average(q => q.y);
        for (int i = 0; i < n; i++)
        {
            var a = p[i]; var c = p[(i + 1) % n];               // clockwise edge a -> c
            // front (+z): triangle (centre, c, a) is counter-clockwise from +z; emitted clockwise for CULLFRONT
            tris.Add(V(cx, cy, ZH, (0, 0, 1), cx + 0.5f, 0.5f - cy));
            tris.Add(V(a.x, a.y, ZH, (0, 0, 1), a.x + 0.5f, 0.5f - a.y));
            tris.Add(V(c.x, c.y, ZH, (0, 0, 1), c.x + 0.5f, 0.5f - c.y));
            tris.Add(V(cx, cy, -ZH, (0, 0, -1), cx + 0.5f, 0.5f - cy));
            tris.Add(V(c.x, c.y, -ZH, (0, 0, -1), c.x + 0.5f, 0.5f - c.y));
            tris.Add(V(a.x, a.y, -ZH, (0, 0, -1), a.x + 0.5f, 0.5f - a.y));
            float dx = c.x - a.x, dy = c.y - a.y, len = (float)Math.Sqrt(dx * dx + dy * dy);
            var nrm = (dy / len, -dx / len, 0f);                 // outward for a clockwise outline
            // Same orientation as Kit.AddBox's top face: (a,z1) (c,z1) (c,z0) (a,z0)
            Kit.AddQuad(tris, (a.x, a.y, ZH), (c.x, c.y, ZH), (c.x, c.y, -ZH), (a.x, a.y, -ZH), nrm);
        }
        return tris;
    }

    static HSD_POBJ Mesh(POBJ_Generator gen, List<GX_Vertex> tris)
    {
        var attrs = new[] { GXAttribName.GX_VA_POS, GXAttribName.GX_VA_NRM, GXAttribName.GX_VA_TEX0 };
        var pobj = gen.CreatePOBJsFromTriangleList(tris, attrs, null);
        for (var pp = pobj; pp != null; pp = pp.Next)
            pp.Flags = (pp.Flags & ~POBJ_FLAG.CULLBACK) | POBJ_FLAG.CULLFRONT;
        return pobj;
    }

    static HSD_MOBJ Mobj(HSD_TOBJ tex) => new HSD_MOBJ
    {
        RenderFlags = RENDER_MODE.DIFFUSE | RENDER_MODE.TEX0,
        Material = new HSD_Material
        {
            AmbientColor = System.Drawing.Color.FromArgb(255, 190, 190, 190),
            DiffuseColor = System.Drawing.Color.FromArgb(255, 255, 255, 255),
            SpecularColor = System.Drawing.Color.FromArgb(255, 0, 0, 0),
            Shininess = 1f, Alpha = 1f,
        },
        Textures = tex,
    };

    // ── Props (Phase 4): small procedural meshes, origin at the base centre, 1 unit = 1 world unit at scale 1.
    // Each kind is 1-2 parts (one DObj each: a bank texture, a material colour, lit or unlit); a prop slot
    // holds every kind's parts (NPARTS DObjs, the blob shows one kind's). Solid-capable kinds get the slot's
    // collision box (Box: centre cx, cy, size w, h at scale 1) when the doc says solid.
    public sealed record PropPart(int Tex, int R, int G, int B, bool Unlit, Func<List<GX_Vertex>> Mesh);
    public sealed record PropKind(string Name, bool Solid, CollMaterial Mat, (float cx, float cy, float w, float h) Box, PropPart[] Parts);

    static (float x, float y)[] Rect(float x0, float x1, float y0, float y1) => new[] { (x0, y1), (x1, y1), (x1, y0), (x0, y0) };
    static (float x, float y)[] Ngon(float cx, float cy, float rx, float ry, int n) =>
        Enumerable.Range(0, n).Select(i =>
        {
            double a = Math.PI / 2 + Math.PI / n - i * 2 * Math.PI / n;                     // clockwise
            return (cx + (float)(rx * Math.Cos(a)), cy + (float)(ry * Math.Sin(a)));
        }).ToArray();

    // Prism of a clockwise star-shaped outline, depth 2 zh, planar UVs (tile world units per repeat).
    static void PPrism(List<GX_Vertex> tris, (float x, float y)[] p, float zh, float tile)
    {
        int n = p.Length;
        float cx = p.Average(q => q.x), cy = p.Average(q => q.y);
        GX_Vertex Cap(float x, float y, float z) => Kit.MakeV(x, y, z, 0, 0, z > 0 ? 1 : -1, x / tile, -y / tile);
        for (int i = 0; i < n; i++)
        {
            var a = p[i]; var c = p[(i + 1) % n];
            tris.Add(Cap(cx, cy, zh)); tris.Add(Cap(a.x, a.y, zh)); tris.Add(Cap(c.x, c.y, zh));
            tris.Add(Cap(cx, cy, -zh)); tris.Add(Cap(c.x, c.y, -zh)); tris.Add(Cap(a.x, a.y, -zh));
            float dx = c.x - a.x, dy = c.y - a.y, len = (float)Math.Sqrt(dx * dx + dy * dy);
            if (len < 1e-4f) continue;
            float nx = dy / len, ny = -dx / len, ua = (a.x * dx + a.y * dy) / len / tile, uc = ua + len / tile;
            GX_Vertex S(float x, float y, float z, float u) => Kit.MakeV(x, y, z, nx, ny, 0, u, z / tile);
            var v0 = S(a.x, a.y, zh, ua); var v1 = S(c.x, c.y, zh, uc); var v2 = S(c.x, c.y, -zh, uc); var v3 = S(a.x, a.y, -zh, ua);
            tris.Add(v0); tris.Add(v2); tris.Add(v1);
            tris.Add(v0); tris.Add(v3); tris.Add(v2);
        }
    }
    static Func<List<GX_Vertex>> Shapes(float zh, float tile, params (float x, float y)[][] outlines) => () =>
    {
        var t = new List<GX_Vertex>();
        foreach (var o in outlines) PPrism(t, o, zh, tile);
        return t;
    };

    // Index = doc prop kind (stagedoc.PROP_KINDS). Textures: grass 0, stone 2, wood 4, metal 5, lava 7, white 10, tile 12.
    public static readonly PropKind[] PropKinds =
    {
        new("tree", false, CollMaterial.Wood, (0f, 16f, 28f, 32f), new[] {
            new PropPart(4, 200, 150, 110, false, Shapes(2.5f, 12f, Rect(-2.5f, 2.5f, 0f, 17f))),
            new PropPart(0, 150, 235, 120, false, Shapes(6f, 14f, Ngon(0f, 23f, 10f, 9f, 10), Ngon(-7.5f, 17f, 6.5f, 6f, 8), Ngon(7.5f, 17f, 6.5f, 6f, 8))) }),
        new("bush", false, CollMaterial.Grass, (0f, 7f, 26f, 14f), new[] {
            new PropPart(0, 115, 205, 100, false, Shapes(5f, 12f, Ngon(-6f, 5.5f, 6f, 5.5f, 8), Ngon(0f, 8f, 7.5f, 7f, 10), Ngon(6f, 5.5f, 6f, 5.5f, 8))) }),
        new("rock", true, CollMaterial.Rock, (0f, 5.5f, 17f, 11f), new[] {
            new PropPart(2, 205, 198, 188, false, Shapes(7f, 12f, new (float, float)[] {
                (-6f, 11f), (2f, 12.5f), (7f, 10f), (9f, 4f), (8f, 0f), (-8f, 0f), (-9.5f, 4f), (-8.5f, 8.5f) })) }),
        new("crate", true, CollMaterial.Wood, (0f, 6f, 12f, 12f), new[] {
            new PropPart(4, 235, 195, 135, false, Shapes(6f, 12f, Rect(-6f, 6f, 0f, 12f))) }),
        new("pipe", true, CollMaterial.LightMetal, (0f, 8.5f, 13f, 17f), new[] {
            new PropPart(5, 110, 225, 110, false, Shapes(5f, 10f, Rect(-5f, 5f, 0f, 13.5f), Rect(-6.5f, 6.5f, 13f, 17f))) }),
        new("column", true, CollMaterial.Rock, (0f, 15f, 13f, 30f), new[] {
            new PropPart(12, 240, 235, 220, false, Shapes(5f, 12f, Rect(-6.5f, 6.5f, 0f, 2.5f), Rect(-4.5f, 4.5f, 2.5f, 27.5f), Rect(-6.5f, 6.5f, 27.5f, 30f))) }),
        new("flag", false, CollMaterial.Basic, (6f, 16f, 16f, 32f), new[] {
            new PropPart(5, 190, 190, 200, false, Shapes(0.7f, 8f, Rect(-0.7f, 0.7f, 0f, 32f))),
            new PropPart(10, 235, 60, 60, false, Shapes(0.3f, 16f, new (float, float)[] { (0.7f, 31f), (14f, 28f), (13f, 23.5f), (0.7f, 22f) })) }),
        new("torch", false, CollMaterial.Basic, (0f, 11.5f, 8f, 23f), new[] {
            new PropPart(4, 150, 100, 60, false, Shapes(1f, 8f, Rect(-1f, 1f, 0f, 12f), Rect(-2.5f, 2.5f, 12f, 14f))),
            new PropPart(7, 255, 225, 170, true, Shapes(1.5f, 10f, new (float, float)[] { (0f, 23f), (3f, 17f), (0f, 13.5f), (-3f, 17f) })) }),
    };

    // Prop slots: joint (DFS) 245 + 2p with every kind's part DObjs (hidden; the blob shows the doc's kind) and
    // child 246 + 2p = collision group PROP_GROUP0 + p (a unit box, dynamic lines).
    static IEnumerable<HSD_JOBJ> PropSlots(POBJ_Generator gen, HSD_TOBJ[] bank)
    {
        var parts = new List<(HSD_POBJ p, HSD_MOBJ m)>();
        foreach (var pk in PropKinds)
            foreach (var pp in pk.Parts)
            {
                var m = Mobj(bank[pp.Tex]);
                m.Material.DiffuseColor = System.Drawing.Color.FromArgb(255, pp.R, pp.G, pp.B);
                m.Material.AmbientColor = System.Drawing.Color.FromArgb(255, pp.R * 3 / 4, pp.G * 3 / 4, pp.B * 3 / 4);
                if (pp.Unlit) m.RenderFlags = RENDER_MODE.CONSTANT | RENDER_MODE.TEX0;
                parts.Add((Mesh(gen, pp.Mesh()), m));
            }
        for (int p = 0; p < NPROP; p++)
        {
            var slot = Kit.MakeJOBJ(0f, 0f, 0f);
            slot.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA | JOBJ_FLAG.HIDDEN;
            HSD_DOBJ? prev = null;
            foreach (var (pobj, mobj) in parts)
            {
                var d = new HSD_DOBJ { Mobj = mobj, Pobj = pobj };
                if (prev == null) slot.Dobj = d; else prev.Next = d;
                prev = d;
            }
            var cj = Kit.MakeJOBJ(0f, 0f, 0f);
            cj.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.HIDDEN;
            slot.Child = cj;
            yield return slot;
        }
    }

    static SBM_Map_GOBJ Arena(POBJ_Generator gen, bool markers)
    {
        var boxP = Mesh(gen, Prism(Outline(0)));
        var wedgeP = Mesh(gen, Prism(Outline(1)));
        var circP = Mesh(gen, Prism(Outline(2)));
        HSD_POBJ[] kindP = { boxP, wedgeP, circP, boxP };       // a slab draws as a (thin) box

        var bank = Textures.Bank();
        // Every shape DObj starts on texture 10 (white); the blob swaps the image per shape.
        var shapeTex = bank[10];
        var shapeMobj = Mobj(shapeTex);                         // one MObj desc: each DObj loads its own copy

        var kids = new List<HSD_JOBJ>();
        for (int s = 0; s < NSLOT; s++)
        {
            var slot = Kit.MakeJOBJ(0f, 0f, 0f);
            slot.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA;
            HSD_DOBJ? prev = null;
            for (int k = 0; k < NKIND; k++)
            {
                var d = new HSD_DOBJ { Mobj = shapeMobj, Pobj = kindP[k] };
                if (prev == null) slot.Dobj = d; else prev.Next = d;
                prev = d;
            }
            HSD_JOBJ? pk = null;
            for (int k = 0; k < NKIND; k++)
            {
                var kj = Kit.MakeJOBJ(0f, 0f, 0f);
                kj.Flags = JOBJ_FLAG.CLASSICAL_SCALING;
                if (pk == null) slot.Child = kj; else pk.Next = kj;
                pk = kj;
            }
            kids.Add(slot);
        }

        // Texture bank: one DObj per texture (a box mesh, never drawn: the joint is hidden).
        var bankJ = Kit.MakeJOBJ(0f, 0f, 0f);
        bankJ.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA | JOBJ_FLAG.HIDDEN;
        HSD_DOBJ? bp = null;
        for (int t = 0; t < NTEX; t++)
        {
            var d = new HSD_DOBJ { Mobj = Mobj(bank[t]), Pobj = boxP };
            if (bp == null) bankJ.Dobj = d; else bp.Next = d;
            bp = d;
        }
        kids.Add(bankJ);

        // Backdrops: one big camera-facing quad each, far behind; canvas.c shows the doc's one.
        kids.Add(Backdrop(gen, Kit.MakeGradientTexture(32, 128, 70, 130, 230, 200, 225, 250), 1f, 1f));   // sky
        kids.Add(Backdrop(gen, Textures.Stars(), 24f, 14f));                                            // space
        kids.Add(Backdrop(gen, Kit.MakeGradientTexture(32, 128, 70, 40, 100, 250, 150, 70), 1f, 1f));     // sunset
        int propK = kids.Count, propJ0 = 245;                       // first prop slot: kids index, DFS joint index
        kids.AddRange(PropSlots(gen, bank));
        int polyK = kids.Count, polyJ0 = propJ0 + 2 * NPROP;
        kids.AddRange(PolySlots(gen, shapeTex));
        kids.AddRange(ObjAnchors(gen, shapeTex));
        if (markers) kids.AddRange(Markers(gen, shapeTex));

        var root = Takeover.Root(kids.ToArray());
        var links = new List<(int, int)>();
        for (int s = 0; s < NSLOT; s++)
            for (int k = 0; k < NKIND; k++)
                links.Add((NKIND * s + k, 2 + 5 * s + k));
        if (root.TreeList.IndexOf(kids[propK]) != propJ0) throw new Exception("prop joint index");
        for (int p = 0; p < NPROP; p++) links.Add((PROP_GROUP0 + p, propJ0 + 2 * p + 1));
        if (root.TreeList.IndexOf(kids[polyK]) != polyJ0) throw new Exception("polygon joint index");
        for (int g = 0; g < NPOLY; g++) links.Add((POLY_GROUP0 + g, polyJ0 + 2 * g + 1));
        return Takeover.Group(root, links);
    }

    // Polygon slots: joint 309 + 2g (one DObj whose POBJ the blob rewrites) and child 310 + 2g = collision group
    // POLY_GROUP0 + g. Each slot has its own POBJ and buffers (shared ones would draw every polygon alike).
    static IEnumerable<HSD_JOBJ> PolySlots(POBJ_Generator gen, HSD_TOBJ white)
    {
        for (int g = 0; g < NPOLY; g++)
        {
            var slot = Kit.MakeJOBJ(0f, 0f, 0f);
            slot.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA | JOBJ_FLAG.HIDDEN;
            slot.Dobj = new HSD_DOBJ { Mobj = Mobj(white), Pobj = PolyMesh(gen) };
            var cj = Kit.MakeJOBJ(0f, 0f, 0f);
            cj.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.HIDDEN;
            slot.Child = cj;
            yield return slot;
        }
    }

    // A rewritable polygon prism (canvas_core.h polyMesh writes the same layout):
    //   POS  [2 MAXV]  F32 xyz: front ring (z = +ZH) then back ring (z = -ZH)
    //   NRM  [2 + MAXV] F32: +z, -z, then edge i's outward normal
    //   TEX0 [3 MAXV + 2] F32 uv: cap uv per ring vertex, then side uv (perimeter, 0 / 1) for points 0..MAXV
    //   display list: one GX_TRIANGLES of PTRI triangles, u16 indices POS NRM TEX0 (unused triangles all zero)
    public const int PTRI = 2 * (MAXV - 2) + 2 * MAXV;
    static HSD_POBJ PolyMesh(POBJ_Generator gen)
    {
        var pobj = new HSD_POBJ { Flags = POBJ_FLAG.CULLFRONT };
        var names = new[] { GXAttribName.GX_VA_POS, GXAttribName.GX_VA_NRM, GXAttribName.GX_VA_TEX0 };
        var cnts = new[] { GXCompCnt.PosXYZ, GXCompCnt.NrmXYZ, GXCompCnt.TexST };
        int[] count = { 2 * MAXV, 2 + MAXV, 3 * MAXV + 2 };
        int[] comps = { 3, 3, 2 };
        var attrs = new List<GX_Attribute>();
        for (int i = 0; i < 3; i++)
            attrs.Add(new GX_Attribute
            {
                AttributeName = names[i], AttributeType = GXAttribType.GX_INDEX16, CompCount = cnts[i],
                CompType = GXCompType.Float, Scale = 0, Stride = (short)(4 * comps[i]),
                Buffer = new HSDAccessor { _s = new HSDStruct(new byte[count[i] * 4 * comps[i]]) },
            });
        attrs.Add(new GX_Attribute { AttributeName = GXAttribName.GX_VA_NULL });
        pobj.FromAttributes(attrs.ToArray());
        int bytes = (3 + 3 * PTRI * 6 + 31) & ~31;
        var dl = new byte[bytes];
        dl[0] = 0x90;                                            // GX_TRIANGLES, vertex format 0
        dl[1] = (byte)((3 * PTRI) >> 8); dl[2] = (byte)(3 * PTRI);
        pobj._s.SetInt16(0x0E, (short)(bytes / 32));            // display list size in 32-byte blocks
        pobj._s.SetReferenceStruct(0x10, new HSDStruct(dl));
        return pobj;
    }

    static IEnumerable<HSD_JOBJ> ObjAnchors(POBJ_Generator gen, HSD_TOBJ white)
    {
        var tris = new List<GX_Vertex>();
        Kit.AddBox(tris, -0.5f, 0.5f, -0.5f, 0.5f, -1f, 1f);
        var p = Mesh(gen, tris);
        for (int i = 0; i < NOBJ; i++)
        {
            var j = Kit.MakeJOBJ(0f, 0f, 0f);
            j.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA | JOBJ_FLAG.HIDDEN;
            var m = Mobj(white);
            m.RenderFlags = RENDER_MODE.CONSTANT | RENDER_MODE.TEX0;
            j.Dobj = new HSD_DOBJ { Mobj = m, Pobj = p };
            yield return j;
        }
    }

    // Builder markers: unit boxes (1 x 1, 2 deep) with an unlit white material each; builder.c places, scales,
    // tints and shows them.
    static IEnumerable<HSD_JOBJ> Markers(POBJ_Generator gen, HSD_TOBJ white)
    {
        var tris = new List<GX_Vertex>();
        Kit.AddBox(tris, -0.5f, 0.5f, -0.5f, 0.5f, -1f, 1f);
        var p = Mesh(gen, tris);
        for (int i = 0; i < NMARK; i++)
        {
            var j = Kit.MakeJOBJ(0f, 0f, 0f);
            j.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA | JOBJ_FLAG.HIDDEN;
            var m = Mobj(white);
            m.RenderFlags = RENDER_MODE.CONSTANT | RENDER_MODE.TEX0;
            j.Dobj = new HSD_DOBJ { Mobj = m, Pobj = p };
            yield return j;
        }
    }

    static HSD_JOBJ Backdrop(POBJ_Generator gen, HSD_TOBJ tex, float tu, float tv)
    {
        const float X0 = -3000f, X1 = 3000f, Y0 = -1400f, Y1 = 1800f, Z = -1300f;
        var tris = new List<GX_Vertex>();
        Kit.AddQuad(tris, (X0, Y0, Z), (X1, Y0, Z), (X1, Y1, Z), (X0, Y1, Z), (0, 0, 1));
        var j = Kit.MakeMeshJOBJ(gen, tris, tex, tu, tv, specular: false);   // tu, tv: texture repeats
        var m = j.Dobj.Mobj.Material;
        m.AmbientColor = System.Drawing.Color.FromArgb(255, 191, 191, 191);
        m.DiffuseColor = System.Drawing.Color.FromArgb(255, 255, 255, 255);
        j.Flags |= JOBJ_FLAG.HIDDEN;      // the blob shows one
        return j;
    }

    // ── Collision ──

    static CollPhysics Kind(float dx, float dy)
    {
        const double TAN30 = 0.577350295784245, TAN60 = 1.7320508368950045;
        if (dx > 0) return dy / dx > TAN60 ? CollPhysics.Left : dy / dx < -TAN60 ? CollPhysics.Right : CollPhysics.Top;
        if (dx < 0) return dy / dx > TAN30 ? CollPhysics.Right : dy / dx < -TAN30 ? CollPhysics.Left : CollPhysics.Bottom;
        return dy > 0 ? CollPhysics.Left : CollPhysics.Right;
    }

    // Groups 0..191: slot s kind k = group 4s + k (dynamic lines only); group 192: static dummy floor.
    static SBM_Coll_Data BuildColl()
    {
        var verts = new List<(float x, float y)>();
        var lines = new List<SBM_CollLine>();
        var groups = new SBM_CollLineGroup[NSLOT * NKIND + 1 + NPROP + NPOLY];
        // Static dummy line first (line 0); its two vertices go after every group's.
        lines.Add(Takeover.Line(0, 0, CollPhysics.Top, CollProperty.None, CollMaterial.Basic));
        int nStatic = lines.Count;
        for (int s = 0; s < NSLOT; s++)
            for (int k = 0; k < NKIND; k++)
            {
                int v0 = verts.Count, l0 = lines.Count;
                var p = Outline(k);
                verts.AddRange(p);
                if (k == 3)
                {
                    // Slab: top line v0 -> v1 and the underside v1 -> v0, linked to each other.
                    lines.Add(Takeover.Line(v0, v0 + 1, CollPhysics.Top | DYN, CollProperty.None, CollMaterial.Basic, l0 + 1, l0 + 1));
                    lines.Add(Takeover.Line(v0 + 1, v0, CollPhysics.Bottom | DYN, CollProperty.None, CollMaterial.Basic, l0, l0));
                }
                else
                {
                    int n = p.Length;
                    for (int i = 0; i < n; i++)
                    {
                        var a = p[i]; var c = p[(i + 1) % n];
                        // Next = the line ending where this starts, Prev = the line starting where this ends.
                        lines.Add(Takeover.Line(v0 + i, v0 + (i + 1) % n, Kind(c.x - a.x, c.y - a.y) | DYN, CollProperty.None,
                                                CollMaterial.Basic, l0 + (i + n - 1) % n, l0 + (i + 1) % n));
                    }
                }
                groups[NKIND * s + k] = new SBM_CollLineGroup
                {
                    DynamicLineIndex = (short)l0, DynamicLineCount = (short)(lines.Count - l0),
                    VertexStart = (short)v0, VertexCount = (short)p.Length,
                    XMin = p.Min(q => q.x) - 0.02f, XMax = p.Max(q => q.x) + 0.02f,
                    YMin = p.Min(q => q.y) - 0.02f, YMax = p.Max(q => q.y) + 0.02f,
                };
            }
        // Prop slot p: group PROP_GROUP0 + p, a closed unit box (scaled to the kind's box by its joint).
        for (int pp = 0; pp < NPROP; pp++)
        {
            int v0 = verts.Count, l0 = lines.Count;
            var p = Outline(0);
            verts.AddRange(p);
            for (int i = 0; i < 4; i++)
            {
                var a = p[i]; var c = p[(i + 1) % 4];
                lines.Add(Takeover.Line(v0 + i, v0 + (i + 1) % 4, Kind(c.x - a.x, c.y - a.y) | DYN, CollProperty.None,
                                        CollMaterial.Basic, l0 + (i + 3) % 4, l0 + (i + 1) % 4));
            }
            groups[PROP_GROUP0 + pp] = new SBM_CollLineGroup
            {
                DynamicLineIndex = (short)l0, DynamicLineCount = 4, VertexStart = (short)v0, VertexCount = 4,
                XMin = -0.52f, XMax = 0.52f, YMin = -0.52f, YMax = 0.52f,
            };
        }
        // Polygon slot g: group POLY_GROUP0 + g, a closed loop of MAXV vertices (a unit MAXV-gon until the blob
        // writes the polygon's points; points beyond its count sit along its closing edge, so no line is empty).
        for (int g = 0; g < NPOLY; g++)
        {
            int v0 = verts.Count, l0 = lines.Count;
            var p = Enumerable.Range(0, MAXV).Select(i =>
            {
                double a = Math.PI / 2 - i * 2 * Math.PI / MAXV;                                 // clockwise
                return (x: (float)(0.5 * Math.Cos(a)), y: (float)(0.5 * Math.Sin(a)));
            }).ToArray();
            verts.AddRange(p);
            for (int i = 0; i < MAXV; i++)
            {
                var a = p[i]; var c = p[(i + 1) % MAXV];
                lines.Add(Takeover.Line(v0 + i, v0 + (i + 1) % MAXV, Kind(c.x - a.x, c.y - a.y) | DYN, CollProperty.None,
                                        CollMaterial.Basic, l0 + (i + MAXV - 1) % MAXV, l0 + (i + 1) % MAXV));
            }
            groups[POLY_GROUP0 + g] = new SBM_CollLineGroup
            {
                DynamicLineIndex = (short)l0, DynamicLineCount = MAXV, VertexStart = (short)v0, VertexCount = MAXV,
                XMin = -1f, XMax = 1f, YMin = -1f, YMax = 1f,
            };
        }
        int dv = verts.Count;
        verts.Add((-1f, -9500f)); verts.Add((1f, -9500f));
        lines[0] = Takeover.Line(dv, dv + 1, CollPhysics.Top, CollProperty.None, CollMaterial.Basic);
        groups[NSLOT * NKIND] = new SBM_CollLineGroup
        {
            TopLineIndex = 0, TopLineCount = 1, DynamicLineIndex = 0, DynamicLineCount = 0,
            VertexStart = (short)dv, VertexCount = 2, XMin = -5f, XMax = 5f, YMin = -9505f, YMax = -9495f,
        };
        if (lines.Count >= 0x600) throw new Exception($"{lines.Count} lines: mpIsland's visited[0x600] would overflow");
        Console.WriteLine($"collision: {groups.Length} groups, {lines.Count} lines, {verts.Count} vertices");
        if (lines.Count > 1535) throw new Exception("over the 1535-line budget");
        return new SBM_Coll_Data
        {
            Vertices = verts.Select(q => new SBM_CollVertex { X = q.x, Y = q.y }).ToArray(),
            Links = lines.ToArray(),
            LineGroups = groups,
            TopLinksOffset = 0, TopLinksCount = (short)nStatic,
            BottomLinksOffset = 0, BottomLinksCount = 0,
            RightLinksOffset = 0, RightLinksCount = 0,
            LeftLinksOffset = 0, LeftLinksCount = 0,
            DynamicLinksOffset = (short)nStatic, DynamicLinksCount = (short)(lines.Count - nStatic),
        };
    }
}

// The texture bank: 16 small tiling textures drawn procedurally (64 x 64, CMPR, modulated by the
// material colour so a shape's tint multiplies its texture). Index order = stagedoc.TEXTURES.
static class Textures
{
    const int N = 64;

    public static HSD_TOBJ[] Bank()
    {
        Func<int, int, (int r, int g, int b)>[] gens =
        {
            Grass, Dirt, Stone, Brick, Wood, Metal, Ice, Lava, Sand, Checker, White, Water, Tile, Grate, Cloud, Space,
        };
        return gens.Select(Make).ToArray();
    }

    public static HSD_TOBJ Stars() => Make(Space);

    static HSD_TOBJ Make(Func<int, int, (int r, int g, int b)> f)
    {
        var bgra = new byte[N * N * 4];
        for (int y = 0; y < N; y++)
            for (int x = 0; x < N; x++)
            {
                var c = f(x, y);
                int o = (y * N + x) * 4;
                bgra[o] = Cl(c.b); bgra[o + 1] = Cl(c.g); bgra[o + 2] = Cl(c.r); bgra[o + 3] = 255;
            }
        var t = Kit.EncodeTOBJ(bgra, N, N, modulate: true);
        t.RepeatS = 1; t.RepeatT = 1;
        return t;
    }

    static byte Cl(int v) => (byte)Math.Clamp(v, 0, 255);

    // Periodic value noise (period N), smooth, in -1..1.
    static float Hash(int x, int y, int seed)
    {
        uint h = (uint)(x * 374761393 + y * 668265263 + seed * 2147483647);
        h = (h ^ (h >> 13)) * 1274126177u;
        return ((h ^ (h >> 16)) & 0xFFFF) / 32767.5f - 1f;
    }
    static float Noise(int x, int y, int cell, int seed)
    {
        int p = N / cell;
        float fx = (float)x / cell, fy = (float)y / cell;
        int x0 = (int)Math.Floor(fx), y0 = (int)Math.Floor(fy);
        float tx = fx - x0, ty = fy - y0;
        tx = tx * tx * (3 - 2 * tx); ty = ty * ty * (3 - 2 * ty);
        float H(int a, int b) => Hash(((a % p) + p) % p, ((b % p) + p) % p, seed);
        float a0 = H(x0, y0) + (H(x0 + 1, y0) - H(x0, y0)) * tx;
        float a1 = H(x0, y0 + 1) + (H(x0 + 1, y0 + 1) - H(x0, y0 + 1)) * tx;
        return a0 + (a1 - a0) * ty;
    }
    static float Fbm(int x, int y, int seed) => 0.5f * Noise(x, y, 16, seed) + 0.3f * Noise(x, y, 8, seed + 1) + 0.2f * Noise(x, y, 4, seed + 2);
    static (int, int, int) Shade((int r, int g, int b) c, float k) => ((int)(c.r * k), (int)(c.g * k), (int)(c.b * k));

    static (int, int, int) Grass(int x, int y)
    {
        float n = Fbm(x, y, 11), blade = Noise(x, y * 4 % N, 4, 12);
        return Shade((76, 156, 64), 1f + 0.22f * n + 0.12f * blade);
    }
    static (int, int, int) Dirt(int x, int y)
    {
        float n = Fbm(x, y, 21);
        bool pebble = Noise(x, y, 4, 22) > 0.55f;
        return pebble ? Shade((150, 120, 92), 1f + 0.1f * n) : Shade((122, 86, 56), 1f + 0.25f * n);
    }
    static (int, int, int) Stone(int x, int y)
    {
        // Irregular blocks: 16 x 16 cells with jittered borders, mortar between.
        float n = Fbm(x, y, 31);
        int jx = x + (int)(3 * Noise(x, y, 8, 32)), jy = y + (int)(3 * Noise(x, y, 8, 33));
        bool mortar = (jx & 15) < 1 || ((jy + ((jx >> 4) & 1) * 8) & 15) < 1;
        int cell = (((jx >> 4) & 3) * 7 + ((jy >> 4) & 3) * 3) % 5;
        return mortar ? Shade((70, 68, 66), 1f + 0.1f * n) : Shade((128 + cell * 6, 126 + cell * 5, 122 + cell * 4), 1f + 0.18f * n);
    }
    static (int, int, int) Brick(int x, int y)
    {
        int row = y / 8, off = (row & 1) * 8;
        bool mortar = (y & 7) == 7 || ((x + off) & 15) == 15;
        float n = Fbm(x, y, 41);
        int tone = ((x + off) / 16 * 5 + row * 3) % 4;
        return mortar ? Shade((200, 192, 178), 1f + 0.05f * n) : Shade((170 - tone * 8, 72 - tone * 3, 52), 1f + 0.15f * n);
    }
    static (int, int, int) Wood(int x, int y)
    {
        int plank = y / 16;
        bool gap = (y & 15) == 15;
        float grain = (float)Math.Sin((x + 6 * Noise(x, y, 16, 51 + plank)) * Math.PI * 4 / N + plank);
        return gap ? (70, 44, 26) : Shade((176, 122, 70), 0.92f + 0.08f * grain + 0.06f * Noise(x, y, 4, 52));
    }
    static (int, int, int) Metal(int x, int y)
    {
        bool edge = (x & 31) == 0 || (y & 31) == 0;
        int rx = x & 31, ry = y & 31;
        bool rivet = (rx - 4) * (rx - 4) + (ry - 4) * (ry - 4) < 3 || (rx - 28) * (rx - 28) + (ry - 28) * (ry - 28) < 3;
        float brush = Noise(x, y * 8 % N, 2, 61) * 0.06f;
        float k = 0.95f + brush + 0.1f * (1f - (rx + ry) / 62f);
        if (edge) k = 0.6f;
        if (rivet) k = 1.25f;
        return Shade((150, 156, 166), k);
    }
    static (int, int, int) Ice(int x, int y)
    {
        float n = Fbm(x, y, 71);
        bool streak = Math.Abs(((x + y) % 32) - 16) < 1 && Noise(x, y, 8, 72) > 0;
        return streak ? (245, 252, 255) : Shade((176, 214, 245), 1f + 0.12f * n);
    }
    static (int, int, int) Lava(int x, int y)
    {
        float n = Fbm(x, y, 81);
        float hot = Math.Clamp(0.5f + 1.6f * n, 0f, 1f);
        return ((int)(120 + 135 * hot), (int)(20 + 150 * hot * hot), (int)(10 + 40 * hot * hot * hot));
    }
    static (int, int, int) Sand(int x, int y)
    {
        float n = Fbm(x, y, 91), fine = Hash(x, y, 92);
        float ripple = (float)Math.Sin((y + 4 * Noise(x, y, 16, 93)) * Math.PI * 8 / N);
        return Shade((226, 202, 146), 1f + 0.06f * n + 0.05f * fine + 0.04f * ripple);
    }
    static (int, int, int) Checker(int x, int y) => ((x / 16 + y / 16) & 1) == 0 ? (235, 235, 235) : (60, 60, 70);
    static (int, int, int) White(int x, int y) => (255, 255, 255);
    static (int, int, int) Water(int x, int y)
    {
        float w = (float)Math.Sin((x + 5 * Noise(x, y, 16, 101)) * Math.PI * 4 / N) + (float)Math.Sin((y + 3 * Noise(x, y, 8, 102)) * Math.PI * 6 / N);
        return Shade((48, 110, 200), 1f + 0.12f * w + (w > 1.6f ? 0.3f : 0f));
    }
    static (int, int, int) Tile(int x, int y)
    {
        bool grout = (x & 15) == 0 || (y & 15) == 0;
        float n = Fbm(x, y, 111);
        return grout ? (150, 150, 150) : Shade((236, 236, 230), 1f + 0.03f * n);
    }
    static (int, int, int) Grate(int x, int y)
    {
        bool bar = (x & 7) < 2 || (y & 15) < 2;
        return bar ? Shade((120, 124, 130), 1f + 0.08f * Noise(x, y, 4, 121)) : (24, 24, 28);
    }
    static (int, int, int) Cloud(int x, int y)
    {
        float n = Fbm(x, y, 131);
        float k = Math.Clamp(0.5f + 1.4f * n, 0f, 1f);
        return ((int)(196 + 59 * k), (int)(206 + 49 * k), (int)(226 + 29 * k));
    }
    static (int, int, int) Space(int x, int y)
    {
        float n = Fbm(x, y, 141);
        float star = Hash(x, y, 142);
        if (star > 0.985f) return (255, 255, 255);
        if (star > 0.97f) return (170, 180, 220);
        return ((int)(18 + 20 * n), (int)(10 + 8 * n), (int)(40 + 30 * n));
    }
}
