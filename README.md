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

To try a stage straight away instead, launch Melee Unlocked with it loaded as a mod layer (pass your Melee Unlocked folder or binary — `melee_source` on Linux/macOS, `melee_source.exe` on Windows):

```bash
python3 stagebuilder/mu_export.py my_stage.json --iso path/to/melee.iso --launch path/to/MeleeUnlocked
```

Or run the local browser bridge for one-click **Bake Now** / **Bake & Launch** right inside the editor:

```bash
./stagebuilder.sh --iso path/to/melee.iso --melee path/to/MeleeUnlocked --open
```

(On Windows, use `stagebuilder.bat` or `python stagebuilder/serve.py ...`.)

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

**Online play.** Melee Unlocked only allows stage mods online when they change textures alone. A built
stage changes gameplay, so with the zip import it is offline-only, and online matches use the standard
Battlefield. A files pack in `Mods/Files` makes your game a mod build: online Direct then matches you only
with players who have the same files.

### Native Melee Unlocked module (`--native`)

Data-only stages (the default) work on stock Battlefield in Melee Unlocked with zero code changes. To bring
back **every feature from the console/ISO edition** on the Source Port:

- **Crumble, bounce, conveyor, and breakable shapes**
- **Stage-fixed flippers and timed item spawners**
- **In-match title card**

bake with `--native`:

```bash
python3 stagebuilder/mu_export.py my_stage.json --iso melee.iso --native
```

This embeds a big-endian `SBB2` table in the stage's `sb_behaviours` root symbol for the native `MuGrStage`
module in `native/stagebuilder/` (drop into Melee Unlocked's `sourceport/game/mexstages/stagebuilder/`).
Without `--native`, those behaviours are baked as static shapes and objects are left out with a warning.

Old `.stagedoc` files from the console edition still load: `mu_export.py old.stagedoc --iso melee.iso`.

## Building from source

Requirements:

- Python 3.10+ with Pillow (`pip install -r requirements.txt`).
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
| `editor/index.html` | The browser editor: a single file with no build step. Supports all shapes, behaviours, objects, item rates, camera zoom, undo/redo, and light/dark themes. |
| `stagebuilder/stagedoc.py` | The StageDoc format: JSON, plus the binary `.stagedoc` from the console edition. |
| `stagebuilder/bake.py` | Turns a StageDoc into a bake plan: world-space meshes, typed collision lines and groups, moving shapes, settings, `--native` SBB2 metadata, and warnings. |
| `stagebuilder/mu_export.py` | The export driver: reads the host file from your ISO, runs `hsdtool bake`, and writes the zip, files pack, preview and m-ex descriptor. |
| `stagebuilder/preview.py`, `iso.py` | The preview renderer and the disc reader. |
| `hsdtool/` | C# (.NET 8). `Bake.cs` writes a plan (and optional `sb_behaviours` SBB2 table) into the host `.dat`. `Parts.cs` holds the textures and prop meshes. `Synth.cs` is the test host and verifier. |
| `native/stagebuilder/` | Rollback-safe C implementation (`gr_stagebuilder.c`, `mu_gr_stagebuilder.c`) of all ISO runtime features for Melee Unlocked's `sourceport/game/mexstages/stagebuilder/`. |
| `examples/` | Example stages. `mu_showcase.json` uses moving shapes, three backgrounds and item frequencies. |
| `tests/` | `test_bake.py`, `test_hsdtool.py`, `test_editor.py`, and `test_native_module.py`. |
| `docs/stage_builder.md` | Design notes: how the bake works, the Melee Unlocked and m-ex findings, the format reference, and what is still unverified. |

## Legal

The repo holds no Nintendo game data. Builds read the one file they need from your own ISO.
