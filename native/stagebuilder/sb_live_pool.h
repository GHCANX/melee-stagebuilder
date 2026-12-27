#ifndef SB_LIVE_POOL_H
#define SB_LIVE_POOL_H

#include "sb_editor.h"

/*
 * Deterministic live geometry & collision pool synchronizer for in-match playtesting.
 *
 * Maps the editor's shapes onto pre-allocated mover/pool joints and collision groups so shapes
 * placed or moved in the in-game editor update live without restarting. A polygon takes one
 * slot per edge, and a polygon being drawn shows a marker per corner plus its edges. Returns
 * the number of slots used.
 */

/* How a box slot's texture lies and how see-through it is: the texture matrix's scale and translation (the pool's unit
 * cube has u = x and v = -y on its front, v = z on its sides, z -6..6), and 1 solid .. 0 clear. */
struct SbPoolSkin {
    float scale_u, scale_v;
    float move_u, move_v;
    float alpha;
};

typedef struct SbLivePoolOps {
    void (*set_slot_transform)(void* ctx, uint16_t slot, float x, float y, float w, float h, float rot_rad, bool visible);
    void (*set_slot_coll_enabled)(void* ctx, uint16_t slot, bool enabled);
    void (*set_cursor_pos)(void* ctx, uint8_t port, float x, float y, bool visible);
    /* Triangle slots: a unit right triangle (corner at the origin, legs along +x and +y) scaled by (sx, sy),
     * rotated by rot_rad about its corner and moved to (x, y). Drawn only, never solid. */
    void (*set_tri_transform)(void* ctx, uint16_t slot, float x, float y, float sx, float sy, float rot_rad, bool visible);
    /* The texture (0..15, stagedoc TEXTURES order) a visible slot shows; tri = false for box slots. */
    void (*set_slot_texture)(void* ctx, bool tri, uint16_t slot, uint8_t texture);
    /* Which shape (index in ed->doc.shapes) a box slot belongs to, SB_POOL_NO_OWNER for drafts, markers and
     * unused slots: the host maps a fighter's floor back to the shape for its effect (bounce, conveyor...). */
    void (*set_slot_owner)(void* ctx, uint16_t slot, uint16_t shape);
    /* A visible slot's depth offset and depth (world units towards / away from the camera; the pool's unit
     * cube and prisms are 12 deep). */
    void (*set_slot_depth)(void* ctx, bool tri, uint16_t slot, float z, float depth);
    /* Outline collision: outline idx gets m corners (xy[2 * i], xy[2 * i + 1]), clockwise, every edge longer than
     * zero, for shape `shape`; visible = false parks it (shape SB_POOL_NO_OWNER). Solid circles, wedges and
     * polygons use one while any is free, so their edges join as one linked loop; otherwise edge bars. */
    void (*set_outline)(void* ctx, uint8_t idx, const float* xy, uint8_t m, uint16_t shape, bool visible);
    /* Whether the lines of box slot idx (outline = false) or outline loop idx (outline = true) are ledges: true for
     * the slots and loop of a solid shape of any type with ledges on (SB_SHAPE_LEDGES), and the ledge stubs of a
     * "solid from below" one, false for everything else, unused
     * slots included. As baked (stagebuilder/bake.py), every line of the shape is marked; the game grabs at the
     * ends of the floors among them. */
    void (*set_ledges)(void* ctx, bool outline, uint16_t idx, bool ledges);
    /* Which of the lines of box slot idx (outline = false) or outline loop idx (outline = true) collide, as an
     * SbSolidity: SB_SOLID_FULL every line; SB_SOLID_PLATFORM the floors only, which can be dropped through;
     * SB_SOLID_ABOVE the floors only, no drop-through; SB_SOLID_BELOW the ceilings only; SB_SOLID_TOPBOTTOM floors and ceilings. Floor or ceiling is the
     * line's direction as the game sorts it (stagebuilder/bake.py line_kind), so it follows a turning slot.
     * Unused slots and loops get SB_SOLID_FULL. Set together with set_ledges. */
    void (*set_one_way)(void* ctx, bool outline, uint16_t idx, uint8_t solidity);
    /* A visible slot's colour over its texture: 0 the plain material, else 0x01RRGGBB (SbPoolLive.tint). */
    void (*set_slot_tint)(void* ctx, bool tri, uint16_t slot, uint32_t rgb);
    /* A visible box slot's skin (scrolling, laid out over the world, see-through), or NULL: as a plain box of its size.
     * After its transform, texture and tint. */
    void (*set_slot_skin)(void* ctx, uint16_t slot, const struct SbPoolSkin* skin);
    /* Which edges of outline loop idx are no ground (bit i: from corner i to the next), so that a fighter falls through
     * and walks off the ones beside them, and which carry its ledges. After its set_outline's solidity and ledges. */
    void (*set_outline_edges)(void* ctx, uint8_t idx, uint32_t off, uint32_t ledges);
} SbLivePoolOps;

