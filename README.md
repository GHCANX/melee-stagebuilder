# Melee Stage Builder

You build a stage inside Super Smash Bros. Melee (NTSC 1.02), test-play it straight away and export it.
Each export is a small `.xdelta` that patches a vanilla ISO so your stage replaces one of 5 stage slots.

- **Editor in a match:** boxes, ramps, circles, slabs and free-form polygons. Textures, tints, solid /
  platform / decoration, ledges, depth into the background or foreground.
- **Props:** trees, rocks, crates, pipes, flags and torches, plus vanilla items: permanent flippers and timed
  item spawners.
- **Behaviours:** moving, rotating, crumbling and breakable (breaks when hit, then comes back).
- **Stage settings:** 4 spawns, respawn point, camera bounds, blast zone, background, music, light tint and
  name.
- **Switch modes:** Z + D-pad Up goes between Build and Play with no reload.
- **Saves:** memory card slot A holds 4 save slots plus an autosave.
- **Export:** to Mute City, Flat Zone, Poké Floats, Venom or Peach's Castle. A PC script, or a background
  service, turns each export into an `.xdelta`.

## Quick start (play it)

1. Get a vanilla **Super Smash Bros. Melee NTSC 1.02** ISO (GALE01, revision 2). You have to supply this
   yourself.
2. Download `stage_builder.xdelta` from the [latest release](../../releases/latest) and apply it:
   ```bash
   xdelta3 -d -s vanilla_melee.iso stage_builder.xdelta "Super Smash Bros. Melee (Stage Builder).iso"
   ```
3. Boot it in Dolphin or Slippi. Give memory card slot A a GCI folder (`SlotA = 8`), then pick the
   **Stage Builder** icon (the Mute City slot) in VS or Training.

Basic controls (port 1):

| Input | Action |
|---|---|
| Z + D-pad Up | switch between Build and Play |
| Z + D-pad Down | menu: shapes, polygon, props, stage settings, behaviour, depth, name, save, load, export |
| Stick / A / B | move the cursor / select and drag (empty space: add a shape) / deselect |
| X / Y | duplicate / delete |
| L / R, C-stick | rotate, resize |
| Hold Z | show the Z combos (depth, step, behaviour, mirror, grid) |

The on-screen hint panel shows the rest. Full tables: [docs/stage_builder.md](docs/stage_builder.md).

## Getting exports out

Menu > Export > *slot* writes the memory card file `SBX <name> <slot>`. To turn exports into patches:

```bash
python3 stagebuilder/gci2xdelta.py "<Dolphin user dir>/GC/USA/Card A" -o exported/
```

Each export gives you two files:

- `<name>_<slot>.xdelta`: apply it to a **vanilla** ISO to get your stage in that slot.
- `<name>_<slot>.stagedoc`: the stage source, which you can rebuild or combine on the PC.

To convert exports automatically as you save them, install the watcher (a systemd user service). It reads
slot A from your Slippi Dolphin config:

```bash
service/install_export_watch.sh "$HOME/Melee/Exported Stages"
```

To put several stages in one ISO (one per slot):

```bash
python3 stagebuilder/doc2xdelta.py --combo a.stagedoc:GrMc b.stagedoc:GrVe -o mine.xdelta
```

### Export slots

| Slot | File | Stage id | Notes |
|---|---|---|---|
| Mute City | GrMc | 10 | also where the builder itself lives in the builder ISO |
| Flat Zone | GrFz | 27 | flat rendering and flat fighter scale turned off |
| Poké Floats | GrPu | 23 | float spawner removed |
| Venom | GrVe | 22 | NTSC loads `GrVe.usd`, so the `.dat` FST entry is aliased to it |
| Peach's Castle | GrCs | 4 | water / backdrop group emptied |

## Building from source

**Requirements**

- Linux.
- Python 3.10+ with Pillow (`pip install -r requirements.txt`).
- `clang` with the PowerPC target, plus `llvm-objcopy-19` / `llvm-objdump-19`. Set `LLVM_SUFFIX` for
  another version.
- .NET 8 SDK (`dotnet`). NuGet restores `OpenTK.Mathematics`. `HSDRaw.dll`, from
  [HSDLib](https://github.com/Ploaj/HSDLib), is vendored in `hsdtool/lib/`.
- `xdelta3`.
- A vanilla NTSC 1.02 ISO at `./vanilla_melee.iso`, or set `MELEE_ISO`.

**Build**

```bash
python3 build.py builder          # out/Super Smash Bros. Melee (Stage Builder).iso + out/stage_builder.xdelta
python3 build.py canvas_GrVe      # a Canvas stage (examples/demo.json or $CANVAS_DOC) in one slot
python3 stagebuilder/doc2xdelta.py examples/demo.json --slot GrFz -o demo.xdelta
```

Each temporary ISO is about 1.4 GB. `SB_OUT_DIR` and `SB_TMP_DIR` move them to a bigger drive. The first
`builder` build also makes the 5 export templates (`build/templates/`, a full ISO build each). After that,
a template is only rebuilt when the Canvas engine changes.

## Repository layout

| Path | What |
|---|---|
| `build.py` | build driver: compiles the PowerPC blob, runs hsdtool, patches the stage-select screen, splices the ISO, writes the xdelta |
| `engine/` | PowerPC C that runs in-game. `canvas_core.h` is the shared layout / collision / behaviour engine. `canvas.c` is the lean runtime for exported stages. `builder.c` is the in-match editor. `canvas_doc.h` is the StageDoc layout. `takeover.py` holds the per-slot `main.dol` hook tables |
| `hsdtool/` | C# (.NET 8) tool that builds the stage `.dat`: Canvas joint / mesh / collision pools, textures, the polygon POBJs, the item anchors, the stage-select icon |
| `stagebuilder/` | PC tools: `stagedoc.py` (StageDoc ⇄ JSON), `doc2xdelta.py` (doc → xdelta, templates, combos), `gci2xdelta.py` / `gccard.py` (read memory card saves), `export_watch.py` (auto-convert) |
| `examples/` | StageDoc JSON: the starter stage, a demo, behaviours, space |
| `service/` | systemd user unit and installer for the export watcher |
| `tests/` | Dolphin-driven tests: `sb_e2e.py` (scripted build → save → export → byte-exact check on the PC) and `live.py` (CPU match on a Canvas slot) |
| `docs/stage_builder.md` | design, StageDoc format, export container, memory card files, controls and the development log |

### How export works

The builder ISO's `GrTe.dat` (the debug Test stage, never loaded in play) holds a *template* xdelta for each
slot. Each template was built from a doc full of 4096 known marker bytes and encoded without checksum or
compression, so the marker sits in the delta as one literal run. On export, the game copies the template,
overwrites the marker with the current 4096-byte StageDoc and writes the result to the memory card. The
result is a valid xdelta for that stage, made without any delta encoding on the GameCube.

## Tests

The tests need Xvfb and a Slippi Playback Dolphin. They are slow (minutes per boot) and only run for debug
builds:

```bash
SB_REPLAY=any.slp python3 tests/sb_e2e.py --user /path/to/private/dolphin-user-dir
python3 tests/live.py --key canvas_GrVe --stage-id 22 --doc examples/behaviours.json \
    --user DIR --dolphin squashfs-root/AppRun --out out/live --lock /tmp/sb.lock
```

## Legal

The repo holds no Nintendo game data. Builds read the files they need from your own ISO, and releases are
xdelta patches.
