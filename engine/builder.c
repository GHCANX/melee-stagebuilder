// Stage Builder ISO: the Canvas engine (canvas_core.h, the same layout code the exported runtime
// canvas.c runs) plus an in-match editor that edits the live StageDoc in RAM (yakumono_param + Tb.docOff),
// so every change shows (and collides) at once. Mute City slot (GrMc.dat), takeover stage (takeover.py).
// Plan / controls / file names: docs/stage_builder.md. Pools: hsdtool/Canvas.cs
// (builder mode adds 16 marker joints after the backdrops and the TbX block below). UI helpers: sb_ui.h.
//
// Modes (P1's controller):
//   Play  - normal play. Z + D-pad Up -> Build.
//   Build - every fighter is frozen (asleep, hidden, intangible) and parked around the cursor, so the
//           game camera follows the cursor; the camera range is widened to the blast zone. P1's pad drives
//           the editor (the game copy is zeroed, the fighters never see it). Z + D-pad Up -> Play (fighters
//           drop onto spawns 1-4, the doc is autosaved to "SB WORK"); Z + D-pad Down opens the menu. Start
//           is left to the game (it pauses: gm_DoPauseChecksAndRoutine reads HSD_PadCopyStatus from the
//           match scene's frame function, which the blob can't intercept).
// Phase 4: props (Props menu; select / drag / turn / scale / copy / delete like shapes, D-pad Up = next kind,
// D-pad Right = solid on-off for rock, crate, pipe, column; the selected prop blinks), Stage menu Music (the
// track switches at once) and Light (8 tint presets), and the title card (the doc's name) on every Build ->
// Play switch. Layout of props / music / light / title: canvas_core.h (shared with the export runtime).
// Persistence: at match start "SB WORK" is loaded if present (else the starter doc); Save writes
// "SB SLOT1".."SB SLOT4" (and SB WORK); Export writes "SBX <name>": the SBX1 container (gci2xdelta.py) with
// the embedded template delta (template_GrMc.xdelta) whose marker run is replaced by the doc.
//
// Entry (first function in .text): void* sb_entry(char* gobj, char* fgobj, void** out)
//   fgobj = 0 -> per-frame update (then the stub updates the collision); fgobj = 1 -> load time
#include "canvas_core.h"
#include "sb_ui.h"

// Helpers used at many call sites are real (non-inlined) functions defined after sb_entry, so the entry
// point stays first in .text; intra-section calls need no relocation.
#define NI __attribute__((noinline)) static

#define YP_R13       (-0x4CD0)        // grMuteCity yakumono_param (r13-relative)
#define GP_STATE     0x110            // Ground union 0x110..0x203 (St of canvas_core.h)
#define INIT_CALL    1                // takeover.py: the init code also runs entry(gobj, 1, 0) at load

#define FN_CAMBOX    0x800761C8       // ftCamera_UpdateCameraBox(fighter gobj): camera box from fp->cur_pos
#define NMARK        32             // marker joints (Canvas.cs NMARK); the first NMCOL have preset colours
#define NMCOL        16
#define HSLOT        12             // hint grid: up to 4 rows of 3 key + verb pairs (text lines 1..4)
#define HCOLS        3
#define NLINE        22             // status, 4 hints, 2 selection, 13 menu, 2 messages (a line shows ~44 chars)
#define NAME_MAX     20
#define MAX_COORD    1000
#define CARD_DOC     0x2000           // one block: the doc + zero padding

typedef struct {                      // Tb + 0xC0 (Canvas.cs builder mode)
    int starterOff, unused1, unused2, unused3;    // (Phase 3-4: the embedded template; now in the pack)
    int edOff, scriptOff, scriptLen;
} TbX;

// Embedded constants (SB_EMBED in sb_entry); the string table follows at sizeof(SbK).
typedef struct {
    float zero, one, half, five;              // 00
    float inv5, curK, dead, inv80;            // 10 grid; cursor units/frame at full tilt; stick dead zone (raw)
    float scaleK, minSize, maxSize, zoomK;    // 20 size change per frame per unit tilt; clamps; zoom per frame
    float tx, ty, txtScale, lineH;            // 30 text origin, glyph scale, line spacing (px)
    float markZ, bar, dot, crossLen;          // 40 marker z; frame bar width; spawn marker size; cursor arm
    float margin, probe, dupOff, zoomMin;     // 50 cursor margin around the blast zone; floor probe; copy offset
    float zoomMax, zoom0, rate, panelW;       // 60 fighter spread (camera zoom) range / default; fine turn rate;
                                              //    text panel width (px)
    u32 white, yellow, grey, red;             // 70 text RGBA
    u32 green, cyan, panel, hint;             // 80 text panel background (RGBA, translucent); hint lines
    u8 tints[8][4];                           // 90 tint presets
    u8 mcol[NMCOL][4];                        // B0 marker colours
    u8 lights[8][4];                          // F0 light tint presets (doc.tint)
    float scaleStep, bhK, bhK2, bounce0;      // 110 prop scale step (Z + C-stick flick); behaviour edit rates
                                              //     (move offset, bounce / conveyor speed per frame per
                                              //     C-stick unit); default bounce speed
    float conv0, move0, maxMove, maxBounce;   // 120 default conveyor speed, move offset (y); clamps
    float maxConv, minBounce, ten, panelPad;  // 130 ...; text panel padding (px)
    float pairW, keyW;                        // 140 hint grid: column width; key label width (px)
    u32 verb; float textDy;                   // 148 hint verb colour; glyphs draw this far below their
                                              //     subtext y (measured), so lines are placed that much higher
} SbK;                                        // 0x150

// String table: X(id, text). Text shown on screen uses letters, digits, ':' and spaces only.
#define SB_STRINGS(X) \
    X(S_STATUS_B, "BUILD   Shapes %%d  Props %%d") \
    X(S_STATUS_P, "PLAY   Shapes %%d  Props %%d") \
    X(K_A, "A") X(K_B, "B") X(K_X, "X") X(K_Y, "Y") X(K_LR, "L R") X(K_C, "C") X(K_Z, "Z") \
    X(K_ZUP, "Z Up") X(K_ZDN, "Z Dn") X(K_ZX, "Z X") X(K_ZLT, "Z Lt") X(K_ZRT, "Z Rt") X(K_ZC, "Z C") \
    X(K_UP, "Up") X(K_DN, "Dn") X(K_LT, "Lt") X(K_RT, "Rt") X(K_UD, "Up Dn") X(K_LRD, "Lt Rt") X(K_STICK, "Stick") \
    X(V_PICK, "Pick") X(V_DROP, "Drop") X(V_COPY, "Copy") X(V_DEL, "Delete") X(V_TURN, "Turn") X(V_SIZE, "Size") \
    X(V_ZOOM, "Zoom") X(V_MORE, "More") X(V_PLAY, "Play") X(V_BUILD, "Build") X(V_MENU, "Menu") X(V_GRID, "Grid") \
    X(V_DEPTH, "Depth") X(V_BEHAV, "Behaviour") X(V_MIRROR, "Mirror") X(V_STEP, "Step") X(V_TEX, "Texture") \
    X(V_TINT, "Tint") X(V_SOLID, "Solid") X(V_LEDGE, "Ledges") X(V_KIND, "Kind") X(V_CHOOSE, "Choose") X(V_OK, "OK") \
    X(V_BACK, "Back") X(V_LETTER, "Letter") X(V_MOVE, "Move") X(V_DONE, "Done") X(V_CANCEL, "Cancel") X(V_SET, "Set") \
    X(V_TYPE, "Type") X(V_PERIOD, "Period") X(V_AMOUNT, "Amount") X(V_FAR, "Further") X(V_NEAR, "Nearer") \
    X(V_THIN, "Thinner") X(V_DEEP, "Deeper") X(V_UNDO, "Undo") X(V_POINT, "Point") X(V_FINISH, "Finish") \
    X(S_POLYT, "POLYGON") X(S_PPTS, "Points %%d of 10") X(S_PNEED, "Place at least 3 points") \
    X(S_PCLOSE, "Click the start point to finish") X(S_PCROSS, "Edges cannot cross") \
    X(S_PMAX, "10 points: finish at the start") X(S_PFULLG, "No polygon slots left") \
    X(S_SEL, "Shape %%d  %%s  %%s  %%s") \
    X(S_SEL2, "%%s  Turn %%d  %%dx%%d  %%s") \
    X(S_NOSEL, "Nothing selected") \
    X(S_BLANK, " ") \
    X(S_MENU, "MENU") \
    X(S_SHAPES, "Shapes") \
    X(S_PROPS, "Props") \
    X(S_STAGE, "Stage") \
    X(S_NAME, "Name") \
    X(S_SAVE, "Save") \
    X(S_LOAD, "Load") \
    X(S_EXPORT, "Export") \
    X(S_NEW, "New") \
    X(S_BEHAVM, "Behaviour") \
    X(S_DEPTHM, "Depth") \
    X(S_BACK, "Back") \
    X(S_ADD, "ADD SHAPE") \
    X(S_BOX, "Box") \
    X(S_RAMP, "Ramp") \
    X(S_CIRCLE, "Circle") \
    X(S_SLAB, "Slab") \
    X(S_POLY, "Polygon") \
    X(S_ADDP, "ADD PROP") \
    X(S_PK0, "Tree") X(S_PK1, "Bush") X(S_PK2, "Rock") X(S_PK3, "Crate") \
    X(S_PK4, "Pipe") X(S_PK5, "Column") X(S_PK6, "Flag") X(S_PK7, "Torch") \
    X(S_PK8, "Flipper") X(S_PK9, "Item spawner") \
    X(S_MUSIC, "Music: %%s") \
    X(S_LIGHT, "Light: %%s") \
    X(S_MUS0, "Mute City") X(S_MUS1, "Battlefield") X(S_MUS2, "Final Destination") X(S_MUS3, "Fountain of Dreams") \
    X(S_MUS4, "Yoshis Story") X(S_MUS5, "Corneria") X(S_MUS6, "Big Blue") X(S_MUS7, "Brinstar") \
    X(S_MUS8, "Peachs Castle") X(S_MUS9, "Great Bay") X(S_MUS10, "Temple") X(S_MUS11, "Rainbow Cruise") \
    X(S_LT0, "Day") X(S_LT1, "Morning") X(S_LT2, "Dusk") X(S_LT3, "Night") \
    X(S_LT4, "Cave") X(S_LT5, "Ice") X(S_LT6, "Toxic") X(S_LT7, "Inferno") X(S_LTC, "Custom") \
    X(S_PSEL, "Prop %%d  %%s  %%s") \
    X(S_PSEL2, "Turn %%d  Size %%d") \
    X(S_PFULL, "Props full 32:32") \
    X(S_STAGET, "STAGE") \
    X(S_BG, "Background: %%s") \
    X(S_SPAWN, "Spawn %%d") \
    X(S_RESPAWN, "Respawn") \
    X(S_BLAST, "Blast zone") \
    X(S_CAMERA, "Camera") \
    X(S_SAVET, "SAVE TO SLOT") \
    X(S_LOADT, "LOAD FROM SLOT") \
    X(S_SLOT, "Slot %%d") \
    X(S_NEWT, "START OVER") \
    X(S_NEWYES, "Yes: clear this stage") \
    X(S_NAMET, "NAME") \
    X(S_NAMEV, "Name: %%s") \
    X(S_LETTER, "Letter %%d: %%s") \
    X(S_DECO, "Deco") \
    X(S_SOLID, "Solid") \
    X(S_PLATFORM, "Platform") \
    X(S_TEX0, "Grass") X(S_TEX1, "Dirt") X(S_TEX2, "Stone") X(S_TEX3, "Brick") \
    X(S_TEX4, "Wood") X(S_TEX5, "Metal") X(S_TEX6, "Ice") X(S_TEX7, "Lava") \
    X(S_TEX8, "Sand") X(S_TEX9, "Checker") X(S_TEX10, "White") X(S_TEX11, "Water") \
    X(S_TEX12, "Tile") X(S_TEX13, "Grate") X(S_TEX14, "Cloud") X(S_TEX15, "Space") \
    X(S_TINT0, "White") X(S_TINT1, "Red") X(S_TINT2, "Orange") X(S_TINT3, "Yellow") \
    X(S_TINT4, "Green") X(S_TINT5, "Cyan") X(S_TINT6, "Blue") X(S_TINT7, "Purple") \
    X(S_BG0, "Sky") X(S_BG1, "Space") X(S_BG2, "Sunset") \
    X(S_LEDGES, "Ledges") \
    X(S_MIRROR, "Mirror") \
    X(S_LOADING, "Loading") \
    X(S_LOADED, "Loaded %%s") \
    X(S_STARTER, "Starter stage") \
    X(S_SAVING, "Saving %%s") \
    X(S_SAVED, "Saved %%s") \
    X(S_CARDERR, "Card error %%d: %%s") \
    X(S_EXPORTING, "Exporting %%s") \
    X(S_EXPORTED, "Exported %%s  %%d KB") \
    X(S_NOSAVE, "Nothing saved in %%s") \
    X(S_FULL, "Shapes full 48:48") \
    X(S_NOFLOOR, "No floor under spawn %%d") \
    X(S_CAMBAD, "Camera outside blast zone") \
    X(S_NOEXPORT, "Not exported") \
    X(S_WAIT, "Waiting for fighters") \
    X(S_MOVEPT, "Move it with the stick") \
    X(S_TL, "Move top left corner") \
    X(S_BR, "Move bottom right corner") \
    X(S_NOMEM, "Out of memory") \
    X(S_SPACE, "space") \
    X(S_WORK, "SB WORK") \
    X(S_SLOTF, "SB SLOT%%d") \
    X(S_SBX, "SBX %%s") \
    X(S_CHARS, " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") \
    X(S_DEFNAME, "STAGE") \
    X(S_LOG_MODE, "SB mode %%d frame %%d ui %%d shapes %%d\\n") \
    X(S_LOG_CARD, "SB card op %%d %%s state %%d err %%d frames %%d\\n") \
    X(S_LOG_HASH, "SB doc hash %%08x shapes %%d name %%s frame %%d\\n") \
    X(S_LOG_EXPORT, "SB export %%s xdelta %%d bytes file %%d bytes\\n") \
    X(S_LOG_VALID, "SB validate spawn %%d floor %%d line %%d\\n") \
    X(S_LOG_SCRIPT, "SB script %%d frame %%d\\n") \
    X(S_LOG_READY, "SB ready frame %%d loaded %%d text %%x\\n") \
    X(S_LOG_SHOT, "SB shot %%d frame %%d\\n") \
    X(S_LOG_MUSIC, "SB music %%d bgm %%d now %%d frame %%d\\n") \
    X(S_BEHAVT, "BEHAVIOUR") \
    X(S_BHTYPE, "Type: %%s") \
    X(S_BH0, "None") X(S_BH1, "Move") X(S_BH2, "Spin") X(S_BH3, "Crumble") X(S_BH4, "Bounce") X(S_BH5, "Conveyor") X(S_BH6, "Breakable") \
    X(S_BHBRK, "Breaks when attacked") X(S_BHRET, "Returns after %%d frames") \
    X(S_OSEL, "Object %%d  %%s") X(S_OSEL2, "%%s  every %%d s") X(S_OFULL, "Object limit reached") \
    X(V_ITEM, "Item") X(V_TIME, "Time") \
    X(S_IT00, "Capsule") X(S_IT01, "Crate") X(S_IT02, "Barrel") X(S_IT03, "Egg") X(S_IT04, "Party Ball") \
    X(S_IT05, "Barrel Cannon") X(S_IT06, "Bob omb") X(S_IT07, "Mr Saturn") X(S_IT08, "Heart") X(S_IT09, "Tomato") \
    X(S_IT0A, "Starman") X(S_IT0B, "Bat") X(S_IT0C, "Beam Sword") X(S_IT0D, "Parasol") X(S_IT0E, "Green Shell") \
    X(S_IT0F, "Red Shell") X(S_IT10, "Ray Gun") X(S_IT11, "Freezie") X(S_IT12, "Food") X(S_IT13, "Mine") \
    X(S_IT14, "Flipper") X(S_IT15, "Super Scope") X(S_IT16, "Star Rod") X(S_IT17, "Lips Stick") X(S_IT18, "Fan") \
    X(S_IT19, "Fire Flower") X(S_IT1A, "Mushroom") X(S_IT1B, "Poison Mushroom") X(S_IT1C, "Hammer") \
    X(S_IT1D, "Warp Star") X(S_IT1E, "Screw Attack") X(S_IT1F, "Bunny Hood") X(S_IT20, "Metal Box") \
    X(S_IT21, "Cloaking Device") X(S_IT22, "Poke Ball") \
    X(S_BHMOVE, "%%s %%d  %%s %%d") \
    X(S_BHPER, "Period %%d frames") \
    X(S_BHSPIN, "Turns %%s") \
    X(S_BHCRUM, "Falls when stood on  returns") \
    X(S_BHPOW, "Power %%d") \
    X(S_BHCONV, "Speed %%d %%s") \
    X(S_RIGHT, "Right") X(S_LEFT, "Left") X(S_UP, "Up") X(S_DOWN, "Down") \
    X(S_CW, "clockwise") X(S_CCW, "anticlockwise") \
    X(S_BHSHOW, "Behaviour: %%s") \
    X(S_NOSHAPE, "Select a shape first") \
    X(S_EXPT, "EXPORT TO") \
    X(S_SL0, "Mute City") X(S_SL1, "Flat Zone") X(S_SL2, "Poke Floats") X(S_SL3, "Venom") X(S_SL4, "Peachs Castle") \
    X(S_SLTAGS, "GrMcGrFzGrPuGrVeGrCs") \
    X(S_PACK, "/GrTe.dat") \
    X(S_READING, "Reading templates") \
    X(S_NOPACK, "Template missing %%d") \
    X(S_LOG_DVD, "SB dvd %%d state %%d len %%d frames %%d\\n") \
    X(S_DEPTHT, "DEPTH") \
    X(S_DPOS, "Position %%d %%s") \
    X(S_DFRONT, "in front") X(S_DBEHIND, "behind") X(S_DMID, "centre") \
    X(S_DDEP, "Depth %%d") \
    X(S_DSHOW, "Position %%d %%s  Depth %%d") \
    X(S_NOSEL2, "Select something first")

