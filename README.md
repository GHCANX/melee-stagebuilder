# Melee Stage Builder for Melee Unlocked

Build Super Smash Bros. Melee stages in your browser or inside the game, then bake them into stage files that
[Melee Unlocked](https://github.com/hero88go/melee-unlocked) loads like any other stage mod.

Stages are **data only**: a rebuilt Battlefield (`GrNBa.dat`) or Final Destination (`GrNLa.dat`) file that the
retail stage code drives. The same file works on Melee Unlocked's Source Port, its Static Recomp and Dolphin.
Moving and spinning shapes are baked as looping joint animations, so they are rollback-safe and draw smoothly
at unlocked frame rates.

Checked against **Melee Unlocked 1.0.64** (host API 41).

## Usage

**1. Get it.** Download `melee-stagebuilder-vX.Y.Z-any-os.zip` from the
[latest release](https://github.com/GHCANX/melee-stagebuilder/releases/latest) and unpack it anywhere, or clone
the repository (`git clone https://github.com/GHCANX/melee-stagebuilder`). The tool runs from its folder; it is
not on PyPI.

**2. Run it** from that folder (on Windows, `stagebuilder.bat` with the same arguments):

```bash
./stagebuilder.sh --iso path/to/melee.iso --melee path/to/MeleeUnlocked --open
```

You bring your own vanilla **Melee NTSC 1.02 ISO** (only read; nothing from it leaves your machine) and a
Melee Unlocked install. The first run checks everything else and asks before it installs what is missing:

| Needs | Installed with |
|---|---|
| Python 3.10+ | your package manager (apt, dnf, pacman, zypper, apk, Homebrew) or winget |
| Pillow | `pip install --user`, or the system package where pip is refused |
| .NET 10 runtime (the SDK in a git clone, which builds `hsdtool` itself) | a download from Microsoft into `~/.dotnet`, no admin rights |

Set `STAGEBUILDER_YES=1` to install without asking, or run `python3 stagebuilder/prereqs.py --check` to only
check.

**3. Build a stage.** The editor opens in your browser, served on `127.0.0.1:8765`:

- **Bake Now** writes the stage to `exported/<name>/`.
- **Bake & Launch** also starts Melee Unlocked with the stage loaded and goes straight into a 2-player VS
  match on it (`--menu` starts on the main menu instead).
- **In-game editor** (Linux): the release's `game-library/` holds it for one Melee Unlocked version. When your
  install is that version it loads by itself, and Bake & Launch opens the match (99 stocks, no clock) in the
  in-game editor. For another version, build the library (see [The editors](#the-editors)) and pass
  `--game-dll path/to/melee_game.so`; `--no-ingame-editor` turns it off.

`--melee` takes the install folder, the game binary or the `MeleeUnlocked` launcher; the tool prints the
version actually installed. Without `--iso` and `--melee`, the editor still works: build, then **Save** a
`<name>.json` to bake later.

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

Shapes you place in the in-game editor are added to the open browser editor as you place them (within a couple
of seconds, with the bridge started with `--melee`), and moving, deleting or changing one in the game (ledges
included) changes it there too; the next Bake & Launch bakes them and takes them off the in-game layer. Shapes Bake & Launch baked can be
selected and edited in the game too (moved, resized, deleted, ledges), and those changes reach the browser the
same way. The
bridge warns, in its console and under *In-game editor*, when the game library it launches is older than this. The in-game stage menu (**Y**, with nothing selected) has an **Export** row: the running bridge
bakes the stage with the in-game shapes into `exported/<name>/`, and the browser offers the zip.

To build the game library, check out Melee Unlocked at the tag that matches your install (for example
`v1.0.64`) and run:

```bash
python3 scripts/install_native_module.py path/to/melee-unlocked --build
```

The library is written to `path/to/melee-unlocked/build-stagebuilder/`. A library from another version stops
the game with `refused host API version`, so rebuild (or download the matching release) after every
Melee Unlocked update. Each release ships a Linux library for the Melee Unlocked version it was checked
against, in the bundle's `game-library/` and as a separate download; the manual **Build Custom Melee Unlocked** GitHub Actions workflow builds Linux and Windows binaries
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

Run the tests (unittest; no game data needed, but they use the .NET 10 SDK, Node and gcc):

```bash
python3 -m unittest discover -s tests -v
```

**Releases.** Pushing a `vX.Y.Z` tag runs `.github/workflows/release.yml`: it runs the tests, builds the
game library for `TESTED_MU_VERSION` (`stagebuilder/mu_export.py`) and the any-OS bundle, which carries that
library in `game-library/` with its GPL-3.0 text and a `SOURCE.md` naming the exact source commits, and
publishes them as a GitHub release. Run it by hand to get the same files as workflow artifacts without a release.

**Staging and auto-merge.** CI runs only on the `staging` branch: open pull requests into `staging` (they run
no checks by themselves; run the tests locally) and merge them there. Each push to `staging` runs CI once, and when it
passes `.github/workflows/auto-merge.yml` opens the pull request `staging` -> `main` if there is none and merges it at
the commit CI tested. Mark that pull request a draft or label it `no-automerge` to hold `main` back. The merge commit
is made by `github-actions[bot]`, so no personal email lands in history.

| Path | What |
|---|---|
| `editor/index.html` | The browser editor: one file, no build step. |
| `stagebuilder.sh`, `stagebuilder.bat` | Launchers: find or install Python, run `prereqs.py` (Pillow, .NET 10), then `serve.py`. |
| `stagebuilder/` | Python: `serve.py` (bridge), `mu_export.py` (export and launch), `bake.py` (geometry and collision), `prereqs.py`, `stagedoc.py`, `preview.py`, `iso.py`. |
| `hsdtool/` | C# (.NET 10) tool that writes the plan into the host `.dat` with HSDRaw. |
| `native/stagebuilder/` | Rollback-safe C module for Melee Unlocked: behaviours and the in-game editor. |
| `scripts/install_native_module.py` | Installs the native module into a Melee Unlocked checkout and builds it. |
| `examples/` | Example stages. |
| `tests/` | `test_bake.py`, `test_hsdtool.py`, `test_editor.py`, `test_ingame.py`, `test_native_module.py`, `test_mu_compat.py`, `test_prereqs.py`. |
| `docs/stage_builder.md` | Design notes: the bake, Melee Unlocked and m-ex findings, the format, and verification status. |

## License

Free for noncommercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE.md): download it, change
it, share it and build stages with it. Commercial use, including selling modified versions, needs a separate
license; contact admin@ssbm.win. The native module in `native/stagebuilder/` is GPL-3.0-or-later, like Melee
Unlocked, which it is built into; the `melee_game` library on the releases page and in the bundle's
`game-library/` is Melee Unlocked's own GPL code at the tag in its name plus that module (its license and
source links are beside it). `HSDRaw.dll` is MIT. Contributions are welcome; see
[CONTRIBUTING.md](CONTRIBUTING.md).

This project is not affiliated with Nintendo or HAL Laboratory. The repository holds no Nintendo game data:
every build reads the one stage file it needs from your own ISO, and outputs are written only to your machine.
