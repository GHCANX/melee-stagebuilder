// Shared mesh / texture / file helpers for the physics stages (lifted from the Pendulum Pit
// builder, HsdTools/TetherbuildStage).
using System.Drawing;
using HSDRaw;
using HSDRaw.Common;
using HSDRaw.Common.Animation;
using HSDRaw.GX;
using HSDRaw.Melee.Gr;
using HSDRaw.Tools;

static class Kit
{
    public static HSD_JOBJ MakeJOBJ(float tx, float ty, float tz)
        => new HSD_JOBJ { TX = tx, TY = ty, TZ = tz, SX = 1f, SY = 1f, SZ = 1f };
    public static HSD_JOBJ MakeMeshJOBJ(POBJ_Generator gen, List<GX_Vertex> tris, HSD_TOBJ tex, float uvScaleU, float uvScaleV, bool specular = true)
    {
        var j = MakeJOBJ(0f, 0f, 0f);
        var attrs = new[] { GXAttribName.GX_VA_POS, GXAttribName.GX_VA_NRM, GXAttribName.GX_VA_TEX0 };
        // Scale UVs cleanly
        if (uvScaleU != 1f || uvScaleV != 1f)
        {
            for (int i = 0; i < tris.Count; i++)
            {
                var v = tris[i];
                v.TEX0 = new GXVector2(v.TEX0.X * uvScaleU, v.TEX0.Y * uvScaleV);
                tris[i] = v;
            }
        }
        var pobj = gen.CreatePOBJsFromTriangleList(tris, attrs, null);
        for (var pp = pobj; pp != null; pp = pp.Next)
            pp.Flags = (pp.Flags & ~POBJ_FLAG.CULLBACK) | POBJ_FLAG.CULLFRONT;

        var mat = new HSD_Material
        {
            AmbientColor  = System.Drawing.Color.FromArgb(255, 190, 190, 190),
            DiffuseColor  = System.Drawing.Color.FromArgb(255, 225, 225, 225),
            SpecularColor = System.Drawing.Color.FromArgb(255, 160, 160, 160),
            Shininess     = 30f,
            Alpha         = 1.0f,
        };
        var mobj = new HSD_MOBJ
        {
            // Large flat stage faces get no specular: GX lights per vertex, so a shine on a few big quads
            // flips the whole face light/dark as the camera moves.
            RenderFlags = RENDER_MODE.DIFFUSE | (specular ? RENDER_MODE.SPECULAR : 0) | RENDER_MODE.TEX0,
            Material    = mat,
            Textures    = tex,
        };
        var dobj = new HSD_DOBJ { Mobj = mobj, Pobj = pobj };
        j.Dobj = dobj;
        j.Flags = JOBJ_FLAG.CLASSICAL_SCALING | JOBJ_FLAG.OPA | JOBJ_FLAG.ROOT_OPA;
        return j;
    }
    public static void AddSlab(List<GX_Vertex> tris, (float x, float y) a, (float x, float y) b, float t, float z0, float z1, bool capA, bool capB)
    {
        float dx = b.x - a.x, dy = b.y - a.y, len = (float)Math.Sqrt(dx * dx + dy * dy);
        (float, float, float) up = (-dy / len, dx / len, 0f);
        AddQuad(tris, (a.x, a.y - t, z1), (b.x, b.y - t, z1), (b.x, b.y, z1), (a.x, a.y, z1), (0, 0, 1));
        AddQuad(tris, (b.x, b.y - t, z0), (a.x, a.y - t, z0), (a.x, a.y, z0), (b.x, b.y, z0), (0, 0, -1));
        AddQuad(tris, (a.x, a.y, z1), (b.x, b.y, z1), (b.x, b.y, z0), (a.x, a.y, z0), up);
        AddQuad(tris, (a.x, a.y - t, z0), (b.x, b.y - t, z0), (b.x, b.y - t, z1), (a.x, a.y - t, z1), (dy / len, -dx / len, 0f));
        if (capA) AddQuad(tris, (a.x, a.y - t, z0), (a.x, a.y - t, z1), (a.x, a.y, z1), (a.x, a.y, z0), (-1, 0, 0));
        if (capB) AddQuad(tris, (b.x, b.y - t, z1), (b.x, b.y - t, z0), (b.x, b.y, z0), (b.x, b.y, z1), (1, 0, 0));
    }
    public static void AddColumn(List<GX_Vertex> tris, (float x, float y) a, (float x, float y) b, float yBot, float z0, float z1, bool capA, bool capB)
    {
        AddQuad(tris, (a.x, yBot, z1), (b.x, yBot, z1), (b.x, b.y, z1), (a.x, a.y, z1), (0, 0, 1));
        AddQuad(tris, (b.x, yBot, z0), (a.x, yBot, z0), (a.x, a.y, z0), (b.x, b.y, z0), (0, 0, -1));
        AddQuad(tris, (a.x, yBot, z0), (b.x, yBot, z0), (b.x, yBot, z1), (a.x, yBot, z1), (0, -1, 0));
        if (capA) AddQuad(tris, (a.x, yBot, z0), (a.x, yBot, z1), (a.x, a.y, z1), (a.x, a.y, z0), (-1, 0, 0));
        if (capB) AddQuad(tris, (b.x, yBot, z1), (b.x, yBot, z0), (b.x, b.y, z0), (b.x, b.y, z1), (1, 0, 0));
    }
    public static void AddBox(List<GX_Vertex> tris, float x0, float x1, float y0, float y1, float z0, float z1)
    {
        // Front (+Z), Back (-Z), Top (+Y), Bottom (-Y), Left (-X), Right (+X)
        AddQuad(tris, (x0,y0,z1), (x1,y0,z1), (x1,y1,z1), (x0,y1,z1), (0,0,1));
        AddQuad(tris, (x1,y0,z0), (x0,y0,z0), (x0,y1,z0), (x1,y1,z0), (0,0,-1));
        AddQuad(tris, (x0,y1,z1), (x1,y1,z1), (x1,y1,z0), (x0,y1,z0), (0,1,0));
        AddQuad(tris, (x0,y0,z0), (x1,y0,z0), (x1,y0,z1), (x0,y0,z1), (0,-1,0));
        AddQuad(tris, (x0,y0,z0), (x0,y0,z1), (x0,y1,z1), (x0,y1,z0), (-1,0,0));
        AddQuad(tris, (x1,y0,z1), (x1,y0,z0), (x1,y1,z0), (x1,y1,z1), (1,0,0));
    }
    public static void AddCylinder(List<GX_Vertex> tris, float cx, float y0, float cz, float r, float h, int segs)
    {
        float y1 = y0 + h;
        for (int i = 0; i < segs; i++)
        {
            double a0 = 2.0 * Math.PI * i / segs;
            double a1 = 2.0 * Math.PI * (i + 1) / segs;
            float nx0 = (float)Math.Cos(a0), nz0 = (float)Math.Sin(a0);
            float nx1 = (float)Math.Cos(a1), nz1 = (float)Math.Sin(a1);
            float x0 = cx + r * nx0, z0 = cz + r * nz0;
            float x1 = cx + r * nx1, z1 = cz + r * nz1;
            float u0 = (float)i / segs, u1 = (float)(i + 1) / segs;

            var v00 = MakeV(x0, y0, z0, nx0, 0, nz0, u0, 0);
            var v10 = MakeV(x1, y0, z1, nx1, 0, nz1, u1, 0);
            var v11 = MakeV(x1, y1, z1, nx1, 0, nz1, u1, 1);
            var v01 = MakeV(x0, y1, z0, nx0, 0, nz0, u0, 1);
            // CW winding for CULLFRONT
            tris.Add(v00); tris.Add(v11); tris.Add(v10);
            tris.Add(v00); tris.Add(v01); tris.Add(v11);
        }
    }
    public static void AddSphere(List<GX_Vertex> tris, float cx, float cy, float cz, float r, int slices, int stacks)
    {
        for (int st = 0; st < stacks; st++)
        {
            double phi0 = Math.PI * st / stacks;
            double phi1 = Math.PI * (st + 1) / stacks;
            for (int sl = 0; sl < slices; sl++)
            {
                double th0 = 2.0 * Math.PI * sl / slices;
                double th1 = 2.0 * Math.PI * (sl + 1) / slices;

                var p00 = SphV(cx, cy, cz, r, phi0, th0, (float)sl / slices, (float)st / stacks);
                var p10 = SphV(cx, cy, cz, r, phi0, th1, (float)(sl + 1) / slices, (float)st / stacks);
                var p11 = SphV(cx, cy, cz, r, phi1, th1, (float)(sl + 1) / slices, (float)(st + 1) / stacks);
                var p01 = SphV(cx, cy, cz, r, phi1, th0, (float)sl / slices, (float)(st + 1) / stacks);

                // CW winding for CULLFRONT
                if (st > 0)
                {
                    tris.Add(p00); tris.Add(p10); tris.Add(p11);
                }
                if (st < stacks - 1)
                {
                    tris.Add(p00); tris.Add(p11); tris.Add(p01);
                }
            }
        }
    }
    public static GX_Vertex SphV(float cx, float cy, float cz, float r, double phi, double th, float u, float v)
    {
        float nx = (float)(Math.Sin(phi) * Math.Cos(th));
        float ny = (float)Math.Cos(phi);
        float nz = (float)(Math.Sin(phi) * Math.Sin(th));
        return MakeV(cx + r * nx, cy + r * ny, cz + r * nz, nx, ny, nz, u, v);
    }
    public static void AddQuad(List<GX_Vertex> tris, (float x, float y, float z) p0, (float x, float y, float z) p1,
                        (float x, float y, float z) p2, (float x, float y, float z) p3, (float nx, float ny, float nz) n)
    {
        var v0 = MakeV(p0.x, p0.y, p0.z, n.nx, n.ny, n.nz, 0f, 1f);
        var v1 = MakeV(p1.x, p1.y, p1.z, n.nx, n.ny, n.nz, 1f, 1f);
        var v2 = MakeV(p2.x, p2.y, p2.z, n.nx, n.ny, n.nz, 1f, 0f);
        var v3 = MakeV(p3.x, p3.y, p3.z, n.nx, n.ny, n.nz, 0f, 0f);
        // CW winding (0, 2, 1) and (0, 3, 2) for CULLFRONT
        tris.Add(v0); tris.Add(v2); tris.Add(v1);
        tris.Add(v0); tris.Add(v3); tris.Add(v2);
    }
    public static GX_Vertex MakeV(float x, float y, float z, float nx, float ny, float nz, float u, float v)
        => new GX_Vertex { POS = new GXVector3(x, y, z), NRM = new GXVector3(nx, ny, nz), TEX0 = new GXVector2(u, v) };
    public static HSD_TOBJ MakeCheckerTexture(int w, int h, byte r1, byte g1, byte b1, byte r2, byte g2, byte b2)
    {
        var bgra = new byte[w * h * 4];
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
            {
                bool alt = ((x / 16) + (y / 16)) % 2 == 0;
                int o = (y * w + x) * 4;
                bgra[o + 0] = alt ? b1 : b2;
                bgra[o + 1] = alt ? g1 : g2;
                bgra[o + 2] = alt ? r1 : r2;
                bgra[o + 3] = 255;
            }
        return EncodeTOBJ(bgra, w, h);
    }
    // Vertical gradient with a sprinkle of lighter specks (cave / sky backdrops).
    public static HSD_TOBJ MakeGradientTexture(int w, int h, byte r1, byte g1, byte b1, byte r2, byte g2, byte b2)
    {
        var bgra = new byte[w * h * 4];
        var rng = new Random(7);
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
            {
                float k = y / (float)(h - 1);
                int o = (y * w + x) * 4;
                int add = rng.Next(100) < 3 ? 40 : 0;
                bgra[o + 0] = (byte)Math.Min(255, b1 + (b2 - b1) * k + add);
                bgra[o + 1] = (byte)Math.Min(255, g1 + (g2 - g1) * k + add);
                bgra[o + 2] = (byte)Math.Min(255, r1 + (r2 - r1) * k + add);
                bgra[o + 3] = 255;
            }
        return EncodeTOBJ(bgra, w, h);
    }