#define SB_ENUM(id, s) id,
#define SB_ASM(id, s) ".asciz \"" s "\"\n"
enum { SB_STRINGS(SB_ENUM) S_COUNT };

enum { UI_EDIT, UI_MENU, UI_NAME, UI_HANDLE, UI_BEHAV, UI_DEPTH, UI_POLY };
enum { MN_MAIN, MN_SHAPES, MN_STAGE, MN_SAVE, MN_LOAD, MN_NEW, MN_PROPS, MN_EXPORT };
enum { OP_NONE, OP_LOADWORK, OP_SAVE, OP_LOAD, OP_EXPORT, OP_READ };
#define NXSLOT       5                // export target slots (S_SL0.., S_SLTAGS; template pack entries)

// DVD (Dolphin SDK) for the export template pack: the builder ISO's GrTe.dat (the debug-only Test stage, never
// loaded in play) holds the templates of every target slot (build.py _template_pack):
//   +00 u32 file size, +04 'SBT1', +08 u32 count, +0C 0, +10 count x { char slot[4]; u32 offset, length,
//   markerOff } (offsets from the file start; the marker is the 4096-byte doc run inside that template)
#define FN_DVD_PATH2ENTRY 0x8033796C  // DVDConvertPathToEntrynum(path) -> entry (-1: none)
#define FN_DVD_FASTOPEN   0x80337C60  // DVDFastOpen(entry, DVDFileInfo*) -> bool (no I/O)
#define FN_DVD_READASYNC  0x80337CF8  // DVDReadAsyncPrio(fi, buf, len, offset, cb, prio); len 32-byte multiple
#define FN_DVD_CLOSE      0x80337CD4  // DVDClose(fi)
#define FN_DCINVALIDATE   0x803447DC  // DCInvalidateRange(addr, len)
#define DVDFI_STATE       0x0C        // DVDFileInfo.cb.state: 0 done, 1 busy, 2 waiting, -1 fatal, 10 cancelled
#define DVDFI_LENGTH      0x34        // DVDFileInfo.length
#define PACK_MAGIC        0x53425431u // 'SBT1'
enum { H_SPAWN0, H_SPAWN1, H_SPAWN2, H_SPAWN3, H_RESPAWN, H_BLAST, H_CAMERA };
// Marker joints (Canvas.cs: 16 after the backdrops)
enum { MK_CROSS_H, MK_CROSS_V, MK_SPAWN0, MK_RESPAWN = MK_SPAWN0 + 4, MK_CAM, MK_BLAST = MK_CAM + 4, MK_UNUSED = MK_BLAST + 4,
       MK_EDGE0 = 16, MK_PSTART = MK_EDGE0 + POLY_MAXV };   // polygon tool: placed edges + the rubber band; start point

typedef struct {
    u8 started, build, ui, menu;              // 00
    u8 item, drag, handle, hphase;            // 04
    s8 sel; u8 namePos, ready, wantBuild;     // 08
    u8 op, opSlot, qWork, qSlot;              // 0C current card op; queued WORK save, slot save (1-4)
    u8 qLoad, qExport, dirty, cHold;          // 10 queued slot load (1-4), export
    u8 navHold, scrOn, loaded, pad17;         // 14
    s32 frame;                                // 18 editor frames
    s32 msgT;                                 // 1C message frames left (0 = stays)
    s32 msgId[2], msgA[2], msgB[2];           // 20 two message lines (string id, args; id -1 = none)
    float cx, cy, offX, offY;                 // 38 cursor; drag offset (shape - cursor)
    float zoom, hb[4];                        // 48 fighter spread; handle backup
    char* text; s32 canvas;                   // 5C
    s32 line[NLINE];                          // 64 (later fields: offsets vary with NLINE)
    SbPad pad;
    SbCard card;
    char* work; char* buf; char* big;
    s32 scrIdx, scrLeft;
    char fname[32];
    char nameBak[24];
    char nameBuf[24];
    s32 shot;
    s8 psel, pblink; u8 pad2[2];              // selected prop (-1 none); prop slot hidden by the blink
    s32 titleT0;                              // editor frame the Play-mode title card started
    u8 xslot, pad3[3];                        // export target slot (0..NXSLOT-1) of the running export
    s32 phase;                                // behaviour phase: frames since the switch to Play (-1: Build)
    char* pack; s32 packLen, dvdT;            // template pack being read; its length; frames waited
    u32 xlen, xoff, xmark;                    // the export's template: length, offset in the pack, marker offset
    u32 dvd[16];                              // DVDFileInfo (0x3C bytes)
    s32 hk[HSLOT], hv[HSLOT];                 // hint grid subtexts: key label, verb
    u8 zShown, pad4[3];                       // the hint grid shows the Z combos (Z was held at the redraw)
    float pts[POLY_MAXV][2];                  // polygon tool: points placed so far (world)
    u8 pn, psnap, pad5[2];                    // their count; the cursor snaps to the start point (A finishes)
    s8 osel; u8 pad6[3];                      // selected object (-1 none)
} Ed;
_Static_assert(sizeof(Ed) <= 0x800, "Ed must fit Canvas.cs ED_SIZE");

NI const char* str(const SbK* k, int id);

// Word copy that clang can't turn into a memcpy call.
NI void copyWords(void* dst, const void* src, u32 bytes);
NI void zeroWords(void* dst, u32 bytes);

// FNV-1a of the doc (host check: tests/sb_e2e.py)
NI u32 docHash(const u8* p);

NI void message(Ed* e, int line, int id, int a, int b, int frames);

NI float roundGrid(float v, const SbK* k, double magic);

// Shape slot index -> rotation in whole degrees (0..359)
AI int rotDeg(int r16) { return ((u32)(u16)r16 * 360u + 32768u) >> 16; }
AI int rotStep(int r16, int dir)   // next 15-degree step (snapped)
{
    int n = (int)(((u32)(u16)r16 * 24u + 32768u) >> 16) + dir;
    n = (n + 48) % 24;
    return (int)(((u32)n * 65536u + 12u) / 24u) & 0xFFFF;
}

// Is world point (px, py) on shape sh? (same matrix as layout(); thin shapes get a pick margin)
NI int hitShape(StageDoc* d, DocShape* sh, float px, float py, Tb* t, const SbK* k);

NI int tintIndex(DocShape* sh, const SbK* k);

AI void fighterHold(Ed* e, const SbK* k, int wake, StageDoc* d)
{
    int i = 0;
    for (char* f = firstFighter(); f; f = nextGObj(f), i++) {
        char* fp = userData(f);
        if (!fp) continue;
        if (wake) {
            int p = *(u8*)(fp + FP_PORT) & 3;
            sbFreezeExit(f, fp, d->spawn[p][0], d->spawn[p][1], k->zero);
            continue;
        }
        // Spread the parked fighters symmetrically around the cursor: the camera frames them, so their
        // spread is the zoom; their centre (the cursor) is what it follows.
        float sx = (i & 1) ? e->zoom : -e->zoom, sy = (i & 2) ? e->zoom * k->half : -e->zoom * k->half;
        if (i == 0 && !nextGObj(f)) { sx = k->zero; sy = k->zero; }
        sbFreezeHold(fp, e->cx + sx, e->cy + sy, k->zero);
        ((void (*)(char*))FN_CAMBOX)(f);
    }
}

AI int allCanFreeze(void)
{
    for (char* f = firstFighter(); f; f = nextGObj(f)) {
        char* fp = userData(f);
        if (fp && !sbCanFreeze(fp)) return 0;
    }
    return 1;
}

// Floors under the spawns (mpLib, the live collision) and camera inside the blast zone; messages for
// the first two problems. Returns the number of problems.
AI int validate(Ed* e, StageDoc* d, Tb* t, const SbK* k)
{
    int bad = 0;
    for (int i = 0; i < 4; i++) {
        float vec[3], nrm[3];
        int line = -1;
        u32 fl = 0;
        float x = d->spawn[i][0], y = d->spawn[i][1];
        int hit = ((CheckFloorFn)FN_CHECK_FLOOR)(x, y + k->one, x, y - k->probe, t->zero, vec, &line, &fl, nrm,
                                                  -1, -1, -1, 0, 0);
        CALL_OSREPORT(str(k, S_LOG_VALID), i + 1, hit, line, 0);
        if (!hit) { if (bad < 2) message(e, bad, S_NOFLOOR, i + 1, 0, 0); bad++; }
    }
    float* b = d->blast;
    float* c = d->camera;
    if (!(c[0] >= b[0] && c[1] <= b[1] && c[2] <= b[2] && c[3] >= b[3] && c[0] < c[1] && c[3] < c[2])) {
        if (bad < 2) message(e, bad, S_CAMBAD, 0, 0, 0);
        bad++;
    }
    return bad;
}

NI void setMarker(char* j, float x, float y, float w, float h, float z, const SbK* k);

NI void rectMarkers(char** mk, int base, float* r, const SbK* k);

// The doc point(s) a handle edits: 2 floats (a point) or 4 (a rectangle l, r, t, b)
NI float* handlePtr(StageDoc* d, int h);

NI void startCard(Ed* e, int op, int slot, const SbK* k, StageDoc* d, char* yp, TbX* x);

// Export, step 1: read the template pack (GrTe.dat) asynchronously (polled by stepCard).
NI void startRead(Ed* e, const SbK* k, int slot);


// Export, step 2 (the read finished): find the slot's template in the pack, then write the export (startCard).
NI void endRead(Ed* e, const SbK* k, StageDoc* d, char* yp, TbX* x, int st);

// One CARD step (or DVD poll); on completion apply the result. Returns 1 while busy.
AI int stepCard(Ed* e, const SbK* k, StageDoc* d, char* yp, TbX* x)
{
    SbCard* c = &e->card;
    if (e->op == OP_NONE) return 0;
    if (e->op == OP_READ) {
        int st = *(s32*)((char*)e->dvd + DVDFI_STATE);
        if (st == 0 || st == -1 || st == 10 || ++e->dvdT > 1800) endRead(e, k, d, yp, x, st);
        return 1;
    }
    int s = sbCardStep(c, e->fname);
    if (s == SBC_FILL) {
        if (e->big) c->buf = e->big + c->off;
        sbCardFilled(c);
        return 1;
    }
    if (s == SBC_GOT) {
        StageDoc* nd = (StageDoc*)e->buf;
        int ok = nd->magic == DOC_MAGIC && nd->version == DOC_VERSION && nd->shapeCount <= DOC_MAX_SHAPES &&
                 nd->propCount <= DOC_MAX_PROPS && nd->itemCount <= DOC_MAX_ITEMS;
        if (ok) copyWords(d, nd, DOC_SIZE);
        e->loaded = (u8)ok;
        sbCardConsumed(c);
        s = c->state;
        if (s != SBC_DONE) return 1;
    }
    if (s != SBC_DONE && s != SBC_FAIL) return 1;
    CALL_OSREPORT(str(k, S_LOG_CARD), e->op, (int)e->fname, s, c->err, c->frames);
    int op = e->op;
    e->op = OP_NONE;
    sbFree(e->buf); sbFree(e->work);
    e->buf = 0; e->work = 0; e->big = 0;
    if (op == OP_LOADWORK || op == OP_LOAD) {
        if (s == SBC_DONE && e->loaded) message(e, 0, S_LOADED, (int)e->fname, 0, 180);
        else if (op == OP_LOADWORK) {
            copyWords(d, yp + x->starterOff, DOC_SIZE);
            message(e, 0, S_STARTER, 0, 0, 180);
        } else if (c->err == CARD_NOFILE || s == SBC_DONE) message(e, 0, S_NOSAVE, (int)e->fname, 0, 180);
        else message(e, 0, S_CARDERR, -c->err, (int)e->fname, 240);
        if (op == OP_LOADWORK) e->ready = 1;
        if (s == SBC_DONE && e->loaded) { e->sel = -1; e->psel = -1; e->osel = -1; }
        CALL_OSREPORT(str(k, S_LOG_HASH), docHash((u8*)d), d->shapeCount, (int)d->name, e->frame);
    } else if (s == SBC_DONE) {
        if (op == OP_EXPORT) message(e, 0, S_EXPORTED, (int)e->fname, (int)((16 + e->xlen + DOC_SIZE + 1023) >> 10), 300);
        else if (e->opSlot) message(e, 0, S_SAVED, (int)e->fname, 0, 180);
    } else message(e, 0, S_CARDERR, -c->err, (int)e->fname, 240);
    return 0;
}

