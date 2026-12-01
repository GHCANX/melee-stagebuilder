# Stage Builder: design and development log

> Written while the Stage Builder lived inside a larger Melee modding workspace. Paths are updated to this
> repo's layout; a few historical notes (live-test scratch files, the shared slot registry, other physics
> stages) refer to things that were not carried over. Start with the [README](../README.md).

A standalone ISO (`Super Smash Bros. Melee (Stage Builder).iso`, built from `vanilla_melee.iso`)
where a player builds a stage inside the game, test-plays it, and exports it. An export becomes
one `.xdelta` per stage, which turns a vanilla 1.02 ISO into an ISO with that stage in a chosen
slot.

Status: Phases 1-5 built: Canvas engine, the builder ISO (editor, memory card saves, in-game export),
Phase 4 content (props, music, light tint, title card), Phase 5 (behaviours, three export slots, combined
export); spikes S1-S6 answered (below).

## Goals

- **Shapes:** boxes, ramps (wedges), circles (n-gons), thin slabs. Each can be moved, rotated and
  scaled, and set to solid, drop-through platform, or decoration only.
- **Textures:** each shape gets a texture from a bank, plus a tint colour and texture scale.
- **Props:** preset decorative or solid objects, such as trees, rocks, crates, pipes, flags and
  torches.
- **Slot settings:** spawns (4), respawn point, blast zones, camera bounds, background, music,
  lighting/fog tint, item spawn points, and the name shown on the stage-select screen.
- **Test-play:** switch between building and fighting on the same stage instantly, without a
  reload.
- **Save/load:** keep several unfinished stages on a memory card.
- **Export:** one xdelta per stage, plus the stage's source file so it can be rebuilt or combined
  on the PC.

## Core idea: one stage engine, data-driven

The physics stages each hard-code their layout in a `.cs` builder and a `.c` blob. The builder
can't do that, because the layout is only known at run time. Instead:

1. **Canvas engine** (`engine/canvas.c` + `hsdtool/Canvas.cs`). This is
   a takeover stage, the same pattern as Crumble, Seesaw and the others (`takeover.py`). Its `.dat`
   holds pools of hidden, reusable parts:
   - **Shape pool:** e.g. 48 joints. Each joint has its own DObj/MObj/TObj, a set of unit meshes
     (box, wedge, 16-gon, slab), and a collision group linked to it: a closed unit loop, or a single
     soft top line for platforms. All lines use the dynamic floor/wall/ceiling bit (0x10, as Barrel
     Roll does), so any rotation works.
   - **Texture bank:** 16–24 tiling 64×64 textures, such as grass, stone, brick, wood, metal, ice,
     lava, sand, checker and plain. These are shared image data, and each shape's TObj points at
     one of them.
   - **Prop pool:** a few copies of each prop mesh, with optional collision.
   - **Backgrounds:** 3–4 backdrop joints (sky, hills, space, void), one shown at a time.
   - **Stage document (StageDoc):** a fixed-size buffer, e.g. 4 KB, that describes the stage.
2. Every frame the blob reads the StageDoc and lays out the pools:
   - It writes each used joint's user matrix (position, rotation, scale), material, texture and
     tint, and switches collision groups on or off (`collOn`/`collOff`).
   - It hides everything unused.
   - It drives spawns, blast zones and camera bounds from the doc.
3. **Exported stage:** the Canvas engine for the target slot, with the doc baked into its `.dat`.
4. **Builder:** the same Canvas engine plus an editor overlay that edits the doc in RAM. What you
   see while building is exactly what the export will play like.

### StageDoc v1 (binary, fixed size, versioned)

```
header   magic 'STG1', version, name[24], target slot hint, background, music, light tint
bounds   blast zones (l, r, t, b), camera bounds (l, r, t, b)
points   spawn[4] (x, y), respawn (x, y), item spawns[8]
shapes   count, then N × {kind u8, solidity u8, texture u8, flags u8, x, y, w, h (f32),
                          rot (s16, 1/65536 turn), tint rgb, uv scale u8, ledges u8}
props    count, then N × {kind u8, solid u8, x, y, scale, rot}
```

The doc doesn't depend on the slot. The same doc can be exported to any supported slot.

## Export path: patch a pre-built delta with markers

The game can't run xdelta3, but it doesn't need to:

1. **Host build:** for each supported target slot, the build makes
   `template_<slot>.xdelta` = vanilla ISO → ISO with Canvas in that slot. Settings:
   - `xdelta3 -e -n -S none`: no checksum and no secondary compression.
   - The doc buffer is filled with a unique random **marker** pattern, so xdelta3 has to store it
     as literal ADD bytes (it can't match anything in the source).
   - The build finds the marker's offset inside the delta and records it.
2. **Builder ISO:** the template delta is embedded in the builder's GrMc.dat (`yakumono_param`,
   with its marker offset; v1 has one slot). (Planned: a file on the disc per slot.)
3. **Export in game:**
   - Copy the template into a heap buffer.
   - Overwrite the marker bytes with the real StageDoc. (Phase 4: a second marker for the
     stage-select name works the same way.)
   - Write the result to the memory card as a save file `SBX <name>` (SBX1 container, see the
     Editor section). The doc is also appended after the delta, so the PC can rebuild the stage.
4. **Getting the file out:**
   - **Dolphin, GCI-folder memory cards (recommended):** each save is already a host file under
     `User/GC/USA/Card A/`.
   - `stagebuilder/gci2xdelta.py` strips the 0x40-byte GCI header and writes `<name>.xdelta`
     and `<name>.stagedoc`.
   - The MeleeUnlocked launcher could import these automatically (later).
   - **Real hardware:** dump the save with a homebrew save manager, then run the same script.

Why this approach: there's no delta encoder on the GameCube, and the output is a real xdelta3 file
by construction. Spike S6 checks the one risk: xdelta3 has to store the marker as one ADD run.

The PC side also gets `stagebuilder/doc2xdelta.py`. It rebuilds an xdelta from a
`.stagedoc` through the normal pipeline. This covers several cases:
- regenerating stages after the Canvas engine is updated;
- combining several custom stages into one ISO;
- writing docs by hand or in a PC editor, without the builder ISO.

**Combining:** each exported xdelta is for vanilla, and they can't be stacked. Combining is done on
the PC from the `.stagedoc` files: `doc2xdelta.py --combo a.stagedoc@GrMc b.stagedoc@GrFz …`.

## Editor (inside the builder ISO) — built (Phases 2 and 3)