    public static HSD_TOBJ MakeStripeTexture(int w, int h, byte r1, byte g1, byte b1, byte r2, byte g2, byte b2)
    {
        var bgra = new byte[w * h * 4];
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
            {
                bool alt = (y / 8) % 2 == 0;
                int o = (y * w + x) * 4;
                bgra[o + 0] = alt ? b1 : b2;
                bgra[o + 1] = alt ? g1 : g2;
                bgra[o + 2] = alt ? r1 : r2;
                bgra[o + 3] = 255;
            }
        return EncodeTOBJ(bgra, w, h);
    }
    public static HSD_TOBJ EncodeTOBJ(byte[] rgba, int w, int h, bool modulate = false)
    {
        var tobj = new HSD_TOBJ
        {
            TexMapID    = GXTexMapID.GX_TEXMAP0,
            GXTexGenSrc = GXTexGenSrc.GX_TG_TEX0,
            Blending    = 1.0f,
            Flags       = TOBJ_FLAGS.LIGHTMAP_DIFFUSE | (modulate ? TOBJ_FLAGS.COLORMAP_MODULATE : TOBJ_FLAGS.COLORMAP_REPLACE) | TOBJ_FLAGS.COORD_UV,
            WrapS       = GXWrapMode.REPEAT,
            WrapT       = GXWrapMode.REPEAT,
            MagFilter   = GXTexFilter.GX_LINEAR,
            SX = 1f, SY = 1f, SZ = 1f,
        };
        tobj.EncodeImageData(rgba, w, h, GXTexFmt.CMP, GXTlutFmt.IA8);
        return tobj;
    }
    public static void SortRelocTable(string path)
    {
        var dat = File.ReadAllBytes(path);
        int dataSize   = (dat[4] << 24) | (dat[5] << 16) | (dat[6] << 8) | dat[7];
        int relocCount = (dat[8] << 24) | (dat[9] << 16) | (dat[10] << 8) | dat[11];
        int relocBase  = 0x20 + dataSize;
        if (relocCount <= 1 || relocBase + relocCount * 4 > dat.Length) return;

        var relocs = new uint[relocCount];
        for (int i = 0; i < relocCount; i++)
        {
            int o = relocBase + i * 4;
            relocs[i] = (uint)((dat[o] << 24) | (dat[o + 1] << 16) | (dat[o + 2] << 8) | dat[o + 3]);
        }
        Array.Sort(relocs);
        for (int i = 0; i < relocCount; i++)
        {
            int o = relocBase + i * 4;
            dat[o + 0] = (byte)(relocs[i] >> 24);
            dat[o + 1] = (byte)(relocs[i] >> 16);
            dat[o + 2] = (byte)(relocs[i] >> 8);
            dat[o + 3] = (byte)(relocs[i]);
        }
        File.WriteAllBytes(path, dat);
    }
    public static byte[] BuildCostumeColors()
    {
        var C = new Dictionary<string, (byte, byte, byte)>
        {
            ["Re"] = (220, 45, 45),  ["Bu"] = (55, 95, 230),  ["Gr"] = (60, 175, 70),   ["Ye"] = (240, 205, 40),
            ["Bk"] = (55, 55, 65),   ["Wh"] = (240, 240, 240), ["Gy"] = (95, 95, 105),  ["Or"] = (240, 130, 40),
            ["La"] = (150, 105, 225), ["Pi"] = (245, 135, 185), ["Aq"] = (70, 200, 215), ["LBu"] = (110, 175, 245),
        };
        (byte, byte, byte) rgb(int r, int g, int b) => ((byte)r, (byte)g, (byte)b);
        var kinds = new (byte, byte, byte)[][]
        {
            /* 00 Mario   */ new[] { rgb(225, 40, 40), C["Ye"], C["Bk"], C["Bu"], C["Gr"] },
            /* 01 Fox     */ new[] { rgb(200, 140, 70), C["Or"], C["Bu"], C["Gr"] },
            /* 02 Falcon  */ new[] { rgb(45, 75, 200), C["Gy"], C["Re"], C["Wh"], C["Gr"], C["LBu"] },
            /* 03 DK      */ new[] { rgb(140, 85, 45), C["Bk"], C["Re"], C["Bu"], C["Gr"] },
            /* 04 Kirby   */ new[] { rgb(250, 150, 195), C["Ye"], C["Bu"], C["Re"], C["Gr"], C["Wh"] },
            /* 05 Bowser  */ new[] { rgb(70, 150, 60), C["Re"], C["Bu"], C["Bk"] },
            /* 06 Link    */ new[] { rgb(60, 165, 60), C["Re"], C["Bu"], C["Bk"], C["Wh"] },
            /* 07 Sheik   */ new[] { rgb(60, 75, 170), C["Re"], C["LBu"], C["Gr"], C["Wh"] },
            /* 08 Ness    */ new[] { rgb(220, 50, 50), C["Ye"], C["Bu"], C["Gr"] },
            /* 09 Peach   */ new[] { rgb(245, 140, 190), C["Ye"], C["Wh"], C["Bu"], C["Gr"] },
            /* 0A Popo    */ new[] { rgb(70, 105, 235), C["Gr"], C["Or"], C["Re"] },
            /* 0B Nana    */ new[] { rgb(70, 105, 235), C["Gr"], C["Or"], C["Re"] },
            /* 0C Pikachu */ new[] { rgb(245, 215, 50), C["Re"], C["Bu"], C["Gr"] },
            /* 0D Samus   */ new[] { rgb(235, 125, 40), C["Pi"], C["Bk"], C["Gr"], C["La"] },
            /* 0E Yoshi   */ new[] { rgb(70, 190, 70), C["Re"], C["Bu"], C["Ye"], C["Pi"], C["Aq"] },
            /* 0F Jiggly  */ new[] { rgb(250, 175, 205), C["Re"], C["Bu"], C["Gr"], C["Ye"] },
            /* 10 Mewtwo  */ new[] { rgb(195, 170, 225), C["Re"], C["Bu"], C["Gr"] },
            /* 11 Luigi   */ new[] { rgb(60, 170, 70), C["Wh"], C["Aq"], C["Pi"] },
            /* 12 Marth   */ new[] { rgb(60, 90, 205), C["Re"], C["Gr"], C["Bk"], C["Wh"] },
            /* 13 Zelda   */ new[] { rgb(215, 150, 205), C["Re"], C["Bu"], C["Gr"], C["Wh"] },
            /* 14 YLink   */ new[] { rgb(60, 165, 60), C["Re"], C["Bu"], C["Wh"], C["Bk"] },
            /* 15 DrMario */ new[] { rgb(240, 240, 240), C["Re"], C["Bu"], C["Gr"], C["Bk"] },
            /* 16 Falco   */ new[] { rgb(65, 90, 205), C["Re"], C["LBu"], C["Gr"] },
            /* 17 Pichu   */ new[] { rgb(245, 215, 50), C["Re"], C["Bu"], C["Gr"] },
            /* 18 G&W     */ new[] { rgb(50, 50, 55), C["Re"], C["Bu"], C["Gr"] },
            /* 19 Ganon   */ new[] { rgb(120, 85, 60), C["Re"], C["Bu"], C["Gr"], C["La"] },
            /* 1A Roy     */ new[] { rgb(80, 110, 200), C["Re"], C["LBu"], C["Gr"], C["Ye"] },
        };
        var table = new byte[27 * 6 * 3];   // unlisted entries stay 0 = use the neutral colour
        for (int k = 0; k < kinds.Length; k++)
            for (int c = 0; c < kinds[k].Length && c < 6; c++)
            {
                int o = (k * 6 + c) * 3;
                (table[o], table[o + 1], table[o + 2]) = kinds[k][c];
            }
        return table;
    }