AI void addShape(Ed* e, StageDoc* d, int kind, Tb* t, const SbK* k)
{
    int n = d->shapeCount;
    if (n >= DOC_MAX_SHAPES) { message(e, 0, S_FULL, 0, 0, 180); return; }
    DocShape* sh = &d->shapes[n];
    zeroWords(sh, sizeof(DocShape));
    sh->kind = (u8)kind;
    sh->solidity = kind == KIND_SLAB ? SOLID_PLATFORM : SOLID_SOLID;
    sh->texture = kind == KIND_BOX ? 3 : kind == KIND_WEDGE ? 2 : kind == KIND_CIRCLE ? 5 : 4;
    sh->flags = kind == KIND_BOX || kind == KIND_WEDGE ? SHAPE_LEDGES : 0;
    sh->x = roundGrid(e->cx, k, t->magic); sh->y = roundGrid(e->cy, k, t->magic);   // new shapes sit on the grid
    // box 40 x 20, ramp 40 x 20, circle 30 x 30, slab 40 x 4
    sh->w = i2f(opaque(kind == KIND_CIRCLE ? 30 : 40), t->magic);
    sh->h = i2f(opaque(kind == KIND_CIRCLE ? 30 : kind == KIND_SLAB ? 4 : 20), t->magic);
    sh->r = 255; sh->g = 255; sh->b = 255;
    zeroWords(&d->behav[n], sizeof(DocBehav));
    d->shapeCount = (u8)(n + 1);
    e->sel = (s8)n; e->psel = -1; e->osel = -1;
}

AI void deleteShape(Ed* e, StageDoc* d)
{
    int s = e->sel, n = d->shapeCount;
    if (s < 0 || s >= n) return;
    for (int i = s; i < n - 1; i++) {
        copyWords(&d->shapes[i], &d->shapes[i + 1], sizeof(DocShape));
        copyWords(&d->behav[i], &d->behav[i + 1], sizeof(DocBehav));
    }
    zeroWords(&d->shapes[n - 1], sizeof(DocShape));
    zeroWords(&d->behav[n - 1], sizeof(DocBehav));
    d->shapeCount = (u8)(n - 1);
    e->sel = -1;
    e->drag = 0;
}

// ── Props ──
// A new object at the cursor (on the grid): a flipper, or an item spawner (Maxim Tomato, every 10 s).
AI void addObj(Ed* e, StageDoc* d, int kind, Tb* t, const SbK* k)
{
    int n = d->objCount;
    if (n >= DOC_MAX_OBJ) { message(e, 0, S_OFULL, 0, 0, 180); return; }
    DocObj* o = &d->obj[n];
    zeroWords(o, sizeof(DocObj));
    o->kind = (u8)kind; o->item = 9;
    o->x = roundGrid(e->cx, k, t->magic); o->y = roundGrid(e->cy, k, t->magic);
    d->objCount = (u8)(n + 1);
    e->osel = (s8)n; e->sel = -1; e->psel = -1;
}

AI void deleteObj(Ed* e, StageDoc* d)
{
    int s = e->osel, n = d->objCount;
    if (s < 0 || s >= n) return;
    for (int i = s; i < n - 1; i++) copyWords(&d->obj[i], &d->obj[i + 1], sizeof(DocObj));
    zeroWords(&d->obj[n - 1], sizeof(DocObj));
    d->objCount = (u8)(n - 1);
    e->osel = -1; e->drag = 0;
}

// Selected object: drag (A held), Up / Down = item (spawner), Left / Right = respawn time (1 s steps, 1..60 s),
// X = copy, Y = delete.
AI void uiObj(Ed* e, StageDoc* d, Tb* t, const SbK* k, int z)
{
    DocObj* o = &d->obj[e->osel];
    if (e->drag) {
        float nx = e->cx + e->offX, ny = e->cy + e->offY;
        if (z) { nx = roundGrid(nx, k, t->magic); ny = roundGrid(ny, k, t->magic); }
        o->x = nx; o->y = ny;
    }
    u32 pr = e->pad.pressed;
    if (o->kind == OBJ_ITEM) {
        if (pr & BTN_DUP) o->item = (u8)((o->item + 1) % NITEMK);
        if (pr & BTN_DDOWN) o->item = (u8)((o->item + NITEMK - 1) % NITEMK);
    }
    if (pr & (BTN_DLEFT | BTN_DRIGHT)) {
        int p = (o->period ? o->period : 600) + ((pr & BTN_DRIGHT) ? 60 : -60);
        o->period = (u16)(p < 60 ? 60 : p > 3600 ? 3600 : p);
    }
    if (pr & BTN_X) {
        int n = d->objCount;
        if (n >= DOC_MAX_OBJ) message(e, 0, S_OFULL, 0, 0, 180);
        else {
            copyWords(&d->obj[n], o, sizeof(DocObj));
            d->obj[n].x += k->dupOff; d->obj[n].y += k->dupOff;
            d->objCount = (u8)(n + 1);
            e->osel = (s8)n; e->drag = 0;
        }
    } else if (pr & BTN_Y) deleteObj(e, d);
    if (pr & (BTN_DUP | BTN_DDOWN | BTN_DLEFT | BTN_DRIGHT | BTN_X | BTN_Y)) e->dirty = 1;
}

AI void addProp(Ed* e, StageDoc* d, int kind, Tb* t, const SbK* k)
{
    int n = d->propCount;
    if (n >= DOC_MAX_PROPS) { message(e, 0, S_PFULL, 0, 0, 180); return; }
    DocProp* pr = &d->props[n];
    zeroWords(pr, sizeof(DocProp));
    pr->kind = (u8)kind;
    pr->solid = TBP(t)->solidOk[kind];                 // rock, crate, pipe, column start solid
    pr->x = roundGrid(e->cx, k, t->magic); pr->y = roundGrid(e->cy, k, t->magic);   // base on the grid
    pr->scale = k->one;
    d->propCount = (u8)(n + 1);
    e->psel = (s8)n; e->sel = -1;
}

AI void deleteProp(Ed* e, StageDoc* d)
{
    int s = e->psel, n = d->propCount;
    if (s < 0 || s >= n) return;
    for (int i = s; i < n - 1; i++) copyWords(&d->props[i], &d->props[i + 1], sizeof(DocProp));
    zeroWords(&d->props[n - 1], sizeof(DocProp));
    d->propCount = (u8)(n - 1);
    e->psel = -1; e->osel = -1;
    e->drag = 0;
}

// Is (px, py) inside prop pr's box (the kind's collision / pick box, scaled and turned like the prop)?
NI int hitProp(DocProp* pr, float px, float py, Tb* t, const SbK* k);

// Show / hide the DObjs of kind in a prop slot (the selection blink; layout() only touches them on change).
AI void propParts(char* slot, TbP* p, int kind, int show)
{
    char* dobj = slot ? *(char**)(slot + 0x18) : 0;
    for (int i = 0; dobj && i < p->nPart; i++, dobj = *(char**)(dobj + 0x04))
        if (p->partKind[i] == kind) { if (show) *(u32*)(dobj + 0x14) &= ~1u; else *(u32*)(dobj + 0x14) |= 1; }
}

NI int lightIndex(StageDoc* d, const SbK* k);

AI void enterHandle(Ed* e, StageDoc* d, int h)
{
    float* p = handlePtr(d, h);
    int nf = h >= H_BLAST ? 4 : 2;
    for (int i = 0; i < nf; i++) e->hb[i] = p[i];
    e->ui = UI_HANDLE; e->handle = (u8)h; e->hphase = 0;
    if (nf == 2) { e->cx = p[0]; e->cy = p[1]; }
    else { e->cx = p[0]; e->cy = p[2]; }
    e->dirty = 1;
}

// Depth editor (UI_DEPTH) on the selected shape or prop: the two depth bytes are backed up for B = cancel.
AI u8* depthBytes(Ed* e, StageDoc* d)
{
    if (e->psel >= 0 && e->psel < d->propCount) return &d->props[e->psel].depth;
    if (e->sel >= 0 && e->sel < d->shapeCount) return &d->shapes[e->sel].depth;
    return 0;
}

AI void enterDepth(Ed* e, StageDoc* d, const SbK* k)
{
    u8* b = depthBytes(e, d);
    e->dirty = 1;
    if (!b) { e->ui = UI_EDIT; message(e, 0, S_NOSEL2, 0, 0, 180); return; }
    u8* bak = (u8*)e->hb;                              // hb is idle outside UI_HANDLE
    bak[0] = b[0]; bak[1] = b[1];
    e->ui = UI_DEPTH; e->drag = 0;
}

// A polygon pool entry no shape names (-1: all 8 in use).
AI int freePoly(StageDoc* d)
{
    u32 used = 0;
    for (int s = 0; s < d->shapeCount; s++)
        if (d->shapes[s].kind == KIND_POLY) used |= 1u << SHAPE_POLY(&d->shapes[s]);
    for (int j = 0; j < DOC_MAX_POLY; j++) if (!(used & (1u << j))) return j;
    return -1;
}

AI void startPoly(Ed* e, StageDoc* d, const SbK* k)
{
    if (d->shapeCount >= DOC_MAX_SHAPES) { message(e, 0, S_FULL, 0, 0, 180); return; }
    if (freePoly(d) < 0) { message(e, 0, S_PFULLG, 0, 0, 180); return; }
    e->ui = UI_POLY; e->pn = 0; e->psnap = 0; e->sel = -1; e->psel = -1; e->osel = -1; e->drag = 0;
    (void)k;
}

AI int menuCount(int m)
{
    return m == MN_MAIN ? 11 : m == MN_PROPS ? NPKIND + NOBJK + 1 : m == MN_SHAPES ? 6 : m == MN_STAGE ? 11 : m == MN_NEW ? 2 :
           m == MN_EXPORT ? NXSLOT + 1 : 5;
}

AI void menuOpen(Ed* e, int m) { e->ui = UI_MENU; e->menu = (u8)m; e->item = 0; e->dirty = 1; }

AI void menuSelect(Ed* e, StageDoc* d, const SbK* k, Tb* t)
{
    int m = e->menu, i = e->item, last = menuCount(m) - 1;
    if (i == last) {                                     // Back
        if (m == MN_MAIN) e->ui = UI_EDIT; else menuOpen(e, MN_MAIN);
        return;
    }
    if (m == MN_MAIN) {
        if (i == 0) menuOpen(e, MN_SHAPES);
        else if (i == 1) menuOpen(e, MN_PROPS);
        else if (i == 2) menuOpen(e, MN_STAGE);
        else if (i == 3) {
            e->ui = UI_NAME; e->namePos = 0;
            for (int j = 0; j < 24; j++) e->nameBak[j] = d->name[j];
            int end = 0;
            for (int j = 0; j < NAME_MAX; j++) { if (!d->name[j]) end = 1; e->nameBuf[j] = end ? ' ' : d->name[j]; }
            e->nameBuf[NAME_MAX] = 0;
        }
        else if (i == 4) menuOpen(e, MN_SAVE);
        else if (i == 5) menuOpen(e, MN_LOAD);
        else if (i == 6) menuOpen(e, MN_EXPORT);
        else if (i == 7) menuOpen(e, MN_NEW);
        else if (i == 8) {                               // Behaviour of the selected shape
            if (e->sel >= 0 && e->sel < d->shapeCount) e->ui = UI_BEHAV;
            else { e->ui = UI_EDIT; message(e, 0, S_NOSHAPE, 0, 0, 180); }
        }
        else if (i == 9) enterDepth(e, d, k);           // Depth of the selected shape or prop
    } else if (m == MN_SHAPES) {
        e->ui = UI_EDIT;
        if (i == KIND_POLY) startPoly(e, d, k);
        else addShape(e, d, i, t, k);
    } else if (m == MN_PROPS) {
        if (i >= NPKIND) addObj(e, d, i - NPKIND, t, k);
        else addProp(e, d, i, t, k);
        e->ui = UI_EDIT;
    } else if (m == MN_STAGE) {
        if (i == 0) d->background = (u8)((d->background + 1) % NBG);
        else if (i == 8) d->music = (u8)((d->music + 1) % TBP(t)->nMusic);   // musicStep switches the track
        else if (i == 9) {
            int li = (lightIndex(d, k) + 1) & 7;
            d->tint[0] = k->lights[li][0]; d->tint[1] = k->lights[li][1]; d->tint[2] = k->lights[li][2];
        }
        else enterHandle(e, d, i - 1);
    } else if (m == MN_SAVE) { e->qSlot = (u8)(i + 1); e->qWork = 1; e->ui = UI_EDIT; }
    else if (m == MN_LOAD) { e->qLoad = (u8)(i + 1); e->ui = UI_EDIT; }
    else if (m == MN_EXPORT) { e->qExport = (u8)(i + 1); e->ui = UI_EDIT; }
    else if (m == MN_NEW) { e->ui = UI_EDIT; e->sel = -1; e->psel = -1; e->osel = -1; e->wantBuild = 2; }   // 2: reset to starter (below)
    e->dirty = 1;
}

// Up/down navigation from the D-pad or the stick (with auto-repeat).
NI int navDir(Ed* e, const SbK* k, int horizontal);

NI void moveCursor(Ed* e, const SbK* k, Tb* t, StageDoc* d, int clampBlast);