- **Build:** `python3 build.py builder` (under the shared build lock) writes
  `$SB_OUT_DIR/Super Smash Bros. Melee (Stage Builder).iso` (kept) and
  `stage_builder.xdelta` (vanilla 1.02 -> builder ISO) in the repo root. The stage is in the Mute City
  slot; its stage-select icon and name say "Stage Builder". Pick it in any mode (VS or Training).
- **Code:** `engine/canvas_core.h` is the layout engine (pools, collision, points), shared
  by `canvas.c` (the lean export runtime: 5,532 bytes since Phase 4; 3,024 in Phases 1-3) and
  `builder.c` (core + editor, 28,364 bytes). `Canvas.cs` builder mode adds 16 marker joints (cursor, spawn and
  respawn markers, camera and blast-zone frames) and, in `yakumono_param`, the starter doc
  (`examples/starter.json`), 2 KB of editor state and the export template
  (`template_GrMc.xdelta`, 95,050 bytes since Phase 4) with its marker offset (`TbX` at Tb + 0xC0). The build first
  checks the template against the current Canvas build (`doc2xdelta.ensure_template`: GrMc.dat and
  stage-select hashes in the sidecar) and rebuilds it if stale.
- **Live doc:** the editor writes the StageDoc in RAM (`yakumono_param + Tb.docOff`), so every change
  shows and collides at once. The .dat reloads every match, so the working doc lives on the card.

### Controls (P1's GC pad)

| Where | Input | Action |
|---|---|---|
| Play | Z + D-pad Up | to Build |
| Build | Z + D-pad Up | to Play: fighters wake up on spawns 1-4 (port order); autosave `SB WORK` |
| Build | Z + D-pad Down | open / close the menu |
| Build | Start | not used: the game pauses (see below) |
| Build | Stick | move the cursor (speed grows with tilt); Z held: 5-unit grid |
| Build | A | select the top prop, else the top shape, under the cursor and drag it while A is held; on empty space: deselect, or (nothing selected) open the Add Shape menu |
| Build | B | deselect |
| Build | X / Y | duplicate (offset 10, 10) / delete the selected shape or prop |
| Build (shape) | D-pad Up / Down / Left / Right | texture (16) / tint (8 presets) / solidity (deco, solid, platform) / ledges on-off |
| Build (shape) | Z + D-pad Left | mirror (wedge: ramp rises the other way) |
| Build (prop) | D-pad Up / Right | next prop kind / solid on-off (rock, crate, pipe, column only) |
| Build | L / R click | turn 15° (snapped to 15° steps); light analog press: slow turn (shapes and props) |
| Build (shape) | C-stick | width (x) and height (y), continuous; Z held: 5-unit steps; nothing selected: C up/down zooms |
| Build (prop) | C-stick | scale (either axis, 0.25-8), continuous; Z held: 0.25 steps |
| Menu | D-pad / stick, A, B | choose, OK, back |

Start is left to the game: `gm_DoPauseChecksAndRoutine` (0x8016CA68) runs from the match scene's frame
function and picks the pauser from `HSD_PadCopyStatus` (0x804C20BC, the Start "down" bit), not from the
`HSD_PadGameStatus` the blob zeroes, so Start still pauses in Build mode (checked in the disassembly; the
headless test can't press real buttons). Hence Z + D-pad Down for the menu. A one-line hint is always on
screen ("Z Up:Build mode" in Play; the Build hints list the rest).

- **Build mode:** every fighter is frozen (`sbFreezeEnter`: asleep, hidden, intangible) and parked
  around the cursor every frame with its camera box refreshed (`ftCamera_UpdateCameraBox`), so the game
  camera follows the cursor; with two or more fighters their spread is the zoom (C up/down with nothing
  selected). The camera range is widened to the blast zone while building (Play restores the doc's
  camera bounds). The selected shape pulses; markers show the cursor (yellow with Z = grid), spawns 1-4
  (red, blue, yellow, green), the respawn point (white), the camera bounds (yellow frame) and the blast
  zone (red frame).
- **Menu:** Shapes (add Box / Ramp / Circle / Slab at the cursor, on the grid), Props (add Tree / Bush /
  Rock / Crate / Pipe / Column / Flag / Torch with its base at the cursor, on the grid; rock, crate, pipe
  and column start solid), Stage (Background cycle; move Spawn 1-4 or Respawn; Blast zone / Camera: move
  the top-left corner, A, then the bottom-right corner, A; B cancels; Music: next track, switched at once;
  Light: next tint preset), Name (letter picker: up/down letter, left/right position, A done, B cancel;
  letters, digits, space, up to 20), Save (slot 1-4), Load (slot 1-4), Export, New (back to the starter
  doc), Back. The status line shows the limits, e.g. "Shapes 12:48  Props 3:32". On-screen text uses
  only letters, digits, ':' and spaces. A selected prop blinks (hidden 8 of every 32 frames); its info
  lines show kind, Solid/Deco, turn and size (percent).

### Memory card files (slot A)

| File | Size | Contents | When |
|---|---|---|---|
| `SB WORK` | 1 block | the doc (4096 bytes) + zero pad | written on Build -> Play and on every Save; loaded at match start ("Loading"; if missing: the starter doc: one floor box, 4 spawns, sky) |
| `SB SLOT1`..`SB SLOT4` | 1 block each | the doc | Save / Load menu |
| `SBX <name>` | 13 blocks (104 KB) | SBX1 container: 'SBX1', u32 xdelta length, u32 doc length, 'GrMc', the template delta with its 4096 marker bytes replaced by the doc, the doc; zero pad to 8 KB | Export |

Export first validates: a floor (solid or platform, `mpCheckFloor` from the spawn down 300 units) under
each of the 4 spawns, and camera bounds inside the blast zone; problems are shown as text and nothing is
written. Card jobs run asynchronously (one CARD call per frame); editing continues during saves.

**Getting exports out:** with a Dolphin GCI-folder card (Config/Dolphin.ini `SlotA = 8`) every save is a
file in `<Dolphin user dir>/GC/USA/Card A/` (e.g. `01-GALE-SBX MY STAGE2.gci`). Run
`python3 stagebuilder/gci2xdelta.py "<user dir>/GC/USA/Card A" -o exported` to get
`<name>_GrMc.xdelta` (apply to a vanilla 1.02 ISO: the stage in the Mute City slot, Canvas icon) and
`<name>_GrMc.stagedoc` (rebuild or combine with `doc2xdelta.py`). Real hardware: copy the save off with a
save manager and run the same script on it.

**Automatic conversion:** `stagebuilder/export_watch.py -o OUTDIR` watches the card and writes
`<name>_<slot>.xdelta` + `.stagedoc` a few seconds after each export is saved. Re-exporting replaces the
file, and a new or changed xdelta raises a desktop notification. It takes slot A from the Slippi Online
`Dolphin.ini`: a GCI folder (`SlotA = 8`) or a raw card image (`SlotA = 1`, read through
`stagebuilder/gccard.py`), re-checked on every scan. `--card PATH` picks a card, and `--once`
converts what is there and exits. A save is converted only once it reads the same on two scans, and a
truncated one is retried when it changes. `stagebuilder/install_export_watch.sh [OUTDIR]` installs
it as the systemd user service `stage-builder-export-watch` (default OUTDIR
`~/Melee/Exported Stages`; logs:
`journalctl --user -u stage-builder-export-watch -f`). Tested 2026-11-30:
- The user's GCI folder and the raw card produce the same bytes as `gci2xdelta.py` (the raw card's GrPu was
  an older export, and both copies decode cleanly).