    public static void WriteBE32(byte[] buf, int off, int val)
    {
        buf[off] = (byte)(val >> 24); buf[off + 1] = (byte)(val >> 16);
        buf[off + 2] = (byte)(val >> 8); buf[off + 3] = (byte)val;
    }
    public static void WriteF(byte[] buf, int off, float v) => WriteBE32(buf, off, BitConverter.SingleToInt32Bits(v));

    // Replace one stage-select icon (iconProp tree joint / matanim / image index, keeping its own size
    // and formats) and one stage-name banner (224x56 I4) in MnSlMap.usd, in place.
    public static void PatchSss(string vanillaUsd, string outUsd, string iconProp, int iconJoint, int iconMat,
                                int iconImg, string iconBgra, int nameIdx, string nameBgra)
    {
        byte[] raw = File.ReadAllBytes(vanillaUsd);
        var f = new HSDRawFile(vanillaUsd);
        var dt = f["MnSelectStageDataTable"].Data;

        var root = (HSD_MatAnimJoint)dt.GetType().GetProperty(iconProp)!.GetValue(dt)!;
        var ma = root.TreeList[iconJoint].MaterialAnimation;
        for (int i = 0; i < iconMat; i++) ma = ma.Next;
        var ta = ma.TextureAnimation;
        var oldImg = ta.ImageBuffers[iconImg].Data;
        var tluts = ta.TlutBuffers;
        var oldTlut = tluts != null && iconImg < tluts.Length ? tluts[iconImg].Data : null;
        var t = new HSD_TOBJ();
        t.EncodeImageData(File.ReadAllBytes(iconBgra), oldImg.Width, oldImg.Height, oldImg.Format,
                          oldTlut != null ? oldTlut.Format : GXTlutFmt.RGB565);
        ReplaceInPlace(raw, oldImg.ImageData, t.ImageData.ImageData, "icon image");
        if (oldTlut != null && t.TlutData != null)
            ReplaceInPlace(raw, oldTlut.TlutData, t.TlutData.TlutData, "icon palette", allowShorter: true);

        var pName = (HSD_MatAnimJoint)dt.GetType().GetProperty("StageNameMatAnimJoint")!.GetValue(dt)!;
        var tn = pName.Child.Child.MaterialAnimation.TextureAnimation;
        var oldName = tn.ImageBuffers[nameIdx].Data;
        var nt = new HSD_TOBJ();
        nt.EncodeImageData(File.ReadAllBytes(nameBgra), oldName.Width, oldName.Height, oldName.Format, GXTlutFmt.IA8);
        ReplaceInPlace(raw, oldName.ImageData, nt.ImageData.ImageData, "stage name");

        File.WriteAllBytes(outUsd, raw);
        Console.WriteLine($"Patched MnSlMap.usd in place: {iconProp}[{iconJoint}].m{iconMat}[{iconImg}] {oldImg.Width}x{oldImg.Height} {oldImg.Format}, name[{nameIdx}]");
    }

