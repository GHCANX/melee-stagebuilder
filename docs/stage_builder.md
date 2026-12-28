# Stage Builder for Melee Unlocked: design notes

This explains why the Stage Builder was rewritten, how a stage is baked, what Melee Unlocked and m-ex offer a stage
builder, and what has and has not been verified. Players use the Stage Builder through
[Melee Unlocked](https://github.com/hero88go/melee-unlocked), which ships it; changes reach it through the fork [GHCANX/melee-unlocked](https://github.com/GHCANX/melee-unlocked).
For how this repository feeds it, start with the [README](../README.md).

## Why the console design does not fit Melee Unlocked

The console edition (in git history before this rewrite) was a "takeover" stage. It patched `main.dol` to
hook a vanilla stage's callbacks and put a PowerPC blob in the stage file's `yakumono_param`. Every frame,
the blob laid out pools of hidden joints and collision groups from a 4 KB StageDoc. The editor ran in a match,
and exports were xdelta patches written to the memory card.

[Melee Unlocked](https://github.com/hero88go/melee-unlocked) has two engines:

- **Source Port** (the main build): the decompiled game compiled to native x86-64. No GameCube code runs. A
  mod disc whose `main.dol` differs, or that carries `.gct` codes, is a *code mod*. The Source Port loads its
  files and runs none of its code (`port/runtime/host/mod_scan.cpp`). A blob in a stage file is never executed.
- **Static Recomp**: the retail PowerPC translated ahead of time. It runs code mods, but their support status
  is "untested".

So the takeover engine, the in-match editor and the memory-card export cannot work on the Source Port. What
the Source Port does run is the **retail stage code**, against whatever stage file it loads. The rewrite makes
every stage plain data, shaped so that a retail stage's own code drives it.

## Pipeline

```
in-game editor ──Export──▶ stage.json ──bake.py──▶ plan.json ──hsdtool bake (+ GrNBa.dat from your ISO)──▶ GrNBa.dat
                                                                                    └─▶ zip / files pack / preview / m-ex
```

- **Stage**: the StageDoc JSON the in-game editor writes (`ingame_stage.json`, or `stage.json` in a `.sbstage`
  export), or one written by hand like `examples/`. The in-game editor draws and collides placed shapes the way
  `bake.py` bakes them (outlines, spike pruning, line types), so a stage looks the same once baked.
- **`bake.py`**: all the geometry, in Python so it can be tested without game data. It turns each shape into
  a clockwise world-space outline. Caps are ear-clipped. It builds the collision lines and groups in the
  layout `coll_data` needs, and reports what cannot be baked.
- **`hsdtool bake`** (`hsdtool/Bake.cs`): builds the meshes, materials, prop models, joint animations,
  backgrounds and points with HSDRaw, and writes them into the host file.

**Prerequisites.** Python 3.10+ with Pillow, and .NET 10 (LTS, supported to November 2028; `hsdtool` rolls
forward to a newer major runtime). `stagebuilder/prereqs.py` checks them and, after asking, installs what is
missing: Pillow with pip `--user` (the system package where PEP 668 refuses pip), and the SDK (or the runtime, for a
prebuilt `hsdtool` newer than its sources) as the newest 10.0 archive for this machine from Microsoft's
`releases.json`, checked against its SHA-512 and unpacked into `~/.dotnet`, so no admin rights and no system-wide
change. `mu_export.dotnet()` uses the same search, and skips a `dotnet` on `PATH` older than 10. `hsdtool` is built
with `InvariantGlobalization`, so that runtime needs no ICU.

## The host: Battlefield (or Final Destination)

A data-only stage is only as good as the code that drives it. Battlefield's code
(decomp `src/melee/gr/grbattle.c`) is generic.

| Map gobj | What Battlefield's code does with it | Stage Builder puts there |
|---|---|---|
| 0 | starts animation set 0; no collision binding | the static layout: one joint with every static shape's DObj, then one joint per prop |
| 6 | `Ground_InitMapCollAndAnim` at creation, `Ground_UpdateMapColl` every frame; carries the lights and fog | the moving shapes, as animated joints with their collision groups linked |
| 1, 2, 4 | backgrounds; the BG gobj switches between them every 40 to 60 s | up to three backgrounds from the doc |
| 3 | the background transition; the code reads the AObj of its joint 7 | left as it is in the original file |
| 5 | the background in single-player modes | the first background |

Collision lines that never move need no joint. Melee keeps unlinked groups active at their file position (the
console edition's static dummy floor relied on the same thing). The general points (spawns, four respawns, up
to 20 item spawns, camera bounds and blast zone) and `grGroundParam` (music in every row and variation, item
frequencies, camera distance) come from the doc. Light tint multiplies every light colour in the file.

m-ex stages that have no code of their own take the same approach: their MxDt row names Battlefield's callbacks.
Melee Unlocked's Source Port plays such rows natively (see below).

### Backdrop hosts: Dream Land, Yoshi's Story, Fountain of Dreams

In the Melee Unlocked fork's in-game editor (and its Custom stage tile), a stage can also be played on Dream Land
(`"host": "dreamland"`, stage 28), Yoshi's Story (`"yoshistory"`, 8) or Fountain of Dreams (`"fountain"`, 2). These
keep the host's own backdrop (Dream Land's sky, Whispy and the trees, Yoshi's Story's papercraft room and sea,
Fountain's sky, pillars and fountain) and the hazards that need no platform (Whispy's wind, the Shy Guys), while the
floor, the platforms and what stands on them are gone: the stage's shapes are the ground. They are drawn by the
native module's live pool only, so they exist in the game alone: `mu_export.py` does not bake them into a file, and
the Stage Settings' Sky row does not apply to them.

The base stage for each comes from `base_plan.py` and `hsdtool base-overlay` like Battlefield's, as a version 2
overlay (`Bake.HostRoles`): the live pool replaces map group 0 (joints and lights only on all three), the groups
named in `Keep` stay as they are but for the joints in `StripJoints`, every other group loses its meshes, and every
group but 0 loses its collision links, which named the host's collision groups. The roles were read from a vanilla
NTSC 1.02 disc with `hsdtool roles <stage.dat>` (each map group's joints, meshes and their world box, textures,
collision links) and `hsdtool roles-joints <stage.dat> <group>` (each joint's meshes, box and texture names). Both
print numbers and symbol names only. The fork's stage code binds and re-syncs group 0's collision itself
(`sb_attach_runtime_host`), leaves out the host's own collision joint table, and on Yoshi's Story does not create
Randall. Pokémon Stadium is not a host yet: its transformations change its collision groups by number.

### Moving shapes

Each `move` or `spin` shape becomes a joint pair under map gobj 6:

- The parent's translation is the pivot (the shape's centre). `move` animates TRA X/Y with eased spline keys,
  going out and back each period. `spin` animates ROT Z linearly through ±2π.
- The child's translation is −pivot. It holds the mesh, with world-space vertices, and the collision link.

At frame 0 the pair is the identity, so the collision lines start exactly where the file has them. The console
edition had to call `Ground_UpdateMapColl` twice at load to stop a moving line sweeping a fighter off its
spawn; this layout makes that unnecessary. The map gobj's `anim_loops` byte (`UnkStageDat_x8_t +0x28`) is set,
so `grAnime_801C8138` marks every AObj as looping. Moving lines use the dynamic bit (0x10), so a rotated line
re-sorts into floor, wall or ceiling. Moving platforms use property 5: drop-through, and solid only while
facing up. Fighters ride moving floors through the game's own floor-speed step, as on the retail moving
stages.

Because the motion is animation data, not code writing matrices:

- **Rollback** (Slippi and YouGame netplay) re-simulates it like any retail stage animation.
- **Unlocked frame rate**: Melee Unlocked builds in-between frames "from the game's own animation data", so
  moving platforms are drawn smoothly at 144 Hz and above. A per-frame matrix write would step at 60 Hz.
- **Lab view** draws stages "from the collision the game is actually using each frame", so moving platforms
  show there too.

### Collision layout

`coll_data` keeps its lines in five sections (top, bottom, right, left, dynamic), and each line group's lines
of one type must be contiguous within that section. `bake.Collision.build` assigns global line indices section
by section, group by group. Each line's next and previous links stay inside its own loop. The rules the
console edition tested in game carry over:

- line type from the clockwise edge direction (30° and 60° thresholds)
- ledges as property 2 on a ledge shape's lines, for any solid type: the game grabs at the ends of a floor
  chain whose lines carry it (`mpLib_80051BA8_Floor`, enabled floors only). A *solid from below* shape has no
  floor, so with ledges on it gets a 1-unit drop-through floor carrying the ledge at each end of each run of its
  floor-facing edges (`bake.ledge_stubs`); a fighter falling exactly onto a corner can land on one
- platforms as drop-through floor lines
- one-way shapes: *solid from above* (`"solidity": "above"`) keeps only its floor-facing lines, with no
  drop-through bit, and *solid from below* (`"below"`) only its ceiling-facing lines. The game lands a fighter on
  a floor only while falling and bumps a ceiling only while rising, so each lets fighters through from the
  other side. On a mover the lines of the rest pose are kept as dynamic lines with no floor-only bit (property
  4 makes the game force drop-through on), so on a spinning shape the one-way side turns with it
- *solid top and bottom* (`"topbottom"`): floor- and ceiling-facing lines, no walls
- slabs as a top line, plus an underside for solid (and top-and-bottom) slabs; a *from above* slab is the top
  line alone and a *from below* slab the underside alone
- material from the texture (ice is slippery)
- a dummy floor at y = −9500

The budget is 1,535 lines (`mpIsland`'s `visited[0x600]`). Without the console edition's fixed pools, the
budget is the only limit: shapes, props and polygon points are no longer capped at 48, 32 and 10.

## What is data and what needs code

| Feature | Console edition | Melee Unlocked edition |
|---|---|---|
| Shapes, polygons, props, textures, tints, depth | runtime layout | baked meshes |
| Solid, platform, ledges, materials | runtime line properties | baked lines |
| Spawns, respawn, camera, blast zone | moved at load | general points |
| Item spawn points | 8 | up to 20 |
| Item frequencies, camera zoom range | none | `grGroundParam` |
| Music | written at load | `grGroundParam` music rows |
| Light tint | written every frame | baked into the light colours |
| Backgrounds | 1 of 3 | up to 3, cycled by the host |
| Move, spin | blob matrices | looping joint animation |
| Swing | none | looping joint animation about a pivot above the shape, with a rope |
| Pendulum (Pendulum Pit's physics) | physics stage blob | static at rest with a warning; in a match with the native module, drawn by its live pool and run from the `SBB2` table |
| Crumble, bounce, conveyor, breakable | blob | static with a warning; with `--native`, an `SBB2` table run by the native module |
| Flipper, item spawner objects | blob | left out with a warning; with `--native`, run by the native module |
| Title card | blob | Mods page shows the name and preview; with `--native`, shown in the match by the native module |
| Editor | in the match | in the match, with the native module (the fork's VS Mode > Stage Builder) |
| Export | memory card, then xdelta | `.sbstage` from the in-game stage menu; zip, files pack, m-ex descriptor from `mu_export.py` |

## Melee Unlocked features this uses

Sources: the repository's `docs/cosmetic-imports.md`, `port/runtime/host/stage_floor_fit.h`, `docs/native-mod-imports.md`,
`port/runtime/host/cosmetic_mods.cpp`, `mod_scan.cpp`, `source_mod_overlay.cpp` and `port/app/source_host.cpp`.

Checked against Melee Unlocked 1.1.19 (December 2026; first written against 1.0.57), on a Linux install loading an exported stage with
`--mod-dir`.

- **Stage imports.** *Mods > Import / Refresh* takes a zip with a stage DAT and maps it to a disc file by the
  token in its name. The import shows as the DAT's stem, so `Sky Gears (GrNBa).dat` shows as "Sky Gears
  (GrNBa)". A PNG in the zip, preferably named `screenshot_0`, becomes the preview. `mod.json` is read for
  `name` only; other keys are ignored. Several imports per stage can be installed and chosen in Mods, and
  *Random installed stage skin each match* rotates them. Imports never touch the ISO, and *Restore Vanilla*
  undoes them.
- **Online forms (1.0.57).** Earlier versions kept a replacement that changes gameplay offline, and online
  matches read the clean file. 1.0.57 instead builds an "online form" of every stage skin
  (`cosmetic_mods.cpp` `stage_online_form`): the original stage's collision and gameplay, with the skin's
  models grafted or drawn over it. It checks whether the skin draws its floors on the original's floor lines
  (`stage_floor_fit.h`) and moves platforms onto real floors where it can. When it cannot, the form is still
  used ("no skin is held back"), and the log says `the skin draws floor N away from its collision`. A built
  stage almost always lands there, because its floors are not Battlefield's. So online, Unranked, Teams and
  Party show the built stage over Battlefield's gameplay; Direct with *Mods in Direct* uses the whole stage.
- **Files packs.** `--mod-dir DIR` overlays the files under `DIR` at their disc paths. `Mods/Files` beside the
  game (relative to its working folder) is loaded the same way automatically, except in YouGame mode. Each
  file can be up to 64 MiB, up to 512 MiB in all. 1.0.57 gives a files pack the same online form: the log
  reads `every file these mods change is a look`, and opponents need no same files.
- **Launcher and game binary.** Linux and Windows installs have a launcher (`MeleeUnlocked`) beside the game
  binary (`melee_source`, `melee_source_compat` for processors without AVX2). The game binary takes `--iso`
  and `--mod-dir`; `mu_export.py --launch` resolves a launcher path or folder to it.
- **Booting into a match.** Release builds refuse `--boot-match`, and `--match <stage>:<p1>:<p2>` only replaces
  the stage and fighters of a VS match started from the menus. So `mu_export.py --launch` also sets
  `MELEE_TEST_GOTO_MAJOR=120:2` (jump to VS character select), `MELEE_TEST_CSS_CHAR=2` (cursors on Fox) and
  `MELEE_TEST_VS_STAGE=31` or `32` (skip stage select), and pass `--script stagebuilder/boot_match.txt`, which
  presses A for both ports and START, then hands the pads back 30 frames into the match (`@release 30`). The
  `MELEE_TEST_*` settings are read only when the game binary is started directly, not by the launcher.
  Checked on 1.0.57: character select at frame 120, the match on Battlefield at frame 244. 1.0.62 reads the same
  `MELEE_TEST_*` settings, `--match`, `--script` and `--mod-dir`.
- **Native in-game editor.** `MELEE_GAME_DLL=<path>` makes the host load another `melee_game` library
  (`--game-dll` sets it). The library must use the same host API as the install (1.0.54 is 38, 1.0.57 is 39, 1.0.62 is 41, 1.0.64 is 41, 1.0.67 is 44, 1.0.78 is 44, 1.0.84 is 44, 1.0.91 is 44, 1.0.94 is 44, 1.1.9 is 44, 1.1.19 is 44),
  or the game stops with `refused host API version`, so every Melee Unlocked update needs a rebuild:
  `scripts/install_native_module.py <checkout at the same vX.Y.Z tag> --build`. From 1.0.58 the game also
  applies `sourceport/patches/meleevs-native.patch` to the decomp, and `prepare_native_sources.py` refuses decomp
  sources with local changes, so the script takes its Battlefield and Final Destination hooks out before it runs
  that and puts them back after. The decomp itself (doldecomp/melee 039c4bf4) is the same from 1.0.57 to 1.0.62.
  **1.0.67 changed:** host API 44, and `melee-native.patch` now adds `|| mu_replay_tag(*slot)` to the tag condition in
  `ifnametag.c` without updating `meleevs-native.patch`, so `prepare_native_sources.py` failed with
  `src/melee/if/ifnametag.c: patch does not apply`. The install script fixes that one context line in
  `meleevs-native.patch` (`MU_PATCH_FIXES`) before preparing the sources; it does nothing once Melee Unlocked fixes it.
  **1.0.78 changed:** host API stays 44, but Melee Unlocked now carries the Stage Builder itself. It has a copy of
  `native/stagebuilder/` in `sourceport/game/mexstages/stagebuilder` (newer than ours: `sb_sis_text`, which turns
  the name characters the game's font cannot draw into safe ones, and the import buffer on the heap), more code in
  `mexstages/stagebuilder_fork/` (slots, online agreement, menu entry) that calls into it, and
  `sourceport/patches/stagebuilder-native.patch`, which `prepare_native_sources.py` applies and which already
  has the Battlefield and Final Destination hooks. Our script used to take its own hooks out before preparing the
  sources, which left that patch half applied (`gm_1601.c: patch does not apply`) and put an older copy of the
  module over the bundled one. Now `native/stagebuilder/` is identical to Melee Unlocked's copy, and the script
  leaves the decomp hooks alone when `stagebuilder-native.patch` has `sb_attach_runtime` (older versions: as before).
  On a matching build, `--match` attaches the editor.
  Players get the library with the module built in from Melee Unlocked's releases; this repository no longer
  publishes a game library of its own.
  New releases are checked by `.github/workflows/watch-melee-unlocked.yml`. GitHub sends release events only
  to the repository that made the release, so it polls: every hour it compares Melee Unlocked's newest
  `vX.Y.Z` tag with `TESTED_MU_VERSION`. For a newer release, on branch `mu-compat/vX.Y.Z`, it reads
  `MU_HOST_API_VERSION` from `port/runtime/abi/mu_host.h`, runs `scripts/mu_compat.py bump` (TESTED_MU_VERSION,
  the "checked against" lines and the host API list above) and `scripts/mu_check.sh` (install this module and
  build `melee_game.so` at the tag with GCC 14, check `sb_attach_runtime` and `mu_gr_stagebuilder` are in it,
  build hsdtool, run the unit tests), then the full CI (`ci.yml`: Ubuntu, Windows, Debian) on the branch. If
  any of that fails and the repository has an `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` secret, Claude
  Code (`anthropics/claude-code-action`) edits the branch, the workflow runs `mu_check.sh` and the full CI again,
  and commits the fix. Green opens a pull request with the built library as a run artifact; red opens an issue
  saying what failed. Each release gets one pull request or issue; run the workflow by hand (version, force) to
  retry one. `scripts/mu_check.sh <melee-unlocked checkout>` also works by hand. None of this replaces the
  in-game check.
  Shapes placed in a match are drawn from a pool baked at the end of the mover map gobj (64 box slots, 112
  triangle slots, cursor, texture palette, info joint; the editor keeps 256 collision lines for it, so a
  stage's own budget is 1,535 minus 256). Findings from the 1.0.57 decomp used by the editor:
  SisLib texts have a render callback that runs before the glyphs with the HUD camera set
  (`hsd_3A76.c`), so the HUD box and button shapes are drawn there; `HSD_SisLib_803A746C` moves a sub-text.
  `itFlipper_Spawn` only reads its joint's world position, and a flipper with `isStageFixed` and no anchor stays
  where it was spawned. The match camera is clamped to `stage_info.cam_info` bounds and depth, and frames every
  active `CmSubject`, so the editor widens the bounds and turns the fighters' subjects off while editing.

  **The in-game layer.** The in-game editor's shapes are a layer over the baked stage, kept in
  `Mods/StageBuilder/ingame_stage.json` in the game folder. While edit mode is open the game writes it whenever
  the stage changes (checked every 20 frames, written to `ingame_stage.json.tmp` and renamed, so it is never
  read half written), and again when edit mode closes. The game library carries
  `SB_NATIVE_FEATURES:livesave,ledges,export,oneway,editbaked,topbottom` as plain text, so a library can be told
  apart from one built before these. `mu_export.py --install` keeps the installed stage as
  `Mods/StageBuilder/base_stage.json` and takes everything it bakes off the in-game layer (`ingame.drop_baked`),
  so nothing is drawn or collided with twice. Close the game before installing again: a game still open writes
  its whole layer back when edit mode next closes. (Until 2026-12 a browser editor mirrored this layer through a
  local server; it was retired, see git history.)
  **Editing the baked stage in a match.** `mu_export.py --install` writes, with the stage in `base_stage.json`, where each
  shape was baked (`bake_map`, from `bake.plan`'s `shape_map`: collision group, DObj on map gobj 0's layout joint,
  mover on map gobj 6), how many static shapes and movers there are, and a `bake_id` for the install; shapes and
  objects are written with names and defaults filled in (`ingame.explicit_shape`), as the in-game editor reads
  them. At match start the native module checks that the loaded stage has that many DObjs and mover joints, then
  puts the baked shapes (tagged `"baked": index`) and objects ahead of the in-game layer's own, so they can be
  selected, moved, resized, deleted and given ledges like any other. A baked shape left as it was (to two
  decimals) stays as baked: the pool skips it and its effects run on its baked group and joint. Once changed or
  deleted, its DObj or mover joint and its collision group are hidden (`mpJointHide`, fighters on it dropped) and
  the pool draws the changed one; undo brings the baked one back. The layer file then carries the launch's
  `bake_id` and holds the whole stage (`ingame.is_whole`): Export starts from it (a changed baked shape keeps the
  keys the game does not write, such as tint), and the next install drops the tags. Shapes the editor cannot
  hold (a polygon with more than 16 corners, more than 64 shapes in all) stay as baked and out of the editor, and
  a `base_stage.json` from another stage turns this off. Props and item points are not editable in the game.
  **Ledges in a match.** Holding D-Pad Up and pressing X turns the selected shape's ledges on or off (select it
  with A, A again to let go of the grab, keep the cursor on it), on shapes placed in the game and baked shapes alike. The ledge search
  (`mplib.c`, around line 3474) reads `LINE_FLAG_LEDGE` (bit 9) from each floor line's `MapLine.lo_flags`, dynamic
  lines included, which is where the baked `CollProperty` ledge bit lands, so the native module sets and
  clears that bit on every line of the shape's pool group (the game's own `mpLib_80054D68` writes the same
  field).
  **One-way shapes in a match.** X cycles the selected shape through Decoration, Solid, Platform, Solid from
  above, Solid from below and Top and bottom. Ledges (D-Pad Up + X) work on all of them but Decoration; a
  from-below shape with ledges takes two extra box slots for its ledge stubs, thin platform boxes under the
  ends of its top. Every pool line is dynamic, so the game sorts it into floor, wall or ceiling by
  direction on each joint update and leaves `LINE_FLAG_ENABLED` alone; after each sync the native module
  (`sb_apply_one_way`) switches each line of a one-way slot or loop on or off by the kind it was given, and sets
  `LINE_FLAG_PLATFORM` in `lo_flags` (drop-through) for platforms only. Platforms placed in the game used to
  collide on every side; they now match the baked ones. A one-way wedge or polygon drawn with edge bars (no free
  outline loop) only gets bars for its colliding edges.
  **Export from the game.** The stage menu's Export row first writes `Mods/StageBuilder/exports/<slug>.sbstage`
  itself (see *Shareable stages* below), and the HUD title says `Exported <slug>.sbstage`. Nothing else runs.
- **m-ex discs.** A disc with `MxDt.dat` is detected as m-ex and plays on both engines. The Source Port loads
  its files and builds a native row for each added stage (`sourceport/game/shim/mu_mex_stage.c`). It matches
  every callback and table word of the row against the retail rows. A row whose words all name retail code
  plays with no code at all. A row that needs its own code plays only if Melee Unlocked carries a native C
  port of that code (`MuGrStage` descriptors under `sourceport/game/mexstages/`). Otherwise the row stays
  locked.

## Stage Builder in Melee Unlocked's menus (the fork)

[GHCANX/melee-unlocked](https://github.com/GHCANX/melee-unlocked) (and upstream Melee Unlocked since 1.0.78) is Melee Unlocked with
the native module built in. It adds a **Stage Builder** row at the bottom of VS Mode. Picking it starts a session:
the character select works as usual, then Start goes straight into a match on the session stage with no stage
select (one player is enough), a time match with no clock that can be paused, and the editor open from the first frame. Going back to
the menus ends the session.

- The session stage is the host of the stage the editor saved (`ingame_stage.json`): Battlefield (31), Final
  Destination (32), or in the Melee Unlocked fork Dream Land (28), Yoshi's Story (8) or Fountain of Dreams (2). Changing the Host row, or loading a shared stage with the other host, saves it and the HUD says
  `Host changes when you restart the session`; the stage file cannot change under a running match. A stage installed
  in another slot wins: when `Mods/StageBuilder/session_stage.txt` names a stage other than 31 or 32 (`mu_export.py
  --install --slot` writes it, `ingame.remember_launch`), the session plays that slot.
  `mu_export.py --install` also writes `base_stage.json`, so a session opens the installed stage with its shapes
  editable. With neither file, it is Battlefield.
- **The editor's base stage.** The editor needs the live pool baked into the stage file. So that nobody bakes
  anything, the fork makes a *base stage* when the stage select opens: the host's file from the player's own disc
  with only the live pool added (`stagebuilder/base_plan.py` writes the plans). At release time the fork's CI turns
  each plan into an overlay (`hsdtool base-overlay`: the plan baked into the stand-in host from `synth-base`, so it
  holds no game data, plus a `sb_base_overlay` root naming the map groups it replaces) and ships the overlays in the
  release's `StageBuilder/` folder. The game joins an overlay onto the retail `GrNBa.dat` (or `GrNLa.dat`) in
  memory (`mexstages/stagebuilder_fork/sb_base_merge.c`), which takes milliseconds; no program ships or runs, so
  Windows Security has nothing to flag. The join gives the same stage as `hsdtool bake`, and the fork's CI checks
  that on stand-in hosts (`hsdtool dump-deep` on both, compared line by line). During a session the fork's disc layer serves that file
  in place of the host's, from memory (`shim/mu_dvd.c`, `sb_dvd_override` in `mexstages/stagebuilder_fork/sb_base.c`):
  no Mods/Files overlay, no restart, and normal or online matches keep the retail file. A Stage Builder stage
  already installed in the host's slot is played as it is. The first session starts with the Starter template.
  When the base stage cannot be made, `Mods/StageBuilder/base/status.txt` says why and the HUD says
  `No editor pool: see Mods/StageBuilder/base`.
- **Custom stage on stage select.** The fork adds a *Custom stage* tile in the empty strip left of the stage icons on
  VS stage select (the cursor may go further left than usual to reach it). A
  opens a list of the `.sbstage` files in `Mods/StageBuilder/exports/` (then `imports/`); D-Pad Up/Down picks, A
  plays, B closes. The match runs on the stage's host with the VS rules the players set (time, stocks, items): the
  base stage is served for the host's file as in a session, and the module loads the stage into the editor shut
  (`sb_play_begin`, `sb_play_end`, `sb_play_active`): its shapes, behaviours and objects play as in a playtest,
  nothing can be edited, the clock stays, and `ingame_stage.json` is not touched. Offline only for now. Spawn
  points are the host's; the camera limits and blast zone are the stage's own (`sb_apply_doc_ranges`, also in
  sessions), since the baked base stage can come up without them ("use dummy CamRange / DeadRange").
- In the module: `sb_session_begin`, `sb_session_end`, `sb_session_active` and `sb_session_stage`
  (`mu_gr_stagebuilder.c`). In the fork: the row and its label (`mexstages/stagebuilder_menu/`), the menu tables
  and the session rules (`sourceport/patches/stagebuilder-native.patch`), and `mu_test_vs_stage` returning the
  session stage.

### Any stage slot

A baked stage is Battlefield's (or Final Destination's) file rebuilt, so only that stage's code can drive it, and
plain Melee Unlocked plays it only in that stage's own slot. The fork plays it in any slot:

- The baker marks every stage file with a root symbol `sb_stage_battlefield` or `sb_stage_finaldestination`
  (`hsdtool` `WriteStageMarker`; `hsdtool verify` checks it).
- `mu_export.py --slot GrOp` (or `"slot": "GrOp"` in the stage) installs it as
  that slot's file: `files/GrOp.dat`, `<Name> (GrOp).dat` in the zip, `--launch` boots into that stage and
  `--install` points sessions at it (`session_stage.txt`). The slots are `bake.SLOTS`: every VS stage but Corneria (its file
  name has no `.dat`).
- At a match, the fork's stage table (`ground.c` `mu_stage_data`, `mexstages/stagebuilder_fork/sb_slots.c`) reads
  the slot file's public roots once per run. A marked file gets the host's row (callbacks, map gobjs) with the slot's
  file name, so it plays as built and the in-game editor attaches. Unmarked files keep the slot's own row.
  Lookups keyed by stage id (the ground params' item rates and music) use the host's id, 31 or 32
  (`sb_slot_param_stkind`): the slot's id has no row in the host's file.
- Melee Unlocked keeps the game's own stage when a replacement file has fewer map parts (map_head entries) than the
  retail file (`mods: … lacks 1 of the 8 map parts`). So with a slot, `mu_export.py` adds the slot's count to the
  plan (`bake.SLOT_MAP_PARTS`, read from the 1.02 disc) and `hsdtool` pads the map_head with hidden empty parts
  (`PadMapParts`). The host's code creates only the parts it knows, so the padding is never drawn.
- Offline only: online, opponents play the slot's own code on the clean file (Melee Unlocked's online forms), so the
  fork leaves online matches alone. A few engine behaviours tied to a slot rather than its stage code may still
  show on some slots; that is untested.

## Shareable stages (.sbstage)

A baked `GrNBa.dat` (and the zip and files pack that carry it) is Battlefield's file from your own disc rebuilt
with your stage, so it keeps Nintendo's data and is for your own install only. To share a stage, share a
`.sbstage`: a zip with `stage.json` (the StageDoc) and `meta.json` (`"format": "sbstage"`, `format_version`, `name`,
`host`, `needs_native`, and optionally `author` and `description`), plus an optional `preview.png` (at most
1280 x 720). It holds no game data; whoever gets it bakes it from their own disc (`mu_export.py stage.sbstage --iso
…` takes it like a stage JSON).

- **From the game:** the stage menu's Export row writes `Mods/StageBuilder/exports/<slug>.sbstage` by itself
  (`sb_editor_export_sbstage`, a stored zip). The file is named after the
  stage when the player gave it a name (the Name row; exporting again replaces it), otherwise after the time
  (`<yyyy>_<mm>_<dd>_<hh>_<mm>_<slug>.sbstage`, never replacing an earlier one).
- **Into the game:** put `.sbstage` files in `Mods/StageBuilder/imports/`. The stage menu's third page, *Load
  stage* (`Y` with nothing selected, then `D-Pad Right` twice), lists them and the game's own exports; `A` loads one into the
  editor in place of your stage, drawn by the live pool, with nothing baked (`sb_list_sbstage`,
  `sb_editor_import_sbstage`). The game reads stored zips only (what Export and `sbstage.py pack` write), checks
  the same things as `sbstage.read` that it can (file names, sizes, CRCs, `format_version`), and keeps stage.json to
  32,000 bytes. Every number it reads is held to the ranges `stagedoc.normalize` accepts (coordinates within
  +-20000, sizes 0.5..4000, effect values within +-2000, periods 0..65535 frames, prop scale 0.25..8, respawn up to
  1092 s; angles wrapped to +-360), so a hostile file, or a stage an online opponent sends, cannot hand the game
  huge or out-of-range values. Online the page stays empty: only one player has the files.
- **Fuzzing:** `tests/test_fuzz.py` builds `tests/fuzz/fuzz_sbstage.c` with AddressSanitizer and
  UndefinedBehaviorSanitizer and feeds the loader and the live pool mutated `.sbstage` files (hostile numbers,
  broken JSON, damaged zip headers) on every CI run on Linux; a memory error, undefined conversion or non-finite
  value the live pool hands the game fails it. Longer runs: `SB_FUZZ_SEEDS=1-50 SB_FUZZ_ITERS=200000`.
- **From the command line:** `stagebuilder/sbstage.py pack stage.json -o stage.sbstage [--author …]`, and
  `sbstage.py check stage.sbstage` to validate one.
- **Checks on read** (`sbstage.read`): only `stage.json`, `meta.json` and `preview.png`; no absolute or `..` paths,
  links or game or program files (`.dat`, `.iso`, `.gci`, `.xdelta`, …); at most 64 entries and 8 MB unpacked; a
  `format_version` newer than this Stage Builder is refused; `stage.json` must bake (`bake.plan`).

## m-ex findings

[m-ex](https://github.com/akaneia/m-ex) is what custom stages are usually built with, and Melee Unlocked reads
its data natively. What matters for a stage builder:

- **Stage rows (MxDt `GrDesc`, MexTK `include/stage.h`, `mxdt.h`).** Each added stage has a row in the retail
  `StageData` layout: map gobj table, file name, the seven callbacks, flags and joints. Each also has a name,
  a sound bank (`MexStageSound`), a playlist (`MEXPlaylist`) and stage-select icon data. A row may borrow any
  retail stage's code by address. `mu_export.py --mex` writes Battlefield's values for such a row
  (`stagebuilder/mu_export.py MEX_BATTLEFIELD`) next to a copy of the baked file.
- **grFunction (MexTK `grFunction.txt`).** A stage file may carry compiled code whose exports replace row
  words: `map_gobjs`, `oninit`, `ondemoinit`, `onload`, `ongo`, `ontouchline`, `oncheckshadowrender` and
  `moving_coll`. The Static Recomp runs it. The Source Port never does: it needs a C port compiled into Melee
  Unlocked. That is why the code-only behaviours are not baked here.
- **Shared data-only template.** Melee Unlocked's `mexstages/template106/` shows several ACE stages sharing one
  106-instruction block that creates every map gobj with plain collision and animation. It confirms that most
  custom stages need nothing beyond the retail pattern the baker relies on.
- **m-ex runtime services** (`mu_gr_mex.h`: stage sound bank, playlists, `MEX_GetData`) are what native stage code
  would call. They are not needed for data-only stages.

**Bringing back crumble, bounce and conveyor.** These need stage code on the Source Port. The way that fits
Melee Unlocked's own architecture is a native `MuGrStage` descriptor contributed to Melee Unlocked
(`sourceport/game/mexstages/stagebuilder/`): C written against the decomp headers, reading per-shape behaviour
parameters from a table in the stage file. A standalone, rollback-safe C prototype and binary table spec
(`SBB2`) live in [`native/stagebuilder/`](../native/stagebuilder/README.md). An m-ex `grFunction` build of
the same code would serve the Static Recomp and Dolphin.

## StageDoc JSON (Melee Unlocked edition)

Everything the console edition's JSON had (`stagebuilder/stagedoc.py` docstring) still applies, without its
fixed limits. Added:

| Field | Meaning |
|---|---|
| `host` | `"battlefield"` (default), `"finaldestination"`, or (in-game only, see *Backdrop hosts*) `"dreamland"`, `"yoshistory"`, `"fountain"` |
| `backgrounds` | 1 to 3 of `sky`, `space`, `sunset`, `night`, `host` (Battlefield's own); replaces `background` |
| `item_rates` | `{item name: frequency}` for `grGroundParam` (names: `stagedoc.ITEMS`) |
| `camera_distance` | `[min, max]` camera zoom distance |
| `spawns` | 4 to 6 start points, a left one then its right one, the nearest pair first. The game takes the blast lines, camera, start, respawn and item points from the file; the console baker uses the first four |
| `items` | up to 20 item spawn points |

Behaviours `move` (`dx`, `dy`, `period`), `spin` (`period`, `clockwise`, `pivot`) and `swing` (`angle`, `length`, `period`)
are baked. `crumble`, `bounce`, `conveyor` and `breakable` are baked into the `SBB2` table with `--native`, and
otherwise warned about. A `pendulum` (`angle`, `length`), a `seesaw` (`tilt`) or a `bridge` (`chain`) is baked at rest; the native module hides that copy and runs
it in the match (below).

### Seesaw

A `seesaw` shape (`{"type": "seesaw", "tilt"}`) is Seesaw's plank (melee-physics-stages
`tools/physics_stages/seesaw.c`), run by `gr_stagebuilder.c` (`step_seesaw`) and drawn by the live pool, which turns
the shape about its own centre by the angle it reached. Each frame:

- every fighter standing on it (its floor is the shape) tips it by weight × distance from the centre
  (`SB_SEESAW_WEIGHT_K`), and one that has just landed kicks it by weight × fall speed × distance;
- a fighter hanging from the ledge at one of its ends weighs on that end;
- an attack within reach of the plank pushes it by its strength (as the pendulum's) × the vertical part of its angle
  × distance, once per `SB_SEESAW_ATK_CD` frames per fighter;
- a spring pulls it toward level, it is damped and its speed limited, and it stops at `tilt` degrees either way
  (0..80, 0 = 25) with a small bounce;
- a fighter standing still (Wait) on it past 6° slides downhill, through the conveyor op;
- a fighter on an end that rises faster than 1.4 units per frame is launched straight up: the stage hazard callback
  the pendulum registered (`sb_pend_device`, the game's single slot) asks `sb_seesaw_launch` first, which gives a
  set knockback of 40 to 110 by the end's speed, once per 60 frames.

Every value from the stage file or a fighter is clamped and the state lives in the match's heap, so rollback
restores it. `examples/seesaw.json` is Seesaw: a 180-unit plank over a pit, on a stone fulcrum, with a barrel cannon
low in each corner aimed up at the plank.

### Barrel cannon

A `cannon` shape (`{"type": "cannon", "apex": [x, y], "hold", "flight"}`) is one of Seesaw's barrels (seesaw.c,
Seesaw.cs), run by `gr_stagebuilder.c` (`step_cannon`). An airborne fighter (not on a ledge, grabbing, grabbed or
reviving) whose body, a line from its feet to its head, comes within `SB_CANNON_CATCH` (3) units of the barrel as drawn,
turned with it, is caught (standing on it counts): put in Fall and held
6 units below the centre with no speed for `hold` frames (default 20), then shot (sound 0x5B) along a fixed arc, the
same for every character, that tops out at `apex` after `flight` frames (default 40). There it is let go drifting 0.6
units a frame toward the apex side, with its double jump given back, and can't be caught again for 60 frames. A hit,
a grab or a ledge ends the ride. The host moves the fighter through `command_fighter` (Fall, a teleport that moves
its last positions too, its speed, its facing and its jumps). The ride lives in the match state, so rollback restores
it; two cannons never hold the same fighter.

### Topple

A `topple` shape (`{"type": "topple", "damage", "falls", "period"}`) is one of Topple Towers' pillars
(melee-physics-stages `tools/physics_stages/topple_towers.c`, `ToppleTowers.cs`), run by `gr_stagebuilder.c`
(`step_topple`) and drawn by the live pool, which turns it about the bottom corner on its `falls` side
(`sb_topple_pivot`). It has four states:

- **standing**: an attack within its reach adds its strength (as the pendulum counts it) to the damage, once per 15
  frames per fighter, with hitlag and the hitbox's sound for the attacker. A white count under it shows the damage
  left; it darkens toward 40% as it takes damage and cracks (sound 0x5A) at half. At `damage` (1..999; 0 = 30) it
  stops colliding, and anyone standing on it or hanging on its ledge is put in Fall.
- **tipping**: it leans over faster and faster (0.004 radians a frame, gaining 0.0025 × (sin lean + 0.15) a frame).
  A fighter within 14 units of its middle line is launched straight up once a fall, with a set knockback of 50 plus
  800 × its speed, at most 120 (through `sb_seesaw_launch`, like the seesaw).
- **down**: a quarter turn over it is solid again as a bridge (sound 0x5D), with an amber count of the seconds until
  it rises. After `period` frames (0 = 1200) it waits until nobody stands on it.
- **rising**: it swings back up in 75 frames without collision, and is solid and whole again once nobody is in its
  space.

The counts are whole numbers, so `set_counter` takes a value with flags (`SB_COUNTER_WHOLE`, `SB_COUNTER_WHITE`,
`SB_COUNTER_AMBER`); a worn crumble's tenths are unchanged. `examples/topple_towers.json` is Topple Towers: two brick
cliffs with a pit between them, a stone pillar on each inner edge that falls toward the middle, the two halves meeting
as a bridge flush with the cliff tops, and a soft platform over each cliff. Standing, a pillar is solid from every side;
lying down it is solid from above only (the live pool), so fighters below can jump up through it.

### Portal

A `portal` shape (`{"type": "portal", "pair", "mirror", "exit"}`) is one of Portal Gap's portals (melee-physics-stages
`tools/physics_stages/portal_gap.c`, `PortalGap.cs`), run by `gr_stagebuilder.c` (`step_portals`). Its whole face
works: the ellipse inscribed in the shape, turned by its rotation. A fighter whose body touches it anywhere, from any
side (the frame's flight is traced, so a fast one can't skip it), is sent to the other portal with the same `pair`
(0..7) and comes out of that face where it went into this one. Its own speed and knockback turn by the angle between
the two portals, flipped along the width when the exit has `mirror`, and it gets its double jump back. A helpless
fighter (after an up-B) is put in Fall, so it can act again. No portal takes it again until it has come clear of all
of them and 12 frames have passed, so it never bounces between the two; both portals pulse wider for 12 frames and a
sound plays. A portal with `exit` sends nobody, and fighters on a ledge, grabbing, grabbed or reviving are left alone.
A pair more than 1000 units apart either way sends nobody (the host moves a fighter at most that far).

The host does the move through `command_fighter`: a teleport, the new `SB_FC_TURN` (its own speed and knockback times
a 2×2 matrix) and `SB_FC_REFRESH` (FallSpecial to Fall). A round or polygon portal turns slowly in the live pool;
its face stays as drawn. `examples/portal_gap.json` is Portal Gap: a metal deck with a soft platform over each half,
and a portal in each corner of the map, paired across it: the bottom left one (orange) with the top right one, the
bottom right one (blue) with the top left one, so a fighter who falls in beside the stage drops back in from above on the
other side with the same speed. The portals are octagons, not circles: a round fill
costs 28 triangle slots, an octagon 12.

### Vine

A `vine` shape (`{"type": "vine"}`) is one of Vine Swing's vines (melee-physics-stages
`tools/physics_stages/vine_swing.c`, `VineSwing.cs`), run by `gr_stagebuilder.c` (`step_vines`) and drawn by the
live pool, which swings it about the middle of its top edge (`sb_vine_pivot`). It is as long as the shape is tall,
starts at the angle it is drawn at (within 75°), and swings as a pendulum under 0.07 units/frame² of gravity:

- **grab**: an airborne fighter holding L or R while jumping or falling, or air dodging, whose hand (the top of its
  ECB, from the snapshot's `mid_y`) comes within 9 units of the vine (no closer than 16 to the pivot) grabs it there.
  It is put in Fall with one jump used, and the vine takes on 0.7 of its speed (averaged with anyone already on it).
- **riding**: every frame the rider is put with the middle of its body on the vine where it caught it, on the vine as it
  is drawn that frame, with the swing's speed and no knockback, and its model is turned to the vine's angle
  (`SB_FC_LEAN`). Its stick pumps the swing (0.016 a frame at full tilt). The swing is damped (0.997 ridden, 0.985
  empty), limited to 2 units a frame at the grip and to 75° either way. Shielding again keeps it on.
- **letting go**: a jump (the double jump, or a character's own jump with X, Y or stick up) adds 0.6 of the swing's
  speed plus 0.4 up and gives the double jump back; stick down (not a down-air) drops with 0.6 of the swing; a hit, a
  grab or anything but falling or an aerial lets go. It can't grab again for 20 frames.
- **attacks** that touch a vine (other than the one held) push it the way the attacker faces, by strength × 0.001,
  with the hitbox's sound and no hitlag.

The snapshot carries the fighter's motion id and held buttons for this (`motion`, `held`), and the host's
`command_fighter` gained `SB_FC_ADDVEL` (add to its own speed). `examples/vine_swing.json` is Vine Swing: two jungle
cliffs over a pit with a stone island in the middle, a soft platform over each cliff, and four vines (78, 66, 66 and
78 long) hanging from a branch at y = 112.

### Log

A `log` shape (`{"type": "log"}`) is Log Roll's drum (melee-physics-stages `tools/physics_stages/log_roll.c`,
`LogRoll.cs`), run by `gr_stagebuilder.c` (`step_log`) and drawn by the live pool, which rolls it about its centre
and moves it by its bob. Its top surface moves at a speed (at most 2.56 units a frame) that carries everyone standing
on it (the conveyor op). A fighter standing on it pushes the surface back by its ground speed × weight × 0.000176,
so running right turns the top left and carries you back; the spin loses 1.5% a frame to friction. It sinks under
the weight of whoever stands on it (about 3 units for a 100-weight fighter), a landing kicks it down by weight × fall
speed, and it bobs on a 2-unit swell every 4 seconds, from 9 units below where it is drawn to 4 above. A hit that
touches it changes the spin by its torque about the centre (strength as the pendulum counts it) and pushes it up or
down, with the hit sound and no hitlag. `examples/log_roll.json` is Log Roll: a 112-wide wooden drum half-sunk in water,
with a soft platform on each side, in a `water` shape (below).

### Sand

A `sand` shape (`{"type": "sand", "pit"}`) is one segment of Quicksand Pit's sand (melee-physics-stages
`tools/physics_stages/quicksand_pit.c`, `QuicksandPit.cs`), run by `gr_stagebuilder.c` (`step_sand`) and drawn by the
live pool. All segments with the same `pit` (0 or 1, so two pits per stage) make one pit: they are sorted left to
right and the points where neighbouring segments meet become nodes (at most 16 segments a pit), with the two outer
nodes pinned level. A fighter standing on the sand presses the two nodes under it down by weight × 0.0056 a frame (at
most 0.7), to 16 units deep; nodes nobody stands on rise back at full depth over 8 seconds, and every node is pulled
8% a frame toward its neighbours, so the sand sinks into a bowl. The live pool draws the pit as one unbroken surface
through the nodes, solid from above along all of it and filled down to a bottom that doesn't move (`put_field`), so
nobody falls between two segments.

On the sand a fighter keeps 86% of its ground speed a frame, down to 70% at full depth, and a jump off it loses up to
45% of its height. After 75 frames on the sand (counting down twice as fast off it) a fighter standing, walking,
crouching or landing is stuck: held where it was caught with no ground speed, and its rise capped to a hop (0.9 a
frame), for 120 frames; each jump attempt cuts 20 off that, and a hit, a grab or rising 10 units above the sand frees
it at once. It is then immune for 240 frames. A fighter knocked down on the sand is buried (the game's own pitfall
states, so it mashes out as from Pitfall), and its facing, which the Bury states turn, is put back when it comes out.
`examples/quicksand_pit.json` is Quicksand Pit: twelve sand segments in a stone block, with a soft metal platform
over each side.

### Crater

`crater` shapes (`{"type": "crater"}`) are Crater Field's ground (melee-physics-stages
`tools/physics_stages/crater_field.c`, `CraterField.cs`), run by `gr_stagebuilder.c` (`step_crater`) and drawn by the
live pool. The stage's crater shapes together are one field, sorted left to right and cut into thin segments (at least 2
wide, at most 42 over the field), however few and wide the shapes are; the points where segments meet are nodes. Only the
surface moves: the bottom stays where it was drawn. A segment dug to 4 units of its bottom from end to end is a hole
(`sb_crater_hole`): not drawn, and no ground from above or below, so there is a gap down to the blast zone. The field is
one unbroken surface otherwise, held by six outline loops of seven segments each, and every segment always has the same
loop edge, box and triangle, so nothing is drawn or stood on in two places. The host takes a hole's edges out of their
loop (`set_outline_edges`), and whoever stands on one falls.

- **Steps.** Jumping off the ground dents it 1.6 deep, and an ordinary landing 1 deep, 10 either way.
- **Digging.** A downward attack (angle 181 to 359, not the Sakurai angle) whose hitbox reaches within 2 units of the
  ground, with strength (damage + base knockback × 0.10 + growth × 0.05) of 8 or more, digs a bowl half its strength
  deep (at most 24) and 14 + 0.6 × depth wide either way, with its hit sound; that fighter's attacks dig again after 20
  frames. A fighter falling onto the ground (its own and its knockback's speed, so meteors count) digs by weight ×
  speed² over 540, × 0.016. The ground sinks toward what was dug at 2 units a frame and never rises by itself; a slope
  limit (a step at most 1.5 × the node spacing) lowers the higher side, so craters widen as they deepen. Ground dug
  deeper than 1.5 turns from grass to earth (a tint).
- **Buried items.** Six items (Mr. Saturn, crate, barrel, capsule, Goomba, ReDead or Octorok) are buried at random
  spots across the field, 8 to 51 deep. Once the ground over one is dug down to it, it pops out 4 units above the
  ground, rising at 2.2 (the game's item-drop spawner, so enemies work). The spots come from
  the stage's own random generator, saved in the stage state and seeded by the field's layout, so every client and
  replay agrees.
- **The switch.** The crater shape with `"switch": true` is the switch, not a segment. Any attack that touches it
  (hitlag by its damage) refills the field: the ground rises back at 0.6 units a frame, and fighters up
  to 40 units under the rising ground are lifted onto it. The switch is red when ready, grey and pressed down while
  the field refills, and amber as it rises back over 150 frames; then a new set of items is buried away from the old
  spots.

`examples/crater_field.json` is Crater Field: one grass field 320 wide and 48 deep over nothing, between the side blast
zones, with a metal platform over the middle carrying the switch. Put the field last in `shapes`: it takes the box slots
the others leave. Not ported: the outer walls that followed the end nodes and Hyrule Temple's dynamics wind.

### Lava, water and rams

A `lava` shape (`{"type": "lava"}`, best a deco box) burns any fighter whose hurtbox touches it, through the same stage
hazard callback as the pendulum (`sb_hazard_contact`): 10%, straight up, growth 50, base knockback 90, fire. A `ram`
(`{"type": "ram", "dir": "left"` or `"right"}`) hits the same way, 20% at 40°, growth 80, base 60, away to its side: the
front of a train. Each hits the same fighter again 30 frames later. The numbers are ours, not read from Brinstar's file.

A `water` shape (`{"type": "water"}`) is only drawn. The live pool draws lava (`put_liquid`) as a surface of
strips riding slow waves and drifting, over a body behind it, up to 32 box slots. Water (`put_water`) is see-through, so
seams would show: it is one sheet the size of the shape that swells as a whole, with fainter ripples drifting the other
way over it and one body under it. A fighter going through its surface, either way, throws up drops and a ring of foam
(`step_water`, `SbSplash`; three at once), as Great Bay's splash where fighters cross the water line; no sound.
A `conveyor`'s texture runs the way it carries, at its speed.

### Bumper

A `bumper` shape (`{"type": "bumper", "up"}`) is one of Smash Pinball's bumpers (melee-physics-stages
`HsdTools/PinballStage`, whose bumpers and plunger pad were damage-floor lines set up by `tools/build_pinball_stage.py`).
Its hit area is the capsule inscribed in the shape: a circle for a circle or a regular polygon, a bar with round ends
for a slab. A fighter whose hurtbox touches it is hit as a stage hazard (`sb_pendulum_contact`, the same per-fighter
callback the pendulum uses): 10% with growth 110 and set knockback 155, launched from the capsule's core through the
contact point; with `"up": true` (the plunger pad) 6%, growth 100 and set knockback 185, straight up whichever way the
fighter faces. A raised shield is left alone. It hits the same fighter again 20 frames later, and flashes white for 8
frames after a hit (`set_tint`).

### Orb

An `orb` shape (`{"type": "orb"}`) is Gravity Flip's switch (melee-physics-stages `tools/physics_stages/gravity_flip.c`,
`GravityFlip.cs`), run by `gr_stagebuilder.c` (`step_orb`; one orb a stage). Build the stage as two copies facing each
other across the horizontal line through the orb's centre. A hitbox that sweeps through the orb (from where it was
last frame) gives its attacker hitlag for half its damage and, unless the orb is resting, charges it by its damage;
each fighter's hits count again 20 frames later. At 35 gravity reverses: every fighter that is not dead, reviving, on
a ledge or in a grab is mirrored across the line (`SB_FC_MIRROR`: its height kept clear of the surface by its ECB plus
1, its vertical speeds turned round, a standing one put in Fall with its ground speed), and the host draws the match
upside down from then on (`set_view_flip`, which also mirrors the camera on the change and rumbles it for 30 frames),
so everyone falls "up" onto the other copy on screen. The orb then rests 600 frames. The next full charge
turns everything back. The live pool draws its state on it (`put_gauge`): ready, it is bright, with the damage it still
takes and a green ring that empties as it is hit; resting, it is grey, with the seconds left in amber and a red ring
that fills. The number is turned over with the match, and the match camera always frames the orb (`set_camera`).

In Melee Unlocked the upside-down view is the CObj flag `0x00100000` on the match camera, set every frame by the host;
the decomp hook (`stagebuilder-native.patch`) negates that camera's view matrix y row and swaps front and back face
culling while it draws. `examples/gravity_flip.json` is Gravity Flip: a stone block with a soft platform each side,
the same hanging upside down above it (its platforms drawn only), and the orb between them. Differences: the flip
sound is a common one instead of Brinstar Depths' rock sound, and the revive platform
starts from the stage's respawn point as usual.

### Rope bridge

A `bridge` shape (`{"type": "bridge", "chain"}`) is one plank of Rope Bridge (melee-physics-stages
`tools/physics_stages/rope_bridge.c`), run by `gr_stagebuilder.c` (`step_bridge`) and drawn by the live pool. All
planks with the same `chain` (0 or 1, so two bridges per stage) make one bridge: they are sorted left to right, the
points where neighbouring planks meet become rope nodes, and the two outer nodes are pinned. Each plank is moved and
turned every frame to follow the two nodes at its ends. A bridge has three modes:

- **intact**: the nodes are a damped string pulled back toward the shape drawn in the editor. A fighter standing on a
  plank presses its two nodes down by weight, one that lands kicks them by fall speed, and an attack within reach
  pushes the nearest plank. A fighter on a node that springs up faster than 1.6 units per frame is launched up with a
  set knockback of 35 to 110 (the same hazard callback as the seesaw, `sb_seesaw_launch`). A dip of 15 units, or a
  dip of 8 held for 30 frames, snaps the bridge: the plank under the strain is hidden and loses its collision.
- **snapped**: the two halves fall as rope with rigid planks under gravity and hang from the cliffs; a plank tilted
  past about 38° or hanging past vertical loses its collision until it turns back.
- **reeling**: after 360 frames the halves are pulled back to the drawn shape over 75 frames, and the snapped plank
  returns two fifths of the way in.

Every value is clamped and the state lives in the match's heap, so rollback restores it. `examples/rope_bridge.json`
is Rope Bridge: ten wooden planks between two cliffs, with a platform over each cliff and one above the middle, a stone
anchor post on each cliff edge, and a cloud platform riding Randall's loop in the gap below (a `loop` shape). Each
plank is stretched between its two nodes (`set_joint_scale`, as the old planks' joint scale), its floor runs from
right above one node to right above the other, so the planks' floors and the cliffs always meet (`put_plank_floor`), and
carries a rope rail 7.5 above its top with a post at its left end, drawn by the live pool. Not ported: the puff the old stage showed when
a plank snaps (Yoshi's Island 64's own effect); the snap sound plays instead.

### Loop

A `loop` shape (`{"type": "loop", "width", "height", "period"}`) travels a rectangle from where it is drawn, as Randall
does: along its top edge by `width` (+ left first, - right first), down by `height`, back along the bottom and up,
once every `period` frames (0: at 0.5 units a frame). It is a pure function of the match frame
(`sb_loop_offset`), drawn and collided by the live pool, so rollback needs nothing; a baked loop stays put (the baker
says so).

### Spin about a shared pivot

A spin turns about its shape's centre, or about `"pivot": [x, y]` (world units, at most 500 from the centre on each
axis). The pivot is kept as its offset from the centre in the behaviour's `a` and `b`, so moving the shape moves its
pivot with it, and a stage from before has none. The baker uses it as the mover's pivot (the parent joint's
translation), and the live pool turns the shape's centre about it along with the shape. Shapes with the same pivot
and period turn as one body: `examples/barrel_roll.json` is Barrel Roll (melee-physics-stages
`tools/physics_stages/barrel_roll.c`), a hollow square of four slabs with four platforms inside, turning once every
1500 frames about (0, 100). With `"ease": true` (flags bit1) the turn waits 60 frames, then speeds up evenly over 240
frames to full speed, as the old stage did; the turn is still a pure function of the match frame (`sb_spin_turn`), so
rollback and in-between frames treat it like any other spin. A baked spin turns at full speed from the start. Its lines are
dynamic, so a slab re-sorts into floor, wall or ceiling as it turns, and a platform is solid only while it faces up.

