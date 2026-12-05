#include "sb_live_pool.h"

#include <math.h>
#include <stddef.h>

/*
 * Each box slot is a unit cube that the host scales, rotates and moves, with a dynamic unit-square collision
 * group linked to it; each triangle slot is a unit right-triangle prism with no collision. Any triangle splits
 * into two right triangles at the foot of the altitude onto its longest side, and a right triangle is the unit
 * one scaled by its legs and rotated, so wedges, polygon fills and decoration boxes are drawn from triangle
 * slots. While editing, every joined player's polygon draft is drawn first (a marker per corner, a bar per
 * edge and one to the cursor) so corners stay visible.
 */

#define SB_POOL_EDGE_THICKNESS 1.5f
#define SB_POOL_CORNER_SIZE    4.0f
#define SB_POOL_DEG2RAD        (3.14159265f / 180.0f)

typedef struct PoolWriter {
    const SbLivePoolOps* ops;
    void* ctx;
    uint16_t box_cap, box_used;
    uint16_t tri_cap, tri_used;
} PoolWriter;

static void put_block(PoolWriter* pw, float x, float y, float w, float h, float rot_rad, bool coll) {
    if (pw->box_used >= pw->box_cap) return;
    uint16_t slot = pw->box_used++;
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

/* A right triangle with its right angle at (px, py) and legs u, v (perpendicular). */
static void put_right_tri(PoolWriter* pw, float px, float py, float ux, float uy, float vx, float vy) {
    if (pw->tri_used >= pw->tri_cap || !pw->ops->set_tri_transform) return;
    if (ux * vy - uy * vx < 0.0f) { /* the unit triangle's +y leg is 90 degrees counter-clockwise of its +x leg */
        float tx = ux, ty = uy;
        ux = vx; uy = vy; vx = tx; vy = ty;
    }
    float su = sqrtf(ux * ux + uy * uy), sv = sqrtf(vx * vx + vy * vy);
    if (su < 0.01f || sv < 0.01f) return;
    pw->ops->set_tri_transform(pw->ctx, pw->tri_used++, px, py, su, sv, atan2f(uy, ux), true);
}

static void put_triangle(PoolWriter* pw, const float a[2], const float b[2], const float c[2]) {
    const float* p[3] = { a, b, c };
    int k = 0; /* k = the vertex opposite the longest side */
    float best = -1.0f;
    for (int i = 0; i < 3; i++) {
        const float* s0 = p[(i + 1) % 3];
        const float* s1 = p[(i + 2) % 3];
        float l = (s1[0] - s0[0]) * (s1[0] - s0[0]) + (s1[1] - s0[1]) * (s1[1] - s0[1]);
        if (l > best) { best = l; k = i; }
    }
    if (best < 1e-4f) return;
    const float* top = p[k];
    const float* s0 = p[(k + 1) % 3];
    const float* s1 = p[(k + 2) % 3];
    float ex = s1[0] - s0[0], ey = s1[1] - s0[1];
    float t = ((top[0] - s0[0]) * ex + (top[1] - s0[1]) * ey) / best;
    float hx = s0[0] + t * ex, hy = s0[1] + t * ey; /* foot of the altitude, inside the longest side */
    float ax = top[0] - hx, ay = top[1] - hy;
    put_right_tri(pw, hx, hy, s0[0] - hx, s0[1] - hy, ax, ay);
    put_right_tri(pw, hx, hy, s1[0] - hx, s1[1] - hy, ax, ay);
}

static float tri_cross(const float a[2], const float b[2], const float c[2]) {
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
}

/* Ear clipping of a simple polygon (either winding). */
static void put_fill(PoolWriter* pw, const float pts[][2], uint8_t n) {
    if (n < 3u || n > SB_ED_MAX_POLY_PTS) return;
    uint8_t idx[SB_ED_MAX_POLY_PTS];
    float area = 0.0f;
    for (uint8_t i = 0; i < n; i++) {
        const float* p0 = pts[i];
        const float* p1 = pts[(i + 1u) % n];
        area += p0[0] * p1[1] - p1[0] * p0[1];
    }
    for (uint8_t i = 0; i < n; i++) idx[i] = area >= 0.0f ? i : (uint8_t)(n - 1u - i); /* counter-clockwise */
    uint8_t m = n;
    uint16_t guard = 0;
    while (m > 3u && guard++ < 512u) {
        bool clipped = false;
        for (uint8_t i = 0; i < m; i++) {
            const float* a = pts[idx[(i + m - 1u) % m]];
            const float* b = pts[idx[i]];
            const float* c = pts[idx[(i + 1u) % m]];
            if (tri_cross(a, b, c) <= 1e-5f) continue; /* reflex or flat */
            bool inside = false;
            for (uint8_t j = 0; j < m && !inside; j++) {
                const float* q = pts[idx[j]];
                if (q == a || q == b || q == c) continue;
                inside = tri_cross(a, b, q) >= 0.0f && tri_cross(b, c, q) >= 0.0f && tri_cross(c, a, q) >= 0.0f;
            }
            if (inside) continue;
            put_triangle(pw, a, b, c);
            for (uint8_t j = i; j + 1u < m; j++) idx[j] = idx[j + 1u];
            m--;
            clipped = true;
            break;
        }
        if (!clipped) break; /* degenerate input: draw what is left as a fan */
    }
    for (uint8_t i = 1; i + 1u < m; i++) put_triangle(pw, pts[idx[0]], pts[idx[i]], pts[idx[i + 1u]]);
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

static void put_outline_bars(PoolWriter* pw, const float pts[][2], uint8_t n, bool coll) {
    for (uint8_t i = 0; i < n; i++) {
        uint8_t j = (uint8_t)((i + 1u) % n);
        put_bar(pw, pts[i][0], pts[i][1], pts[j][0], pts[j][1], coll);
    }
}

static void put_shape(PoolWriter* pw, const SbEdShape* s, bool live) {
    float rot = s->rot_deg * SB_POOL_DEG2RAD;
    float c = cosf(rot), sn = sinf(rot);
    bool solid = s->solidity != 0u;
    bool coll = live && solid;
    float local[SB_ED_MAX_POLY_PTS][2];
    uint8_t n = 0;
    if (s->kind == 4u && s->poly_count >= 3u) {
        n = s->poly_count > SB_ED_MAX_POLY_PTS ? (uint8_t)SB_ED_MAX_POLY_PTS : s->poly_count;
        for (uint8_t i = 0; i < n; i++) { local[i][0] = s->poly_pts[i][0]; local[i][1] = s->poly_pts[i][1]; }
    } else if (s->kind == 1u) { /* wedge rising to the right; mirror: to the left */
        float hw = s->w * 0.5f, hh = s->h * 0.5f;
        bool mirror = (s->flags & 2u) != 0u;
        local[0][0] = -hw; local[0][1] = -hh;
        local[1][0] = mirror ? -hw : hw; local[1][1] = hh;
        local[2][0] = hw; local[2][1] = -hh;
        n = 3;
    } else if (solid || pw->tri_cap == 0u) {
        put_block(pw, s->x, s->y, s->w, s->h, rot, coll);
        return;
    } else { /* decoration box, slab or circle: filled, no collision */
        float hw = s->w * 0.5f, hh = s->h * 0.5f;
        local[0][0] = -hw; local[0][1] = -hh;
        local[1][0] = -hw; local[1][1] = hh;
        local[2][0] = hw; local[2][1] = hh;
        local[3][0] = hw; local[3][1] = -hh;
        n = 4;
    }
    float world[SB_ED_MAX_POLY_PTS][2];
    for (uint8_t i = 0; i < n; i++) {
        world[i][0] = s->x + local[i][0] * c - local[i][1] * sn;
        world[i][1] = s->y + local[i][0] * sn + local[i][1] * c;
    }
    put_fill(pw, world, n);
    if (solid || pw->tri_cap == 0u) put_outline_bars(pw, world, n, coll);
}

uint16_t sb_live_pool_sync2(const SbEditor* ed, uint16_t box_capacity, uint16_t tri_capacity,
                            const SbLivePoolOps* ops, void* ctx, uint16_t* tris_used) {
    if (!ed || !ops) return 0u;
    PoolWriter pw = { ops, ctx, box_capacity, 0u, ops->set_tri_transform ? tri_capacity : 0u, 0u };
    if (ed->active) {
        for (uint8_t p = 0; p < SB_ED_MAX_PLAYERS; p++) {
            const SbPlayerState* pl = &ed->players[p];
            if (pl->joined && pl->tool == SB_TOOL_POLYGON) put_draft(&pw, pl);
        }
    }
    for (uint16_t i = 0; i < ed->doc.shape_count; i++) {
        put_shape(&pw, &ed->doc.shapes[i], !ed->active);
    }
    for (uint16_t i = pw.box_used; i < box_capacity; i++) {
        if (ops->set_slot_transform) ops->set_slot_transform(ctx, i, 0.0f, -9500.0f, 1.0f, 1.0f, 0.0f, false);
        if (ops->set_slot_coll_enabled) ops->set_slot_coll_enabled(ctx, i, false);
    }
    if (ops->set_tri_transform) {
        for (uint16_t i = pw.tri_used; i < pw.tri_cap; i++) {
            ops->set_tri_transform(ctx, i, 0.0f, -9500.0f, 1.0f, 1.0f, 0.0f, false);
        }
    }
    if (ops->set_cursor_pos) {
        for (uint8_t p = 0; p < SB_ED_MAX_PLAYERS; p++) {
            const SbPlayerState* pl = &ed->players[p];
            ops->set_cursor_pos(ctx, p, pl->cursor_x, pl->cursor_y, ed->active && pl->joined);
        }
    }
    if (tris_used) *tris_used = pw.tri_used;
    return pw.box_used;
}

uint16_t sb_live_pool_sync(const SbEditor* ed, uint16_t pool_capacity,
                           const SbLivePoolOps* ops, void* ctx) {
    return sb_live_pool_sync2(ed, pool_capacity, 0u, ops, ctx, NULL);
}