#define SB_POOL_NO_OWNER 0xFFFFu

/* Playtest state of the shapes' effects, from the host: a hidden shape (crumbled or broken) takes no slots,
 * and an offset moves a shape (a crumbling shape shakes, then falls). */
typedef struct SbPoolLive {
    uint32_t frame;                        /* playtest frame, for move and spin */
    uint64_t hidden;                       /* bit i: shape i is gone */
    float    offset[SB_ED_MAX_SHAPES][2];  /* per-shape x, y offset */
    uint8_t  outlines;                     /* outline collision loops the host has (0: edge bars only) */
    uint8_t  outline_verts;                /* corners per outline loop (at most SB_POOL_MAX_OUTLINE_VERTS) */
    float    angle[SB_ED_MAX_SHAPES];      /* pendulum shapes: radians turned about the pivot (counter-clockwise); seesaws and bridge planks: about their centre */
    uint32_t tint[SB_ED_MAX_SHAPES];       /* 0, or 0x01RRGGBB: a pendulum's owner colour on the shape (not its rope),
                                            * or a worn crumble's darkening */
    uint64_t ghost;                        /* bit i: shape i is drawn but collides with nothing (a worn crumble falling) */
    /* Appended. */
    float    scale_x[SB_ED_MAX_SHAPES];    /* 0 or 1: as drawn; else the shape's width times this about its centre (a
                                            * worn crumble unfolding, a bridge plank stretched between its nodes) */
    uint16_t counter[SB_ED_MAX_SHAPES];    /* 0, or a countdown under it (SB_COUNTER_*: a worn crumble's tenths, a topple's) */
    /* Appended: Crater Field's ground and the quicksand pits (SB_MAX_SANDS) as the engine has them, which the pool draws
     * as one bending surface each; NULL: their shapes as they are. */
    const SbCraterState* ground;
    const SbSandState* sands;
    const SbSplash* splash;                /* SB_SPLASHES of them, or NULL */
} SbPoolLive;

#define SB_POOL_COUNTER_GAP    7.5f        /* a countdown's middle sits this far below its shape (Crumble Tiles) */
#define SB_POOL_COUNTER_H      7.0f        /* digit height, width and stroke */
#define SB_POOL_COUNTER_W      4.0f
#define SB_POOL_COUNTER_T      1.1f
#define SB_POOL_COUNTER_TINT   0x01FFE66Eu /* yellow, on the white texture */
#define SB_POOL_COUNTER_WHITE  0x01F5F5F5u /* SB_COUNTER_WHITE (a standing topple's damage left) */
#define SB_POOL_COUNTER_AMBER  0x01FFBE3Cu /* SB_COUNTER_AMBER (a fallen topple's seconds) */
#define SB_POOL_COUNTER_TEXTURE 10u
#define SB_POOL_RAIL_HEIGHT    7.5f        /* a bridge plank's rope rail runs this far above its top, */
#define SB_POOL_RAIL_T         0.8f        /* this thick, with a post of the same width at its left end */