### Worn crumble

A crumble with a `wear` time (`{"type": "crumble", "wear", "meteor", "period"}`) is Crumble Tiles' tile
(melee-physics-stages `tools/physics_stages/crumble_tiles.c`), run by `gr_stagebuilder.c`; without one it is the
classic crumble. Each fighter standing on it, or hanging on its ledge with its near top corner up to 20 units ahead
(3 behind, at most 40 below the top), wears it a point a frame. A downward hit on its top (sin(angle) at most -0.5, not
the Sakurai angle, within the hitbox's radius + 6 of the top) with strength 8 or more (damage + bkb x 0.10 + kbg x
0.05, as the pendulum) wears it strength x `meteor`, once every 20 frames per fighter. From half wear it cracks
(sound 0x5A, once), shakes down and back up to 1.2 units and darkens to 45% (the pool's `set_slot_tint`, through the host's
`set_tint`); at `wear` it falls (sound 0x56): it stops colliding but is still drawn (`set_solid`, `SbPoolLive.ghost`)
and drops at 0.35 per frame per frame for 50 frames, then it is gone. It comes back `period` frames later (default 240)
once no fighter is within 6 units of it. The host reads the ledge from the fighter's state (`ftCo_MS_CliffCatch` and
the 11 ledge states after it) and facing. While it wears, the time left (tenths of a second of one fighter standing,
"2.0" .. "0.1", at most "9.9") shows in yellow seven-segment digits 7.5 units under it (`set_counter`, drawn by the live
pool after every shape); it tumbles 0.04 radians a frame as it falls (every other tile the other way,
`set_joint_rotation`), and when it comes back it unfolds from a tenth of its width over 20 frames (`set_joint_scale`,
`SbPoolLive.scale_x`), during which nothing wears it. Only what is drawn shakes and unfolds: its floor is whole and still
from the frame it is back until the frame it falls, and while the stage plays no shape's floor ever moves to another
pool slot (`sb_live_pool.c`: colliding slots count from the front, drawn ones from the back, and a hidden shape keeps
its own), so the rest of the row stays put when a tile goes or comes back. Its state lives in the module's match state, so rollback
restores it. Baked tiles (not edited in the game) only hide and show.

