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

typedef struct SbLivePoolOps {
    void (*set_slot_transform)(void* ctx, uint16_t slot, float x, float y, float w, float h, float rot_rad, bool visible);
    void (*set_slot_coll_enabled)(void* ctx, uint16_t slot, bool enabled);
    void (*set_cursor_pos)(void* ctx, uint8_t port, float x, float y, bool visible);
    /* Triangle slots: a unit right triangle (corner at the origin, legs along +x and +y) scaled by (sx, sy),
     * rotated by rot_rad about its corner and moved to (x, y). Drawn only, never solid. */
    void (*set_tri_transform)(void* ctx, uint16_t slot, float x, float y, float sx, float sy, float rot_rad, bool visible);
} SbLivePoolOps;

/* Box slots only (no fills): kept for hosts without triangle slots. */
SB_API uint16_t sb_live_pool_sync(const SbEditor* ed, uint16_t pool_capacity,
                                  const SbLivePoolOps* ops, void* ctx);

/* Box slots carry collision: solid and platform boxes, slabs and circles take one, and every edge of a solid
 * wedge or polygon takes one (a thin bar). Triangle slots fill wedges, polygons (ear clipped) and decoration
 * boxes. Returns box slots used; *tris_used (optional) gets triangle slots used. */
SB_API uint16_t sb_live_pool_sync2(const SbEditor* ed, uint16_t box_capacity, uint16_t tri_capacity,
                                   const SbLivePoolOps* ops, void* ctx, uint16_t* tris_used);

#endif /* SB_LIVE_POOL_H */
