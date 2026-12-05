#include "sb_live_pool.h"

#include <math.h>

/*
 * Each pool slot is a unit cube that the host scales, rotates and moves. Shapes are drawn as
 * one block (box, wedge, circle, slab: their bounding box) or, for polygons, as one bar per
 * edge so the outline matches the shape that will be baked. Every joined player's polygon
 * draft is drawn first: a marker on each placed corner, a bar between consecutive corners and
 * a bar from the last corner to the cursor, so corners stay visible while drawing.
 */

#define SB_POOL_EDGE_THICKNESS 1.5f
#define SB_POOL_CORNER_SIZE    4.0f
#define SB_POOL_DEG2RAD        (3.14159265f / 180.0f)

typedef struct PoolWriter {
    const SbLivePoolOps* ops;
    void* ctx;
    uint16_t capacity;
    uint16_t used;
} PoolWriter;

static void put_block(PoolWriter* pw, float x, float y, float w, float h, float rot_rad, bool coll) {
    if (pw->used >= pw->capacity) return;
    uint16_t slot = pw->used++;
    if (pw->ops->set_slot_transform) pw->ops->set_slot_transform(pw->ctx, slot, x, y, w, h, rot_rad, true);
    if (pw->ops->set_slot_coll_enabled) pw->ops->set_slot_coll_enabled(pw->ctx, slot, coll);
}

static void put_bar(PoolWriter* pw, float ax, float ay, float bx, float by, bool coll) {
    float dx = bx - ax, dy = by - ay;
    float len = sqrtf(dx * dx + dy * dy);
    if (len < 0.01f) return;
    put_block(pw, (ax + bx) * 0.5f, (ay + by) * 0.5f, len + SB_POOL_EDGE_THICKNESS, SB_POOL_EDGE_THICKNESS,
              atan2f(dy, dx), coll);
}

static void put_draft(PoolWriter* pw, const SbPlayerState* pl) {
    uint8_t n = pl->poly_draft_n;
    if (n > SB_ED_MAX_POLY_PTS) n = SB_ED_MAX_POLY_PTS;
    for (uint8_t i = 0; i < n; i++) {
        put_block(pw, pl->poly_draft[i][0], pl->poly_draft[i][1], SB_POOL_CORNER_SIZE, SB_POOL_CORNER_SIZE, 0.0f, false);
    }
    for (uint8_t i = 1; i < n; i++) {
        put_bar(pw, pl->poly_draft[i - 1][0], pl->poly_draft[i - 1][1], pl->poly_draft[i][0], pl->poly_draft[i][1], false);
    }
    if (n > 0u) {
        put_bar(pw, pl->poly_draft[n - 1][0], pl->poly_draft[n - 1][1], pl->cursor_x, pl->cursor_y, false);
    }
}

static void put_shape(PoolWriter* pw, const SbEdShape* s, bool coll) {
    float rot = s->rot_deg * SB_POOL_DEG2RAD;
    if (s->kind != 4u || s->poly_count < 3u) {
        put_block(pw, s->x, s->y, s->w, s->h, rot, coll);
        return;
    }
    float c = cosf(rot), sn = sinf(rot);
    uint8_t n = s->poly_count > SB_ED_MAX_POLY_PTS ? (uint8_t)SB_ED_MAX_POLY_PTS : s->poly_count;
    for (uint8_t i = 0; i < n; i++) {
        uint8_t j = (uint8_t)((i + 1u) % n);
        float ax = s->poly_pts[i][0], ay = s->poly_pts[i][1];
        float bx = s->poly_pts[j][0], by = s->poly_pts[j][1];
        put_bar(pw, s->x + ax * c - ay * sn, s->y + ax * sn + ay * c,
                s->x + bx * c - by * sn, s->y + bx * sn + by * c, coll);
    }
}

uint16_t sb_live_pool_sync(const SbEditor* ed, uint16_t pool_capacity,
                           const SbLivePoolOps* ops, void* ctx) {
    if (!ed || !ops) return 0u;
    PoolWriter pw = { ops, ctx, pool_capacity, 0u };
    if (ed->active) {
        for (uint8_t p = 0; p < SB_ED_MAX_PLAYERS; p++) {
            const SbPlayerState* pl = &ed->players[p];
            if (pl->joined && pl->tool == SB_TOOL_POLYGON) put_draft(&pw, pl);
        }
    }
    for (uint16_t i = 0; i < ed->doc.shape_count && pw.used < pw.capacity; i++) {
        const SbEdShape* s = &ed->doc.shapes[i];
        put_shape(&pw, s, !ed->active && s->solidity != 0u);
    }
    uint16_t active = pw.used;
    for (uint16_t i = pw.used; i < pool_capacity; i++) {
        if (ops->set_slot_transform) ops->set_slot_transform(ctx, i, 0.0f, -9500.0f, 1.0f, 1.0f, 0.0f, false);
        if (ops->set_slot_coll_enabled) ops->set_slot_coll_enabled(ctx, i, false);
    }
    if (ops->set_cursor_pos) {
        for (uint8_t p = 0; p < SB_ED_MAX_PLAYERS; p++) {
            const SbPlayerState* pl = &ed->players[p];
            ops->set_cursor_pos(ctx, p, pl->cursor_x, pl->cursor_y, ed->active && pl->joined);
        }
    }
    return active;
}