- A half-written save waits until the full save lands.
- A re-save with unchanged content writes nothing.
- Non-export saves are ignored.

### Verified, Phase 3 (2026-11-30; numbers from before Phase 4)

`tests/sb_e2e.py` (debug only): the builder blob built with `SB_SCRIPT` plays timed pad
states from its .dat in place of P1's pad (12-byte entries: frames, buttons, sticks, triggers, flags
wait-for-card / log-hash / screenshot), so the run is deterministic. It boots the debug builder ISO in
Slippi Playback Dolphin on a Mute City replay (Xvfb :96, private Dolphin user dir, GCI-folder slot A).
Live keyboard input via XTest was not needed. Result:
- boot 1 from an empty card (starter doc): added a ramp turned 15°, a drop-through slab, a box (retextured,
  made decoration, widened), retextured the floor, moved spawn 2 onto the slab, renamed to "MY STAGE2",
  Save slot 1, Export, Play, Build. On the PC: gci2xdelta.py extracted the export; the exported xdelta
  decoded against vanilla and doc2xdelta.py's build of the extracted .stagedoc decode to the same ISO
  (SHA-1 `773c78925c8e60a0171f0bf726a3df6a779d7562`); the export's doc == `SB SLOT1` == `SB WORK`
  (FNV-1a `7cecc343`). Export file 80 KB (10 blocks), written in 138 frames; saves ~30-40 frames.
- boot 2: `SB WORK` loaded at match start (same hash), New gave the starter doc, Load slot 1 restored
  the boot 1 doc (same hash).
- Sizes: builder GrMc.dat 1,291,455 of the slot's 1,376,256-byte gap (83 KB left); builder blob 25.0 KB
  (limit 32 KB); `stage_builder.xdelta` 91 KB. Screenshots: `build/stagebuilder/e2e_shots/`.
- Run it: `python3 tests/sb_e2e.py --user <Dolphin user dir with SlotA = 8> --lock <build lock>`
  (Phase 4 run: `--out build/stagebuilder/e2e_shots_p4`).
- Replay caveat: Slippi playback forces the replay fighters' positions, so Play mode in this harness
  shows the stage with replay-driven fighters, not fighters dropped onto the doc's spawns.

## Phase 4: content (built)

