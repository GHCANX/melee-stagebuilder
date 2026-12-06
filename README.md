# Melee Stage Builder for Melee Unlocked

Build a Super Smash Bros. Melee stage in your browser, then bake it into a stage file that
[Melee Unlocked](https://github.com/hero88go/melee-unlocked) loads like any other stage mod.

Melee Unlocked's main engine, the Source Port, runs Melee from C source. It never runs PowerPC code from
a disc. So this Stage Builder makes **data-only** stages. Each stage is a rebuilt Battlefield file that
Battlefield's own code drives, with no code of its own. The same file works on the Source Port, on the
Static Recomp and in Dolphin.

- **Editor** (`editor/index.html`, opens offline in any browser): boxes, ramps, circles, slabs, free-form
  polygons, props, spawns, respawn, up to 20 item spawn points, camera bounds and blast zone. It checks the
  stage against Melee's 1,535-line collision budget as you work.
- **Moving shapes**: a shape can move back and forth or spin. These are baked into looping joint
  animations, so they are rollback-safe and Melee Unlocked draws them smoothly at unlocked frame rates.
- **Stage settings**: music, light tint, up to three backgrounds (Battlefield's code switches between them
  during a match), item frequencies and camera zoom range.
- **Export**: a zip that Melee Unlocked imports with its preview image, a files pack for `--mod-dir` or
  `Mods/Files`, and optionally an m-ex stage descriptor.

## Quick start

1. Open `editor/index.html` and build a stage. Press **Play** to preview the moving shapes. **Save**
   downloads `<name>.json`.
2. Bake it with your own Melee NTSC 1.02 ISO. The ISO is only read; nothing from it leaves your machine:
   ```bash
   python3 stagebuilder/mu_export.py my_stage.json --iso melee.iso
   ```
3. In Melee Unlocked, open PC Settings (F1), go to **Mods**, choose **Import / Refresh**, and pick
   `exported/my_stage/my_stage.zip`. Restart when it asks, then choose Battlefield.

Tested with Melee Unlocked 1.0.62. The updater writes each release over the same folder, so a folder named
`MeleeUnlocked-1.0.51` can hold 1.0.62: `--install`, `--launch` and `--melee` print the version actually
installed (from its `README.txt`).

To try a stage straight away instead, launch Melee Unlocked with it loaded as a mod layer. Pass your Melee Unlocked folder, its game binary (`melee_source` on Linux/macOS, `melee_source.exe` on Windows) or its `MeleeUnlocked` launcher; the game binary is what gets started, because the launcher does not pass the stage on:

```bash
python3 stagebuilder/mu_export.py my_stage.json --iso path/to/melee.iso --launch path/to/MeleeUnlocked
```

Or run the local browser bridge for one-click **Bake Now** / **Bake & Launch** right inside the editor:

```bash
./stagebuilder.sh --iso path/to/melee.iso --melee path/to/MeleeUnlocked --open
```

(On Windows, use `stagebuilder.bat` or `python stagebuilder/serve.py ...`.)

`--launch` and **Bake & Launch** go straight into a 2-player VS match on the stage (two Foxes; your
controllers take over half a second in), with no menus to click through. Pass `--menu` to start on the main
menu instead. With a game library built with the native module (see below), add
`--game-dll path/to/melee_game.so`: the match then starts by itself with 99 stocks and no clock, and opens in
the in-game editor (toggle it with **L + R + D-Pad Up**). The library must be built from the same Melee Unlocked
version as the install.

Shapes you place in the in-game editor show up in the browser editor (dashed, under *In-game editor*) when you
leave edit mode; **Add to stage** makes them ordinary shapes, and the next Bake & Launch bakes them and takes
them off the in-game layer. The in-game stage menu (**Z + D-Pad Up**) has an **Export** row: the running bridge
bakes the stage with the in-game shapes into `exported/<name>/`, and the browser offers the zip.

Both **Battlefield (`GrNBa.dat`)** and **Final Destination (`GrNLa.dat`)** are supported as host stages.

### What you get

`exported/<name>/` holds:

| File | Use |
|---|---|
| `<name>.zip` | Melee Unlocked import: `<Name> (GrNBa).dat`, `screenshot_0.png` (the preview in Mods) and the stage source. You can install several stages and pick one in Mods, or turn on *Random installed stage skin each match*. |
| `files/GrNBa.dat` | A files pack. Pass it with `--mod-dir exported/<name>/files`, or copy `GrNBa.dat` into Melee Unlocked's `Mods/Files` folder (`--install MU_DIR` does the copy). |
| `screenshot_0.png` | A flat preview of the layout. |
| `<name>.plan.json` | The baked geometry, collision and settings, for inspection. |
| `mex/` | With `--mex`: the stage file plus a descriptor for adding it to an m-ex build as a new stage that uses Battlefield's code. |

**Online play.** Since Melee Unlocked 1.0.57 (this exporter is checked against 1.0.62), a built stage
stays on online as a look only. Unranked, Teams and Party keep Battlefield's own collision, spawns and blast
zones, and draw your stage's models over them, so a platform can show where there is no floor (the game's log
says `the skin draws floor N away from its collision`). Opponents need no same files. Play built stages
offline, or in Direct with *Mods in Direct* on at both ends, where the whole stage is used. In YouGame mode,
`Mods/Files` is ignored and mods come from the listing.