    static void ReplaceInPlace(byte[] raw, byte[] oldBytes, byte[] newBytes, string what, bool allowShorter = false)
    {
        if (newBytes.Length > oldBytes.Length || (!allowShorter && newBytes.Length != oldBytes.Length))
            throw new Exception($"{what}: size {newBytes.Length} vs {oldBytes.Length}");
        int off = FindBytes(raw, oldBytes);
        if (off < 0) throw new Exception($"{what}: not found in MnSlMap.usd");
        Buffer.BlockCopy(newBytes, 0, raw, off, newBytes.Length);
        if (newBytes.Length < oldBytes.Length) Array.Clear(raw, off + newBytes.Length, oldBytes.Length - newBytes.Length);
    }

    static int FindBytes(byte[] h, byte[] n)
    {
        for (int i = 0; i <= h.Length - n.Length; i++)
        {
            int j = 0;
            while (j < n.Length && h[i + j] == n[j]) j++;
            if (j == n.Length) return i;
        }
        return -1;
    }

    // Empty animation tree with the same shape as a joint tree (keeps grAnime calls harmless).
    public static HSD_AnimJoint EmptyAnimTree(HSD_JOBJ j)
    {
        var a = new HSD_AnimJoint();
        if (j.Child != null) a.Child = EmptyAnimTree(j.Child);
        if (j.Next != null) a.Next = EmptyAnimTree(j.Next);
        return a;
    }

    // Set an existing general point (spawn, blast zone, camera...) on a stage.
    public static void SetPoint(SBM_Map_Head mh, PointType type, float x, float y)
    {
        var gp = mh.GeneralPoints.Array[0];
        var jl = gp.JOBJReference.TreeList;
        foreach (var p in gp.Points)
            if (p.Type == type && p.JOBJIndex < jl.Count)
            {
                jl[p.JOBJIndex].TX = x; jl[p.JOBJIndex].TY = y; jl[p.JOBJIndex].TZ = 0f;
            }
    }

    // Swap a vanilla map group's model for ours but keep the group's own camera, lights and fog:
    // the stage takes its light set from its main group (callback flag), so those must survive.
    public static void ReplaceModel(SBM_Map_GOBJ vanilla, SBM_Map_GOBJ built)
    {
        vanilla.RootNode = built.RootNode;
        vanilla.JointAnimations = built.JointAnimations;
        vanilla.MaterialAnimations = null;
        vanilla.ShapeAnimations = null;
        vanilla.CollisionLinks = built.CollisionLinks;
        vanilla.CollisionLinkCount = built.CollisionLinkCount;
        vanilla.CollisionLinks2 = null;
        vanilla.CollisionLinkCount2 = 0;
    }
}
