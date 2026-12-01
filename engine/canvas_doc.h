// StageDoc v1 as the Canvas blob sees it (C mirror of stagebuilder/stagedoc.py, which is the
// reference: it packs / unpacks / validates docs and checks the DOC_OFF_* values below).
// 4096 bytes, big-endian like everything on the GameCube, 32-byte aligned inside yakumono_param.
#ifndef CANVAS_DOC_H
#define CANVAS_DOC_H
#include "stagekit.h"

#define DOC_SIZE          4096
#define DOC_MAGIC         0x53544731u     // 'STG1'
#define DOC_VERSION       1
#define DOC_MAX_SHAPES    48
#define DOC_MAX_PROPS     32
#define DOC_MAX_ITEMS     8
#define DOC_SHAPE_SIZE    28
#define DOC_PROP_SIZE     20
#define DOC_BEHAV_SIZE    12

#define DOC_OFF_NAME         0x006
#define DOC_OFF_BACKGROUND   0x01E
#define DOC_OFF_MUSIC        0x01F
#define DOC_OFF_TINT         0x020
#define DOC_OFF_BLAST        0x024
#define DOC_OFF_CAMERA       0x034
#define DOC_OFF_SPAWN        0x044
#define DOC_OFF_RESPAWN      0x064
#define DOC_OFF_ITEMS        0x06C
#define DOC_OFF_SHAPE_COUNT  0x0AC
#define DOC_OFF_PROP_COUNT   0x0AD
#define DOC_OFF_ITEM_COUNT   0x0AE
#define DOC_OFF_SHAPES       0x0B0
#define DOC_OFF_PROPS        0x5F0
#define DOC_OFF_BEHAV        0x870
#define DOC_OFF_POLY         0xAB0
#define DOC_OFF_OBJ          0xC10
#define DOC_OFF_OBJ_COUNT    0x023

enum { KIND_BOX, KIND_WEDGE, KIND_CIRCLE, KIND_SLAB, NKIND };
// Polygons: a shape of kind KIND_POLY draws and collides as pool entry (flags >> 4) & 7 (DocPoly: its points
// in shape-local units, scaled by w x h like every kind's unit mesh); Canvas.cs NPOLY / MAXV.
#define KIND_POLY     4
#define DOC_MAX_POLY  8
#define POLY_MAXV     10
#define POLY_UNIT     16384                 // DocPoly.v: 16384 = 1 (w or h)
#define SHAPE_POLY(sh) (((sh)->flags >> 4) & 7)
enum { SOLID_DECO, SOLID_SOLID, SOLID_PLATFORM };
// Prop kinds (stagedoc.PROP_KINDS; meshes and collision boxes: Canvas.cs PropKinds). Rock, crate, pipe and
// column may be solid (DocProp.solid = 1: a collision box); the others are always decoration.
enum { PROP_TREE, PROP_BUSH, PROP_ROCK, PROP_CRATE, PROP_PIPE, PROP_COLUMN, PROP_FLAG, PROP_TORCH, NPKIND };
#define SHAPE_LEDGES  0x01
#define SHAPE_MIRROR  0x02
// Phase 5 per-shape behaviours (DocBehav, one per shape slot, in v1's formerly reserved bytes: a zeroed
// record = none, so Phase 1-4 docs load unchanged). period 0 = the default (TbB / builder defaults).
//   move     oscillates between its position and (x + a, y + b): offset = (a, b) (1 - cos(2 pi t / period)) / 2
//   spin     turns once per period frames, counter-clockwise (BHF_CW: clockwise)
//   crumble  falls away after fighters have stood on it for TbB.crumbleFrames, back TbB.regrowFrames later
//   bounce   grounded fighters on it are launched up at a units/frame (0 = TbB.bounceDef)
//   conveyor grounded fighters on it move along its top at a units/frame (+ = the shape's +x direction)
//   breakable a fighter's attack (an active hitbox touching it) breaks it; back period frames later
//            (0 = REGROW_FRAMES), once no fighter is in its space
enum { BH_NONE, BH_MOVE, BH_SPIN, BH_CRUMBLE, BH_BOUNCE, BH_CONVEYOR, BH_BREAK, NBH };
// Objects (vanilla game objects at a point; canvas_core.h objStep spawns them in play): a permanent flipper
// (the game's stage-fixed flipper, anchored to the object's joint) or an item spawner (a common item, ItemKind
// 0..0x22, made again period frames after it is taken, knocked away or gone; 0 = 600).
#define DOC_MAX_OBJ   12
enum { OBJ_FLIPPER, OBJ_ITEM, NOBJK };
#define NITEMK        0x23
#define BHF_CW        0x01
// Depth (both in v1's formerly reserved bytes, so older docs load unchanged): z moves the mesh towards the
// camera (+) or into the background (-); depth stretches it along z. Collision is 2D and ignores both.
#define DEPTH_DEFAULT 4                     // DocShape.depth 0 = 4 steps = 20 units (Canvas.cs ZH = 10)
#define PDEPTH_ONE    8                     // DocProp.depth 0 = 8 eighths = 1x

