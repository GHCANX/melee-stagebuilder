# Native Stage Builder Module (`MuGrStage`)

This directory contains the complete, rollback-safe C implementation for running **every feature from the console/ISO edition** natively in [Melee Unlocked](https://github.com/hero88go/melee-unlocked)'s Source Port:

- **Crumble shapes**: 90-frame shake on fighter contact, gravity fall, collision disable, and 240-frame regrow once no fighter overlaps the shape.
- **Bounce shapes**: launches grounded fighters upward through `Fall` with configurable `power` (default `4.5`).
- **Conveyor shapes**: slides grounded fighters along the shape's rotation angle `(cos θ, sin θ) × speed` (default `0.6`).
- **Breakable shapes**: OBB hitbox strike detection against active fighter hitboxes, break + collision disable, configurable `period` respawn once clear of fighters.
- **Stage objects**: stage-fixed **Flippers** (using anchor joints under map gobj 6) and timed **Item Spawners** (respawn after pickup or > 30 units displacement, configurable `period` default 600 frames).
- **In-match Title Card**: 180-frame (3 s) fade-in / hold / fade-out stage name banner.

## Baking a stage for the native module

Pass `--native` to `mu_export.py` (or `bake.py`):

```bash
python3 stagebuilder/mu_export.py examples/behaviours.json --iso melee.iso --native
```

This writes the big-endian `SBB2` table into the stage `.dat` file's `sb_behaviours` root symbol, places `crumble`/`breakable` shapes on individual joints under map gobj 6 with linked collision groups, and creates anchor joints for flipper objects.

## Binary table format (`SBB2`)

Header (36 bytes, big-endian):

| Offset | Size | Field |
|---|---|---|
| `0x00` | 4 | Magic `'SBB2'` (`0x53424232`) |
| `0x04` | 2 | Version (`2`) |
| `0x06` | 2 | `behav_count` (`0..64`) |
| `0x08` | 2 | `obj_count` (`0..32`) |
| `0x0A` | 2 | `flags` (`bit0` = show title card) |
| `0x0C` | 24 | `name` (ASCII, NUL-padded) |

Behaviour entry (`36` bytes each, starting at `0x24`):

| Offset | Size | Field |
|---|---|---|
| `+0x00` | 1 | `kind`: `3` crumble, `4` bounce, `5` conveyor, `6` breakable |
| `+0x01` | 1 | `flags` |
| `+0x02` | 2 | `group_idx`: `coll_data` line group index (`0xFFFF` if none) |
| `+0x04` | 2 | `jobj_idx`: parent joint index in map gobj 6 (`0xFFFF` if static) |
| `+0x06` | 2 | `period`: respawn frames (`0` → 240) |
| `+0x08` | 16 | `x, y, w, h` (`f32`) |
| `+0x18` | 4 | `rot` (`f32`, radians) |
| `+0x1C` | 8 | `param_a, param_b` (`f32`) |

Object entry (`16` bytes each, immediately following behaviours):

| Offset | Size | Field |
|---|---|---|
| `+0x00` | 1 | `kind`: `0` flipper, `1` timed item spawner |
| `+0x01` | 1 | `item_kind`: `ItemKind` (`0..34`) |
| `+0x02` | 2 | `jobj_idx`: anchor joint index in map gobj 6 |
| `+0x04` | 2 | `period`: respawn frames (`0` → 600) |
| `+0x06` | 2 | `reserved` (`0`) |
| `+0x08` | 8 | `x, y` (`f32`) |

## In-game Stage Builder (`sb_editor.h` / `sb_editor.c` / `sb_live_pool.c`)

Full-parity stage building is supported directly inside Melee Unlocked (Linux, macOS & Windows), including **simultaneous 2-to-4-player online editing**:

- **Online Multiplayer Architecture**:
  - Each player (`P1`–`P4`) has their own independent cursor, active tool, selection, grid-snap toggle, in-progress polygon vertex buffer, and **private text menu** (`SbPlayerState players[4]`).
  - Inputs are stepped deterministically in port order (`0..3`) via `sb_editor_step_multi()`, keeping Slippi / YouGame rollback 100% deterministic. Grabbed items are locked to the grabbing player until released.
  - Private text menus are rendered strictly for the local player's port via `sb_editor_hud_text_for_player(ed, local_port, ...)`, so **your menu is invisible to the other online player**, while both players see each other's cursors and all shared stage edits in real time.
- **Toggle editor**: `L + R + D-Pad Up` (same combo as the ISO edition) toggles between editing and live playtest. Melee pauses the match on `Start`, so the editor does not rely on it.
- **Cursor & Snap**: Left Stick moves your cursor; `Z` toggles 5-unit grid snap.
- **Place / Grab**: `A` grabs the shape/prop/object/spawn/item-point/polygon-vertex under your cursor (or places the active tool).
- **Tools (`D-Pad Left / Right`)**: `box`, `wedge`, `circle`, `slab`, **`polygon`** (click vertices with `A`, `B` removes last vertex, `X` commits after a self-intersection check; a crossing outline keeps the draft; corners and edges are drawn while you place them), `prop`, `flipper`, `item spawner`, `item spawn point`.
- **Edit selected shape**: C-Stick resizes (`w`/`h`), `L`/`R` rotates ±15°, `X` cycles solidity (or item kind), `Y` cycles behaviour (`none`/`move`/`spin`/`crumble`/`bounce`/`conveyor`/`breakable`), `D-Pad Down` cycles texture, `L + X` mirrors across `X = 0`.
- **Private Text Menus (`Z + D-Pad Up`)**: cycles your private menu (`Stage` settings: host, music, light, background, title card; `Presets`: Starter, Battlefield, Final Destination, Yoshi's Story, Pokémon Stadium, Fountain of Dreams; `Shape` inspector) without showing anything on the other player's screen. Navigate rows with `D-Pad Up/Down`, change values with `D-Pad Left/Right` or `A`, close with `B`.
- **Delete / Undo / Redo**: `B` deletes the selected item (or undoes when nothing is selected); `Z + L` undoes, `Z + R` redoes.
- **Live Pool & Persistence**: every baked stage ends map gobj 6 (3 on Final Destination) with 48 box slots, 48 triangle slots, the cursor and an info joint whose translation names the slot counts. `sb_live_pool_sync2()` draws each shape placed in a match from them: solid boxes, slabs and circles take a box slot, whose dynamic collision square moves, scales and turns with it, so you can stand on it in playtest; wedges, polygons (ear clipped) and decoration are filled with triangle slots (two right triangles per triangle), and solid wedges and polygons get a collision bar per edge. Exiting edit mode saves `Mods/StageBuilder/ingame_stage.json` (loaded again at the next match) and rebuilds the live `SBB2` table; the title card plays only at match start. The match clock stays hidden.

## Building a Custom Melee Unlocked with the In-Game Editor

### Option 1: One-command local install & build (`scripts/install_native_module.py`)

```bash
git clone https://github.com/hero88go/melee-unlocked.git
python3 scripts/install_native_module.py ./melee-unlocked --build
```

This copies all 7 C/H files (`gr_stagebuilder.h/.c`, `sb_editor.h/.c`, `sb_live_pool.h/.c`, `mu_gr_stagebuilder.c`) into `sourceport/game/mexstages/stagebuilder/` and builds Melee Unlocked with `-DMU_MEX_STAGES=ON`. Melee Unlocked's CMake automatically discovers `const MuGrStage mu_gr_stagebuilder = { ... };` — no CMake edits required.

### Option 2: GitHub Actions custom build workflow

Run the manual **Build Custom Melee Unlocked** workflow (`.github/workflows/build-melee-unlocked.yml`) from the GitHub Actions tab to produce Linux and Windows Melee Unlocked binaries with the native Stage Builder module pre-installed.