Props, music, light tint and a title card, in the export runtime (`canvas.c`) and the builder. The layout
code is shared (`canvas_core.h`: `propLayout`, `musicStep`, `lightStep`, `titleStep`). StageDoc stays v1:
the prop records, `music` and `tint` were already reserved, so v1 docs from Phases 1-3 load unchanged (their
props are empty, music 0 = the slot's own track, tint 255,255,255 = none; 0,0,0 is treated as none too).

- **Props:** 8 kinds, each a small procedural mesh built in `Canvas.cs` (`PropKinds`) from bank textures
  and material colours, origin at the base centre: tree (wood trunk + 3 grass blobs), bush, rock, crate,
  pipe (green metal), column, flag (pole + red cloth), torch (stick + an unlit lava-textured flame). Pool
  of 32 prop slots after the backdrops: slot p = main-group joint 245 + 2p holding all 11 part DObjs (one
  shared mesh and material desc per part; the blob shows the doc kind's parts) and a child joint 246 + 2p
  linked to collision group 193 + p, a unit box with 4 dynamic lines. Every frame the slot joint gets
  T(x, y, z) R(rot) S(scale); on a change of kind / solidity (per-slot signature in StX) the parts are
  shown / hidden and the box is switched on only for solid props of a solid-capable kind (rock, crate,
  pipe, column), scaled to the kind's box (TbP.box: cx, cy, w, h at scale 1), rotated with the prop,
  material per kind (rock, wood, light metal, rock). Decoration props sit behind the fighters (z -26),
  solid ones in the fighters' plane. Cost: 128 lines (1201 -> 1329 of 1535), canvas GrMc.dat +39 KB.
- **Music:** `doc.music` indexes TbP.bgm (12 tracks; `Canvas.cs Bgm`, names in `stagedoc.MUSIC` and the
  builder's strings): 0 Mute City (the slot's own; id 56 only used to switch back), 1 Battlefield (85),
  2 Final Destination (92), 3 Fountain of Dreams (49), 4 Yoshi's Story (96), 5 Corneria (6), 6 Big Blue
  (3), 7 Brinstar (97), 8 Peach's Castle (4), 9 Great Bay (34), 10 Temple (75), 11 Rainbow Cruise (66)
  (ids = `lbAudioAx` hps_files indices). The match's track is chosen after the stage is set up:
  `Stage_80225074` (end of the match scene setup, 0x8016E918) calls `Ground_801C28AC` ->
  `Ground_801C24F8`, which reads `stage_info.param` (grGroundParam) `+0xB0` StageParam[] (`+0xB4` count,
  0x64 bytes each: +4 bgm, +8 alt bgm, +C / +10 other modes), then `lbAudioAx_80023F28(bgm)` plays it.
  So at load (`INIT_CALL`) the blob writes the doc's id into all four fields of every row. In the builder
  a change switches the track at once (`lbAudioAx_80023F28` + `Ground_801C5A84`, i.e. stage_info.x98);
  this also happens when a loaded doc has another track. Checked: `stage_info.x98` = 85 at frame 2 of a
  Battlefield-music export; the builder logs "SB music 1 bgm 85 now 85".
- **Light tint:** the stage light set is the main group's (kept from vanilla Mute City by
  `Kit.ReplaceModel`); `Ground_801C466C` turns it into an HSD_LObj list on the light GObj that
  `Ground_801C498C` returns (3 lights, no colour animation). Every frame the blob sets each LObj colour
  (+0x10) = its own colour (saved on the first frame in StX) x doc tint / 255, so ambient and diffuse light
  are tinted (fighters too); `HSD_LObjSetup` reloads changed colours. Presets (builder Stage > Light;
  `stagedoc.LIGHTS`): day, morning, dusk, night, cave, ice, toxic, inferno; any rgb in JSON.
- **Title card:** the doc's name filtered to letters, digits, spaces and ':' (into StX), a centred SIS
  text at (320, 108) px, scale 1.0, with a black shadow, fading in over 15 frames, held, faded out from
  frame 150 to 180. Exported stages: from the first frame of the match (above "Ready"); builder: on every
  Build -> Play switch (hidden in Build mode).
- **Data:** TbP (Tb + 0xE0, 0xC8 bytes: StX offset, title position/scale, prop boxes, materials,
  solid-capable flags, part -> kind table, BGM table, scale clamp 0.25-8). StX (0x100 bytes after the doc,
  zeroed by the blob at load): prop signatures, saved light colours, current music, title text. Its file
  bytes are a fixed pseudo-random fill: with zeros there, xdelta3 encoded the doc's last byte plus the zero
  run as a COPY from the vanilla ISO and the export template's marker was no longer one literal run
  (`make_template` caught it).
- **Editor:** Props menu (8 kinds), prop selection / drag / turn / scale / copy / delete with the shape
  controls, D-pad Up = next kind, D-pad Right = solid on-off; Stage menu gains Music and Light; status line
  "Shapes n:48  Props n:32"; hint lines switch to "Dpad Up:Kind  Right:Solid" / "LR:Turn  C:Size" while
  a prop is selected; 22 text lines at 12.5 px from y 64 (the menu needs 13 lines). To stay under the blob
  limit, 15 helpers used at many call sites are real functions placed after `sb_entry` (`NI`:
  `__attribute__((noinline))`; intra-section branches need no relocation and the entry stays first).
- **stagedoc.py / JSON:** props take `kind` by name (`PROP_KINDS`), `solid`, `x`, `y`, `scale`, `rot`;
  `music` a name (`MUSIC`) or index; `light` a preset name, [r, g, b] or "#rrggbb". `unpack` gives names
  back. `examples/demo.json` has 9 props, Battlefield music and dusk light.

### Sizes (Phase 4)

| | Phase 3 | Phase 4 | Limit |
|---|---|---|---|
| canvas blob (`canvas.c`) | 3,024 | 5,532 | (32 KB) |
| builder blob (`builder.c`) | 24,992 | 28,364 (29,380 with `SB_SCRIPT`) | 32,736 (`li r4, 0x7FE0` in the init stub) |
| canvas GrMc.dat (demo doc) | 1,185,587 | 1,224,627 | 1,376,256 (151 KB left) |
| builder GrMc.dat | 1,291,455 | 1,351,903 | 1,376,256 (24,353 bytes left) |
| export template | 74,610 | 95,050 | |
| SBX export file | 80 KB (10 blocks) | 104 KB (13 blocks) | |
| collision lines | 1,201 | 1,329 | 1,535 |
| `stage_builder.xdelta` | 90,905 | 110,876 | |
| `canvas.xdelta` (demo doc) | 45,012 | 56,196 | |

### Verified, Phase 4 (2026-11-30)

- `sb_e2e.py` extended: boot 1 now also adds a solid crate at (-30, 0), a tree at (30, 0) turned 15° and
  scaled to 160 %, a flag at (60, 0), sets Music (Battlefield, switched at once: "SB music 1 bgm 85 now
  85") and Light (Night), and screenshots the title card in Play mode. Host checks: the export's doc ==
  SB SLOT1 == SB WORK (FNV-1a `cee2f3fd`), it holds the 3 props (crate solid, tree 15° / scale > 1.2),
  music battlefield and light night; the exported xdelta and doc2xdelta's build of the extracted
  .stagedoc decode to the same ISO (SHA-1 `db89179f0b7b594b094accad5a672c09302e783d`); boot 2: SB WORK
  loads at start (and switches the music), New gives the starter doc, Load slot 1 restores `cee2f3fd`.
  E2E PASS. Screenshots: `build/stagebuilder/e2e_shots_p4/` (boot1_shot2: props, the tree selected;
  shot3: Stage menu with Music and Light under the night tint; shot6: Play mode with the title card).
- Exported runtime (canvas, demo doc, debug blob on a replay): the 9 props draw (torches' flames unlit),
  "Canvas Demo" title card above "Ready", dusk tint, music id 85 at frame 2 (screenshots:
  `build/stagebuilder/canvas_p4/`).
- **Live test (no replay; debug only, nothing in any ISO).** The Slippi Playback Dolphin always plays a
  replay, so the live run uses its extracted AppImage (`--appimage-extract`, in a scratch dir) with that
  copy's `Sys/GameSettings/GALE01r2.ini` reduced to "Required: General Codes" plus a debug Gecko code
  (`build/stagebuilder/live_test/gecko_live_test.ini`): `041BFA20 3860000E` makes the boot scene's exit
  enter `GM_DEBUG_VS` (mode 0x0E, whose only state starts a match from `onEnterDebugVs` defaults) instead
  of the opening movie; `041B13D4 3800000A` stage 10 (Mute City slot) instead of St_Kind_Last;
  `041B1434` / `041B143C` all four slots CPU; a C2 hook at 0x801B1484 sets CPU level 9 and the characters
  (Fox, Mario, Marth, Link). P1's controller is a Dolphin pipe (`GCPadNew.ini`, `Pipe/0/sb1`) that presses
  A every 1.5 s until the match starts (memory card "create game data" prompt). The canvas debug blob
  (`TB_DEBUG`) logs every fighter every 20 frames: position, motion state, grounded, and the collision
  joint of its floor line (`mpJointFromLine(coll_data.floor.index)`). Runner, docs and results:
  `build/stagebuilder/live_test/` (`cvtest.py --live`, `livean.py`, `live2|live4|live5/` screenshots,
  `fighters.log`, `summary.txt`). Results (~35-40 s of game time per run, 4 level-9 CPUs):
  - fighters spawn on the doc's spawn points (CV p 200-203 at frames 0-2 = the doc's spawns, including
    two on drop-through platforms at (+-55, 40)) and land and stand on boxes, wedges, platforms, the
    30°-rotated box, and solid props (crate, rock, pipe);
  - drop through platforms: grounded on a platform slab, then motion 244 (Pass) and lower, many times;
  - ledge grabs (Cliff states 0xFC-0x107): on the floor/wedge ledge at (100, 0..20), and on the 30°-turned
    box at (140, 55) (CliffCatch at (120.0, 48.2) and (150.0, 58.9), then climbs to its top);
  - no sliding on the steep (59°) wedge was observed (no fighter went onto it); untested;
  - **bug found and fixed:** in the first run P1 started on the left wedge's apex (-100, 20) instead of
    its spawn (-60, 5): every dynamic line moves from its .dat (unit) position to the laid-out one in the
    load-time `Ground_UpdateMapColl`, and the left wedge's line swept across the spawn and carried the
    fighter. Both blobs now run `Ground_UpdateMapColl` twice at load (previous == current), and the same
    doc then spawns P1 at (-60, 5) (`live5`). Replays could not show this (they force positions).

## Phase 5: more (built)

### Behaviours
One per shape (StageDoc `behaviours[48]` at 0x870, 12 bytes each, all zero = none, so older docs load
unchanged). JSON: `"behaviour": {"type": ..., ...}` on a shape (`examples/behaviours.json`).

| Type | Parameters | What it does |
|---|---|---|
| move | `dx`, `dy`, `period` (frames, default 240) | eases out to (dx, dy) and back once per period |
| spin | `period` (default 360), `clockwise` | one full turn per period |
| crumble | none | shakes after 2/3 of 90 frames stood on, then falls; returns 240 frames later once no fighter is in its space |
| bounce | `power` | a fighter landing on it is put in Fall with that vertical speed |
| conveyor | `speed` (per frame, signed) | moves grounded fighters along the shape's top |

- Move and spin poses come from the frame counter alone (rollback-safe). Fighters ride move / spin
  shapes through the game's own floor-speed step (`mpGetSpeed` in the fighter physics), so collision must
  be refreshed exactly once per frame (the stub's `Ground_UpdateMapColl`). A second refresh resets every
  line's previous position, and the floor speed drops to zero. The debug blob made that call too, and was
  fixed in Phase 5.
- Builder: Menu > Behaviour (or Z + D-pad Right on a selected shape). Left/Right: type, Up/Down: period,
  C-stick: amount, A: done. Behaviours run in Play mode only; Build mode shows every shape at its base pose.

### Export slots
| Slot | Key | Stage id | Notes (takeover.py SLOTS) |
|---|---|---|---|
| Mute City (GrMc) | `canvas` | 10 | as Phases 1-4 |
| Flat Zone (GrFz) | `canvas_GrFz` | 27 | flat-render and camera calls in OnLoad removed; the fighters' flat scale and bone dynamics switched off |
| Poke Floats (GrPu) | `canvas_GrPu` | 23 | float spawner replaced; the camera-bounds x0.8 scaling removed, so the doc's camera bounds stand |

- In-game: Menu > Export > Mute City / Flat Zone / Poke Floats writes `SBX <name> GrXx` (one card file per
  slot). `gci2xdelta.py` writes `<name>_<slot>.xdelta`.
- The builder ISO's `GrTe.dat` (the debug Test stage, never loaded in play) holds the template pack, one
  template per slot (`build.py _template_pack`; GrMc 96,665, GrFz 89,119, GrPu 93,356 bytes ->
  279,232 of a 688,128-byte gap). Export reads it from the disc (DVD async read) before the card write.
  The templates are no longer embedded in the builder GrMc.dat, which frees the room Phase 4 was short of.
- PC: `doc2xdelta.py DOC --slot GrXx`, `--template --slot GrXx`, and
  `--combo DOC:GrMc DOC:GrFz DOC:GrPu -o OUT.xdelta` for several custom stages in one ISO. Each slot can be
  used once; the stage-select patches are chained, and `check_combo_conflicts` checks the main.dol writes.

### Verified, Phase 5 (2026-12-01)
- Live CPU matches (`tests/live.py`, 4 level-9 CPUs, no replay) on all three slots
  with `examples/behaviours.json`: no errors in the logs.
  - Carry, measured over 20-frame steps while a fighter stood still on the shape: horizontal +8.23 / +8.36
    / +8.12 against the platform's +8.27 / +8.35 / +8.05; vertical -7.63 against -7.72 on Poke Floats.
  - Crumble: shakes, falls at 90 frames (one collision slot off), returns.
  - Bounce: fighters above the pad in Fall, 40-73 units up.
  - Conveyor: carries fighters to its end, where Melee's edge stop holds them during attacks and grabs.
  - Spin carry was not sampled (no fighter stood on the spinning shape in these runs).
- `sb_e2e.py`: E2E PASS. Boot 1 exports to all three slots; each export decodes to the same ISO as
  `doc2xdelta.py` of the same doc for that slot. Boot 2's load checks pass as before.
- `--combo` (demo in GrMc, behaviours in GrFz, starter in GrPu): every slot's .dat decodes byte for byte from
  the combined xdelta (89,893 bytes). Live matches on each of its three slots ran with no errors, each showing its
  own doc (`live.py --xdelta ... --start-re` for release builds).
- Builder ISO rebuilt: `stage_builder.xdelta` 147,301 bytes; builder GrMc.dat 1,265,631 / 1,376,256 bytes;
  `check_stage_slots.py` OK (GrFz / GrPu registered in `tools/stage_slots.json`).
- Release blob sizes: canvas 7,024 bytes; builder 37,156 bytes. That is over the old 32 KB, so the stub flushes
  64 KB for blobs above 0x7FE0.

## Phase 5.1: fixes and polish (2026-11-30)

- **Flat fighters on first load (fixed):**
  - Cause: Build mode froze the fighters at match frame 11, during the match-start entrance (motions 0x142-0x144).
    The entrance grows the root joint's scale.y from about 0 with its own `HSD_JObjSetScale`. Interrupting it
    left fighters flat (scale.y 0.13 and 0.01 in the probe) until they respawned.
  - Fix, in `sb_ui.h`:
    - `sbCanFreeze` refuses fighters in the entrance, so Build mode starts once it ends (frame 80).
    - `sbFreezeExit` calls `Fighter_UpdateModelScale` (0x80067BB4).
  - Verified live: scale.y 0.96 (Fox) and 1.08 (Falcon) throughout, full-height fighters in Play.
- **Depth for shapes and props:**
  - Stored in v1's reserved bytes, so older docs are unchanged:
    - `DocShape` +1A `depth` u8: 5-unit steps; 0 = 20 units, the mesh's own depth.
    - `DocShape` +1B `z` s8: 5-unit steps; + = towards the camera.
    - `DocProp` +02 `depth`: eighths; 0 = 1x.
    - `DocProp` +03 `z`: as for shapes.
  - `canvas_core.h` applies both to the mesh matrix only. Collision joints keep their 2D z and zs.
  - Controls:
    - Open the editor with Z + X on a selection, or Menu > Depth (main menu item 9, before Back).
    - Up / Down: into the background / towards the camera (±200 units).
    - Left / Right: thinner / deeper. Shapes: 5..500 units. Props: 0.25x..8x in quarter steps.
    - A: done. B: undo.
    - A non-default depth shows under the selection.
  - JSON: shapes and props take `"depth"` and `"z"` (`stagedoc.py`; round-trip tested).
- **Text panel (2026-12-01):**
  - Background: Text.viewport_color (`TX_BGCOLOR`, +0x2C) draws a dark translucent box over TX_BOX from the
    text origin.
    - Its height is set every frame from the lines in use, plus 6 px of padding.
    - Its width is 320 px in Build and 210 in Play.
  - Glyphs draw 21 px below their subtext y (measured from screenshots), so every line is placed `textDy`
    higher. Before this, the last lines spilled out of the box.
  - Layout, top to bottom:
    - Status line in yellow.
    - Hint grid: up to 4 rows of 3 pairs of a key label and a one-word action. Each pair is two subtexts:
      `Ed.hk` and `Ed.hv`, at columns `pairW` / `keyW`.
    - Selection in white.
    - Section in a cyan title. The chosen menu item is yellow and the others blue-grey.
    - Messages, right under the content.
  - Key labels use GameCube button colours: A green, B red, C yellow, Z purple, others white.
  - The Z combos (Depth, Step, Behaviour, Mirror, Play, Menu, Grid) show only while Z is held, and the normal
    grid shows a single "Z More" pair. `hintSet` holds the pairs for each state.
  - The SIS font has no '+' glyph: "Z+Up" drew as "Zp", so labels read "Z Up". Text uses letters, digits, ':'
    and spaces only.
  - Checked with debug-build screenshots in these states: idle, Z held, shape selected, Depth editor, menu,
    Play with a message. All text is inside the box.
- **Polygon tool (2026-12-01):**
  - Menu > Shapes > Polygon:
    - The stick moves the cursor (Z = grid). A places a point, B takes the last one back (with no points left,
      B leaves the tool).
    - With 3 or more points (2 edges), the cursor snaps to the start point within 10 units. A there closes the
      polygon (3 or more edges).
    - Points must not overlap (2-unit minimum) and edges must not cross; the rubber band turns red when they
      would. Up to 10 points.
    - Preview: placed edges white; the rubber band yellow, green when closing, red when invalid. The start point
      is shown as a dot, green once the polygon can close. Builder marker joints 16..26 (Canvas.cs NMARK 32).
  - Storage:
    - The result is a shape of kind 4 "polygon", centred on its points' bounding box (w x h = the box).
    - Its points live in the doc's polygon pool (0xAB0: 8 x 44 bytes; points in 1/16384 of w / h). The shape names
      its entry in flags bits 4-6; an entry is free while no shape names it.
    - So move, turn, C-stick size, texture, tint, solid / platform / decoration, ledges, depth, behaviours and
      delete all work as for other shapes. Copy takes a free entry.
    - Limit: 8 polygons.
  - Engine:
    - Canvas.cs adds 8 polygon slots after the props (joints 309..324; markers moved to 325+). Each has its own
      hand-built POBJ: F32 POS / NRM / TEX0 with u16 indices and a 36-triangle GX_TRIANGLES display list.
    - Each slot also has a 10-line collision loop: groups 225..232, 1409 lines in all.
    - `canvas_core.h` places a polygon shape on its slot (`polyPlace`). When the points' hash changes
      (StX.gvsig), it rewrites:
      - the mesh (`polyMesh`): caps by ear clipping (concave polygons are fine), one quad per edge, unused
        triangles degenerate, then DCFlushRange and GXInvalidateVtxCache;
      - the collision base vertices (`polyColl`, groundCollVtx.base_pos): points beyond the count sit along the
        closing edge, so no line has zero length.
    - Counter-clockwise input is walked backwards (clockwise everywhere).
    - Behaviours map polygon collision groups back to their shape.
  - `stagedoc.py`: `{"kind": "polygon", "points": [[x, y], ...]}` (world units around x, y, before rot). It is
    re-centred and validated (3..10 points, no crossing edges, at most 8). Round-trip tested.
  - Verified (debug build, scripted): a 6-point concave polygon drawn under spawn 1 renders textured with its
    notch, and Fox lands and runs on it. The preview, snap and "Finish" hint work. No errors in the log.
- **Vanilla objects and breakable blocks (2026-12-01):**
  - Menu > Props now also lists **Flipper** and **Item spawner**: objects, up to 12 per stage.
    - Doc 0xC10: 12 x 12 bytes {kind, item, period, x, y}; count at 0x023.
    - Selecting one shows "Object n  Flipper / Item spawner" and "<item>  every N s".
    - Controls: A drags. Up / Down = item (all 35 common items, ItemKind 0..0x22). Left / Right = respawn time
      (1 s steps, 1..60 s, default 10 s). X copies, Y deletes.
    - In Build each object shows as a small box (flipper orange, spawner green; the selected one blinks).
  - Engine (`canvas_core.h objStep`, run from layout, so exported stages have objects too):
    - In play each object keeps one live item. A flipper is the game's own stage-fixed flipper: `itFlipper_Spawn`
      at the object's anchor joint, no lifetime.
    - A spawner's item comes from `Item_80268B18` (spawned in the air, so it falls onto what is below). It is
      made again after the period once it is taken (owner set), knocked more than 30 units away, or gone.
    - Build mode and any change to the object remove its item (`Item_8026A8EC`).
    - State lives in StX: og / ot / osig (STX_SIZE 0x1A0).
    - Canvas.cs adds 12 anchor joints after the polygon slots (325..336); markers move to 337+.
  - **Breakable** behaviour (BH_BREAK = 6, Behaviour menu):
    - Any fighter's active hitbox (fp+0x914, 4 x 0x138: state != 0, position +4C, radius +1C) touching the
      shape's turned box breaks it: the shape vanishes and its collision turns off.
    - It returns after period frames (default 240, editable in 30-frame steps) once no fighter is in its space.
    - Uses the crumble state machine (`st->crum`, CRUM_FELL).
    - Brick-textured boxes give Mushroom Kingdom-style bricks. The real Mushroom Kingdom bricks are that stage's
      own code and models, so they can't be reused here.
  - `stagedoc.py`: `"objects": [{"kind": "flipper" | "item", "item": name, "respawn": s, "x", "y"}]` and the
    behaviour `{"type": "breakable", "period"}`. Round-trip tested; old docs load unchanged.
  - Verified (debug build, scripted, with an item log):
    - The flipper (kind 20) stays at its point all match and is removed in Build.
    - The spawner's Maxim Tomato falls onto the platform, is taken, and returns after the period.
    - The brick box breaks under attacks and returns about 240 frames later.
    - No errors in the log.
  - Builder code is now 58,792 bytes against the stubs' 64 KB icache flush (65,504 max). Raise the stub flush
    (`lis r4, 2`) before adding much more.
- **Two more export slots: Venom and Princess Peach's Castle (2026-12-01):**
  - Menu > Export now offers 5 slots: Mute City, Flat Zone, Poke Floats, Venom, Peachs Castle (NXSLOT 5,
    S_SLTAGS "GrMcGrFzGrPuGrVeGrCs").
  - How they were picked:
    - VS-selectable, not tournament-legal, the most room in the ISO, and takeover tables already written.
    - Venom is the largest stage file (2.33 MB of room); the Castle has 1.54 MB.
    - Big Blue (2.29 MB), Corneria (1.74 MB) and Icicle Mountain (1.57 MB) would each need new stage-code
      reverse engineering.
    - Target-test stages are mostly too small (only about 8 fit about 350 KB) and not on the VS stage select.
  - Slot data:
    - takeover.py SLOTS gained stage_id / sss / name: Venom 22 (IconDoubleMatAnimJoint 1/1/8/13), Castle 4
      (2/1/2/0).
    - Canvas.cs Slots: Venom main 5 keep [0, 4]; Castle main 3 keep [0].
    - CANVAS_SLOTS / CANVAS_KEYS, doc2xdelta.SLOTS and stage_slots.json updated. Venom and the Castle are shared
      with Portal Gap and Barrel Roll: an export there replaces that physics stage.
  - The Castle's far backdrop (group 4) has a water plane above the canvas floor, so it is emptied.
  - Template pack: 5 templates in GrTe.dat (~100 KB each, about 500 of 688 KB). A 6th or 7th slot would need a
    second pack file.
  - Verified: live 4-CPU matches on both new slots (behaviours.json doc): the match starts, the stage renders,
    fighters fight on the shapes, no errors. The Castle is clean after emptying group 4.
- **Build scratch:** temporary full-size ISOs (templates, combos, debug builds) go to
  `$SB_TMP_DIR` (`SB_TMP_DIR`). The root disk filled up during the
  polygon work.
- **Depth:** checked in the same screenshots. The editor and its readout ("Position 60 behind  Depth 80") work.
  How depth looks with the camera at an angle was not checked closely.

## Target slots

Each target slot needs:
- a `takeover.py` `SLOTS` entry (callback table, dead body, ISO gap);
- a Canvas `.dat` that fits that slot's gap.

These slots are free and can't clash with the physics stages:
- Mute City (GrMc)
- Poké Floats (GrPu)
- Flat Zone (GrFz)
- Mushroom Kingdom II (GrI2)
- Fourside (GrFs)
- Onett (GrOt)
- Corneria (GrCn)
- Rainbow Cruise (GrRc)
- Pokémon Stadium (GrPs)
- Battlefield (GrNBa), Final Destination (GrNLa) and Dreamland (GrOp), only if you want them
  replaced

v1 ships one slot. Each further slot is mostly table work.

## Phases

| Phase | Deliverable | Done when |
|---|---|---|
| 0. Spikes | Answers to S1–S6 below | each has a yes/no and a tested snippet |
| 1. Canvas engine | Canvas in one slot, doc baked from JSON on the PC (`doc2xdelta.py`) | a hand-written doc with 20 shapes plays in Dolphin: collision, ledges, platforms, textures, spawns, bounds |
| 2. Editor (built) | builder ISO with Build/Play switch, shapes, textures, solidity, spawns, bounds | build a stage from nothing in game and play it |
| 3. Save/Load/Export (built) | memory card saves, marker-patched xdelta export, `gci2xdelta.py` | an exported xdelta applied to vanilla gives a working stage identical to the build |
| 4. Content (built) | props, music, light tint, title card | props / music / light / title card in exports and the builder (stage-select name/icon still static; no new textures or backdrops) |
| 5. More (built) | more target slots, combined export, behaviours (moving, spinning, crumbling, bouncy, conveyor) | export to Mute City / Flat Zone / Poke Floats, `doc2xdelta.py --combo`, behaviours in exports and the builder (portals and item spawners left out) |

## Phase 1: the Canvas engine (built)

- **Build:** `python3 build.py canvas` (key `canvas`, not in `COMBO_KEYS`), or
  `stagebuilder/doc2xdelta.py DOC.json` for any doc. Files: `engine/canvas.c`,
  `canvas_doc.h`, `hsdtool/Canvas.cs`, `stagebuilder/stagedoc.py` (format,
  JSON <-> binary, validation), `examples/demo.json` (20 shapes), `space.json`.
- **Slot:** Mute City, `GrMc.dat` (`takeover.py` `SLOTS["GrMc.dat"]`): main group 30, dead body
  `grMuteCity_801F04B8`; groups 2 (cars), 29 (moving platforms), 36, 37 emptied; .dat groups 0 and 38
  (the "car coming" HUD model the OnLoad loads) kept; joint table cut to 0.
- **Doc location:** the 4096-byte StageDoc sits in `yakumono_param` right after the blob, 32-byte
  aligned (`Tb.docOff`); nothing else in the build depends on the doc, so two builds differ only in
  those bytes (checked: the template patched with a doc decodes to the same ISO as a direct build).
- **Pools:** 48 shape slots. Slot `s` is main-group joint `1 + 5s` with four DObjs (box, wedge,
  16-gon, slab; one shown) and own MObj/TObj each; its four children (`2 + 5s + k`) carry collision
  group `4s + k`, a closed unit outline of kind `k` with every line dynamic (0x10). Joint 241 is the
  hidden texture bank (16 DObjs, one 64x64 CMPR texture each), 242-244 the backdrops (sky, space,
  sunset). 1201 lines in all (mpIsland's `visited[0x600]` caps the stage at 1535).
- **Runtime:** each frame the blob writes every used slot's user matrix (T R S) to the slot joint
  and to the active kind's collision joint, and on change only (per-slot signature in the Ground
  struct) shows/hides DObjs and joints, copies the bank texture's image descriptor, writes the
  lines' property/material bytes (solid, solid+ledge, or 0x05 drop-through) and calls
  `collOff`/`collOn` + `mpJointUpdateDynamics`. Tint and texture repeat are applied every frame.
- **Spawns, bounds:** applied at run time. The takeover init code calls the blob once at load
  (`#define INIT_CALL 1`), which moves the spawn / respawn / item / camera / blast-zone point joints
  to the doc's values and reruns `Ground_801C39C0` / `Ground_801C3BB4`; the blob repeats this when
  the doc header changes. ItemSpawn6-8 point joints are added to the .dat.
- **Not applied yet (Phase 1):** music, light tint, name, props: all added in Phase 4 (below). The
  stage-select name and icon are still static ("Canvas" / "Stage Builder").

## Spike results (2026-11-30)

- **S1:** yes, a joint-linked group follows the joint's whole matrix, scale included
  (`mpLib_80055E9C` transforms each vertex's `base_pos` with `PSMTXMultVec(jobj->mtx)`). Checked in
  Dolphin: the collision vertices mpLib computed equal matrix x unit outline for scaled, rotated and
  mirrored shapes. No vertex rewriting is needed. One trap: when `m[0] == m[5] == m[10]` mpLib takes
  a "uniform scale + translation" fast path that ignores rotation, so the blob nudges `m[10]`.
- **S2:** 48 solid shapes: `Ground_UpdateMapColl` about 40-45k time-base ticks per frame (~1 ms,
  Dolphin's estimate), mostly mpIsland rebuilds of the visible groups; hidden groups cost almost
  nothing. Re-applying every slot's collision (collOff / props / collOn) costs ~71k ticks (~1.8 ms),
  so it is done only on change. mpLib's own queries (`mpCheckFloor`, `mpLib_80051BA8_Floor`) find
  the doc's floors, platforms (flag 0x500), materials (ice) and ledge-flagged floor ends on rotated
  and scaled shapes. Real ledge grabs still need a live test: Slippi replay playback forces the
  fighters' positions, so replays can't show fighters landing or grabbing.

- **S6:** passed. `xdelta3 -e -n -S none` keeps a random 4 KB marker as one literal run, and a delta
  with the marker swapped decodes byte-exact.
- **S3:** passed. In-match text works through the SisLib text functions (`Text_CreateCanvas`,
  `Text_CreateText`, `Text_AddSubtext`, `Text_SetText` and related; see `sb_ui.h`).
  - Create the text on the stage's first frame.
  - Use letters, digits and `:` only: `=` and `/` don't render.
- **S4:** passed. The stage callback runs before `Fighter_procInput`, so it can read and then clear
  `HSD_PadGameStatus` (0x804C21CC).
  - The fighter is frozen with the sleep and invisible flags, made intangible, and parked in place.
  - It survived 18 Build/Play toggles over 75 s.
  - The Start+Z combo is untested in a real run; the toggles came from a timer.
- **S5:** passed. The CARD API runs as a polled async job, one call per frame. Buffers come from
  `OSAllocFromHeap` (about 9 MB free mid-match).
  - A 304 KB save took about 350 frames; reading it back took 65.
  - Write sizes and offsets must be multiples of 8 KB.
  - Helpers are in `engine/sb_ui.h`.

## Spikes (do first)

- **S1 — scaled collision:** does a collision group linked to a joint follow that joint's scale
  (`Ground_UpdateMapColl` / mpLib), or only translation and rotation? If not, the blob rewrites the
  group's vertices itself each time the shape changes.
- **S2 — many live groups:** check the cost of 48+ joint-linked collision groups and of toggling
  them, including ledge detection on moving and rotated lines.
- **S3 — text in a match:** create and update Text objects from blob code in retail 1.02.
- **S4 — freezing the fighter:** freeze and hide P1 and take over their input while Build mode is
  on, without desyncing or crashing. Options: override fighter inputs before `ftCo` reads them, or
  a hold state.
- **S5 — memory card:** CARD create and write (async) from stage code mid-match, with a file of
  about 300 KB.
- **S6 — marker delta:** on the PC, check that `xdelta3 -e -n -S none` keeps the marker as one ADD
  run. Then patch it with a different doc and confirm `xdelta3 -d` gives the expected ISO.

## Risks

- **Slot gap size:** the texture bank, shape pool and meshes must fit each target slot's gap. Keep
  textures small, using CMPR/I8.
- **Template delta size:** the whole Canvas `.dat` is literal ADD data, about 0.3–1 MB, which uses
  roughly 40–130 memory card blocks per export. A 2043-block card is fine, but a 59-block card is
  not.
- **Rollback:** the doc stays constant during a match, so exported stages are as rollback-safe as
  the physics stages. Build mode is offline only.
- **Unplayable layouts:** players can build stages with no floor or with spawns inside walls. The
  editor warns before export: spawns must be on a floor, and the blast zones must contain the
  camera bounds.
- **Builder caveats:** a card job still running when the match ends (export takes ~2.5 s) leaves its
  work area in the freed scene heap; wait for "Exported"/"Saved" before leaving the match. Fighters that
  can't be frozen (dead, on a ledge, grabbed) delay Build mode ("Waiting for fighters"). Start pauses in
  Build mode (pause is read from a pad copy the blob can't intercept), so the menu is Z + D-pad Down.
- **Phase 4 caveats:** the builder GrMc.dat has only ~24 KB left in the Mute City gap (the template delta
  is 95 KB of it), so more builder content needs a bigger slot, a smaller template or moving the template
  to its own disc file; the builder blob is at 28.4 KB of 32 KB. Props have no per-prop tint or texture.
  Solid props have no ledges. A selected prop blinks (a screenshot can catch it hidden). The light tint
  multiplies the stage's own light colours (fighters are tinted too; the backdrop textures are lit as
  well). The title card is SIS text, so names show only letters, digits, spaces and ':'. The stage-select
  name and icon are still the static "Canvas" / "Stage Builder" ones. Music changes in Build mode restart
  the track; a doc whose music is 0 keeps Mute City's own table (including its alternate track).
