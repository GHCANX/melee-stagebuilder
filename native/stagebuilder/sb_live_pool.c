#include "sb_live_pool.h"

uint16_t sb_live_pool_sync(const SbEditor* ed, uint16_t pool_capacity,
                           const SbLivePoolOps* ops, void* ctx) {
    if (!ed || !ops) return 0u;
    uint16_t active = 0u;
    for (uint16_t i = 0; i < pool_capacity; i++) {
        if (i < ed->doc.shape_count) {
            const SbEdShape* s = &ed->doc.shapes[i];
            float rot_rad = s->rot_deg * 3.14159265f / 180.0f;
            if (ops->set_slot_transform) {
                ops->set_slot_transform(ctx, i, s->x, s->y, s->w, s->h, rot_rad, true);
            }
            if (ops->set_slot_coll_enabled) {
                ops->set_slot_coll_enabled(ctx, i, !ed->active && s->solidity != 0u);
            }
            active++;
        } else {
            if (ops->set_slot_transform) {
                ops->set_slot_transform(ctx, i, 0.0f, -9500.0f, 1.0f, 1.0f, 0.0f, false);
            }
            if (ops->set_slot_coll_enabled) {
                ops->set_slot_coll_enabled(ctx, i, false);
            }
        }
    }
    if (ops->set_cursor_pos) {
        for (uint8_t p = 0; p < SB_ED_MAX_PLAYERS; p++) {
            const SbPlayerState* pl = &ed->players[p];
            ops->set_cursor_pos(ctx, p, pl->cursor_x, pl->cursor_y, ed->active && pl->joined);
        }
    }
    return active;
}
