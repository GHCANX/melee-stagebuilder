// hsdtool: bakes Stage Builder plans into stage .dat files for Melee Unlocked (bake), plus inspection helpers.
static class Program
{
    static int Main(string[] args)
    {
        try { return Run(args); }
        catch (Exception e)
        {
            // An unhandled exception aborts the process (SIGABRT on Linux) and buries the message in a stack trace.
            Console.Error.WriteLine($"hsdtool: {e.Message}");
            Console.Error.WriteLine(e.StackTrace);
            return 1;
        }
    }

    static int Run(string[] args)
    {
        switch (args.Length > 0 ? args[0] : "")
        {
            // bake <host .dat from your ISO> <plan.json from stagebuilder/bake.py> <out .dat>
            case "bake": Bake.Run(args[1], args[2], args[3]); return 0;
            // base-overlay <base plan.json> <out .dat>: what the base stage adds, without game data (Overlay.cs)
            case "base-overlay": Overlay.Run(args[1], args[2]); return 0;
            // synth-base <out .dat> [host]: a minimal stand-in host file (tests only; not playable)
            case "synth-base": Synth.Base(args[1], args.Length > 2 ? args[2] : "battlefield", args.Length > 3 && args[3] == "rich"); return 0;
            // dump-deep <dat>: every map group, joint, DObj, point, collision array and root as text (join test)
            case "dump-deep": Dump.Deep(args[1]); return 0;
            // verify <baked .dat> <plan.json>: reload a baked file and check it against its plan (tests)
            case "verify": return Synth.Verify(args[1], args[2]);
            // dump-sbb2 <baked .dat> <out.bin>: extract raw sb_behaviours SBB2 payload (tests)
            case "dump-sbb2": return Synth.DumpSbb2(args[1], args[2]);
            case "dump": Dump.Stage(args[1]); return 0;
            // roles <stage.dat>: what each map group holds, numbers only (picking a host's backdrop groups)
            case "roles": Roles.Run(args[1]); return 0;
            // roles-joints <stage.dat> <group>: each joint of a map group, its meshes' box and texture names
            case "roles-joints": Roles.Joints(args[1], int.Parse(args[2])); return 0;
            case "anim": Dump.Anim(args[1], int.Parse(args[2])); return 0;
            case "dump-sss": Dump.Sss(args[1], args[2]); return 0;
            case "ledges":
            {
                var f = new HSDRaw.HSDRawFile(args[1]);
                var cd = f["coll_data"].Data as HSDRaw.Melee.Gr.SBM_Coll_Data;
                var c = cd!.Links.GroupBy(l => l.Flag.ToString()).Select(g => $"{g.Key}:{g.Count()}");
                Console.WriteLine(string.Join("  ", c));
                return 0;
            }
            default:
                Console.WriteLine("usage: bake <host.dat> <plan.json> <out.dat> | synth-base <out.dat> | verify <dat> <plan.json> | dump <dat>");
                return 1;
        }
    }
}
