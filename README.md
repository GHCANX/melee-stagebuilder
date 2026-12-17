# Melee Stage Builder: tools and native module

This repository is where the Stage Builder for [Melee Unlocked](https://github.com/hero88go/melee-unlocked) is
developed. Players don't download anything from here: the Stage Builder ships built into Melee Unlocked's game
library. Get it from [Melee Unlocked's releases](https://github.com/hero88go/melee-unlocked/releases). Changes reach Melee Unlocked through
**[GHCANX/melee-unlocked](https://github.com/GHCANX/melee-unlocked)** ("the fork" below), where they are tried first. In the game you
build stages with the in-game editor (**VS Mode > Stage Builder**), export them as `.sbstage` files, import other
players' stages and play them on the **Custom stage** tile, online too.

> **The browser editor is retired.** Earlier versions had a browser editor (`editor/index.html`) with a local
> server (`stagebuilder.sh` / `serve.py`) for Bake & Launch. Everything it did is now done in the game, so it was
> removed. Its local server also accepted requests from any website, so please don't run an old copy. It is still in
> git history (before this change) and in the old v0.6.0 release, which is no longer maintained.

Stages are **data only**: a rebuilt Battlefield (`GrNBa.dat`) or Final Destination (`GrNLa.dat`) file that the
retail stage code drives. Moving, spinning and swinging shapes are baked as looping joint animations, so they are
rollback-safe and draw smoothly at unlocked frame rates. Crumble, bounce, conveyor, breakable and pendulum shapes,
flippers and item spawners are run by the native module. `examples/pendulum_pit.json` is Pendulum Pit, the first of
the xdelta physics stages ported to a `.sbstage`.

Checked against **Melee Unlocked 1.0.94** (host API 44).

## What is here, and what the fork takes from it

| Path | What | Used by the fork |
|---|---|---|
| `native/stagebuilder/` | The native module (C, GPL-3.0-or-later): the in-game editor, the live pool, behaviours, the `.sbstage` loader and exporter. See its [README](native/stagebuilder/README.md). | Copied into `sourceport/game/mexstages/stagebuilder/` |
| `hsdtool/` | C# (.NET 10) tool on HSDRaw: bakes a plan into a host `.dat`, makes the base stage overlays (`base-overlay`), and checks files (`verify`, `dump-deep`, `synth-base`). | Built by the fork's `kit` job |
| `stagebuilder/bake.py`, `base_plan.py` | The geometry and collision baker, and the editor base stage's plans (the live pool on an empty host). | `base_plan.py` + `bake.py` in the `kit` job |
| `stagebuilder/stagedoc.py`, `sbstage.py` | The stage format (StageDoc JSON, old binary `.stagedoc`) and the shareable `.sbstage` zip: `sbstage.py check` / `pack`. | Rules the game's loader follows |
| `stagebuilder/mu_export.py`, `ingame.py`, `iso.py`, `preview.py`, `prereqs.py` | Command-line baking from your own ISO, installing a stage into a Melee Unlocked folder (any slot), and the checks for Python, Pillow and .NET. | Optional, for developers and modders |
| `scripts/` | `install_native_module.py` (build the module into plain Melee Unlocked), `mu_check.sh` and `mu_compat.py` (follow new Melee Unlocked releases). | |
| `examples/` | Example stages. | |
| `tests/` | Unit tests, the hsdtool checks, the native module tests and the `.sbstage` fuzzer. | |
| `docs/stage_builder.md` | Design notes: the bake, the in-game editor, the fork's menus, `.sbstage`, m-ex findings and what was checked in game. | |

How it fits together:

1. Change the module or tools here, on a branch, with the tests passing.
2. Merge into `staging`; CI runs there, and `auto-merge.yml` brings `staging` into `main` when it passes.
3. In the fork ([GHCANX/melee-unlocked](https://github.com/GHCANX/melee-unlocked)), copy `native/stagebuilder/` to `sourceport/game/mexstages/stagebuilder/` and write this repository's
   commit into `sourceport/game/mexstages/stagebuilder/UPSTREAM` (one commit, "Sync Stage Builder module (...)").
   The fork's `kit` job builds `StageBuilder/base_<host>.overlay.dat` with `hsdtool` and `base_plan.py` from that
   commit, and its CI checks that the game's join of an overlay matches `hsdtool`'s own bake.
4. From the fork the changes go to upstream Melee Unlocked, whose releases carry the game library and the kit for
   players.

## Command-line tools

These need Python 3.10+ with Pillow and .NET 10. `python3 stagebuilder/prereqs.py` checks them and offers to install
what is missing (`--check` only reports). You bring your own vanilla **Melee NTSC 1.02 ISO**; it is only read.

```bash
python3 stagebuilder/sbstage.py check my_stage.sbstage          # validate a shared stage
python3 stagebuilder/sbstage.py pack stage.json -o my.sbstage   # make one from a stage JSON
python3 stagebuilder/mu_export.py my_stage.sbstage --iso path/to/melee.iso --native
```

`mu_export.py` takes a stage JSON or a `.sbstage` and writes `exported/<name>/`:

| File | Use |
|---|---|
| `<name>.zip` | Import in Melee Unlocked: PC Settings (F1) > **Mods** > **Import / Refresh**, then restart. |
| `files/GrNBa.dat` (or `GrNLa.dat`) | A files pack for `--mod-dir exported/<name>/files`, or copy it into `Mods/Files`. |
| `screenshot_0.png` | Layout preview (shown in Mods). |
| `<name>.plan.json` | The baked geometry, collision and settings, for inspection. |
| `mex/` | With `--mex`: the stage file and an m-ex stage descriptor. |

`--native` adds the behaviour table the native module reads (crumble, bounce, conveyor, breakable, objects, title
card). `--install MU_DIR` copies the stage into `MU_DIR/Mods/Files` and makes it the fork's session stage, with its
shapes editable in game; `--slot GrOp` bakes it for another stage's slot. `--launch` starts Melee Unlocked straight
into a match on it. Run with `--help` for all options.

A baked `.dat` is Battlefield's or Final Destination's file from your own disc, rebuilt: it holds Nintendo data and
is for your own install only. Share stages as `.sbstage` files.

## Building the module into plain Melee Unlocked

For development without the fork, check out Melee Unlocked at a tag (for example `v1.0.94`) and run:

```bash
python3 scripts/install_native_module.py path/to/melee-unlocked --build
```

The library is written to `path/to/melee-unlocked/build-stagebuilder/`, and `mu_export.py --launch … --game-dll`
loads it. A library from another version stops the game with `refused host API version`. The fork's own menus (VS
Mode row, Custom stage tile, online stage transfer, base stage) are not part of this build.

## Development

Run the tests (no game data needed; they use the .NET 10 SDK and gcc, and skip what is missing):

```bash
python3 -m unittest discover -s tests -v
```

**Staging and auto-merge.** CI runs only on the `staging` branch: open pull requests into `staging` (they run
no checks by themselves; run the tests locally) and merge them there. Each push to `staging` runs CI once, and when it
passes `.github/workflows/auto-merge.yml` merges the commit CI tested into `main`. To hold `main` back, open a pull
request `staging` -> `main` as a draft or label it `no-automerge`. The merge commit
is made by `github-actions[bot]`, so no personal email lands in history.

**New Melee Unlocked releases.** `.github/workflows/watch-melee-unlocked.yml` checks hourly for a release newer than
`TESTED_MU_VERSION` (`stagebuilder/mu_export.py`), builds the module against it and opens a `mu-compat/vX.Y.Z` pull
request, or an issue when that fails.

**Releases.** This repository no longer publishes releases. Players get the Stage Builder from
[Melee Unlocked's releases](https://github.com/hero88go/melee-unlocked/releases).

## License

Free for noncommercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE.md): download it, change
it, share it and build stages with it. Commercial use, including selling modified versions, needs a separate
license; contact admin@ssbm.win. The native module in `native/stagebuilder/` is GPL-3.0-or-later, like Melee
Unlocked, which it is built into. `HSDRaw.dll` is MIT. Contributions are welcome; see
[CONTRIBUTING.md](CONTRIBUTING.md).

This project is not affiliated with Nintendo or HAL Laboratory. The repository holds no Nintendo game data:
every build reads the one stage file it needs from your own ISO, and outputs are written only to your machine.
