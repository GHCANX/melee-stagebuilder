# Melee Stage Builder for Melee Unlocked

Build Super Smash Bros. Melee stages in your browser or inside the game, then bake them into stage files that
[Melee Unlocked](https://github.com/hero88go/melee-unlocked) loads like any other stage mod.

Stages are **data only**: a rebuilt Battlefield (`GrNBa.dat`) or Final Destination (`GrNLa.dat`) file that the
retail stage code drives. The same file works on Melee Unlocked's Source Port, its Static Recomp and Dolphin.
Moving and spinning shapes are baked as looping joint animations, so they are rollback-safe and draw smoothly
at unlocked frame rates.

Checked against **Melee Unlocked 1.0.62** (host API 41).

## Install

### From a release (recommended)

Download the latest [release](https://github.com/GHCANX/melee-stagebuilder/releases/latest) and unpack it
anywhere:

| Asset | What it is |
|---|---|
| `melee-stagebuilder-vX.Y.Z-any-os.zip` (or `.tar.gz`) | The editor, the exporter and a prebuilt `hsdtool`. Linux, macOS and Windows. |
| `melee_game-muA.B.C-linux-x86_64.so` | Optional: the game library with the in-game editor, built for Melee Unlocked **A.B.C** only. |

You also need:

- Python 3.10+ with Pillow: `pip install -r requirements.txt` in the unpacked folder.
- The [.NET 8 runtime](https://dotnet.microsoft.com/download/dotnet/8.0) (the SDK works too) to run `hsdtool`.
- Your own vanilla **Melee NTSC 1.02 ISO**. It is only read; nothing from it leaves your machine.
- A Melee Unlocked install. For the in-game editor it must be the version in the `.so` file's name.

The tool is not on PyPI: it runs from its folder, because the editor page and `hsdtool` live beside the
Python code.

### From source

```bash
git clone https://github.com/GHCANX/melee-stagebuilder
cd melee-stagebuilder
pip install -r requirements.txt
```

This needs the **.NET 8 SDK** instead of the runtime: `hsdtool` (C#) is built on first use, and rebuilt when its
sources change. `HSDRaw.dll` from [HSDLib](https://github.com/Ploaj/HSDLib) (MIT) is vendored in
`hsdtool/lib/`. For the in-game editor on Windows, on another Melee Unlocked version, or on a commit newer than
the release, build the game library yourself (see [The editors](#the-editors)).

## Quick start

From the unpacked release or the repository root:

```bash
./stagebuilder.sh --iso path/to/melee.iso \
                  --melee path/to/MeleeUnlocked \
                  --game-dll path/to/melee_game.so \
                  --open
```

On Windows use `stagebuilder.bat` with the same arguments. Either script runs `python3 stagebuilder/serve.py`,
which you can also call directly. `--game-dll` is optional.

This opens the editor (`editor/index.html`) in your browser with a local bridge on `127.0.0.1:8765`:

- **Bake Now** writes the stage to `exported/<name>/`.
- **Bake & Launch** also starts Melee Unlocked with the stage loaded as a mod layer and goes straight into a
  2-player VS match on it. Add `--menu` to start on the main menu instead.
- With `--game-dll`, the match starts by itself (99 stocks, no clock) and opens in the in-game editor.

`--melee` takes the install folder, the game binary (`melee_source` / `melee_source.exe`) or the
`MeleeUnlocked` launcher. The updater writes new releases over the same folder, so the tool prints the version
actually installed (from its `README.txt`).

The editor also works offline on its own: open `editor/index.html`, build, and **Save** a `<name>.json`.

## The editors

**Browser editor**: boxes, ramps, circles, slabs, free-form polygons, props, spawns, respawn, up to 20 item
spawn points, camera bounds and blast zone, move and spin behaviours, music, light tint, up to three
backgrounds, item frequencies and camera zoom. It checks the stage against Melee's 1,535-line collision budget
as you work.

**In-game editor** (native module): place and edit shapes in a running match, with
crumble, bounce, conveyor and breakable shapes, flippers and item spawners. Up to four players can edit
together online, each with their own cursor and private menu. **L + R + D-Pad Up** switches between editing
and playtest. Edits are saved to `Mods/StageBuilder/ingame_stage.json`. Full controls are in
[`native/stagebuilder/README.md`](native/stagebuilder/README.md).

Shapes you place in the in-game editor show up in the browser editor (dashed, under *In-game editor*) when you
leave edit mode; **Add to stage** makes them ordinary shapes, and the next Bake & Launch bakes them and takes
them off the in-game layer. The in-game stage menu (**Z + D-Pad Up**) has an **Export** row: the running bridge
bakes the stage with the in-game shapes into `exported/<name>/`, and the browser offers the zip.

To build the game library, check out Melee Unlocked at the tag that matches your install (for example
`v1.0.62`) and run:

```bash
python3 scripts/install_native_module.py path/to/melee-unlocked --build
```

The library is written to `path/to/melee-unlocked/build-stagebuilder/`. A library from another version stops
the game with `refused host API version`, so rebuild (or download the matching release asset) after every
Melee Unlocked update. Each release ships a Linux library for the Melee Unlocked version it was checked
against; the manual **Build Custom Melee Unlocked** GitHub Actions workflow builds Linux and Windows binaries
for other versions.

## Command-line export

```bash
python3 stagebuilder/mu_export.py my_stage.json --iso path/to/melee.iso [--native] [--launch path/to/MeleeUnlocked]
```

`--native` adds the behaviour table that the in-game module reads (crumble, bounce, conveyor, breakable,
objects, title card). `--install MU_DIR` copies the stage into `MU_DIR/Mods/Files`. `--mex` also writes an
m-ex stage descriptor. Old `.stagedoc` files from the console edition still load. Run with `--help` for all
options.

`exported/<name>/` holds:

| File | Use |
|---|---|
| `<name>.zip` | Import in Melee Unlocked: PC Settings (F1) > **Mods** > **Import / Refresh**, then restart. |
| `files/GrNBa.dat` (or `GrNLa.dat`) | A files pack for `--mod-dir exported/<name>/files`, or copy it into `Mods/Files`. |
| `screenshot_0.png` | Layout preview (shown in Mods). |
| `<name>.plan.json` | The baked geometry, collision and settings, for inspection. |
| `mex/` | With `--mex`: the stage file and an m-ex descriptor. |

**Online play.** Melee Unlocked treats a built stage as a skin online: Unranked, Teams and Party keep
Battlefield's own collision and draw your stage over it. Play built stages offline, or in Direct with
*Mods in Direct* on at both ends.

## Development

Run the tests (unittest; no game data needed, but they use .NET 8, Node and gcc):

```bash
python3 -m unittest discover -s tests -v
```

**Releases.** Pushing a `vX.Y.Z` tag runs `.github/workflows/release.yml`: it runs the tests, builds the
any-OS bundle and the game library for `TESTED_MU_VERSION` (`stagebuilder/mu_export.py`), and publishes them
as a GitHub release. Run it by hand to get the same files as workflow artifacts without a release.

**Auto-merge.** `.github/workflows/auto-merge.yml` merges a pull request into `main` as soon as CI passes on
it, when GHCANX opened it from a branch of this repository (Claude's pull requests included). Forks, other
authors, drafts and pull requests labelled `no-automerge` wait for a manual merge. The merge commit is made by
`github-actions[bot]`, so no personal email lands in history.

| Path | What |
|---|---|
| `editor/index.html` | The browser editor: one file, no build step. |
| `stagebuilder/` | Python: `serve.py` (bridge), `mu_export.py` (export and launch), `bake.py` (geometry and collision), `stagedoc.py`, `preview.py`, `iso.py`. |
| `hsdtool/` | C# (.NET 8) tool that writes the plan into the host `.dat` with HSDRaw. |
| `native/stagebuilder/` | Rollback-safe C module for Melee Unlocked: behaviours and the in-game editor. |
| `scripts/install_native_module.py` | Installs the native module into a Melee Unlocked checkout and builds it. |
| `examples/` | Example stages. |
| `tests/` | `test_bake.py`, `test_hsdtool.py`, `test_editor.py`, `test_native_module.py`. |
| `docs/stage_builder.md` | Design notes: the bake, Melee Unlocked and m-ex findings, the format, and verification status. |

## License

Free for noncommercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE.md): download it, change
it, share it and build stages with it. Commercial use, including selling modified versions, needs a separate
license; contact admin@ssbm.win. The native module in `native/stagebuilder/` is GPL-3.0-or-later, like Melee
Unlocked, which it is built into; the `melee_game` library on the releases page is Melee Unlocked's own GPL code
at the tag in its name plus that module. `HSDRaw.dll` is MIT. Contributions are welcome; see
[CONTRIBUTING.md](CONTRIBUTING.md).

This project is not affiliated with Nintendo or HAL Laboratory. The repository holds no Nintendo game data:
every build reads the one stage file it needs from your own ISO, and outputs are written only to your machine.
