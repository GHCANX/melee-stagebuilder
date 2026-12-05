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
} SbLivePoolOps;

SB_API uint16_t sb_live_pool_sync(const SbEditor* ed, uint16_t pool_capacity,
                                  const SbLivePoolOps* ops, void* ctx);

#endif /* SB_LIVE_POOL_H */
