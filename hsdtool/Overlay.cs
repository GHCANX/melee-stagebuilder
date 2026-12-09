// base-overlay <plan.json> <out.dat>: everything the in-game editor's base stage adds to the host's file, baked into
// a stand-in host (Synth.Base) so that it holds no game data. The Melee Unlocked Stage Builder fork ships this file
// instead of hsdtool, and the game joins it onto the player's own retail stage file itself
// (mexstages/stagebuilder_fork/sb_base_merge.c): the map groups the host's roles use are taken from here, the others
// lose their meshes (as Bake.StripLeftovers), coll_data is this file's, the general points are set to this file's
// (as Bake.Points), and the sb_behaviours and sb_stage_<host> roots are added.
//
// Root "sb_base_overlay" tells the game how: "SBBO", version, the host's map group count, the mover group, then the
// count and indices of the replaced groups (big-endian u32 each). Only plans the join can reproduce exactly are
// accepted: white light, host music, no item rates or camera distance, no host background, no map part padding.
using System.Text.Json;
using HSDRaw;

static class Overlay
{
    public const int Version = 1;

    public static void Run(string planPath, string outPath)
    {
        using var json = JsonDocument.Parse(File.ReadAllText(planPath));
        var plan = json.RootElement;
        string host = plan.GetProperty("host").GetString()!;
        var roles = Bake.RolesOf(host);

        var light = plan.GetProperty("light").EnumerateArray().Select(e => e.GetInt32()).ToArray();
        bool white = light.All(c => c == 255) || light.All(c => c == 0);
        var bgs = plan.GetProperty("backgrounds").EnumerateArray().Select(e => e.GetString()).ToArray();
        if (!white || plan.GetProperty("music").ValueKind != JsonValueKind.Null ||
            plan.GetProperty("item_rates").GetArrayLength() != 0 ||
            plan.GetProperty("camera_distance").ValueKind != JsonValueKind.Null ||
            plan.GetProperty("points").GetProperty("items").GetArrayLength() != 0 ||
            bgs.Length == 0 || bgs.Contains("host") || plan.TryGetProperty("map_parts", out _))
            throw new Exception("base-overlay takes base stage plans only (stagebuilder/base_plan.py)");

        string synth = outPath + ".synth.tmp";
        try
        {
            Synth.Base(synth, host);
            Bake.Run(synth, planPath, outPath);
        }
        finally { File.Delete(synth); }

        var replaced = new SortedSet<int>(roles.Backgrounds) { roles.Static, roles.Movers, roles.SinglePlayerBg };
        var info = new List<int> { 0x5342424F /* SBBO */, Version, roles.Groups, roles.Movers, replaced.Count };
        info.AddRange(replaced);
        var buf = new byte[info.Count * 4];
        for (int i = 0; i < info.Count; i++)
        {
            buf[4 * i] = (byte)(info[i] >> 24); buf[4 * i + 1] = (byte)(info[i] >> 16);
            buf[4 * i + 2] = (byte)(info[i] >> 8); buf[4 * i + 3] = (byte)info[i];
        }
        var file = new HSDRawFile(outPath);
        file.Roots.Add(new HSDRootNode { Name = "sb_base_overlay", Data = new HSDAccessor { _s = new HSDStruct(buf) } });
        file.Save(outPath);
        Kit.SortRelocTable(outPath);
        Console.WriteLine($"base overlay for {host} written: {outPath}");
    }
}