### Swing and pendulum

Both hang from a pivot `length` units straight above the shape's centre (defaults 40 and 58, at most 300) and draw a
wooden rope from the pivot to the shape.

- **Swing** swings `angle` degrees either way (default 45) once every `period` frames (default 180): rotation z =
  angle x sin(2 pi t / period). Baked, it is a spline animation on the mover's parent joint at the pivot; in a match
  the live pool draws the same curve (`sb_swing_angle`).
- **Pendulum** is Pendulum Pit's physics (melee-physics-stages `tools/tetherball_physics/physics.c`), run by
  `gr_stagebuilder.c`: gravity 0.12, damping 0.998 per frame, at most 30.45 units per frame. A fighter's hitbox that
  sweeps into it (shape radius = half its larger side) freezes it for the hitlag (damage x 0.5 / 3 + 3 frames, and
  the attacker gets the same hitlag through the game's item-hit path), then pushes it away from the attacker by
  (damage + bkb x 0.10 + kbg x 0.05) x 0.43125 / length along its tangent. A hit against its swing reverses it. Faster
  than 1.6 units per frame it hurts: the game's stage hazard check (`ftCo_800C07F8`, type 1) asks
  `sb_pendulum_contact` about each fighter's hurtboxes, and a hit does 6 + 1.5 per unit per frame above 1.6, set
  knockback 36.2 + 21.7 and growth 58 + 8.7 per the same, launched from the ball's centre through the contact
  point. The fighter who hit it last (and their Nana) is immune, each fighter has a 25-frame cooldown either way, and
  a raised shield in its path takes shield damage and turns it back at 0.6 of its speed. Its state lives in the
  module's match state (heap), so rollback restores it. The fighter who owns it shows on it: their costume colour
  tints the shape's pool slots (`SbPoolLive.tint`, the pool's `set_slot_tint`; the rope keeps its own), and their
  stock icon (the HUD's `Stc_scemdls` model from IfAll, jumped to their character and costume) sits on its face.
  When it hurts a fighter the home-run bat's smash plays (sound 0x20D). While the ball swings above its pivot less a
  quarter of its length, a camera subject of its own (`set_camera`; up to four pendulums) frames the point halfway from
  where it rests to the ball, its radius + 10 around it, so loops nudge the camera instead of leaving the screen
  (physics.c's camHighY, camBlend and camExt). Binary `.stagedoc` files still load.

## Verification

Done here, with no game data:

- `tests/test_bake.py`: collision section and group layout invariants, line types and
  properties, slabs and rotated slabs, moving shapes, warnings, the line budget, the absence of the old fixed
  limits, triangulation, outline winding, depth order, settings, bad input, and the binary `.stagedoc` round
  trip.
- `tests/test_hsdtool.py`: builds `hsdtool` and writes a synthetic host with Battlefield's map gobj layout
  (`hsdtool synth-base`). It bakes every example, reloads each file with HSDRaw, and checks it against its
  plan (`hsdtool verify`): collision arrays and links, the mover joint layout and links, `anim_loops`, the
  lights kept on gobj 6, the points and their count field, and the music. It also checks the zip, files pack,
  m-ex output and `--install`.
- `tests/test_ingame.py`: what the in-game layer adds to a stage (boxes included); merging into the stage; an
  install taking baked shapes off the layer and letting the game edit them; the layer file staying readable by
  the in-game editor. `tests/test_prereqs.py`: the .NET check and download choice and archive path checks.
  `tests/test_native_module.py` covers ledges (D-Pad Up and X turning them on
  and off again, the HUD layer, ledge bits on the pool's slots and loops, floors kept whole), one-way shapes (X cycling
  all five types, JSON round trip, which lines each slot and loop collide on, edge bars for colliding edges
  only, ledges on every solid type and the from-below ledge stubs) and the stage menu's Export row.
  `tests/test_bake.py` covers one-way and top-and-bottom lines for shapes, slabs and movers, and their ledges.

**In game:** exported stages have been launched in Melee Unlocked on Linux with `--mod-dir`, and the native
in-game editor (`--game-dll`) was checked in matches on 1.0.57. A full in-game pass on 1.0.62 is still pending,
and the checks below have not all been confirmed:

**In game, fork, 1.0.64 on Linux (2026-12-08):** with `MELEE_GAME_DLL` pointing at the fork's library, these passed:
the VS Mode row (seven rows, readable); a session (character select, then straight into the editor on the session
stage, time match with no clock, pause; normal Melee still shows stage select afterwards); a stage baked with
`--slot GrOp` played in Dream Land's slot in normal VS and in a session; Export in the stage menu, and
`sbstage.py check` on the file; the baked shapes editable in a session (10 of 10). Four bugs found on the way are
fixed: the row overlapping MeleeVS, a crash (`event queue full`) and a hang (`panicMissingStageParam`) on other
slots, the map part count (above), and the editor reading the wrong joint for the baked shapes. The checks below
were not repeated.

1. `mu_export.py examples/mu_showcase.json --iso melee.iso --launch …/melee_source.exe`, then Battlefield in
   Training: the stage draws; the fighters spawn on the spawn points and stand, drop through platforms and
   grab ledges.
2. The moving platforms carry fighters, and the spinning platform turns its collision with it. The
   background changes after 40 to 60 s without a crash (BG gobj 3 reads joint 7 of the original transition
   model, which is left untouched).
3. A *solid from above* shape can be jumped up through and stood on, and down + jump does not drop through
   it; a *solid from below* shape stops a jump from beneath and can be fallen through from above; a *solid
   top and bottom* shape can be stood on and bumped from below but walked through from the side. With ledges
   on, each of these and a platform can be grabbed at the ends of its top. The same in
   the in-game editor (X to set the type, then playtest), where a platform can now be dropped through.
4. The zip imports under Mods with its preview, and *Restore Vanilla* brings Battlefield back.
5. The same file in Dolphin (on a copy of the ISO with `GrNBa.dat` replaced) behaves the same.

Specific risks to watch:

- Battlefield's original gobj 0 and 6 may carry material or shape animations that the code starts.
  `Kit.ReplaceModel` clears them.
- Point types the original file lacks are added as new joints, which the console edition did successfully on
  Mute City.
- The `anim_loops` field is written raw, because HSDRaw does not name it.