AI void uiEdit(Ed* e, StageDoc* d, Tb* t, const SbK* k)
{
    SbPad* p = &e->pad;
    int z = (p->held & BTN_Z) != 0;
    moveCursor(e, k, t, d, 1);
    float gx = z ? roundGrid(e->cx, k, t->magic) : e->cx, gy = z ? roundGrid(e->cy, k, t->magic) : e->cy;
    int n = d->shapeCount, np = d->propCount;
    if (e->sel >= n) e->sel = -1;
    if (e->psel >= np) e->psel = -1; e->osel = -1;
    if (p->pressed & BTN_A) {
        // Props first (small, often in front), then shapes, topmost first.
        int hit = -1, phit = -1, ohit = -1;
        for (int s = d->objCount - 1; s >= 0 && ohit < 0; s--)       // objects first (small points)
            if (absf(d->obj[s].x - gx, k->zero) <= k->dot && absf(d->obj[s].y - gy, k->zero) <= k->dot) ohit = s;
        for (int s = np - 1; s >= 0 && phit < 0 && ohit < 0; s--)
            if (hitProp(&d->props[s], gx, gy, t, k)) phit = s;
        for (int s = n - 1; s >= 0 && hit < 0 && phit < 0 && ohit < 0; s--)
            if (hitShape(d, &d->shapes[s], gx, gy, t, k)) hit = s;
        float* at = ohit >= 0 ? &d->obj[ohit].x : phit >= 0 ? &d->props[phit].x : hit >= 0 ? &d->shapes[hit].x : 0;
        if (at) {
            e->sel = (s8)hit; e->psel = (s8)phit; e->osel = (s8)ohit; e->drag = 1;
            e->offX = at[0] - gx; e->offY = at[1] - gy;
        } else if (e->sel >= 0 || e->psel >= 0 || e->osel >= 0) { e->sel = -1; e->psel = -1; e->osel = -1; }
        else menuOpen(e, MN_SHAPES);
        e->dirty = 1;
    }
    if (!(p->held & BTN_A)) e->drag = 0;
    if (p->pressed & BTN_B) { e->sel = -1; e->psel = -1; e->osel = -1; e->drag = 0; e->dirty = 1; }
    if (e->osel >= d->objCount) e->osel = -1;
    if (e->osel >= 0) { uiObj(e, d, t, k, z); return; }
    if (e->sel < 0 && e->psel < 0) {
        // Zoom: C-stick up/down spreads the parked fighters (the camera frames them)
        if (p->cy > 40 || p->cy < -40) {
            e->zoom += p->cy > 0 ? -k->zoomK : k->zoomK;
            e->zoom = clampNaN(e->zoom, k->zoomMin, k->zoomMax);
        }
        return;
    }
    DocShape* sh = &d->shapes[e->sel < 0 ? 0 : e->sel];
    DocProp* pp = &d->props[e->psel < 0 ? 0 : e->psel];
    int isProp = e->psel >= 0;
    float* pos = isProp ? &pp->x : &sh->x;
    short* rot = isProp ? &pp->rot : &sh->rot;
    if (e->drag) {
        float nx = e->cx + e->offX, ny = e->cy + e->offY;
        if (z) { nx = roundGrid(nx, k, t->magic); ny = roundGrid(ny, k, t->magic); }
        pos[0] = nx; pos[1] = ny;
    }
    u32 pr = p->pressed;
    // Rotate: L / R click = 15-degree steps (snapped); a light analog press turns slowly.
    if (pr & BTN_L) { *rot = (short)rotStep(*rot, 1); e->dirty = 1; }
    else if (pr & BTN_R) { *rot = (short)rotStep(*rot, -1); e->dirty = 1; }
    else if (!(p->held & (BTN_L | BTN_R))) {
        int a = (int)p->l - (int)p->r;
        if (a > 40 || a < -40) {
            int rate = (int)(i2f(a > 0 ? a - 40 : a + 40, t->magic) * k->rate);
            *rot = (short)(*rot + rate);
            e->dirty = 1;
        }
    }
    int cx = p->cx, cy = p->cy;
    if (cx > 12 || cx < -12 || cy > 12 || cy < -12) e->dirty = 1;
    if (isProp) {
        TbP* tp = TBP(t);
        if (pr & BTN_DUP) { pp->kind = (u8)((pp->kind + 1) % NPKIND); pp->solid = tp->solidOk[pp->kind]; }
        if ((pr & BTN_DRIGHT) && tp->solidOk[pp->kind % NPKIND]) pp->solid ^= 1;
        if (pr & (BTN_DUP | BTN_DRIGHT)) e->dirty = 1;
        // Size: C-stick (either axis) scales; with Z: 0.25 steps on each flick
        int v = cx > 12 || cx < -12 ? cx : cy;
        if (z) {
            int f = v > 50 ? 1 : v < -50 ? -1 : 0;
            if (f && !e->cHold) {
                float q = pp->scale / k->scaleStep;
                pp->scale = i2f((int)(q + k->half), t->magic) * k->scaleStep + (f > 0 ? k->scaleStep : -k->scaleStep);
                e->cHold = 1;
            }
            if (!f) e->cHold = 0;
        } else if (v > 12 || v < -12) pp->scale *= k->one + i2f(v, t->magic) * k->scaleK;
        pp->scale = clampNaN(pp->scale, tp->minScale, tp->maxScale);
        if (z && (pr & BTN_X)) { enterDepth(e, d, k); return; }
        if (pr & BTN_X) {                                  // duplicate
            if (np >= DOC_MAX_PROPS) message(e, 0, S_PFULL, 0, 0, 180);
            else {
                copyWords(&d->props[np], pp, sizeof(DocProp));
                d->props[np].x += k->dupOff; d->props[np].y += k->dupOff;
                d->propCount = (u8)(np + 1);
                e->psel = (s8)np; e->drag = 0;
            }
            e->dirty = 1;
        } else if (pr & BTN_Y) { deleteProp(e, d); e->dirty = 1; }
        return;
    }
    if (z && (pr & BTN_X)) { enterDepth(e, d, k); return; }
    if (z) {
        if (pr & BTN_DLEFT) { sh->flags ^= SHAPE_MIRROR; e->dirty = 1; }
        if (pr & BTN_DRIGHT) { e->ui = UI_BEHAV; e->dirty = 1; return; }
    } else {
        if (pr & BTN_DUP) sh->texture = (u8)((sh->texture + 1) & (NTEX - 1));
        if (pr & BTN_DDOWN) {
            int ti = (tintIndex(sh, k) + 1) & 7;
            sh->r = k->tints[ti][0]; sh->g = k->tints[ti][1]; sh->b = k->tints[ti][2];
        }
        if (pr & BTN_DLEFT) sh->solidity = (u8)((sh->solidity + 1) % 3);
        if (pr & BTN_DRIGHT) sh->flags ^= SHAPE_LEDGES;
        if (pr & (BTN_DUP | BTN_DDOWN | BTN_DLEFT | BTN_DRIGHT)) e->dirty = 1;
    }
    // Size: C-stick x = width, y = height (continuous; with Z: 5-unit steps on each flick)
    if (z) {
        int fx = cx > 50 ? 1 : cx < -50 ? -1 : 0, fy = cy > 50 ? 1 : cy < -50 ? -1 : 0;
        if ((fx || fy) && !e->cHold) {
            if (fx) sh->w = roundGrid(sh->w, k, t->magic) + (fx > 0 ? k->five : -k->five);
            if (fy) sh->h = roundGrid(sh->h, k, t->magic) + (fy > 0 ? k->five : -k->five);
            e->cHold = 1;
        }
        if (!fx && !fy) e->cHold = 0;
    } else {
        if (cx > 12 || cx < -12) sh->w *= k->one + i2f(cx, t->magic) * k->scaleK;
        if (cy > 12 || cy < -12) sh->h *= k->one + i2f(cy, t->magic) * k->scaleK;
    }
    sh->w = clampNaN(sh->w, k->minSize, k->maxSize);
    sh->h = clampNaN(sh->h, k->minSize, k->maxSize);
    if (pr & BTN_X) {                                  // duplicate
        int s = e->sel;
        int pj = d->shapes[s].kind == KIND_POLY ? freePoly(d) : 0;
        if (n >= DOC_MAX_SHAPES) message(e, 0, S_FULL, 0, 0, 180);
        else if (pj < 0) message(e, 0, S_PFULLG, 0, 0, 180);
        else {
            copyWords(&d->shapes[n], &d->shapes[s], sizeof(DocShape));
            if (d->shapes[s].kind == KIND_POLY) {        // its own copy of the points
                copyWords(&d->poly[pj], &d->poly[SHAPE_POLY(&d->shapes[s])], sizeof(DocPoly));
                d->shapes[n].flags = (u8)((d->shapes[n].flags & 0x0F) | (pj << 4));
            }
            copyWords(&d->behav[n], &d->behav[s], sizeof(DocBehav));
            d->shapes[n].x += k->dupOff; d->shapes[n].y += k->dupOff;
            d->shapeCount = (u8)(n + 1);
            e->sel = (s8)n; e->drag = 0;
        }
        e->dirty = 1;
    } else if (pr & BTN_Y) { deleteShape(e, d); e->dirty = 1; }
}

AI void uiMenu(Ed* e, StageDoc* d, const SbK* k, Tb* t)
{
    int dir = navDir(e, k, 0);
    if (dir) { int c = menuCount(e->menu); e->item = (u8)((e->item + dir + c) % c); e->dirty = 1; }
    if (e->pad.pressed & BTN_A) menuSelect(e, d, k, t);
    else if (e->pad.pressed & BTN_B) { if (e->menu == MN_MAIN) e->ui = UI_EDIT; else menuOpen(e, MN_MAIN); e->dirty = 1; }
}

AI void uiName(Ed* e, StageDoc* d, const SbK* k)
{
    const char* cs = str(k, S_CHARS);
    int nc = 37;
    int pos = e->namePos;
    int v = navDir(e, k, 0);
    if (v) {
        char ch = e->nameBuf[pos];
        int ci = 0;
        for (int i = 0; i < nc; i++) if (cs[i] == ch) ci = i;
        ci = (ci - v + nc) % nc;                       // up = next letter
        e->nameBuf[pos] = cs[ci];
        e->dirty = 1;
    }
    int hdir = navDir(e, k, 1);
    if (hdir) { pos += hdir; if (pos < 0) pos = 0; if (pos > NAME_MAX - 1) pos = NAME_MAX - 1; e->namePos = (u8)pos; e->dirty = 1; }
    if (e->pad.pressed & BTN_A) {
        int n = NAME_MAX;
        while (n > 0 && e->nameBuf[n - 1] == ' ') n--;
        int s0 = 0;
        while (s0 < n && e->nameBuf[s0] == ' ') s0++;
        for (int i = 0; i < 24; i++) d->name[i] = 0;
        if (n <= s0) { const char* dn = str(k, S_DEFNAME); for (int i = 0; dn[i]; i++) d->name[i] = dn[i]; }
        else for (int i = s0; i < n; i++) d->name[i - s0] = e->nameBuf[i];
        e->ui = UI_EDIT; e->dirty = 1;
    } else if (e->pad.pressed & BTN_B) { e->ui = UI_EDIT; e->dirty = 1; }
}

AI void uiHandle(Ed* e, StageDoc* d, Tb* t, const SbK* k)
{
    int rect = e->handle >= H_BLAST;
    moveCursor(e, k, t, d, e->handle != H_BLAST);
    int z = (e->pad.held & BTN_Z) != 0;
    float gx = z ? roundGrid(e->cx, k, t->magic) : e->cx, gy = z ? roundGrid(e->cy, k, t->magic) : e->cy;
    float* p = handlePtr(d, e->handle);
    float ten = k->five + k->five;
    if (!rect) { p[0] = gx; p[1] = gy; }
    else if (e->hphase == 0) {                         // top left: left < right, top > bottom
        if (gx > p[1] - ten) gx = p[1] - ten;
        if (gy < p[3] + ten) gy = p[3] + ten;
        p[0] = gx; p[2] = gy;
    } else {
        if (gx < p[0] + ten) gx = p[0] + ten;
        if (gy > p[2] - ten) gy = p[2] - ten;
        p[1] = gx; p[3] = gy;
    }
    if (e->pad.pressed & BTN_A) {
        if (rect && e->hphase == 0) { e->hphase = 1; e->cx = p[1]; e->cy = p[3]; }
        else e->ui = UI_EDIT;
        e->dirty = 1;
    } else if (e->pad.pressed & BTN_B) {
        for (int i = 0; i < (rect ? 4 : 2); i++) p[i] = e->hb[i];
        e->ui = UI_EDIT; e->dirty = 1;
    }
}

// Behaviour of the selected shape (Phase 5): D-pad left / right = type (defaults set on a change), up / down =
// period (move, spin; 30-frame steps), C-stick = amount (move: x / y offset, Z = 5-unit grid; spin: left / right
// = direction; bounce: up / down = power; conveyor: left / right = speed), A or B = done. Shapes keep their base
// pose in Build mode; the behaviour runs in Play mode.
AI void uiBehav(Ed* e, StageDoc* d, Tb* t, const SbK* k)
{
    SbPad* p = &e->pad;
    if (e->sel < 0 || e->sel >= d->shapeCount) { e->ui = UI_EDIT; e->dirty = 1; return; }
    DocBehav* bh = &d->behav[e->sel];
    int h = navDir(e, k, 1);
    if (h) {
        int ty = (bh->type + h + NBH) % NBH;
        zeroWords(bh, sizeof(DocBehav));
        bh->type = (u8)ty;
        if (ty == BH_MOVE) { bh->period = MOVE_PERIOD; bh->b = k->move0; }
        else if (ty == BH_SPIN) bh->period = SPIN_PERIOD;
        else if (ty == BH_BOUNCE) bh->a = k->bounce0;
        else if (ty == BH_CONVEYOR) bh->a = k->conv0;
        e->dirty = 1;
    }
    int ty = bh->type;
    int v = navDir(e, k, 0);
    if (v && (ty == BH_MOVE || ty == BH_SPIN || ty == BH_BREAK)) {
        int P = (bh->period ? bh->period : ty == BH_MOVE ? MOVE_PERIOD : ty == BH_SPIN ? SPIN_PERIOD : REGROW_FRAMES) - 30 * v;
        bh->period = (u16)(P < 30 ? 30 : P > 3600 ? 3600 : P);
        e->dirty = 1;
    }
    int cx = p->cx, cy = p->cy;
    int mx = cx > 12 || cx < -12, my = cy > 12 || cy < -12;
    if (ty == BH_MOVE) {
        if (mx) bh->a += i2f(cx, t->magic) * k->bhK;
        if (my) bh->b += i2f(cy, t->magic) * k->bhK;
        if (p->held & BTN_Z) { bh->a = roundGrid(bh->a, k, t->magic); bh->b = roundGrid(bh->b, k, t->magic); }
        bh->a = clampNaN(bh->a, -k->maxMove, k->maxMove);
        bh->b = clampNaN(bh->b, -k->maxMove, k->maxMove);
    } else if (ty == BH_SPIN) {
        if (cx > 50) bh->flags |= BHF_CW;
        if (cx < -50) bh->flags &= ~BHF_CW;
    } else if (ty == BH_BOUNCE) {
        if (my) bh->a += i2f(cy, t->magic) * k->bhK2;
        bh->a = clampNaN(bh->a, k->minBounce, k->maxBounce);
    } else if (ty == BH_CONVEYOR) {
        if (mx) bh->a += i2f(cx, t->magic) * k->bhK2;
        bh->a = clampNaN(bh->a, -k->maxConv, k->maxConv);
    }
    if (mx || my) e->dirty = 1;
    if (p->pressed & (BTN_A | BTN_B)) { e->ui = UI_EDIT; e->dirty = 1; }
}

