#ifndef GR_STAGEBUILDER_H
#define GR_STAGEBUILDER_H

/* MinGW's <stdint.h> pulls in corecrt.h, whose 64-bit ssize_t clashes with the decomp's (Runtime/platform.h,
 * signed int) in Melee Unlocked's Windows build. Keep the decomp's. */
#if defined(MU_NATIVE) && defined(_WIN32) && !defined(_SSIZE_T_DEFINED)
#define _SSIZE_T_DEFINED
#endif
#include <stdint.h>
#include <stdbool.h>

/*
 * Native Melee Unlocked stage module for Stage Builder (full ISO feature parity).
 *
 * Target location in Melee Unlocked:
 *   sourceport/game/mexstages/stagebuilder/
 *
 * Rewrites every runtime feature from the console/ISO edition's PowerPC engine
 * (engine/canvas_core.h) in deterministic, rollback-safe C:
 *   - Crumble shapes: 90-frame shake on contact, gravity fall, collision disable,
 *     240-frame regrow once no fighter overlaps the shape.
 *   - Bounce shapes: launch grounded fighters upward through Fall with configurable power.
 *   - Conveyor shapes: move grounded fighters along the shape's rotation angle.
 *   - Breakable shapes: OBB hitbox strike test against active fighter hitboxes,
 *     break + disable collision, configurable respawn period once clear of fighters.
 *   - Stage objects: stage-fixed Flippers and timed Item Spawners (respawn when
 *     picked up or knocked > 30 units away).
 *   - In-match Title Card: 180-frame (3 s) fade-in / hold / fade-out stage banner.
 */

#define SB_BEHAV_MAGIC       0x53424232u /* 'SBB2' */
#define SB_BEHAV_VERSION     2u
#define SB_BEHAV_HEADER_SIZE 36u
#define SB_BEHAV_ENTRY_SIZE  36u
#define SB_OBJ_ENTRY_SIZE    16u

#define SB_MAX_BEHAVIOURS 64u
#define SB_MAX_OBJECTS    32u
#define SB_MAX_FIGHTERS   6u
#define SB_MAX_HITBOXES   4u

/* Constants matching the console/ISO edition (engine/canvas_core.h). */
#define SB_CRUMBLE_FRAMES         90u    /* ~1.5 s stood on before falling */
#define SB_REGROW_FRAMES          240u   /* ~4.0 s default regrow */
#define SB_DEFAULT_ITEM_RESPAWN   600u   /* 10.0 s default item spawner respawn */
#define SB_TITLE_DURATION         180u   /* 3.0 s title card */
#define SB_CRUMBLE_SHAKE_AMP      0.75f
#define SB_CRUMBLE_FALL_G         0.18f
#define SB_CRUMBLE_CLEAR_MARGIN   6.0f
#define SB_DEFAULT_BOUNCE_POWER   4.5f
#define SB_DEFAULT_CONVEYOR_SPEED 0.6f
#define SB_MAX_SPEED              12.0f
#define SB_ITEM_LOST_DIST         30.0f

#define SB_HDR_FLAG_TITLE_CARD 0x0001u
#define SB_NO_INDEX            0xFFFFu

typedef enum SbBehaviourKind {
    SB_BH_NONE      = 0,
    SB_BH_MOVE      = 1, /* handled by native HSD joint animation */
    SB_BH_SPIN      = 2, /* handled by native HSD joint animation */
    SB_BH_CRUMBLE   = 3,
    SB_BH_BOUNCE    = 4,
    SB_BH_CONVEYOR  = 5,
    SB_BH_BREAKABLE = 6,
} SbBehaviourKind;

typedef enum SbObjectKind {
    SB_OBJ_FLIPPER = 0,
    SB_OBJ_ITEM    = 1,
} SbObjectKind;

typedef enum SbPhase {
    SB_PHASE_IDLE    = 0,
    SB_PHASE_SHAKING = 1,
    SB_PHASE_GONE    = 2,
} SbPhase;