#define SB_POOL_TEX_REPEAT     32.0f       /* world units a texture repeats over */
#define SB_POOL_WATER_COLS     16u         /* lava's surface: at most this many strips across, */
#define SB_POOL_WATER_COL_W    40.0f       /* about this wide, */
#define SB_POOL_WATER_SKIN     2.6f        /* this thick, */
#define SB_POOL_WATER_AMP      1.3f        /* its waves this high either way, */
#define SB_POOL_WATER_ALPHA    0.78f       /* the surface this solid */
#define SB_POOL_WATER_BODY     0.55f       /* and the water under it, as seen from the front, this */
#define SB_POOL_WATER_RIPPLE   0.22f       /* the ripples over water */
#define SB_POOL_WATER_BOXES    3u
#define SB_POOL_SPLASH_BOXES   9u          /* a splash: eight drops and a ring of foam */
#define SB_POOL_SPLASH_TINT    0x01DCF0FFu
#define SB_POOL_GAUGE_TICKS    12u         /* the ring round a gravity orb: */
#define SB_POOL_GAUGE_GAP      4.0f        /* this far outside it, */
#define SB_POOL_GAUGE_READY    0x0128E65Au /* green while it can be hit, */
#define SB_POOL_GAUGE_REST     0x01E63228u /* red while it rests, */
#define SB_POOL_GAUGE_OFF      0x01303038u /* and dark where it is spent */
#define SB_POOL_GAUGE_NUMBER   0x01141420u
#define SB_POOL_DIGIT_TRIS     28u         /* two digits of seven segments, two triangles each */
#define SB_POOL_WATER_TINT     0x01E6F8FFu
#define SB_POOL_WATER_DEEP     0x0196BEE6u

#define SB_POOL_MAX_OUTLINE_VERTS 32u

#define SB_POOL_EDIT_TEXTURE 9u     /* checker: polygon drafts and corner markers */
#define SB_POOL_FLIPPER_TEXTURE 5u  /* metal: flipper markers while editing */
#define SB_POOL_ITEM_TEXTURE 7u     /* lava: item spawner markers while editing */
#define SB_POOL_OBJECT_MARKER 8.0f
#define SB_POOL_ROPE_TEXTURE 4u     /* wood: the rope of a swing or pendulum, from its pivot to its centre */
#define SB_POOL_ROPE_WIDTH 1.5f  /* marker half-size, matching the editor's 10-unit grab box */

/* Box slots only (no fills): kept for hosts without triangle slots. */
SB_API uint16_t sb_live_pool_sync(const SbEditor* ed, uint16_t pool_capacity,
                                  const SbLivePoolOps* ops, void* ctx);

/* Box slots carry collision: solid and platform boxes, slabs and circles take one, and every edge of a solid
 * wedge or polygon takes one (a thin bar; a one-way shape only takes bars for the edges that collide). Triangle slots fill wedges, polygons (ear clipped) and decoration
 * boxes. Returns box slots used; *tris_used (optional) gets triangle slots used. */
SB_API uint16_t sb_live_pool_sync2(const SbEditor* ed, uint16_t box_capacity, uint16_t tri_capacity,
                                   const SbLivePoolOps* ops, void* ctx, uint16_t* tris_used);

/* Like sb_live_pool_sync2, at a match frame: in playtest, shapes with a move or spin effect are drawn (and
 * collide) where the baked joint animation would put them: move eases out to (dx, dy) and back each period,
 * spin turns once per period (default periods 240 and 360 frames, as stagebuilder/bake.py). Circles are the
 * baker's 16-gon. */
SB_API uint16_t sb_live_pool_sync_frame(const SbEditor* ed, uint16_t box_capacity, uint16_t tri_capacity,
                                        const SbLivePoolOps* ops, void* ctx, uint16_t* tris_used, uint32_t frame);

/* Like sb_live_pool_sync_frame, with the effects' playtest state (NULL: none). */
SB_API uint16_t sb_live_pool_sync_live(const SbEditor* ed, uint16_t box_capacity, uint16_t tri_capacity,
                                       const SbLivePoolOps* ops, void* ctx, uint16_t* tris_used, const SbPoolLive* live);

#endif /* SB_LIVE_POOL_H */
