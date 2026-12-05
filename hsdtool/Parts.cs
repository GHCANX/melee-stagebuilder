// Reusable stage parts: the 16-texture bank, the procedural prop meshes and the prism / material helpers
// the baker (Bake.cs) builds every shape from. Index orders match stagebuilder/stagedoc.py (TEXTURES,
// PROP_KINDS); the prop collision boxes are mirrored in stagebuilder/bake.py PROP_BOX.
using HSDRaw.Common;
using HSDRaw.GX;
using HSDRaw.Melee.Gr;
using HSDRaw.Tools;

static class Parts
{
    public static readonly string[] TexNames = { "grass", "dirt", "stone", "brick", "wood", "metal", "ice", "lava",
                                                 "sand", "checker", "white", "water", "tile", "grate", "cloud", "space" };

    public static HSD_POBJ Mesh(POBJ_Generator gen, List<GX_Vertex> tris)
    {
        var attrs = new[] { GXAttribName.GX_VA_POS, GXAttribName.GX_VA_NRM, GXAttribName.GX_VA_TEX0 };
        var pobj = gen.CreatePOBJsFromTriangleList(tris, attrs, null);
        for (var pp = pobj; pp != null; pp = pp.Next)
            pp.Flags = (pp.Flags & ~POBJ_FLAG.CULLBACK) | POBJ_FLAG.CULLFRONT;
        return pobj;
    }

    public static HSD_MOBJ Mobj(HSD_TOBJ tex) => new HSD_MOBJ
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

    public static (float x, float y)[] Rect(float x0, float x1, float y0, float y1) => new[] { (x0, y1), (x1, y1), (x1, y0), (x0, y0) };
    static (float x, float y)[] Ngon(float cx, float cy, float rx, float ry, int n) =>
        Enumerable.Range(0, n).Select(i =>
        {
            double a = Math.PI / 2 + Math.PI / n - i * 2 * Math.PI / n;                     // clockwise
            return (cx + (float)(rx * Math.Cos(a)), cy + (float)(ry * Math.Sin(a)));
        }).ToArray();

    // Prism of a clockwise star-shaped outline, depth 2 zh, planar UVs (tile world units per repeat).
    public static void PPrism(List<GX_Vertex> tris, (float x, float y)[] p, float zh, float tile)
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

    // A TObj of its own with the same settings, sharing t's image data (written once in the file).
    public static HSD_TOBJ Share(HSD_TOBJ t) => new HSD_TOBJ
    {
        TexMapID = t.TexMapID, GXTexGenSrc = t.GXTexGenSrc, Blending = t.Blending, Flags = t.Flags,
        WrapS = t.WrapS, WrapT = t.WrapT, MagFilter = t.MagFilter, RepeatS = t.RepeatS, RepeatT = t.RepeatT,
        SX = t.SX, SY = t.SY, SZ = t.SZ, ImageData = t.ImageData, TlutData = t.TlutData,
    };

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