typedef struct SbBehaviourDesc {
    uint8_t  kind;       /* SbBehaviourKind */
    uint8_t  flags;
    uint16_t group_idx;  /* coll_data line group index (SB_NO_INDEX if none) */
    uint16_t jobj_idx;   /* parent joint index in map gobj 6 (SB_NO_INDEX if static) */
    uint16_t period;     /* respawn frames (0 -> SB_REGROW_FRAMES) */
    float    x, y;       /* world-space centre */
    float    w, h;       /* shape dimensions */
    float    rot;        /* rotation in radians */
    float    param_a;    /* bounce power or conveyor speed */
    float    param_b;    /* reserved */
} SbBehaviourDesc;

typedef struct SbObjectDesc {
    uint8_t  kind;       /* SbObjectKind */
    uint8_t  item_kind;  /* ItemKind 0..34 */
    uint16_t jobj_idx;   /* anchor joint index in map gobj 6 (for flippers) */
    uint16_t period;     /* respawn frames (0 -> SB_DEFAULT_ITEM_RESPAWN) */
    uint16_t reserved;
    float    x, y;
} SbObjectDesc;

typedef struct SbBehaviourState {
    SbBehaviourDesc desc;
    uint8_t  phase;      /* SbPhase */
    uint8_t  pad[3];
    uint16_t timer;      /* frames in current phase */
    uint16_t cooldown;   /* bounce debounce frames */
    float    fall_y;     /* accumulated fall offset for crumbling shapes */
} SbBehaviourState;

typedef struct SbObjectState {
    SbObjectDesc desc;
    void*    live_gobj;  /* spawned flipper or item HSD_GObj* (NULL if waiting to respawn) */
    uint16_t timer;      /* respawn countdown frames */
    uint16_t pad;
} SbObjectState;

typedef struct SbStageState {
    uint16_t behav_count;
    uint16_t obj_count;
    uint16_t flags;
    uint16_t title_age;  /* frame counter for title card (0..SB_TITLE_DURATION) */
    char     name[24];   /* sanitized ASCII stage name for title card */
    SbBehaviourState behaviours[SB_MAX_BEHAVIOURS];
    SbObjectState    objects[SB_MAX_OBJECTS];
} SbStageState;

typedef struct SbHitboxSnapshot {
    float x, y, radius;
} SbHitboxSnapshot;

typedef struct SbFighterSnapshot {
    void*    gobj;
    float    x, y;
    bool     grounded;
    bool     state_owns_pos;
    int32_t  floor_group; /* coll_data line group index under fighter, or -1 */
    uint8_t  hitbox_count;
    SbHitboxSnapshot hitboxes[SB_MAX_HITBOXES];
} SbFighterSnapshot;

typedef struct SbItemStatus {
    bool  alive;
    bool  held;
    float x, y;
} SbItemStatus;

/* Host callbacks abstracted so the engine can be unit-tested standalone AND wired to Melee Unlocked. */
typedef struct SbHostOps {
    void  (*set_group_enabled)(void* ctx, uint16_t group_idx, bool enabled);
    void  (*set_joint_hidden)(void* ctx, uint16_t jobj_idx, bool hidden);
    void  (*set_joint_offset)(void* ctx, uint16_t jobj_idx, float dx, float dy);
    void  (*apply_bounce)(void* ctx, void* fighter_gobj, float vel_y);
    void  (*apply_conveyor)(void* ctx, void* fighter_gobj, float dx, float dy);
    void* (*spawn_flipper)(void* ctx, uint16_t jobj_idx, float x, float y);
    void* (*spawn_item)(void* ctx, uint8_t item_kind, float x, float y);
    void  (*query_item)(void* ctx, void* item_gobj, SbItemStatus* out);
    void  (*update_title_card)(void* ctx, const char* name, uint8_t alpha, bool visible);
} SbHostOps;

#if defined(_WIN32)
#define SB_API __declspec(dllexport)
#else
#define SB_API
#endif

/* Parse big-endian SBB2 table into host-endian SbStageState. Returns total loaded entries, or -1 on error. */
SB_API int sb_load_table(SbStageState* st, const uint8_t* data, uint32_t len);

/* Advance behaviours, objects, and title card by one 60 Hz frame. */
SB_API void sb_step_frame(SbStageState* st, const SbFighterSnapshot* fighters, uint32_t fighter_count,
                          const SbHostOps* ops, void* ctx);

/* Compute title card alpha (0..255) for a given frame age (0..179); 0 outside range. */
SB_API uint8_t sb_title_alpha(uint32_t age);

#endif /* GR_STAGEBUILDER_H */