// Up / Down (D-pad or stick, auto-repeat) = 5 units into the background / towards the camera; Left / Right =
// thinner / deeper (shapes: 5-unit steps, 5..500; props: quarter steps, 0.25x..8x). A = done, B = undo both.
AI void uiDepth(Ed* e, StageDoc* d, const SbK* k)
{
    u8* b = depthBytes(e, d);
    if (!b) { e->ui = UI_EDIT; e->dirty = 1; return; }
    int isProp = e->psel >= 0;
    int v = navDir(e, k, 0), h = navDir(e, k, 1);
    if (v) {
        int z = (s8)b[1] + v;                          // navDir: up = -1
        b[1] = (u8)(s8)(z < -40 ? -40 : z > 40 ? 40 : z);
        e->dirty = 1;
    }
    if (h) {
        int one = isProp ? PDEPTH_ONE : DEPTH_DEFAULT;
        int dp = (b[0] ? b[0] : one) + (isProp ? 2 * h : h);
        int lo = isProp ? 2 : 1, hi = isProp ? 64 : 100;
        dp = dp < lo ? lo : dp > hi ? hi : dp;
        b[0] = (u8)(dp == one ? 0 : dp);               // the default stays 0 (older docs, smaller diffs)
        e->dirty = 1;
    }
    if (e->pad.pressed & BTN_B) { u8* bak = (u8*)e->hb; b[0] = bak[0]; b[1] = bak[1]; }
    if (e->pad.pressed & (BTN_A | BTN_B)) { e->ui = UI_EDIT; e->dirty = 1; }
}

// Do segments ab and cd cross (properly)?
NI int segCross(float ax, float ay, float bx, float by, float cx, float cy, float dx, float dy, const SbK* k)
{
    float d1 = (dx - cx) * (ay - cy) - (dy - cy) * (ax - cx), d2 = (dx - cx) * (by - cy) - (dy - cy) * (bx - cx);
    float d3 = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax), d4 = (bx - ax) * (dy - ay) - (by - ay) * (dx - ax);
    return d1 * d2 < k->zero && d3 * d4 < k->zero;
}

// Can the next point go at (x, y)? Not on top of another point, and its edge from the last point crosses none.
AI int polyPointOk(Ed* e, float x, float y, const SbK* k)
{
    int n = e->pn;
    float min2 = (k->one + k->one) * (k->one + k->one);
    for (int i = 0; i < n; i++) {
        float dx = x - e->pts[i][0], dy = y - e->pts[i][1];
        if (dx * dx + dy * dy < min2) return 0;
    }
    if (n < 2) return 1;
    float lx = e->pts[n - 1][0], ly = e->pts[n - 1][1];
    for (int i = 0; i + 1 < n - 1; i++)
        if (segCross(e->pts[i][0], e->pts[i][1], e->pts[i + 1][0], e->pts[i + 1][1], lx, ly, x, y, k)) return 0;
    return 1;
}

// Can the polygon close (last point -> start)? At least 3 points and the closing edge crosses none.
AI int polyCloseOk(Ed* e, const SbK* k)
{
    int n = e->pn;
    if (n < 3) return 0;
    float lx = e->pts[n - 1][0], ly = e->pts[n - 1][1];
    for (int i = 1; i + 1 < n - 1; i++)
        if (segCross(e->pts[i][0], e->pts[i][1], e->pts[i + 1][0], e->pts[i + 1][1], lx, ly, e->pts[0][0], e->pts[0][1], k)) return 0;
    return 1;
}

// Close the polygon: a new shape of kind polygon centred on the points' box, sized to it (w x h), its points
// in POLY_UNIT per w / h in a free pool entry; it becomes the selection.
AI void finishPoly(Ed* e, StageDoc* d, Tb* t, const SbK* k)
{
    int j = freePoly(d), n = d->shapeCount;
    if (j < 0 || n >= DOC_MAX_SHAPES) { e->ui = UI_EDIT; message(e, 0, j < 0 ? S_PFULLG : S_FULL, 0, 0, 180); return; }
    float x0 = e->pts[0][0], x1 = x0, y0 = e->pts[0][1], y1 = y0;
    for (int i = 1; i < e->pn; i++) {
        float px = e->pts[i][0], py = e->pts[i][1];
        if (px < x0) x0 = px; if (px > x1) x1 = px; if (py < y0) y0 = py; if (py > y1) y1 = py;
    }
    float w = x1 - x0, h = y1 - y0;
    if (w < k->one) w = k->one;
    if (h < k->one) h = k->one;
    float cx = (x0 + x1) * k->half, cy = (y0 + y1) * k->half;
    float unit = i2f(opaque(POLY_UNIT), t->magic);
    DocPoly* P = &d->poly[j];
    zeroWords(P, sizeof(DocPoly));
    P->n = e->pn;
    for (int i = 0; i < e->pn; i++) {
        P->v[i][0] = (short)(int)((e->pts[i][0] - cx) / w * unit);
        P->v[i][1] = (short)(int)((e->pts[i][1] - cy) / h * unit);
    }
    DocShape* sh = &d->shapes[n];
    zeroWords(sh, sizeof(DocShape));
    sh->kind = KIND_POLY; sh->solidity = SOLID_SOLID; sh->texture = 2;
    sh->flags = (u8)(SHAPE_LEDGES | (j << 4));
    sh->x = cx; sh->y = cy; sh->w = w; sh->h = h;
    sh->r = 255; sh->g = 255; sh->b = 255;
    zeroWords(&d->behav[n], sizeof(DocBehav));
    d->shapeCount = (u8)(n + 1);
    e->sel = (s8)n; e->psel = -1; e->osel = -1; e->ui = UI_EDIT; e->pn = 0;
}

// Polygon tool: the stick moves the cursor (Z = grid); near the start point (3+ points) the cursor snaps to it.
// A = place a point there (or finish at the start), B = take the last point back (none left: leave the tool).
AI void uiPoly(Ed* e, StageDoc* d, Tb* t, const SbK* k)
{
    moveCursor(e, k, t, d, 1);
    int z = (e->pad.held & BTN_Z) != 0;
    float gx = z ? roundGrid(e->cx, k, t->magic) : e->cx, gy = z ? roundGrid(e->cy, k, t->magic) : e->cy;
    int snap = 0;
    if (e->pn >= 3) {
        float dx = gx - e->pts[0][0], dy = gy - e->pts[0][1];
        snap = dx * dx + dy * dy < k->ten * k->ten;
    }
    if (snap != e->psnap) { e->psnap = (u8)snap; e->dirty = 1; }
    if (e->pad.pressed & BTN_A) {
        if (snap) {
            if (polyCloseOk(e, k)) finishPoly(e, d, t, k);
            else message(e, 0, S_PCROSS, 0, 0, 120);
        } else if (e->pn >= POLY_MAXV) message(e, 0, S_PMAX, 0, 0, 120);
        else if (!polyPointOk(e, gx, gy, k)) message(e, 0, S_PCROSS, 0, 0, 120);
        else { e->pts[e->pn][0] = gx; e->pts[e->pn][1] = gy; e->pn++; }
        e->dirty = 1;
    } else if (e->pad.pressed & BTN_B) {
        if (e->pn > 0) e->pn--; else e->ui = UI_EDIT;
        e->dirty = 1;
    }
}

// A marker as a bar from (x0, y0) to (x1, y1), tinted r, g, b.
NI void setBar(char* j, float x0, float y0, float x1, float y1, const SbK* k, int r, int g, int b)
{
    if (!j) return;
    float dx = x1 - x0, dy = y1 - y0;
    float len = ((fnf)FN_SQRTF)(dx * dx + dy * dy);
    float c = k->one, s = k->zero;
    if (len > k->zero) { c = dx / len; s = dy / len; }
    setShapeMtx(j, c, s, len + k->bar, k->bar, (x0 + x1) * k->half, (y0 + y1) * k->half, k->markZ + k->one, k->one, k->zero);
    showJObj(j, 1);
    tintJObj(j, r, g, b);
}

// A blank spacer line between panel sections (returns the next line).
AI int gap(char* tx, Ed* e, int L, const SbK* k)
{
    if (L >= NLINE - 2) return L;
    sbSetLine(tx, e->line[L], str(k, S_BLANK), 0, 0, 0, 0);
    return L + 1;
}

// Depth readout: position (5-unit steps, + = in front) and depth (shapes: units; props: percent).
AI void depthText(u8* b, int isProp, int* pos, int* where, int* dep, const SbK* k)
{
    int z = (s8)b[1];
    *pos = (z < 0 ? -z : z) * 5;
    *where = z > 0 ? S_DFRONT : z < 0 ? S_DBEHIND : S_DMID;
    *dep = isProp ? (b[0] ? b[0] : PDEPTH_ONE) * 25 / 2 : (b[0] ? b[0] : DEPTH_DEFAULT) * 5;
    (void)k;
}

// Key + action pairs for the hint grid (string ids into kv); returns the number of pairs (<= HSLOT).
#define HP(a, b) (kv[2 * n] = (u16)(a), kv[2 * n + 1] = (u16)(b), n++)
AI int hintSet(Ed* e, StageDoc* d, u16* kv, int z)
{
    int n = 0;
    int obj = e->osel >= 0 && e->osel < d->objCount;
    int shape = !obj && e->sel >= 0 && e->sel < d->shapeCount, prop = !obj && e->psel >= 0 && e->psel < d->propCount;
    if (!e->build) { HP(K_ZUP, V_BUILD); return n; }
    int ui = e->ui;
    if (ui == UI_MENU) { HP(K_UD, V_CHOOSE); HP(K_A, V_OK); HP(K_B, V_BACK); }
    else if (ui == UI_NAME) { HP(K_UD, V_LETTER); HP(K_LRD, V_MOVE); HP(K_A, V_DONE); HP(K_B, V_CANCEL); }
    else if (ui == UI_HANDLE) { HP(K_STICK, V_MOVE); HP(K_Z, V_GRID); HP(K_A, V_SET); HP(K_B, V_CANCEL); }
    else if (ui == UI_BEHAV) { HP(K_LRD, V_TYPE); HP(K_UD, V_PERIOD); HP(K_C, V_AMOUNT); HP(K_Z, V_GRID); HP(K_A, V_DONE); }
    else if (ui == UI_POLY) { HP(K_A, e->psnap ? V_FINISH : V_POINT); HP(K_B, V_UNDO); HP(K_Z, V_GRID); HP(K_STICK, V_MOVE); }
    else if (ui == UI_DEPTH) { HP(K_UP, V_FAR); HP(K_DN, V_NEAR); HP(K_LT, V_THIN); HP(K_RT, V_DEEP); HP(K_A, V_DONE); HP(K_B, V_UNDO); }
    else if (z) {
        if (shape || prop) { HP(K_ZX, V_DEPTH); HP(K_ZC, V_STEP); }
        if (shape) { HP(K_ZRT, V_BEHAV); HP(K_ZLT, V_MIRROR); }
        HP(K_ZUP, V_PLAY); HP(K_ZDN, V_MENU); HP(K_STICK, V_GRID);
    } else if (obj) {
        HP(K_B, V_DROP); HP(K_X, V_COPY); HP(K_Y, V_DEL);
        if (d->obj[e->osel].kind == OBJ_ITEM) HP(K_UD, V_ITEM);
        HP(K_LRD, V_TIME); HP(K_Z, V_MORE);
    } else if (shape || prop) {
        HP(K_B, V_DROP); HP(K_X, V_COPY); HP(K_Y, V_DEL);
        HP(K_LR, V_TURN); HP(K_C, V_SIZE); HP(K_Z, V_MORE);
        if (shape) { HP(K_UP, V_TEX); HP(K_DN, V_TINT); HP(K_LT, V_SOLID); HP(K_RT, V_LEDGE); }
        else { HP(K_UP, V_KIND); HP(K_RT, V_SOLID); }
    } else { HP(K_A, V_PICK); HP(K_C, V_ZOOM); HP(K_Z, V_MORE); }
    return n;
}
#undef HP

// GameCube button colours: A green, B red, C yellow, Z purple; the rest light grey.
AI u32 keyColor(int id, const SbK* k)
{
    if (id == K_A) return k->green;
    if (id == K_B) return k->red;
    if (id == K_C) return k->yellow;
    if (id == K_Z || (id >= K_ZUP && id <= K_ZC)) return 0xB89CFFFFu;
    return k->white;
}

