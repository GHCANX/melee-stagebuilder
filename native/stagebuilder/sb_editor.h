#ifndef SB_EDITOR_H
#define SB_EDITOR_H

#include "gr_stagebuilder.h"

/*
 * Native in-game Stage Builder editor for Melee Unlocked (Linux & Windows).
 *
 * Replaces the console/ISO edition's PowerPC in-match editor (engine/builder.c)
 * with portable, rollback-safe C that runs directly inside Melee Unlocked's
 * Source Port and saves standard StageDoc JSON files directly to disk.
 */

#define SB_ED_MAX_SHAPES  64u
#define SB_ED_MAX_PROPS   32u
#define SB_ED_MAX_OBJECTS 32u
#define SB_ED_UNDO_DEPTH  16u

/* Controller button bits (matches GameCube / Melee HSD_BUTTON_* masks). */
#define SB_BTN_DLEFT  (1u << 0)
#define SB_BTN_DRIGHT (1u << 1)
#define SB_BTN_DDOWN  (1u << 2)
#define SB_BTN_DUP    (1u << 3)
#define SB_BTN_Z      (1u << 4)
#define SB_BTN_R      (1u << 5)
#define SB_BTN_L      (1u << 6)
#define SB_BTN_A      (1u << 8)
#define SB_BTN_B      (1u << 9)
#define SB_BTN_X      (1u << 10)
#define SB_BTN_Y      (1u << 11)
#define SB_BTN_START  (1u << 12)

typedef enum SbEditorTool {
    SB_TOOL_BOX = 0,
    SB_TOOL_WEDGE = 1,
    SB_TOOL_CIRCLE = 2,
    SB_TOOL_SLAB = 3,
    SB_TOOL_PROP = 4,
    SB_TOOL_FLIPPER = 5,
    SB_TOOL_ITEM_SPAWNER = 6,
    SB_TOOL_COUNT = 7,
} SbEditorTool;

typedef struct SbEdShape {
    uint8_t  kind;       /* 0 box, 1 wedge, 2 circle, 3 slab */
    uint8_t  solidity;   /* 0 deco, 1 solid, 2 platform */
    uint8_t  texture;    /* 0..15 */
    uint8_t  flags;      /* bit0 ledges, bit1 mirror */
    float    x, y, w, h;
    float    rot_deg;
    uint8_t  behav_kind; /* SbBehaviourKind */
    uint8_t  behav_cw;
    uint16_t behav_period;
    float    behav_a;    /* dx / power / speed */
    float    behav_b;    /* dy */
} SbEdShape;

typedef struct SbEdProp {
    uint8_t kind;        /* 0..7 */
    uint8_t solid;
    uint16_t pad;
    float   x, y, scale, rot_deg;
} SbEdProp;

typedef struct SbEdObject {
    uint8_t  kind;       /* 0 flipper, 1 item */
    uint8_t  item_kind;  /* 0..34 */
    uint16_t period;     /* frames */
    float    x, y;
} SbEdObject;

typedef struct SbEdDoc {
    char       name[24];
    float      spawns[4][2];
    float      respawn[2];
    float      camera[4]; /* left, right, top, bottom */
    float      blast[4];
    uint16_t   shape_count;
    uint16_t   prop_count;
    uint16_t   obj_count;
    uint16_t   title_card;
    SbEdShape  shapes[SB_ED_MAX_SHAPES];
    SbEdProp   props[SB_ED_MAX_PROPS];
    SbEdObject objects[SB_ED_MAX_OBJECTS];
} SbEdDoc;

typedef struct SbEditorInput {
    float    stick_x;   /* -1..1 */
    float    stick_y;   /* -1..1 */
    float    cstick_x;  /* -1..1 */
    float    cstick_y;  /* -1..1 */
    uint32_t held;      /* SB_BTN_* held */
    uint32_t pressed;   /* SB_BTN_* newly pressed this frame */
} SbEditorInput;

typedef enum SbSelKind {
    SB_SEL_NONE = 0,
    SB_SEL_SHAPE = 1,
    SB_SEL_PROP = 2,
    SB_SEL_OBJECT = 3,
    SB_SEL_SPAWN = 4,
    SB_SEL_RESPAWN = 5,
} SbSelKind;

typedef struct SbEditor {
    bool     active;        /* true = in-game edit mode, false = live match/playtest */
    bool     snap;          /* 5-unit grid snap */
    bool     grabbing;      /* true = dragging selected item with cursor */
    uint8_t  tool;          /* SbEditorTool */
    uint8_t  sel_kind;      /* SbSelKind */
    uint8_t  pad[3];
    int32_t  sel_index;
    float    cursor_x;
    float    cursor_y;
    SbEdDoc  doc;
    uint32_t undo_count;
    SbEdDoc  undo_stack[SB_ED_UNDO_DEPTH];
} SbEditor;

SB_API void sb_editor_init(SbEditor* ed, const char* name);
SB_API void sb_editor_step(SbEditor* ed, const SbEditorInput* in);
SB_API bool sb_editor_undo(SbEditor* ed);
SB_API int  sb_editor_save_json(const SbEditor* ed, const char* path);
SB_API int  sb_editor_load_json(SbEditor* ed, const char* path);
SB_API int  sb_editor_save_slot(const SbEditor* ed, const char* dir, uint32_t slot);
SB_API int  sb_editor_load_slot(SbEditor* ed, const char* dir, uint32_t slot);
SB_API int  sb_editor_hud_text(const SbEditor* ed, char* buf, uint32_t cap);
SB_API int  sb_editor_build_sbb2(const SbEditor* ed, uint8_t* out, uint32_t cap);

#endif /* SB_EDITOR_H */