typedef struct {
    u8 kind, solidity, texture, flags;      // +00
    float x, y, w, h;                       // +04 centre, size
    short rot;                              // +14 1/65536 turn, counter-clockwise
    u8 r, g, b, uvscale;                    // +16 tint; world units per texture repeat (0 = default)
    u8 depth;                               // +1A mesh depth in 5-unit steps (0 = the default 20 units)
    s8 z;                                   // +1B centre z in 5-unit steps (+ = towards the camera)
} DocShape;                                 // 0x1C

typedef struct {
    u8 kind, solid;                         // +00 PROP_*; 1 = solid (solid-capable kinds only)
    u8 depth;                               // +02 mesh depth stretch in eighths (0 = 1x)
    s8 z;                                   // +03 centre z in 5-unit steps (+ = towards the camera)
    float x, y, scale;                      // +04 base centre; uniform scale (1 = the mesh's size)
    short rot, pad2;                        // +10 1/65536 turn, counter-clockwise
} DocProp;                                  // 0x14

typedef struct {
    u8 kind, item;                          // +00 OBJ_*; item spawner: ItemKind
    u16 period;                             // +02 respawn frames (0 = 600)
    float x, y;                             // +04
} DocObj;                                   // 0x0C

typedef struct {
    u8 n, pad[3];                           // +00 points (3..POLY_MAXV; any order: the engine makes it clockwise)
    short v[POLY_MAXV][2];                  // +04 x, y in POLY_UNIT per w, h, around the shape's centre
} DocPoly;                                  // 0x2C

typedef struct {
    u8 type, flags;                         // +00 BH_*; BHF_*
    u16 period;                             // +02 frames (move, spin)
    float a, b;                             // +04 move dx, dy; bounce / conveyor speed
} DocBehav;                                 // 0x0C

typedef struct {
    u32 magic;                              // 0x000 'STG1'
    u16 version;                            // 0x004
    char name[24];                          // 0x006
    u8 background, music;                   // 0x01E music: index into TbP.bgm (0 = the stage's own)
    u8 tint[3], objCount;                   // 0x020 light tint (0,0,0 = none, like 255,255,255); objects
    float blast[4];                         // 0x024 left, right, top, bottom
    float camera[4];                        // 0x034 left, right, top, bottom
    float spawn[4][2];                      // 0x044
    float respawn[2];                       // 0x064
    float items[DOC_MAX_ITEMS][2];          // 0x06C
    u8 shapeCount, propCount, itemCount, padAF;   // 0x0AC
    DocShape shapes[DOC_MAX_SHAPES];        // 0x0B0
    DocProp props[DOC_MAX_PROPS];           // 0x5F0
    DocBehav behav[DOC_MAX_SHAPES];         // 0x870 Phase 5: shape s's behaviour
    DocPoly poly[DOC_MAX_POLY];             // 0xAB0 polygon pool (an entry is in use while a shape names it)
    DocObj obj[DOC_MAX_OBJ];                // 0xC10 objects
    u8 reserved[DOC_SIZE - 0xCA0];          // 0xCA0
} StageDoc;

#define DOC_CHECK(f, off) _Static_assert(__builtin_offsetof(StageDoc, f) == (off), #f)
DOC_CHECK(name, DOC_OFF_NAME);
DOC_CHECK(background, DOC_OFF_BACKGROUND);
DOC_CHECK(music, DOC_OFF_MUSIC);
DOC_CHECK(tint, DOC_OFF_TINT);
DOC_CHECK(blast, DOC_OFF_BLAST);
DOC_CHECK(camera, DOC_OFF_CAMERA);
DOC_CHECK(spawn, DOC_OFF_SPAWN);
DOC_CHECK(respawn, DOC_OFF_RESPAWN);
DOC_CHECK(items, DOC_OFF_ITEMS);
DOC_CHECK(shapeCount, DOC_OFF_SHAPE_COUNT);
DOC_CHECK(propCount, DOC_OFF_PROP_COUNT);
DOC_CHECK(itemCount, DOC_OFF_ITEM_COUNT);
DOC_CHECK(shapes, DOC_OFF_SHAPES);
DOC_CHECK(props, DOC_OFF_PROPS);
DOC_CHECK(behav, DOC_OFF_BEHAV);
DOC_CHECK(poly, DOC_OFF_POLY);
DOC_CHECK(obj, DOC_OFF_OBJ);
DOC_CHECK(objCount, DOC_OFF_OBJ_COUNT);
_Static_assert(sizeof(DocObj) == 0x0C, "DocObj");
_Static_assert(sizeof(DocPoly) == 0x2C, "DocPoly");
_Static_assert(sizeof(DocBehav) == DOC_BEHAV_SIZE, "DocBehav");
_Static_assert(sizeof(DocShape) == DOC_SHAPE_SIZE, "DocShape");
_Static_assert(sizeof(DocProp) == DOC_PROP_SIZE, "DocProp");
_Static_assert(sizeof(StageDoc) == DOC_SIZE, "StageDoc");

#endif