AI void redraw(Ed* e, StageDoc* d, const SbK* k, Tb* t)
{
    char* tx = e->text;
    if (!tx) return;
    int L = 0;
    sbSetLine(tx, e->line[L], str(k, e->build ? S_STATUS_B : S_STATUS_P), d->shapeCount, d->propCount, 0, 0);
    sbLineColor(tx, e->line[L++], k->yellow);
    // Hint grid: key labels in their GameCube button colours, one-word actions; Z combos while Z is held.
    u16 kv[2 * HSLOT];
    int z = (e->pad.held & BTN_Z) != 0;
    int n = hintSet(e, d, kv, z);
    e->zShown = (u8)z;
    for (int i = 0; i < HSLOT; i++) {
        sbSetLine(tx, e->hk[i], str(k, i < n ? kv[2 * i] : S_BLANK), 0, 0, 0, 0);
        sbSetLine(tx, e->hv[i], str(k, i < n ? kv[2 * i + 1] : S_BLANK), 0, 0, 0, 0);
        if (i < n) { sbLineColor(tx, e->hk[i], keyColor(kv[2 * i], k)); sbLineColor(tx, e->hv[i], k->verb); }
    }
    int rows = (n + HCOLS - 1) / HCOLS;
    for (int r = 0; r < rows; r++) sbSetLine(tx, e->line[L++], str(k, S_BLANK), 0, 0, 0, 0);
    if (e->build) {
        L = gap(tx, e, L, k);
        if (e->osel >= 0 && e->osel < d->objCount) {
            DocObj* o = &d->obj[e->osel];
            sbSetLine(tx, e->line[L], str(k, S_OSEL), e->osel + 1, (int)str(k, S_PK8 + (o->kind ? 1 : 0)), 0, 0);
            sbLineColor(tx, e->line[L++], k->white);
            sbSetLine(tx, e->line[L], str(k, S_OSEL2), (int)str(k, o->kind == OBJ_ITEM ? S_IT00 + (o->item < NITEMK ? o->item : 0) : S_PK8),
                      (o->period ? o->period : 600) / 60, 0, 0);
            sbLineColor(tx, e->line[L++], k->white);
        } else if (e->psel >= 0 && e->psel < d->propCount) {
            DocProp* pr = &d->props[e->psel];
            int kd = pr->kind % NPKIND;
            sbSetLine(tx, e->line[L], str(k, S_PSEL), e->psel + 1, (int)str(k, S_PK0 + kd),
                      (int)str(k, pr->solid && TBP(t)->solidOk[kd] ? S_SOLID : S_DECO), 0);
            sbLineColor(tx, e->line[L++], k->white);
            sbSetLine(tx, e->line[L], str(k, S_PSEL2), rotDeg(pr->rot), (int)(pr->scale * t->hundred + k->half), 0, 0);
            sbLineColor(tx, e->line[L++], k->white);
        } else if (e->sel >= 0 && e->sel < d->shapeCount) {
            DocShape* sh = &d->shapes[e->sel];
            int ti = tintIndex(sh, k);
            sbSetLine(tx, e->line[L], str(k, S_SEL), e->sel + 1, (int)str(k, S_BOX + (sh->kind <= KIND_POLY ? sh->kind : 0)),
                      (int)str(k, S_DECO + (sh->solidity > 2 ? 1 : sh->solidity)), (int)str(k, S_TEX0 + (sh->texture & 15)));
            sbLineColor(tx, e->line[L++], k->white);
            int fl = (sh->flags & SHAPE_LEDGES) ? S_LEDGES : (sh->flags & SHAPE_MIRROR) ? S_MIRROR : S_BLANK;
            ((void (*)(char*, int, const char*, ...))FN_TEXT_SETTEXT)(tx, e->line[L], str(k, S_SEL2),
                str(k, ti < 0 ? S_BLANK : S_TINT0 + ti), rotDeg(sh->rot), (int)sh->w, (int)sh->h, str(k, fl));
            sbLineColor(tx, e->line[L++], k->white);
        } else {
            sbSetLine(tx, e->line[L], str(k, S_NOSEL), 0, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->grey);
        }
        // Menu / name / handle area: lines 7 .. NLINE - 3
        int first = L;
        if (e->ui != UI_EDIT) L = gap(tx, e, L, k);    // a spacer above the section title
        if (e->ui == UI_MENU) {
            int m = e->menu, c = menuCount(m);
            int title = m == MN_MAIN ? S_MENU : m == MN_SHAPES ? S_ADD : m == MN_PROPS ? S_ADDP : m == MN_STAGE ? S_STAGET :
                        m == MN_SAVE ? S_SAVET : m == MN_LOAD ? S_LOADT : m == MN_EXPORT ? S_EXPT : S_NEWT;
            sbSetLine(tx, e->line[L], str(k, title), 0, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->cyan);
            for (int i = 0; i < c; i++) {
                int id = S_BACK, a = 0, b = 0;
                if (i < c - 1) {
                    if (m == MN_MAIN) id = S_SHAPES + i;
                    else if (m == MN_SHAPES) id = S_BOX + i;
                    else if (m == MN_PROPS) id = S_PK0 + i;
                    else if (m == MN_STAGE) {
                        if (i == 0) { id = S_BG; a = (int)str(k, S_BG0 + (d->background < NBG ? d->background : 0)); }
                        else if (i == 8) { id = S_MUSIC; a = (int)str(k, S_MUS0 + (d->music < TBP(t)->nMusic ? d->music : 0)); }
                        else if (i == 9) { int li = lightIndex(d, k); id = S_LIGHT; a = (int)str(k, li < 0 ? S_LTC : S_LT0 + li); }
                        else if (i <= 4) { id = S_SPAWN; a = i; }
                        else id = S_RESPAWN + (i - 5);
                    } else if (m == MN_NEW) id = S_NEWYES;
                    else if (m == MN_EXPORT) id = S_SL0 + i;
                    else { id = S_SLOT; a = i + 1; }
                }
                sbSetLine(tx, e->line[L], str(k, id), a, b, 0, 0);
                sbLineColor(tx, e->line[L++], i == e->item ? k->yellow : k->verb);
            }
        } else if (e->ui == UI_NAME) {
            sbSetLine(tx, e->line[L], str(k, S_NAMET), 0, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->cyan);
            sbSetLine(tx, e->line[L], str(k, S_NAMEV), (int)e->nameBuf, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->white);
            char* ch = e->fname + 28;                  // scratch: one-letter string (fname is idle in the editor UI)
            ch[0] = e->nameBuf[e->namePos]; ch[1] = 0;
            sbSetLine(tx, e->line[L], str(k, S_LETTER), e->namePos + 1, (int)(ch[0] == ' ' ? str(k, S_SPACE) : ch), 0, 0);
            sbLineColor(tx, e->line[L++], k->yellow);
        } else if (e->ui == UI_BEHAV || (e->ui == UI_EDIT && e->sel >= 0 && e->sel < d->shapeCount)) {
            DocBehav* bh = &d->behav[e->sel < 0 ? 0 : e->sel];
            int ty = bh->type < NBH ? bh->type : 0;
            if (e->ui == UI_EDIT) {
                if (ty) { sbSetLine(tx, e->line[L], str(k, S_BHSHOW), (int)str(k, S_BH0 + ty), 0, 0, 0); sbLineColor(tx, e->line[L++], k->white); }
            } else {
                sbSetLine(tx, e->line[L], str(k, S_BEHAVT), 0, 0, 0, 0);
                sbLineColor(tx, e->line[L++], k->cyan);
                sbSetLine(tx, e->line[L], str(k, S_BHTYPE), (int)str(k, S_BH0 + ty), 0, 0, 0);
                sbLineColor(tx, e->line[L++], k->yellow);
                int id = S_BLANK, a = 0, b = 0, c = 0, dd = 0;
                if (ty == BH_MOVE) {
                    id = S_BHMOVE;
                    a = (int)str(k, bh->a < k->zero ? S_LEFT : S_RIGHT); b = (int)(absf(bh->a, k->zero) + k->half);
                    c = (int)str(k, bh->b < k->zero ? S_DOWN : S_UP); dd = (int)(absf(bh->b, k->zero) + k->half);
                } else if (ty == BH_SPIN) { id = S_BHSPIN; a = (int)str(k, (bh->flags & BHF_CW) ? S_CW : S_CCW); }
                else if (ty == BH_CRUMBLE) id = S_BHCRUM;
                else if (ty == BH_BREAK) id = S_BHBRK;
                else if (ty == BH_BOUNCE) { id = S_BHPOW; a = (int)(bh->a * k->ten + k->half); }
                else if (ty == BH_CONVEYOR) {
                    id = S_BHCONV; a = (int)(absf(bh->a, k->zero) * k->ten + k->half);
                    b = (int)str(k, bh->a < k->zero ? S_LEFT : S_RIGHT);
                }
                sbSetLine(tx, e->line[L], str(k, id), a, b, c, dd);
                sbLineColor(tx, e->line[L++], k->white);
                if (ty == BH_MOVE || ty == BH_SPIN || ty == BH_BREAK) {
                    sbSetLine(tx, e->line[L], str(k, ty == BH_BREAK ? S_BHRET : S_BHPER),
                              bh->period ? bh->period : ty == BH_MOVE ? MOVE_PERIOD : ty == BH_SPIN ? SPIN_PERIOD : REGROW_FRAMES, 0, 0, 0);
                    sbLineColor(tx, e->line[L++], k->white);
                }
            }
        } else if (e->ui == UI_POLY) {
            sbSetLine(tx, e->line[L], str(k, S_POLYT), 0, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->cyan);
            sbSetLine(tx, e->line[L], str(k, S_PPTS), e->pn, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->yellow);
            sbSetLine(tx, e->line[L], str(k, e->pn < 3 ? S_PNEED : S_PCLOSE), 0, 0, 0, 0);
            sbLineColor(tx, e->line[L++], e->psnap ? k->green : k->white);
        } else if (e->ui == UI_DEPTH && depthBytes(e, d)) {
            int pos, where, dep, isProp = e->psel >= 0;
            depthText(depthBytes(e, d), isProp, &pos, &where, &dep, k);
            sbSetLine(tx, e->line[L], str(k, S_DEPTHT), 0, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->cyan);
            sbSetLine(tx, e->line[L], str(k, S_DPOS), pos, (int)str(k, where), 0, 0);
            sbLineColor(tx, e->line[L++], k->yellow);
            sbSetLine(tx, e->line[L], str(k, S_DDEP), dep, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->yellow);
        } else if (e->ui == UI_HANDLE) {
            int h = e->handle;
            int tid = h <= H_SPAWN3 ? S_SPAWN : h == H_RESPAWN ? S_RESPAWN : h == H_BLAST ? S_BLAST : S_CAMERA;
            sbSetLine(tx, e->line[L], str(k, tid), h + 1, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->cyan);
            sbSetLine(tx, e->line[L], str(k, h < H_BLAST ? S_MOVEPT : e->hphase ? S_BR : S_TL), 0, 0, 0, 0);
            sbLineColor(tx, e->line[L++], k->yellow);
        }
        if (e->ui == UI_EDIT) {                        // non-default depth of the selection
            u8* db = depthBytes(e, d);
            if (db && (db[0] || db[1])) {
                int pos, where, dep;
                depthText(db, e->psel >= 0, &pos, &where, &dep, k);
                sbSetLine(tx, e->line[L], str(k, S_DSHOW), pos, (int)str(k, where), dep, 0);
                sbLineColor(tx, e->line[L++], k->white);
            }
        }
        if (L > NLINE - 2) L = NLINE - 2;
        (void)first;
    }
    // Messages right under the content, then blanks; the panel ends at the last line in use.
    int msg = 0;
    for (int i = 0; i < 2; i++) if (e->msgId[i] >= 0) msg = 1;
    if (msg) L = gap(tx, e, L, k);
    for (int i = 0; i < 2; i++) {
        int id = e->msgId[i];
        if (id < 0) continue;
        sbSetLine(tx, e->line[L], str(k, id), e->msgA[i], e->msgB[i], 0, 0);
        sbLineColor(tx, e->line[L++], id == S_NOFLOOR || id == S_CAMBAD || id == S_CARDERR || id == S_NOMEM || id == S_FULL
                                     ? k->red : k->green);
    }
    *(float*)(tx + TX_BOX + 4) = i2f(L, t->magic) * k->lineH + k->panelPad + k->panelPad;
    *(float*)(tx + TX_BOX) = e->build ? k->panelW : k->panelW * k->half + k->dupOff * k->five;   // Play: 210
    while (L < NLINE) sbSetLine(tx, e->line[L++], str(k, S_BLANK), 0, 0, 0, 0);
}