### Native Melee Unlocked module (`--native`) & Online Multiplayer In-Game Editor

Data-only stages (the default) work on stock Battlefield or Final Destination in Melee Unlocked with zero code changes. To bring
back **every feature from the console/ISO edition** plus a **multiplayer online in-game editor** on the Source Port:

- **Crumble, bounce, conveyor, and breakable shapes**
- **Stage-fixed flippers and timed item spawners**
- **In-match title card**
- **Online Multiplayer In-Game Editor**: up to 4 players edit together with independent cursors, polygon tool, stage presets, mirror X, undo/redo, and **private per-player text menus** (invisible to other online players).

Bake with `--native`:

```bash
python3 stagebuilder/mu_export.py my_stage.json --iso melee.iso --native
```

To build a custom Melee Unlocked with the native Stage Builder module installed:

```bash
python3 scripts/install_native_module.py /path/to/melee-unlocked --build
```

Or trigger the **Build Custom Melee Unlocked** GitHub Actions workflow (`.github/workflows/build-melee-unlocked.yml`) for Linux and Windows builds. See `native/stagebuilder/README.md` for full controller mappings and online architecture.

Old `.stagedoc` files from the console edition still load: `mu_export.py old.stagedoc --iso melee.iso`.

## Building from source

Requirements:

- Python 3.10+ with Pillow (`pip install -r requirements.txt`, or `pip install -e .` to install the `melee-stagebuilder` CLI commands).
- The .NET 8 SDK. `mu_export.py` builds `hsdtool` on first use (and rebuilds automatically when C# sources change). `HSDRaw.dll`, from
  [HSDLib](https://github.com/Ploaj/HSDLib), is vendored in `hsdtool/lib/`.
- Your Melee NTSC 1.02 ISO (`--iso`, or set `MELEE_ISO`).

Run the tests. Neither suite needs game data:

```bash
python3 -m unittest discover -s tests -v
```

## Repository layout

| Path | What |
|---|---|
| `editor/index.html` | The browser editor: a single file with no build step. Supports all shapes, polygons, stage presets, Shift-click multi-select, behaviours, objects, item rates, camera zoom, undo/redo, stage library, direct `.zip` download, and light/dark themes. |
| `stagebuilder/` | Python package (`pyproject.toml`): `stagedoc.py`, `bake.py`, `mu_export.py`, `serve.py`, `preview.py`, `iso.py`. |
| `hsdtool/` | C# (.NET 8). `Bake.cs` writes a plan (and optional `sb_behaviours` SBB2 table) into the host `.dat`. `Parts.cs` holds the textures and prop meshes. `Synth.cs` is the test host and verifier. |
| `native/stagebuilder/` | Rollback-safe C implementation (`gr_stagebuilder.c`, `sb_editor.c`, `sb_live_pool.c`, `mu_gr_stagebuilder.c`) of all ISO runtime features and the multiplayer online in-game editor for Melee Unlocked's `sourceport/game/mexstages/stagebuilder/`. |
| `scripts/install_native_module.py` | Installs `native/stagebuilder/` into a Melee Unlocked checkout and optionally runs CMake (`-DMU_MEX_STAGES=ON`). |
| `examples/` | Example stages. `mu_showcase.json` uses moving shapes, three backgrounds and item frequencies. |
| `tests/` | `test_bake.py`, `test_hsdtool.py`, `test_editor.py`, and `test_native_module.py`. |
| `docs/stage_builder.md` | Design notes: how the bake works, the Melee Unlocked and m-ex findings, the format reference, and what is still unverified. |

## Legal

The repo holds no Nintendo game data. Builds read the one file they need from your own ISO.
