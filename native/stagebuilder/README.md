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

## In-game Stage Builder (`sb_editor.h` / `sb_editor.c`)

Stage building is supported directly inside Melee Unlocked (Linux & Windows):

- **Toggle editor**: `L + R + D-Pad Up` (same combo as the ISO edition); `Start` exits straight into live playtest.
- **Cursor & Snap**: Left Stick moves the cursor; `Z` toggles 5-unit grid snap.
- **Place / Grab**: `A` grabs the shape/prop/object under the cursor (or places the active tool).
- **Tools**: `D-Pad Left / Right` cycles `box`, `wedge`, `circle`, `slab`, `prop`, `flipper`, `item spawner`.
- **Edit selected shape**: C-Stick resizes (`w`/`h`), `L`/`R` rotates ±15°, `X` cycles solidity (or item kind), `Y` cycles behaviour (`none`/`move`/`spin`/`crumble`/`bounce`/`conveyor`/`breakable`), `D-Pad Down` cycles texture.
- **Delete / Undo**: `B` deletes the selected item, or undoes when nothing is selected.
- **Save, Reload & Live Test**: exiting edit mode writes a standard StageDoc JSON (`Mods/StageBuilder/ingame_stage.json`) and rebuilds the live `SBB2` behaviour table immediately; `sb_on_init` reloads `Mods/StageBuilder/ingame_stage.json` automatically if present.

## Integrating into Melee Unlocked

1. Copy `gr_stagebuilder.h`, `gr_stagebuilder.c`, `sb_editor.h`, `sb_editor.c`, and `mu_gr_stagebuilder.c` into `sourceport/game/mexstages/stagebuilder/` in your Melee Unlocked checkout.
2. Melee Unlocked's CMake (`MU_MEX_STAGES`, which defines `MU_NATIVE`) automatically globs `mexstages/<dir>/*.c` and discovers the single-line `const MuGrStage mu_gr_stagebuilder = { ... };` descriptor at column 0 in `mu_gr_stagebuilder.c` — no CMake edits required.
3. All runtime state lives inside `SbRuntimeCtx` (allocated once at stage init, zero per-frame heap allocations), keeping Slippi / YouGame rollback deterministic.