void* sb_entry(char* gobj, char* fgobj, void** out)
{
    char* yp = *(char**)(readR13() + YP_R13);
    if (!yp) return 0;
    if (fgobj && fgobj != (char*)1) return 0;   // no hazard device on this stage
    Tb* t = (Tb*)(yp + TB_OFFSET);
    TbX* x = (TbX*)((char*)t + 0xC0);
    StageDoc* d = (StageDoc*)(yp + t->docOff);
    char* gp = userData(gobj);
    if (!gp) return 0;
    St* st = (St*)(gp + GP_STATE);
    StX* sx = (StX*)(yp + TBP(t)->stxOff);
    Ed* e = (Ed*)(yp + x->edOff);
    int load = fgobj == (char*)1;

    const SbK* k;
    SB_EMBED(k, ".float 0.0, 1.0, 0.5, 5.0\n"
                ".float 0.2, 4.0, 12.0, 0.0125\n"
                ".float 0.0006, 1.0, 1000.0, 3.0\n"
                ".float 18.0, 64.0, 0.38, 12.5\n"
                ".float 14.0, 1.2, 5.0, 7.0\n"
                ".float 60.0, 300.0, 10.0, 0.0\n"
                ".float 400.0, 90.0, 3.0, 320.0\n"
                ".long 0xFFFFFFFF, 0xFFD838FF, 0xA0A0A0FF, 0xFF6060FF\n"
                ".long 0x80FF90FF, 0x80E0FFFF, 0x0A1224D8, 0xA8BCD8FF\n"
                ".byte 255,255,255,0, 255,120,120,0, 255,180,100,0, 255,235,120,0\n"
                ".byte 140,230,130,0, 130,220,240,0, 140,150,255,0, 210,140,240,0\n"
                ".byte 255,255,255,0, 255,255,255,0\n"                       // cursor
                ".byte 255,70,70,0, 80,130,255,0, 255,220,60,0, 70,220,90,0\n" // spawns 1-4
                ".byte 255,255,255,0\n"                                      // respawn
                ".byte 255,220,60,0, 255,220,60,0, 255,220,60,0, 255,220,60,0\n"   // camera frame
                ".byte 255,70,70,0, 255,70,70,0, 255,70,70,0, 255,70,70,0\n"       // blast zone frame
                ".byte 255,255,255,0\n"
                ".byte 255,255,255,0, 255,236,200,0, 255,170,125,0, 100,118,190,0\n"   // day morning dusk night
                ".byte 150,138,120,0, 185,220,255,0, 160,240,135,0, 255,120,90,0\n"     // cave ice toxic inferno
                ".float 0.25, 0.03, 0.0008, 4.5\n"
                ".float 0.6, 40.0, 400.0, 10.0\n"
                ".float 4.0, 1.0, 10.0, 6.0\n"
                ".float 108.0, 46.0\n.long 0xC8D4E8FF\n.float 21.0\n"
                SB_STRINGS(SB_ASM));

    if (!load) ((void (*)(void))FN_WIND_UPDATE)();
    if (st->init == 0) {
        initState(st);
        initStX(sx);
        zeroWords(e, sizeof(Ed));
        e->sel = -1; e->psel = -1; e->osel = -1; e->pblink = -1; e->titleT0 = -1000;
        e->canvas = -1; e->msgId[0] = -1; e->msgId[1] = -1;
        e->zoom = k->zoom0;
    }

    if (!load) {
        e->frame++;
        // ── Text (the SIS heap is set up per match; create on the first frame) ──
        if (!e->text && e->canvas < 0) {
            e->canvas = sbCanvas();
            // The text's own background box (Text.viewport_color, drawn over TX_BOX from the origin) is the
            // panel: the origin moves up-left by the padding and every line moves down-right by it.
            char* tx = sbText(e->canvas, k->tx - k->panelPad, k->ty - k->panelPad, k->txtScale);
            e->text = tx;
            if (tx) {
                *(u32*)(tx + TX_BGCOLOR) = k->panel;
                *(float*)(tx + TX_BOX) = k->panelW;
                for (int i = 0; i < NLINE; i++)
                    e->line[i] = sbAddLine(tx, k->panelPad, k->panelPad - k->textDy + i2f(i, t->magic) * k->lineH, str(k, S_BLANK));
                for (int i = 0; i < HSLOT; i++) {
                    float hx = k->panelPad + i2f(i % HCOLS, t->magic) * k->pairW;
                    float hy = k->panelPad - k->textDy + i2f(1 + i / HCOLS, t->magic) * k->lineH;
                    e->hk[i] = sbAddLine(tx, hx, hy, str(k, S_BLANK));
                    e->hv[i] = sbAddLine(tx, hx + k->keyW, hy, str(k, S_BLANK));
                }
            }
            e->dirty = 1;
        }

        // ── Input: P1's pad (Build: taken from the game) ──
        char* p1 = sbFighterOfPort(0);
        char* p1p = p1 ? userData(p1) : 0;
        int port = p1p ? *(u8*)(p1p + FP_PAD_PORT) & 3 : 0;
#ifdef SB_SCRIPT
        // Debug builds: timed pad states from yakumono_param (TbX.scriptOff) replace P1's pad once the
        // editor is ready. Entry (12 bytes): u16 frames, u16 buttons, s8 sx, sy, cx, cy, u8 l, r, flags, 0;
        // flags 1 = first wait until no card job is running or queued, 2 = log the doc hash, 4 = log "shot".
        if (x->scriptOff && e->ready && e->scrIdx * 12 < x->scriptLen) {
            u8* en = (u8*)(yp + x->scriptOff + e->scrIdx * 12);
            int busy = e->op != OP_NONE || e->qWork || e->qSlot || e->qLoad || e->qExport || e->wantBuild;
            if ((en[10] & 1) && busy && e->scrLeft == 0) {
                // waiting
            } else {
                if (e->scrLeft == 0) {
                    e->scrLeft = (en[0] << 8) | en[1];
                    if (en[10] & 2) CALL_OSREPORT(str(k, S_LOG_HASH), docHash((u8*)d), d->shapeCount, (int)d->name, e->frame);
                    if (en[10] & 4) CALL_OSREPORT(str(k, S_LOG_SHOT), e->shot++, e->frame, 0, 0);
                    CALL_OSREPORT(str(k, S_LOG_SCRIPT), e->scrIdx, e->frame, 0, 0);
                }
                char* ps = (char*)PAD_GAME + PAD_STRIDE * port;
                *(u32*)(ps + PS_BUTTON) = ((u32)en[2] << 8) | en[3];
                for (int i = 0; i < 6; i++) ps[PS_STICK + i] = (char)en[4 + i];
                if (--e->scrLeft <= 0) { e->scrLeft = 0; e->scrIdx++; }
                if (e->scrIdx * 12 >= x->scriptLen) CALL_OSREPORT(str(k, S_LOG_SCRIPT), 9999, e->frame, 0, 0);
            }
        }
#endif
        if (p1p) sbPadRead(port, &e->pad, e->build);
        SbPad* pad = &e->pad;
        int zUp = (pad->held & BTN_Z) && (pad->pressed & BTN_DUP);
        int zDown = (pad->held & BTN_Z) && (pad->pressed & BTN_DDOWN);

        // ── Memory card: run the current job; start queued ones when idle ──
        if (!stepCard(e, k, d, yp, x)) {
            if (!e->started) { e->started = 1; startCard(e, OP_LOADWORK, 0, k, d, yp, x); if (e->op == OP_NONE) { copyWords(d, yp + x->starterOff, DOC_SIZE); e->ready = 1; } }
            else if (e->qSlot) { int s = e->qSlot; e->qSlot = 0; startCard(e, OP_SAVE, s, k, d, yp, x); }
            else if (e->qWork) { e->qWork = 0; startCard(e, OP_SAVE, 0, k, d, yp, x); }
            else if (e->qLoad) { int s = e->qLoad; e->qLoad = 0; startCard(e, OP_LOAD, s, k, d, yp, x); }
            else if (e->qExport) {
                int slot = e->qExport - 1;
                e->qExport = 0;
                int bad = validate(e, d, t, k);
                if (bad == 1) message(e, 1, S_NOEXPORT, 0, 0, 0);
                if (bad) e->msgT = 420;
                else startRead(e, k, slot < NXSLOT ? slot : 0);
            }
        }
        if (e->msgT > 0 && --e->msgT == 0) { e->msgId[0] = -1; e->msgId[1] = -1; e->dirty = 1; }
        if (e->ready == 1) { e->ready = 2; e->wantBuild = 1; CALL_OSREPORT(str(k, S_LOG_READY), e->frame, e->loaded, (int)e->text, 0); }

        // ── Mode switches ──
        if (e->wantBuild == 2) {                       // New: back to the starter doc
            copyWords(d, yp + x->starterOff, DOC_SIZE);
            message(e, 0, S_STARTER, 0, 0, 180);
            e->wantBuild = 0;
        }
        if (!e->build && e->ready && p1p && (zUp || e->wantBuild == 1)) {
            if (zUp) e->wantBuild = 1;
            if (allCanFreeze()) {
                for (char* f = firstFighter(); f; f = nextGObj(f)) { char* fp = userData(f); if (fp) sbFreezeEnter(f, fp, k->zero); }
                e->build = 1; e->ui = UI_EDIT; e->wantBuild = 0; e->sel = -1; e->psel = -1; e->osel = -1; e->drag = 0;
                e->cx = *(float*)(p1p + FP_POS_X); e->cy = *(float*)(p1p + FP_POS_Y) + k->five + k->five;
                if (e->msgId[0] == S_WAIT) e->msgId[0] = -1;
                CALL_OSREPORT(str(k, S_LOG_MODE), 1, e->frame, e->ui, d->shapeCount);
            } else if (e->msgId[0] != S_WAIT) message(e, 0, S_WAIT, 0, 0, 0);
            e->dirty = 1;
            char* ps = (char*)PAD_GAME + PAD_STRIDE * port;
            *(u32*)(ps + PS_BUTTON) = 0;              // the combo itself never reaches the fighter
        } else if (e->build && zUp && e->ui != UI_NAME) {
            if (e->ui == UI_HANDLE) { float* p = handlePtr(d, e->handle); for (int i = 0; i < (e->handle >= H_BLAST ? 4 : 2); i++) p[i] = e->hb[i]; }
            e->build = 0; e->ui = UI_EDIT; e->sel = -1; e->psel = -1; e->osel = -1; e->drag = 0;
            e->titleT0 = e->frame;                    // title card; behaviours start from their base pose
            zeroWords(st->crum, sizeof(st->crum));
            fighterHold(e, k, 1, d);
            st->headSum = 0;                          // re-apply the doc's camera range (Build widened it)
            e->qWork = 1;                             // autosave
            e->dirty = 1;
            CALL_OSREPORT(str(k, S_LOG_MODE), 0, e->frame, e->ui, d->shapeCount);
            CALL_OSREPORT(str(k, S_LOG_HASH), docHash((u8*)d), d->shapeCount, (int)d->name, e->frame);
        } else if (e->build && zDown && e->ui != UI_NAME) {
            if (e->ui == UI_MENU) e->ui = UI_EDIT; else if (e->ui == UI_EDIT) menuOpen(e, MN_MAIN);
            e->dirty = 1;
        } else if (e->build && !(pad->held & BTN_Z && pad->pressed & (BTN_DUP | BTN_DDOWN))) {
            int busy = e->op == OP_LOAD || e->op == OP_LOADWORK;
            if (!busy) {
                if (e->ui == UI_EDIT) uiEdit(e, d, t, k);
                else if (e->ui == UI_MENU) uiMenu(e, d, k, t);
                else if (e->ui == UI_NAME) uiName(e, d, k);
                else if (e->ui == UI_BEHAV) uiBehav(e, d, t, k);
                else if (e->ui == UI_DEPTH) uiDepth(e, d, k);
                else if (e->ui == UI_POLY) uiPoly(e, d, t, k);
                else uiHandle(e, d, t, k);
            }
        }
    }

    int np;
    int n = docStep(t, d, st, &np);
    int mus0 = sx->musicNow;
    musicStep(TBP(t), d, sx, load);
    if (mus0 != sx->musicNow)
        CALL_OSREPORT(str(k, S_LOG_MUSIC), sx->musicNow, TBP(t)->bgm[sx->musicNow], *(int*)(STAGE_INFO + 0x98), e->frame);
    if (e->build) {
        // Build: the camera may roam the whole blast zone
        float* si = (float*)STAGE_INFO;
        si[0] = d->blast[0]; si[1] = d->blast[1]; si[2] = d->blast[2]; si[3] = d->blast[3];
    }
    // Phase 5 behaviours: run in Play mode only (phase = frames since the switch to Play); Build mode shows every
    // shape at its base pose.
    if (!load && !e->build) { e->phase = e->frame - e->titleT0; behavStep(t, d, st, n); }
    else if (!load) e->phase = -1;
    layout(gobj, t, d, n, st, sx, np, e->phase);
    if (load) {
        ((void (*)(char*))FN_UPDATE_MAPCOLL)(gobj);   // so fighters spawn onto the laid-out shapes; twice so
        ((void (*)(char*))FN_UPDATE_MAPCOLL)(gobj);   // no line sweeps across a spawn (canvas.c)
        return 0;
    }
    st->frame++;

    // ── After layout: selection pulse, markers, parked fighters, text ──
    char* root = jointOf(gobj, 0);
    char* mk[NMARK];
    char* j = root ? child(root) : 0;
    for (int i = 0; j && i < NSHAPE + 1 + NBG; i++) j = next(j);
    char* prop0 = j;
    for (int i = 0; j && i < NPROP; i++) j = next(j);
    char* polyJ0 = j;
    for (int i = 0; j && i < NPOLY; i++) j = next(j);
    for (int i = 0; j && i < DOC_MAX_OBJ; i++, j = next(j)) {      // object anchors: shown in Build only
        int on = e->build && i < d->objCount;
        showJObj(j, on);
        if (!on) continue;
        int fl = d->obj[i].kind == OBJ_FLIPPER, hi = i == e->osel && (e->frame & 16);
        tintJObj(j, hi ? 255 : fl ? 255 : 90, hi ? 255 : fl ? 140 : 220, hi ? 255 : fl ? 40 : 110);
    }
    for (int i = 0; i < NMARK; i++) { mk[i] = j; if (j) j = next(j); }
    // Selected prop blinks (its parts hidden 8 of every 32 frames); the last blinked slot is shown again first.
    if (e->pblink >= 0 && e->pblink < np) {
        char* ps = prop0;
        for (int i = 0; ps && i < e->pblink; i++) ps = next(ps);
        propParts(ps, TBP(t), d->props[e->pblink].kind, 1);
    }
    e->pblink = -1;
    if (e->build && e->psel >= 0 && e->psel < np && (e->frame & 31) >= 24) {
        char* ps = prop0;
        for (int i = 0; ps && i < e->psel; i++) ps = next(ps);
        propParts(ps, TBP(t), d->props[e->psel].kind, 0);
        e->pblink = e->psel;
    }
    lightStep(d, sx);
    titleStep(t, d, sx, e->canvas, e->build ? -1 : e->frame - e->titleT0);
    if (e->build && e->sel >= 0 && e->sel < n && root) {
        DocShape* sh = &d->shapes[e->sel];
        char* slot = child(root);
        for (int i = 0; slot && i < e->sel; i++) slot = next(slot);
        char* dobj = slot ? *(char**)(slot + 0x18) : 0;
        for (int i = 0; dobj && i < sh->kind; i++) dobj = *(char**)(dobj + 0x04);
        if (sh->kind == KIND_POLY) {                   // a polygon is drawn by its pool slot
            char* pj = polyJ0;
            for (int i = 0; pj && i < SHAPE_POLY(sh); i++) pj = next(pj);
            dobj = pj ? *(char**)(pj + 0x18) : 0;
        }
        char* mobj = dobj ? *(char**)(dobj + 0x08) : 0;
        u8* mat = mobj ? *(u8**)(mobj + 0x0C) : 0;
        if (mat) {
            int ph = e->frame & 31, amt = ph < 16 ? ph : 31 - ph;      // 0..15..0
            u8 c[3] = { sh->r, sh->g, sh->b };
            for (int i = 0; i < 3; i++) {
                int v = c[i] + (255 - c[i]) * amt / 18 - (amt > 12 ? 40 : 0);
                if (v < 0) v = 0;
                mat[4 + i] = (u8)v; mat[i] = (u8)(v * 3 / 4);
            }
        }
    }
    for (int i = 0; i < NMARK; i++) if (mk[i]) { showJObj(mk[i], 0); if (i < NMCOL) tintJObj(mk[i], k->mcol[i][0], k->mcol[i][1], k->mcol[i][2]); }
    if (e->build) {
        int z = (e->pad.held & BTN_Z) != 0;
        float gx = z ? roundGrid(e->cx, k, t->magic) : e->cx, gy = z ? roundGrid(e->cy, k, t->magic) : e->cy;
        float arm = k->crossLen;
        setMarker(mk[MK_CROSS_H], gx, gy, arm + arm, k->bar, k->markZ + k->one, k);
        setMarker(mk[MK_CROSS_V], gx, gy, k->bar, arm + arm, k->markZ + k->one, k);
        if (z) { tintJObj(mk[MK_CROSS_H], 255, 220, 60); tintJObj(mk[MK_CROSS_V], 255, 220, 60); }
        for (int i = 0; i < 4; i++)
            setMarker(mk[MK_SPAWN0 + i], d->spawn[i][0], d->spawn[i][1] + k->dot * k->half, k->dot, k->dot, k->markZ, k);
        setMarker(mk[MK_RESPAWN], d->respawn[0], d->respawn[1], k->dot, k->dot, k->markZ, k);
        rectMarkers(mk, MK_CAM, d->camera, k);
        rectMarkers(mk, MK_BLAST, d->blast, k);
        if (e->ui == UI_POLY && e->pn > 0) {           // placed edges white; the rubber band green (finish),
            for (int i = 0; i + 1 < e->pn; i++)          // yellow (a valid point) or red (crossing)
                setBar(mk[MK_EDGE0 + i], e->pts[i][0], e->pts[i][1], e->pts[i + 1][0], e->pts[i + 1][1], k, 255, 255, 255);
            float tx = e->psnap ? e->pts[0][0] : gx, ty = e->psnap ? e->pts[0][1] : gy;
            int ok = e->psnap ? polyCloseOk(e, k) : e->pn < POLY_MAXV && polyPointOk(e, gx, gy, k);
            setBar(mk[MK_EDGE0 + POLY_MAXV - 1], e->pts[e->pn - 1][0], e->pts[e->pn - 1][1], tx, ty, k,
                   ok ? (e->psnap ? 80 : 255) : 255, ok ? (e->psnap ? 230 : 220) : 70, ok ? (e->psnap ? 100 : 60) : 70);
            float dsz = e->pn >= 3 ? k->dot + k->dot * k->half : k->dot;
            setMarker(mk[MK_PSTART], e->pts[0][0], e->pts[0][1], dsz, dsz, k->markZ + k->one, k);
            tintJObj(mk[MK_PSTART], e->pn >= 3 ? 80 : 255, e->pn >= 3 ? 230 : 255, e->pn >= 3 ? 100 : 255);
        }
        fighterHold(e, k, 0, d);
    }
    if (((e->pad.held & BTN_Z) != 0) != e->zShown) e->dirty = 1;     // the hint grid swaps to the Z combos
    if (e->dirty || (e->frame % 30) == 0) { redraw(e, d, k, t); e->dirty = 0; }
    return 0;
}

