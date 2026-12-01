// hsdtool: builds Stage Builder / Canvas stage .dat files (canvas, builder) and patches the
// stage-select screen (sss); dump / bounds / ledges / *-props are inspection helpers.
static class Program
{
    static int Main(string[] args)
    {
        switch (args.Length > 0 ? args[0] : "")
        {
            case "dump": Dump.Stage(args[1]); return 0;
            case "bounds": Takeover.Bounds(args[1]); return 0;
            case "anim": Dump.Anim(args[1], int.Parse(args[2])); return 0;
            // Stage Builder Canvas: base out blob [doc] [slot]: a 4096-byte StageDoc to bake in; target slot
            // (Canvas.Slots: GrMc default, GrFz, GrPu).
            case "canvas": Canvas.Build(args[1], args[2], args[3], args.Length > 4 ? args[4] : null, null, args.Length > 5 ? args[5] : "GrMc"); return 0;
            case "canvas-enums": Canvas.Enums(); return 0;
            // Stage Builder ISO (builder.c): base out blob starter.stagedoc template.xdelta markerOff [script.bin]
            case "builder": Canvas.BuildBuilder(args.Skip(1).ToArray()); return 0;
            case "sss":
                Kit.PatchSss(args[1], args[2], args[3], int.Parse(args[4]), int.Parse(args[5]), int.Parse(args[6]),
                             args[7], int.Parse(args[8]), args[9]);
                return 0;
            case "dump-sss": Dump.Sss(args[1], args[2]); return 0;
            case "ledges":
            {
                var f = new HSDRaw.HSDRawFile(args[1]);
                var cd = f["coll_data"].Data as HSDRaw.Melee.Gr.SBM_Coll_Data;
                var c = cd!.Links.GroupBy(l => l.Flag.ToString()).Select(g => $"{g.Key}:{g.Count()}");
                Console.WriteLine(string.Join("  ", c));
                return 0;
            }
            case "gobj-props":
                foreach (var pr in typeof(HSDRaw.Melee.Gr.SBM_Map_GOBJ).GetProperties()) Console.WriteLine($"{pr.Name}: {pr.PropertyType.Name}");
                return 0;
            case "sss-props":
            {
                var f = new HSDRaw.HSDRawFile(args[1]);
                var dt = f["MnSelectStageDataTable"].Data;
                foreach (var pr in dt.GetType().GetProperties()) Console.WriteLine($"{pr.Name}: {pr.PropertyType.Name}");
                return 0;
            }
            default: Console.WriteLine("usage: dump <dat> | dump-sss <usd> <dir>"); return 1;
        }
    }
}