// ── Out-of-line helpers (see NI) ──

NI const char* str(const SbK* k, int id)
{ return sbStr((const char*)k + sizeof(SbK), id); }

NI void message(Ed* e, int line, int id, int a, int b, int frames)
{
    e->msgId[line] = id; e->msgA[line] = a; e->msgB[line] = b;
    if (line == 0) { e->msgId[1] = -1; e->msgT = frames; }
    e->dirty = 1;
}

NI float roundGrid(float v, const SbK* k, double magic)
{
    float q = v * k->inv5;
    int n = (int)(q < k->zero ? q - k->half : q + k->half);
    return i2f(n, magic) * k->five;
}

NI void copyWords(void* dst, const void* src, u32 bytes)
{
    u32* d = (u32*)dst;
    const u32* s = (const u32*)src;
    for (u32 i = 0; i < bytes / 4; i++) { u32 v = s[i]; __asm__("" : "+r"(v)); d[i] = v; }
}

NI void zeroWords(void* dst, u32 bytes)
{
    u32* d = (u32*)dst;
    for (u32 i = 0; i < bytes / 4; i++) { u32 z = 0; __asm__("" : "+r"(z)); d[i] = z; }
}

NI void setMarker(char* j, float x, float y, float w, float h, float z, const SbK* k)
{
    if (!j) return;
    setShapeMtx(j, k->one, k->zero, w, h, x, y, z, k->one, k->zero);
    showJObj(j, 1);
}

NI void rectMarkers(char** mk, int base, float* r, const SbK* k)
{
    float cx = (r[0] + r[1]) * k->half, cy = (r[2] + r[3]) * k->half;
    float w = r[1] - r[0], h = r[2] - r[3];
    setMarker(mk[base + 0], cx, r[2], w, k->bar, k->markZ, k);
    setMarker(mk[base + 1], cx, r[3], w, k->bar, k->markZ, k);
    setMarker(mk[base + 2], r[0], cy, k->bar, h, k->markZ, k);
    setMarker(mk[base + 3], r[1], cy, k->bar, h, k->markZ, k);
}

NI int tintIndex(DocShape* sh, const SbK* k)
{
    for (int i = 0; i < 8; i++)
        if (sh->r == k->tints[i][0] && sh->g == k->tints[i][1] && sh->b == k->tints[i][2]) return i;
    return -1;
}

NI int lightIndex(StageDoc* d, const SbK* k)
{
    for (int i = 0; i < 8; i++)
        if (d->tint[0] == k->lights[i][0] && d->tint[1] == k->lights[i][1] && d->tint[2] == k->lights[i][2]) return i;
    return (d->tint[0] | d->tint[1] | d->tint[2]) ? -1 : 0;     // 0,0,0 = no tint = day
}

NI int hitShape(StageDoc* d, DocShape* sh, float px, float py, Tb* t, const SbK* k)
{
    fnf fsin = (fnf)FN_SINF, fcos = (fnf)FN_COSF;
    float w = sh->w, h = sh->h;
    int r16 = sh->rot;
    if (sh->kind == KIND_WEDGE && (sh->flags & SHAPE_MIRROR)) { r16 -= 16384; float tmp = w; w = h; h = tmp; }
    float a = i2f(r16, t->magic) * t->rotK;
    float c = fcos(a), s = fsin(a);
    float dx = px - sh->x, dy = py - sh->y;
    float lx = c * dx + s * dy, ly = -s * dx + c * dy;           // shape-local (unscaled)
    float mw = w < k->dot ? k->dot : w, mh = h < k->dot ? k->dot : h;
    float u = lx / mw, v = ly / mh;
    float hf = k->half;
    if (u < -hf || u > hf || v < -hf || v > hf) return 0;
    if (sh->kind == KIND_CIRCLE) return u * u + v * v <= hf * hf;
    if (sh->kind == KIND_WEDGE) return v <= u + k->dot / mh;    // below the slope (plus a little)
    if (sh->kind == KIND_POLY) {                                  // even-odd test against its points
        DocPoly* P = &d->poly[SHAPE_POLY(sh)];
        int pn = P->n > POLY_MAXV ? POLY_MAXV : P->n, in = 0;
        float un = t->inv256 * t->inv256 * (k->one + k->one + k->one + k->one);
        for (int i = 0, j = pn - 1; i < pn; j = i++) {
            float xi = i2f(P->v[i][0], t->magic) * un, yi = i2f(P->v[i][1], t->magic) * un;
            float xj = i2f(P->v[j][0], t->magic) * un, yj = i2f(P->v[j][1], t->magic) * un;
            if ((yi > v) != (yj > v) && u < (xj - xi) * (v - yi) / (yj - yi) + xi) in = !in;
        }
        return in;
    }
    return 1;
}

NI int hitProp(DocProp* pr, float px, float py, Tb* t, const SbK* k)
{
    if (pr->kind >= NPKIND) return 0;
    fnf fsin = (fnf)FN_SINF, fcos = (fnf)FN_COSF;
    float* b = TBP(t)->box[pr->kind];
    float sc = pr->scale;
    float a = i2f(pr->rot, t->magic) * t->rotK;
    float c = fcos(a), s = fsin(a);
    float dx = px - pr->x, dy = py - pr->y;
    float lx = (c * dx + s * dy) / sc - b[0], ly = (-s * dx + c * dy) / sc - b[1];
    float hw = b[2] * k->half, hh = b[3] * k->half;
    return lx >= -hw && lx <= hw && ly >= -hh && ly <= hh;
}

NI u32 docHash(const u8* p)
{
    u32 h = 0x811C9DC5u;
    for (int i = 0; i < DOC_SIZE; i++) h = (h ^ p[i]) * 0x01000193u;
    return h;
}

NI float* handlePtr(StageDoc* d, int h)
{
    if (h <= H_SPAWN3) return d->spawn[h];
    if (h == H_RESPAWN) return d->respawn;
    return h == H_BLAST ? d->blast : d->camera;
}

NI int navDir(Ed* e, const SbK* k, int horizontal)
{
    SbPad* p = &e->pad;
    u32 up = horizontal ? BTN_DRIGHT : BTN_DUP, dn = horizontal ? BTN_DLEFT : BTN_DDOWN;
    if (p->pressed & up) return horizontal ? 1 : -1;
    if (p->pressed & dn) return horizontal ? -1 : 1;
    int v = horizontal ? p->sx : p->sy;
    if (v > -50 && v < 50) { if (!horizontal) e->navHold = 0; else e->cHold = 0; return 0; }
    u8* hold = horizontal ? &e->cHold : &e->navHold;
    int fire = *hold == 0 || (*hold > 18 && (*hold & 3) == 0);
    if (*hold < 255) (*hold)++;
    if (!fire) return 0;
    return horizontal ? (v > 0 ? 1 : -1) : (v > 0 ? -1 : 1);
}

NI void moveCursor(Ed* e, const SbK* k, Tb* t, StageDoc* d, int clampBlast)
{
    float v[2];
    s8 raw[2] = { e->pad.sx, e->pad.sy };
    for (int i = 0; i < 2; i++) {
        int r = raw[i];
        int a = r < 0 ? -r : r;
        if (a < 12) { v[i] = k->zero; continue; }
        float f = i2f(r, t->magic) * k->inv80;
        float af = f < k->zero ? -f : f;
        v[i] = f * af * k->curK;
    }
    e->cx += v[0]; e->cy += v[1];
    float hi = i2f(opaque(MAX_COORD), t->magic), lo = -hi;
    float l = lo, r = hi, b = lo, tp = hi;
    if (clampBlast) { l = d->blast[0] - k->margin; r = d->blast[1] + k->margin; tp = d->blast[2] + k->margin; b = d->blast[3] - k->margin; }
    e->cx = clampNaN(e->cx, l, r);
    e->cy = clampNaN(e->cy, b, tp);
}

NI void startCard(Ed* e, int op, int slot, const SbK* k, StageDoc* d, char* yp, TbX* x)
{
    (void)yp; (void)x;
    u32 size = CARD_DOC;
    e->work = sbAlloc(CARD_WORK_SIZE);
    char* name = e->fname;
    if (op == OP_LOADWORK || (op == OP_SAVE && slot == 0)) {
        const char* w = str(k, S_WORK);
        int i = 0;
        for (; w[i]; i++) name[i] = w[i];
        name[i] = 0;
    } else if (op == OP_SAVE || op == OP_LOAD) {
        const char* f = str(k, S_SLOTF);                // "SB SLOT%d"
        int i = 0;
        for (; f[i] != '%'; i++) name[i] = f[i];
        name[i++] = (char)('0' + slot);
        name[i] = 0;
    } else {                                           // "SBX " + the doc name (letters, digits, spaces)
        name[0] = 'S'; name[1] = 'B'; name[2] = 'X'; name[3] = ' ';
        int n = 4;
        for (int i = 0; i < NAME_MAX && d->name[i]; i++) {
            char ch = d->name[i];
            if ((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') || ch == ' ') name[n++] = ch;
        }
        while (n > 4 && name[n - 1] == ' ') n--;
        if (n == 4) { const char* dn = str(k, S_DEFNAME); for (int i = 0; dn[i]; i++) name[n++] = dn[i]; }
        const char* tg = str(k, S_SLTAGS) + 4 * e->xslot;      // "SBX <name> GrXx": one file per target slot
        name[n++] = ' ';
        for (int i = 0; i < 4; i++) name[n++] = tg[i];
        name[n] = 0;
        size = (16 + e->xlen + DOC_SIZE + CARD_SECTOR - 1) & ~(CARD_SECTOR - 1);
    }
    e->big = 0;
    e->buf = sbAlloc(op == OP_EXPORT ? size : CARD_DOC);
    if (!e->work || !e->buf) {
        sbFree(e->work); sbFree(e->buf); sbFree(e->pack); e->work = 0; e->buf = 0; e->pack = 0;
        message(e, 0, S_NOMEM, 0, 0, 240);
        return;
    }
    if (op == OP_SAVE) {
        copyWords(e->buf, d, DOC_SIZE);
        zeroWords(e->buf + DOC_SIZE, CARD_DOC - DOC_SIZE);
    } else if (op == OP_EXPORT) {
        // SBX1 container: magic, xdelta length, doc length, slot ('GrMc' ...), xdelta (marker run = doc), doc;
        // zero pad. The template comes from the pack read off the disc (startRead); freed once copied.
        char* b = e->buf;
        u32* hw = (u32*)b;
        const u8* tg = (const u8*)str(k, S_SLTAGS) + 4 * e->xslot;
        hw[0] = 0x53425831u; hw[1] = e->xlen; hw[2] = DOC_SIZE;
        hw[3] = ((u32)tg[0] << 24) | ((u32)tg[1] << 16) | ((u32)tg[2] << 8) | tg[3];
        // (byte copies: the template offset, length and marker offset need not be word multiples)
        for (u32 i = 0; i < e->xlen; i++) b[16 + i] = e->pack[e->xoff + i];
        for (int i = 0; i < DOC_SIZE; i++) b[16 + e->xmark + i] = ((char*)d)[i];
        u32 docAt = 16 + e->xlen;
        for (int i = 0; i < DOC_SIZE; i++) b[docAt + i] = ((char*)d)[i];
        for (u32 i = docAt + DOC_SIZE; i < size; i++) b[i] = 0;
        sbFree(e->pack); e->pack = 0;
        e->big = b;
        CALL_OSREPORT(str(k, S_LOG_EXPORT), (int)name, (int)e->xlen, (int)size, 0);
    }
    e->op = (u8)op; e->opSlot = (u8)slot;
    sbCardStart(&e->card, op == OP_SAVE || op == OP_EXPORT ? 1 : 2, 0, e->work, e->buf, size, CARD_DOC);
    int mid = op == OP_EXPORT ? S_EXPORTING : op == OP_SAVE ? S_SAVING : S_LOADING;
    message(e, 0, mid, (int)name, 0, 0);
}

NI void startRead(Ed* e, const SbK* k, int slot)
{
    char* fi = (char*)e->dvd;
    e->xslot = (u8)slot;
    int ent = ((int (*)(const char*))FN_DVD_PATH2ENTRY)(str(k, S_PACK));
    if (ent < 0 || !((int (*)(int, char*))FN_DVD_FASTOPEN)(ent, fi)) { message(e, 0, S_NOPACK, 0, 0, 300); return; }
    e->packLen = *(s32*)(fi + DVDFI_LENGTH);
    u32 len = ((u32)e->packLen + 31) & ~31u;
    e->pack = sbAlloc(len);
    if (!e->pack) { message(e, 0, S_NOMEM, 0, 0, 240); return; }
    ((void (*)(char*, u32))FN_DCINVALIDATE)(e->pack, len);
    ((int (*)(char*, char*, u32, u32, void*, int))FN_DVD_READASYNC)(fi, e->pack, len, 0, 0, 2);
    e->op = OP_READ; e->dvdT = 0;
    message(e, 0, S_READING, 0, 0, 0);
}

NI void endRead(Ed* e, const SbK* k, StageDoc* d, char* yp, TbX* x, int st)
{
    char* fi = (char*)e->dvd;
    ((int (*)(char*))FN_DVD_CLOSE)(fi);
    CALL_OSREPORT(str(k, S_LOG_DVD), e->xslot, st, e->packLen, e->dvdT);
    e->op = OP_NONE;
    u32* h = (u32*)e->pack;
    ((void (*)(char*, u32))FN_DCINVALIDATE)(e->pack, ((u32)e->packLen + 31) & ~31u);
    const u8* tg = (const u8*)str(k, S_SLTAGS) + 4 * e->xslot;
    u32 want = ((u32)tg[0] << 24) | ((u32)tg[1] << 16) | ((u32)tg[2] << 8) | tg[3];
    int found = 0;
    if (st == 0 && h[1] == PACK_MAGIC)
        for (u32 i = 0; i < h[2] && i < 8; i++) {
            u32* en = h + 4 + 4 * i;
            if (en[0] == want && en[1] + en[2] <= (u32)e->packLen && en[3] + DOC_SIZE <= en[2]) {
                e->xoff = en[1]; e->xlen = en[2]; e->xmark = en[3]; found = 1;
            }
        }
    if (!found) { sbFree(e->pack); e->pack = 0; message(e, 0, S_NOPACK, st, 0, 300); return; }
    startCard(e, OP_EXPORT, 0, k, d, yp, x);
}
