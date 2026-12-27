#include "sb_live_pool.h"
#include "gr_stagebuilder.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

/*
 * Each box slot is a unit cube that the host scales, rotates and moves, with a dynamic unit-square collision
 * group linked to it; each triangle slot is a unit right-triangle prism with no collision. Any triangle splits
 * into two right triangles at the foot of the altitude onto its longest side, and a right triangle is the unit
 * one scaled by its legs and rotated, so wedges, polygon fills and decoration boxes are drawn from triangle
 * slots. While editing, every joined player's polygon draft is drawn first (a marker per corner, a bar per
 * edge and one to the cursor) so corners stay visible.
 */

#define SB_POOL_EDGE_THICKNESS 1.5f  /* polygon draft edges */
#define SB_POOL_SOLID_EDGE     4.0f  /* collision bars of solid circles, wedges and polygons */
#define SB_POOL_DRAFT_DEPTH    12.0f
#define SB_POOL_CORNER_SIZE    4.0f
#define SB_POOL_DEG2RAD        (3.14159265f / 180.0f)

typedef struct PoolWriter {
    const SbLivePoolOps* ops;
    void* ctx;
    uint16_t box_cap, box_used;
    uint16_t tri_cap, tri_used;
    uint8_t texture; /* texture of the shape being written */
    uint16_t owner;  /* shape index of the slots being written (SB_POOL_NO_OWNER: drafts, markers) */
    float z, depth;  /* the shape's depth offset and depth (towards / away from the camera) */
    uint8_t outline_cap, outline_used, outline_verts;
    bool ledges;     /* the shape being written is solid (any type) with ledges on */
    uint8_t solidity; /* SbSolidity of the shape being written (SB_SOLID_FULL for drafts and markers) */
    uint32_t tint;    /* colour of the slots being written (0: the plain material) */
    const struct SbPoolSkin* skin; /* of the box slots being written (NULL: plain) */
    bool     split;       /* playing: slots that collide are handed out from the front, drawn-only ones from the back */
    uint16_t box_back;    /* and how many from the back */
    uint16_t back_end, tri_end; /* the last of those, and of the triangles, the shape being written may take */
    uint8_t  mode;        /* SB_POOL_DRAW, or what is left out of a shape's drawing */
} PoolWriter;

/* A fighter stands on a slot, so while the stage is played a shape's colliding slots and loops must stay its own: a shape
 * that is gone for now keeps them (SB_POOL_RESERVE: taken, parked, nothing drawn), and one that is drawn away from where
 * it is solid is written twice, first as collision alone (SB_POOL_SOLID_ONLY). */
enum { SB_POOL_DRAW = 0, SB_POOL_RESERVE = 1, SB_POOL_SOLID_ONLY = 2 };

/* The drawn-only box and triangle slots a shape takes at most, whatever its effect does to it. While the stage plays each
 * shape keeps that many of its own: a slot that went from one shape to another would be drawn on its way between the two
 * on the frames Melee Unlocked makes between the game's own, and flicker. */
static void drawn_need(const SbEdShape* s, const SbPoolLive* live, bool field, uint16_t field_n, uint32_t* boxes, uint32_t* tris) {
    uint8_t k = s->behav_kind;
    bool box = s->kind != 1u && s->kind != 2u && s->kind != 4u, deco = s->solidity == SB_SOLID_DECO;
    *boxes = 0u;
    *tris = 0u;
    if (field) {
        *boxes = *tris = field_n;
        return;
    }
    if (k == SB_BH_SWING || k == SB_BH_PENDULUM || k == SB_BH_BRIDGE) *tris += 4u; /* the rope, or the rail and its post */
    if ((k == SB_BH_WATER || k == SB_BH_LAVA) && deco && box) {
        *boxes = k == SB_BH_LAVA ? 2u * SB_POOL_WATER_COLS : SB_POOL_WATER_BOXES + (live->splash ? SB_SPLASHES * SB_POOL_SPLASH_BOXES : 0u);
        return;
    }
    if (k == SB_BH_ORB) { *boxes += SB_POOL_GAUGE_TICKS; *tris += SB_POOL_DIGIT_TRIS; }
    if (box && (k == SB_BH_CRUMBLE || k == SB_BH_BRIDGE || k == SB_BH_CONVEYOR)) *boxes += 1u;
    if (s->kind == 1u) *tris += 4u;
    else if (s->kind == 2u) *tris += 28u;
    else if (s->kind == 4u) *tris += s->poly_count > 2u ? 4u * (uint32_t)(s->poly_count - 2u) : 0u;
    else if (deco) *tris += 2u;
}

/* What collides of a slot drawn without collision: nothing, while the stage plays (a box slot always has its lines). */
static void put_one_way(PoolWriter* pw, bool outline, uint16_t idx, bool coll) {
    uint8_t off = pw->split || pw->solidity == SB_SOLID_DECO ? (uint8_t)SB_SOLID_DECO : (uint8_t)SB_SOLID_FULL;
    if (pw->ops->set_one_way) pw->ops->set_one_way(pw->ctx, outline, idx, coll ? pw->solidity : off);
}

/* The kind of a clockwise loop's edge a -> b (stagebuilder/bake.py line_kind): 1 floor, 2 ceiling, 4/8 wall. */
static uint8_t edge_kind(float ax, float ay, float bx, float by) {
    float dx = bx - ax, dy = by - ay;
    if (dx > 0.0f) return dy / dx > 1.7320508f ? 8u : dy / dx < -1.7320508f ? 4u : 1u;
    if (dx < 0.0f) return dy / dx > 0.57735030f ? 4u : dy / dx < -0.57735030f ? 8u : 2u;
    return dy > 0.0f ? 8u : 4u;
}

/* Whether a one-way shape collides on an edge of this kind (always, for Solid). */
static bool edge_collides(uint8_t solidity, uint8_t kind) {
    if (solidity == SB_SOLID_PLATFORM || solidity == SB_SOLID_ABOVE) return kind == 1u;
    if (solidity == SB_SOLID_BELOW) return kind == 2u;
    if (solidity == SB_SOLID_TOPBOTTOM) return kind == 1u || kind == 2u;
    return true;
}

static void put_depth(PoolWriter* pw, bool tri, uint16_t slot) {
    if (pw->ops->set_slot_depth) pw->ops->set_slot_depth(pw->ctx, tri, slot, pw->z, pw->depth);
    if (pw->ops->set_slot_tint) pw->ops->set_slot_tint(pw->ctx, tri, slot, pw->tint);
}

static void park_slot(PoolWriter* pw, uint16_t slot) {
    const SbLivePoolOps* ops = pw->ops;
    if (ops->set_slot_transform) ops->set_slot_transform(pw->ctx, slot, 0.0f, -9500.0f, 1.0f, 1.0f, 0.0f, false);
    if (ops->set_slot_coll_enabled) ops->set_slot_coll_enabled(pw->ctx, slot, false);
    if (ops->set_slot_owner) ops->set_slot_owner(pw->ctx, slot, SB_POOL_NO_OWNER);
    if (ops->set_ledges) ops->set_ledges(pw->ctx, false, slot, false);
    if (ops->set_one_way) ops->set_one_way(pw->ctx, false, slot, (uint8_t)SB_SOLID_FULL);
}

/* Whether a slot is left for a box that collides, or for one that is only drawn. */
static bool boxes_left(const PoolWriter* pw, bool coll) {
    if (pw->split && !coll && pw->box_back >= pw->back_end) return false;
    return pw->box_used + (pw->split && coll ? pw->back_end : pw->box_back) < pw->box_cap;
}

static void put_block(PoolWriter* pw, float x, float y, float w, float h, float rot_rad, bool coll) {
    static const struct SbPoolSkin unseen = { 1.0f, 1.0f, 0.0f, 0.0f, 0.0f };
    if (!boxes_left(pw, coll) || (pw->mode != SB_POOL_DRAW && !coll)) return;
    uint16_t slot = pw->split && !coll ? (uint16_t)(pw->box_cap - ++pw->box_back) : pw->box_used++;
    if (pw->mode == SB_POOL_RESERVE) {
        park_slot(pw, slot);
        return;
    }
    if (pw->ops->set_slot_transform) pw->ops->set_slot_transform(pw->ctx, slot, x, y, w, h, rot_rad, true);
    if (pw->ops->set_slot_texture) pw->ops->set_slot_texture(pw->ctx, false, slot, pw->texture);
    if (pw->ops->set_slot_coll_enabled) pw->ops->set_slot_coll_enabled(pw->ctx, slot, coll);
    if (pw->ops->set_slot_owner) pw->ops->set_slot_owner(pw->ctx, slot, pw->owner);
    if (pw->ops->set_ledges) pw->ops->set_ledges(pw->ctx, false, slot, pw->ledges && coll);
    put_one_way(pw, false, slot, coll);
    put_depth(pw, false, slot);
    if (pw->ops->set_slot_skin) pw->ops->set_slot_skin(pw->ctx, slot, pw->mode == SB_POOL_SOLID_ONLY ? &unseen : pw->skin);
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
    if (pw->mode != SB_POOL_DRAW || pw->tri_used >= pw->tri_end || !pw->ops->set_tri_transform) return;
    if (ux * vy - uy * vx < 0.0f) { /* the unit triangle's +y leg is 90 degrees counter-clockwise of its +x leg */
        float tx = ux, ty = uy;
        ux = vx; uy = vy; vx = tx; vy = ty;
    }
    float su = sqrtf(ux * ux + uy * uy), sv = sqrtf(vx * vx + vy * vy);
    if (su < 0.01f || sv < 0.01f) return;
    uint16_t slot = pw->tri_used++;
    pw->ops->set_tri_transform(pw->ctx, slot, px, py, su, sv, atan2f(uy, ux), true);
    if (pw->ops->set_slot_texture) pw->ops->set_slot_texture(pw->ctx, true, slot, pw->texture);
    put_depth(pw, true, slot);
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

/* A rectangle with corners q[0..3] in order: two right triangles, at q[0] and q[2] (half what put_fill takes). */
static void put_rect(PoolWriter* pw, const float q[4][2]) {
    put_right_tri(pw, q[0][0], q[0][1], q[1][0] - q[0][0], q[1][1] - q[0][1], q[3][0] - q[0][0], q[3][1] - q[0][1]);
    put_right_tri(pw, q[2][0], q[2][1], q[1][0] - q[2][0], q[1][1] - q[2][1], q[3][0] - q[2][0], q[3][1] - q[2][1]);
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

/* A solid outline's collision: one bar per edge, exactly as long as the edge and set inside the shape, so its
 * outer face lies on the edge. Neighbouring bars' outer faces then meet at the corners with no lip or overlap
 * to catch a fighter walking from one edge onto the next; where bars overlap, it is inside the shape. */
static void put_outline_bars(PoolWriter* pw, const float pts[][2], uint8_t n, bool coll) {
    float area = 0.0f;
    for (uint8_t i = 0; i < n; i++) {
        uint8_t j = (uint8_t)((i + 1u) % n);
        area += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1];
    }
    float side = area >= 0.0f ? 1.0f : -1.0f; /* inward normal: left of each edge when counter-clockwise */
    float t = SB_POOL_SOLID_EDGE;
    for (uint8_t i = 0; i < n; i++) {
        uint8_t j = (uint8_t)((i + 1u) % n);
        float dx = pts[j][0] - pts[i][0], dy = pts[j][1] - pts[i][1];
        float len = sqrtf(dx * dx + dy * dy);
        if (len < 0.01f) continue;
        /* a one-way shape: only the edges that collide (as a clockwise loop's, so reversed when counter-clockwise) */
        uint8_t kind = side > 0.0f ? edge_kind(pts[j][0], pts[j][1], pts[i][0], pts[i][1])
                                   : edge_kind(pts[i][0], pts[i][1], pts[j][0], pts[j][1]);
        if (!edge_collides(pw->solidity, kind)) continue;
        float nx = -dy / len * side, ny = dx / len * side;
        float cx = (pts[i][0] + pts[j][0]) * 0.5f + nx * t * 0.5f;
        float cy = (pts[i][1] + pts[j][1]) * 0.5f + ny * t * 0.5f;
        put_block(pw, cx, cy, len, t, atan2f(dy, dx), coll);
    }
}

/* Drops corners where the outline doubles back on itself (a zero-area spike): its two edges would leave
 * collision bars on top of each other that catch a fighter walking over the corner (stagebuilder/bake.py
 * prune_spikes does the same for baked shapes). Returns the new corner count. */
static uint8_t prune_spikes(float pts[][2], uint8_t n) {
    bool changed = true;
    while (changed && n >= 3u) {
        changed = false;
        for (uint8_t i = 0; i < n; i++) {
            const float* a = pts[(i + n - 1u) % n];
            const float* b = pts[i];
            const float* c = pts[(i + 1u) % n];
            float ux = b[0] - a[0], uy = b[1] - a[1], vx = c[0] - b[0], vy = c[1] - b[1];
            float lu = sqrtf(ux * ux + uy * uy), lv = sqrtf(vx * vx + vy * vy);
            if (lu < 1e-3f || lv < 1e-3f || (fabsf(ux * vy - uy * vx) <= 1e-3f * lu * lv && ux * vx + uy * vy < 0.0f)) {
                for (uint8_t j = i; j + 1u < n; j++) { pts[j][0] = pts[j + 1u][0]; pts[j][1] = pts[j + 1u][1]; }
                n--;
                changed = true;
                break;
            }
        }
    }
    return n;
}

/* Whether a clockwise loop's edge a -> b is a floor (stagebuilder/bake.py line_kind: running right, no steeper
 * than 60 degrees). */
static bool loop_edge_is_floor(const float a[2], const float b[2]) {
    float dx = b[0] - a[0], dy = b[1] - a[1];
    return dx > 0.0f && fabsf(dy) <= dx * 1.7320508f;
}

/* A solid outline as one linked collision loop: clockwise, resampled to the loop's corner count by splitting
 * the longest edge until it fits. Walls and ceilings are split before floors, so a floor keeps its own two
 * corners (a ledge is grabbed at the end of a floor line, and walking on it crosses no extra seams). Returns
 * false when no loop is free or the outline has too many corners. */
static bool put_outline_loop(PoolWriter* pw, const float pts[][2], uint8_t n) {
    uint8_t m = pw->outline_verts;
    if (!pw->ops->set_outline || pw->outline_used >= pw->outline_cap || n < 3u || n > m ||
        m > SB_POOL_MAX_OUTLINE_VERTS) {
        return false;
    }
    if (pw->mode == SB_POOL_RESERVE) {
        uint8_t slot = pw->outline_used++;
        if (pw->ops->set_ledges) pw->ops->set_ledges(pw->ctx, true, slot, false);
        if (pw->ops->set_one_way) pw->ops->set_one_way(pw->ctx, true, slot, (uint8_t)SB_SOLID_FULL);
        pw->ops->set_outline(pw->ctx, slot, NULL, 0u, SB_POOL_NO_OWNER, false);
        return true;
    }
    float loop[SB_POOL_MAX_OUTLINE_VERTS][2];
    float area = 0.0f;
    for (uint8_t i = 0; i < n; i++) {
        uint8_t j = (uint8_t)((i + 1u) % n);
        area += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1];
    }
    for (uint8_t i = 0; i < n; i++) { /* clockwise, as the baker's loops */
        uint8_t k = area > 0.0f ? (uint8_t)(n - 1u - i) : i;
        loop[i][0] = pts[k][0];
        loop[i][1] = pts[k][1];
    }
    uint8_t c = n;
    while (c < m) {
        uint8_t best = 0;
        float bl = -1.0f;
        bool best_floor = true;
        for (uint8_t i = 0; i < c; i++) {
            uint8_t j = (uint8_t)((i + 1u) % c);
            float dx = loop[j][0] - loop[i][0], dy = loop[j][1] - loop[i][1];
            float l = dx * dx + dy * dy;
            bool floor = loop_edge_is_floor(loop[i], loop[j]);
            if ((best_floor && !floor) || (floor == best_floor && l > bl)) { bl = l; best = i; best_floor = floor; }
        }
        uint8_t j = (uint8_t)((best + 1u) % c);
        float mx = (loop[best][0] + loop[j][0]) * 0.5f, my = (loop[best][1] + loop[j][1]) * 0.5f;
        for (uint8_t k = c; k > best + 1u; k--) { loop[k][0] = loop[k - 1u][0]; loop[k][1] = loop[k - 1u][1]; }
        loop[best + 1u][0] = mx;
        loop[best + 1u][1] = my;
        c++;
    }
    if (pw->ops->set_ledges) pw->ops->set_ledges(pw->ctx, true, pw->outline_used, pw->ledges);
    if (pw->ops->set_outline_edges) pw->ops->set_outline_edges(pw->ctx, pw->outline_used, 0u, pw->ledges ? 0xFFFFFFFFu : 0u);
    put_one_way(pw, true, pw->outline_used, true);
    pw->ops->set_outline(pw->ctx, pw->outline_used++, &loop[0][0], m, pw->owner, true);
    return true;
}

/* A "solid from below" shape has no floor, and a ledge is the end of a floor: as baked (bake.py ledge_stubs), a
 * short drop-through floor at both ends of each run of floor-facing edges carries the ledge. Each is a thin box
 * slot under the run's straight line, its top face on it, colliding as a platform with ledges. */
#define SB_POOL_LEDGE_STUB 1.0f
#define SB_POOL_LEDGE_STUB_THICK 1.0f

static void put_stub(PoolWriter* pw, float ax, float ay, float bx, float by) {
    float dx = bx - ax, dy = by - ay, len = sqrtf(dx * dx + dy * dy);
    if (len < 1e-3f) return;
    float t = SB_POOL_LEDGE_STUB_THICK, nx = -dy / len, ny = dx / len; /* up: left of a left-to-right floor */
    put_block(pw, (ax + bx) * 0.5f - nx * t * 0.5f, (ay + by) * 0.5f - ny * t * 0.5f, len, t, atan2f(dy, dx), true);
}

static void put_ledge_stubs(PoolWriter* pw, const float pts[][2], uint8_t n) {
    if (n < 3u || n > SB_ED_MAX_POLY_PTS) return;
    float area = 0.0f;
    for (uint8_t i = 0; i < n; i++) {
        uint8_t j = (uint8_t)((i + 1u) % n);
        area += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1];
    }
    float cw[SB_ED_MAX_POLY_PTS][2];
    bool top[SB_ED_MAX_POLY_PTS];
    for (uint8_t i = 0; i < n; i++) {
        uint8_t k = area > 0.0f ? (uint8_t)(n - 1u - i) : i;
        cw[i][0] = pts[k][0];
        cw[i][1] = pts[k][1];
    }
    uint8_t ntop = 0;
    for (uint8_t i = 0; i < n; i++) {
        uint8_t j = (uint8_t)((i + 1u) % n);
        float dx = cw[j][0] - cw[i][0], dy = cw[j][1] - cw[i][1];
        top[i] = dx * dx + dy * dy >= 1e-8f && edge_kind(cw[i][0], cw[i][1], cw[j][0], cw[j][1]) == 1u;
        ntop += top[i] ? 1u : 0u;
    }
    if (ntop == 0u || ntop == n) return;
    uint8_t saved_sol = pw->solidity;
    bool saved_ledges = pw->ledges;
    pw->solidity = (uint8_t)SB_SOLID_PLATFORM;
    pw->ledges = true;
    for (uint8_t i = 0; i < n; i++) {
        if (!top[i] || top[(i + n - 1u) % n]) continue; /* i starts a run */
        uint8_t e = i;
        while (top[(e + 1u) % n]) e = (uint8_t)((e + 1u) % n);
        const float* a = cw[i];
        const float* b = cw[(e + 1u) % n];
        float dx = b[0] - a[0], dy = b[1] - a[1], d = sqrtf(dx * dx + dy * dy);
        if (d < 1e-3f) continue;
        float L = d * 0.5f < SB_POOL_LEDGE_STUB ? d * 0.5f : SB_POOL_LEDGE_STUB;
        float ux = dx / d * L, uy = dy / d * L;
        put_stub(pw, a[0], a[1], a[0] + ux, a[1] + uy);
        put_stub(pw, b[0] - ux, b[1] - uy, b[0], b[1]);
    }
    pw->solidity = saved_sol;
    pw->ledges = saved_ledges;
}

/* Where a move/spin/swing shape is at this frame of playtest (bake.py / Bake.cs MoverAnim); a pendulum is turned
 * about its pivot by the angle its behaviour reached (pend_angle). */
static void animate(const SbEdShape* s, uint32_t frame, float pend_angle, float* x, float* y, float* rot) {
    if (s->behav_kind == SB_BH_SWING || s->behav_kind == SB_BH_PENDULUM) {
        float ang = s->behav_kind == SB_BH_SWING ? sb_swing_angle(s->behav_a, s->behav_period, frame) : pend_angle;
        if (!(ang == ang) || ang > 7.0f || ang < -7.0f) ang = 0.0f; /* the engine keeps it within a half turn */
        float L = sb_hang_length(s->behav_kind, s->behav_b);
        float px = *x, py = *y + L; /* the pivot, straight above the centre */
        *x = px + L * sinf(ang);
        *y = py - L * cosf(ang);
        *rot += ang;
        return;
    }
    if (s->behav_kind == SB_BH_SEESAW || s->behav_kind == SB_BH_BRIDGE || s->behav_kind == SB_BH_CRUMBLE ||
        s->behav_kind == SB_BH_SAND || s->behav_kind == SB_BH_CRATER) {
        /* tilted about its own centre by the angle its behaviour reached (a bridge plank also moves by its offset,
         * a worn crumble tumbles as it falls) */
        float ang = pend_angle;
        if (!(ang == ang) || ang > 2.0f || ang < -2.0f) ang = 0.0f; /* the engine keeps it within its stops */
        *rot += ang;
        return;
    }
    if (s->behav_kind == SB_BH_PORTAL) {
        /* a round or polygon portal turns as it swirls (even pairs one way, odd the other); its mouth stays put */
        if (s->kind == 2 || s->kind == 4) {
            int pair = (s->behav_a == s->behav_a && s->behav_a > 0.0f && s->behav_a < 100.0f) ? (int)(s->behav_a + 0.5f) : 0;
            float a = (float)(frame % 7540u) * SB_PORTAL_SPIN; /* 7540 frames: within float precision, ~60 turns */
            *rot += (pair & 1) ? -a : a;
        }
        return;
    }
    if (s->behav_kind == SB_BH_LOG) {
        /* rolled about its own centre (its bob is its offset) */
        float ang = pend_angle;
        if (!(ang == ang) || ang > 3.5f || ang < -3.5f) ang = 0.0f; /* the engine keeps it within a half turn */
        *rot += ang;
        return;
    }
    if (s->behav_kind == SB_BH_VINE) {
        /* swung about the middle of its top edge by the angle the engine reached */
        float ang = pend_angle;
        if (!(ang == ang) || ang > 3.0f || ang < -3.0f) ang = 0.0f; /* the engine keeps it within 75 degrees either way */
        float px, py;
        sb_vine_pivot(*x, *y, s->h, *rot, &px, &py);
        float c = cosf(ang), sn = sinf(ang), dx = *x - px, dy = *y - py;
        *x = px + dx * c - dy * sn;
        *y = py + dx * sn + dy * c;
        *rot += ang;
        return;
    }
    if (s->behav_kind == SB_BH_TOPPLE) {
        /* turned about the bottom corner on the side it falls to */
        float ang = pend_angle;
        if (!(ang == ang) || ang > 2.0f || ang < -2.0f) ang = 0.0f; /* the engine keeps it within a quarter turn */
        float px, py;
        sb_topple_pivot(*x, *y, s->w, s->h, *rot, (s->behav_cw & SB_TOPPLE_FLAG_RIGHT) != 0u, &px, &py);
        float c = cosf(ang), sn = sinf(ang), dx = *x - px, dy = *y - py;
        *x = px + dx * c - dy * sn;
        *y = py + dx * sn + dy * c;
        *rot += ang;
        return;
    }
    if (s->behav_kind == SB_BH_LOOP) {
        float dx, dy;
        sb_loop_offset(s->behav_a, s->behav_b, s->behav_period, frame, &dx, &dy);
        *x += dx;
        *y += dy;
        return;
    }
    if (s->behav_kind == SB_BH_MOVE) {
        uint32_t period = s->behav_period >= 2u ? s->behav_period : 240u;
        float t = (float)(frame % period) / (float)period;
        float k = 0.5f - 0.5f * cosf(t * 2.0f * 3.14159265f); /* 0 -> 1 at half period -> 0, eased */
        *x += s->behav_a * k;
        *y += s->behav_b * k;
    } else if (s->behav_kind == SB_BH_SPIN) {
        float turn = sb_spin_turn(s->behav_period, s->behav_cw, frame);
        *rot += turn;
        /* about a shared pivot (behav_a, behav_b from the centre; 0, 0 = the centre): the centre goes round it too */
        float ax = s->behav_a, ay = s->behav_b;
        if (!(ax == ax) || !(ay == ay) || ax > SB_SPIN_PIVOT_MAX || ax < -SB_SPIN_PIVOT_MAX ||
            ay > SB_SPIN_PIVOT_MAX || ay < -SB_SPIN_PIVOT_MAX) ax = ay = 0.0f;
        if (ax != 0.0f || ay != 0.0f) {
            float c = cosf(turn), sn = sinf(turn);
            float px = *x + ax, py = *y + ay;
            *x = px + (-ax) * c - (-ay) * sn;
            *y = py + (-ax) * sn + (-ay) * c;
        }
    }
}

/* A swing or pendulum's rope: a thin decoration strip from its pivot to its centre (cx, cy). */
static void put_rope(PoolWriter* pw, const SbEdShape* s, float ox, float oy, float cx, float cy) {
    if (s->behav_kind != SB_BH_SWING && s->behav_kind != SB_BH_PENDULUM) return;
    float px = s->x + ox, py = s->y + oy + sb_hang_length(s->behav_kind, s->behav_b);
    float dx = cx - px, dy = cy - py, len = sqrtf(dx * dx + dy * dy);
    if (len < 0.5f || pw->tri_cap == 0u) return;
    float nx = -dy / len * SB_POOL_ROPE_WIDTH * 0.5f, ny = dx / len * SB_POOL_ROPE_WIDTH * 0.5f;
    float q[4][2] = { { px + nx, py + ny }, { cx + nx, cy + ny }, { cx - nx, cy - ny }, { px - nx, py - ny } };
    uint8_t tex = pw->texture;
    bool ledges = pw->ledges;
    uint32_t tint = pw->tint;
    pw->texture = (uint8_t)SB_POOL_ROPE_TEXTURE;
    pw->ledges = false;
    pw->tint = 0u; /* the rope keeps its wood colour */
    pw->depth = 4.0f; /* thinner than what hangs on it, or their faces share a plane and flicker */
    put_fill(pw, q, 4);
    pw->texture = tex;
    pw->ledges = ledges;
    pw->tint = tint;
}

/* A bridge plank's rope rail: a strip SB_POOL_RAIL_HEIGHT above its top, and a post up to it at its left end, turned
 * with the plank (Rope Bridge's rails; drawn only). */
static void put_rails(PoolWriter* pw, const SbEdShape* s, float sx, float sy, float rot) {
    if (s->behav_kind != SB_BH_BRIDGE || pw->tri_cap == 0u) return;
    float hw = s->w * 0.5f, top = s->h * 0.5f, c = cosf(rot), sn = sinf(rot);
    float t = SB_POOL_RAIL_T, rh = SB_POOL_RAIL_HEIGHT;
    float quads[2][4][2] = {
        { { -hw, top + rh }, { hw, top + rh }, { hw, top + rh + t }, { -hw, top + rh + t } },
        { { -hw, top }, { -hw + t, top }, { -hw + t, top + rh }, { -hw, top + rh } },
    };
    uint8_t tex = pw->texture;
    bool ledges = pw->ledges;
    uint32_t tint = pw->tint;
    pw->texture = (uint8_t)SB_POOL_ROPE_TEXTURE;
    pw->ledges = false;
    pw->tint = 0u;
    for (int q = 0; q < 2; q++) {
        float w[4][2];
        for (int i = 0; i < 4; i++) {
            w[i][0] = sx + quads[q][i][0] * c - quads[q][i][1] * sn;
            w[i][1] = sy + quads[q][i][0] * sn + quads[q][i][1] * c;
        }
        put_rect(pw, w);
    }
    pw->texture = tex;
    pw->ledges = ledges;
    pw->tint = tint;
}

/* The seven segments of a digit (a top, b top right, c bottom right, d bottom, e bottom left, f top left, g middle). */
static const uint8_t k_seg7[10] = { 0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F };

/* A countdown centred on (cx, cy), in front of the stage (value: SB_COUNTER_*): tenths of a second ("2.0" .. "0.1",
 * a worn crumble's) or a whole number (a topple's), one or two digits; up -1: upside down. */
static void put_digits(PoolWriter* pw, float cx, float cy, uint16_t value, float up) {
    uint16_t v = (uint16_t)(value & SB_COUNTER_VALUE);
    bool whole = (value & SB_COUNTER_WHOLE) != 0u;
    if (v == 0u || pw->tri_cap == 0u) return;
    if (v > 99u) v = 99u;
    uint8_t digit[2] = { (uint8_t)(v / 10u), (uint8_t)(v % 10u) };
    uint8_t nd = (whole && v < 10u) ? 1u : 2u; /* a whole number drops its leading zero */
    uint32_t rects = whole ? 0u : 1u; /* the point, and every lit segment: drawn whole or not at all */
    for (uint8_t d = 2u - nd; d < 2u; d++)
        for (int k = 0; k < 7; k++) rects += (k_seg7[digit[d]] >> k) & 1u;
    if ((uint32_t)pw->tri_used + 2u * rects > pw->tri_end) return;
    float h = SB_POOL_COUNTER_H, w = SB_POOL_COUNTER_W, t = SB_POOL_COUNTER_T, gap = 2.0f * t;
    float x0[2] = { cx - gap * 0.5f - w, cx + gap * 0.5f };
    if (nd == 1u) x0[1] = cx - w * 0.5f;
    for (int d = 2 - (int)nd; d < 2; d++) {
        float l = x0[d], r = x0[d] + w, b = cy - h * 0.5f, m = cy, tp = cy + h * 0.5f;
        float seg[7][4] = { /* x0, y0, x1, y1 */
            { l, tp - t, r, tp }, { r - t, m, r, tp }, { r - t, b, r, m }, { l, b, r, b + t },
            { l, b, l + t, m }, { l, m, l + t, tp }, { l, m - t * 0.5f, r, m + t * 0.5f },
        };
        for (int k = 0; k < 7; k++) {
            if (!((k_seg7[digit[d]] >> k) & 1u)) continue;
            float y0 = cy + (seg[k][1] - cy) * up, y1 = cy + (seg[k][3] - cy) * up;
            float q[4][2] = { { seg[k][0], y0 }, { seg[k][2], y0 }, { seg[k][2], y1 }, { seg[k][0], y1 } };
            put_rect(pw, q);
        }
    }
    if (!whole) {
        float dot[4][2] = { { cx - t * 0.5f, cy - h * 0.5f }, { cx + t * 0.5f, cy - h * 0.5f },
                            { cx + t * 0.5f, cy - h * 0.5f + t }, { cx - t * 0.5f, cy - h * 0.5f + t } };
        put_rect(pw, dot);
    }
}

static void put_counter(PoolWriter* pw, float cx, float cy, uint16_t value) {
    uint32_t tint = pw->tint;
    if (value & SB_COUNTER_WHITE) pw->tint = SB_POOL_COUNTER_WHITE;
    else if (value & SB_COUNTER_AMBER) pw->tint = SB_POOL_COUNTER_AMBER;
    put_digits(pw, cx, cy, value, 1.0f);
    pw->tint = tint;
}

/* Water and lava, over what is seen of the liquid from the front; nothing in them collides. Lava is solid: a surface of
 * strips that ride slow waves, each as deep as the shape. Water is see-through, so what stands in it shows, and strips
 * would show too where they meet: it is one level sheet the size of the shape, swelling as a whole, with a second fainter
 * one over it whose ripples run the other way, as Great Bay's sea. */
static float lava_height(float x, float len, uint32_t frame) {
    float t = (float)(frame % 72000u) * 0.4f;
    return SB_POOL_WATER_AMP * (0.65f * sinf(x * (6.2831853f / len) + t * (6.2831853f / 240.0f)) +
                                0.35f * sinf(x * (6.2831853f / (len * 0.61f)) - t * (6.2831853f / 150.0f)));
}

static float wrap_repeat(float v) { return fmodf(v, SB_POOL_TEX_REPEAT); }

static bool put_water(PoolWriter* pw, const SbEdShape* s, uint32_t frame) {
    float t = (float)(frame % 72000u), depth = pw->depth, z = pw->z, w = s->w;
    float swell = 0.5f * SB_POOL_WATER_AMP * sinf(t * (6.2831853f / 240.0f));
    float top = s->y + s->h * 0.5f - SB_POOL_WATER_AMP + swell, bottom = s->y - s->h * 0.5f;
    float h = top - SB_POOL_WATER_SKIN * 0.5f - bottom, drift = t * 0.16f;
    if (h < 1.0f || !boxes_left(pw, false)) return false;
    uint32_t tint = pw->tint;
    struct SbPoolSkin skin = { SB_POOL_TEX_REPEAT / w, SB_POOL_TEX_REPEAT / h, -wrap_repeat(drift * 0.5f) / w, 0.0f, SB_POOL_WATER_BODY };
    pw->skin = &skin;
    pw->depth = 1.0f;
    pw->z = z + depth * 0.5f - 1.5f; /* what is seen of it from the front, just behind the surface's edge */
    pw->tint = SB_POOL_WATER_DEEP;
    put_block(pw, s->x, bottom + h * 0.5f, w, h, 0.0f, false);
    pw->depth = depth;
    pw->z = z;
    pw->tint = SB_POOL_WATER_TINT;
    skin.scale_v = 12.0f * SB_POOL_TEX_REPEAT / depth;
    skin.move_u = -wrap_repeat(drift) / w;
    skin.move_v = -wrap_repeat(drift * 1.7f) * 12.0f / depth;
    skin.alpha = SB_POOL_WATER_ALPHA;
    put_block(pw, s->x, top, w, SB_POOL_WATER_SKIN, 0.0f, false);
    skin.scale_u *= 2.3f;
    skin.scale_v *= 2.3f;
    skin.move_u = wrap_repeat(drift * 0.8f) / w;
    skin.move_v = wrap_repeat(drift * 0.6f) * 12.0f / depth;
    skin.alpha = SB_POOL_WATER_RIPPLE;
    pw->depth = depth - 2.0f;
    put_block(pw, s->x, top + SB_POOL_WATER_SKIN * 0.5f + 0.25f, w - 2.0f, 0.1f, 0.0f, false);
    pw->skin = NULL;
    pw->tint = tint;
    pw->z = z;
    pw->depth = depth;
    return true;
}

static bool put_liquid(PoolWriter* pw, const SbEdShape* s, uint32_t frame) {
    bool lava = s->behav_kind == SB_BH_LAVA;
    if (s->solidity != SB_SOLID_DECO || s->kind == 1u || s->kind == 2u || s->kind == 4u || s->rot_deg != 0.0f) return false;
    if (!lava) return put_water(pw, s, frame);
    uint32_t room = (uint32_t)((pw->split ? pw->back_end : pw->box_cap - pw->box_used) - pw->box_back) / 2u, cols = (uint32_t)(s->w / SB_POOL_WATER_COL_W);
    if (cols > SB_POOL_WATER_COLS) cols = SB_POOL_WATER_COLS;
    if (cols > room) cols = room;
    if (cols < 1u) cols = 1u;
    if (room < 1u || s->h < 8.0f) return false;
    float cw = s->w / (float)cols, len = cw * 4.0f > 170.0f ? cw * 4.0f : 170.0f;
    float left = s->x - s->w * 0.5f, top = s->y + s->h * 0.5f - SB_POOL_WATER_AMP, bottom = s->y - s->h * 0.5f;
    float drift = (float)(frame % 72000u) * 0.05f;
    float z = pw->z, depth = pw->depth;
    struct SbPoolSkin skin;
    pw->skin = &skin;
    /* the body first, so the surface goes over it: a thin sheet at the front, a strip under each strip of surface */
    for (uint32_t pass = 0; pass < 2u; pass++) {
        for (uint32_t k = 0; k < cols; k++) {
            float x0 = left + cw * (float)k, x1 = x0 + cw, xm = (x0 + x1) * 0.5f;
            float y0 = top + lava_height(x0, len, frame), y1 = top + lava_height(x1, len, frame);
            if (pass == 0u) {
                float h = (y0 + y1) * 0.5f - SB_POOL_WATER_SKIN * 0.5f - bottom, cy = bottom + h * 0.5f;
                skin.scale_u = SB_POOL_TEX_REPEAT / cw;
                skin.scale_v = SB_POOL_TEX_REPEAT / h;
                skin.move_u = -wrap_repeat(xm + drift * 0.5f) / cw;
                skin.move_v = wrap_repeat(cy) / h;
                skin.alpha = 1.0f;
                pw->depth = 1.0f;
                pw->z = z + depth * 0.5f - 1.5f; /* its front just behind the surface's */
                put_block(pw, xm, cy, cw, h, 0.0f, false);
            } else {
                float dx = x1 - x0, dy = y1 - y0, l = sqrtf(dx * dx + dy * dy);
                skin.scale_u = SB_POOL_TEX_REPEAT / l;
                skin.scale_v = 12.0f * SB_POOL_TEX_REPEAT / depth;
                skin.move_u = -wrap_repeat(xm + drift) / l;
                skin.move_v = -wrap_repeat(drift * 1.7f) * 12.0f / depth;
                skin.alpha = 1.0f;
                pw->depth = depth;
                pw->z = z;
                put_block(pw, xm, (y0 + y1) * 0.5f, l, SB_POOL_WATER_SKIN, atan2f(dy, dx), false);
            }
        }
    }
    pw->skin = NULL;
    pw->z = z;
    pw->depth = depth;
    return true;
}

/* A conveyor: a box whose texture runs with it, laid out over the world. */
static bool put_conveyor(PoolWriter* pw, const SbEdShape* s, float x, float y, float rot, bool coll, uint32_t frame) {
    if (s->kind == 1u || s->kind == 2u || s->kind == 4u || !(s->w > 1.0f) || !(s->h > 1.0f)) return false;
    float v = s->behav_a == 0.0f ? SB_DEFAULT_CONVEYOR_SPEED : s->behav_a;
    if (!(v >= -SB_MAX_SPEED && v <= SB_MAX_SPEED)) v = 0.0f;
    struct SbPoolSkin skin = { SB_POOL_TEX_REPEAT / s->w, SB_POOL_TEX_REPEAT / s->h,
                               -wrap_repeat(-fmodf(v * (float)(frame % 72000u), SB_POOL_TEX_REPEAT)) / s->w, 0.0f, 1.0f };
    pw->skin = &skin;
    put_block(pw, x, y, s->w, s->h, rot, coll);
    pw->skin = NULL;
    return true;
}

/* A bending field of ground (Crater Field's, a quicksand pit): n segments between nodes at x, their tops at y, each
 * reaching down to its bottom, which never moves. gone: segments dug right through (NULL: none), neither drawn nor solid.
 * Its surface is one unbroken line: outline loops that share their end nodes, solid from above; a field solid from every
 * side is solid from below too, and gets walls at its own ends. Each loop always holds the same segments and each segment
 * is always drawn by the same slots, so nothing moves but the ground: a box a segment and a triangle on each sloped one.
 * dug: per segment, whether it shows bare earth (NULL: never). */
#define SB_POOL_FIELD_MAX 64u
static void put_field(PoolWriter* pw, const float* x, const float* y, const float* bottom, uint8_t n, const bool* dug,
                      const bool* gone, uint32_t earth) {
    if (n < 1u || n > SB_POOL_FIELD_MAX) return;
    uint8_t mode = pw->solidity;
    bool ledges = pw->ledges, under = mode == SB_SOLID_FULL || mode == SB_SOLID_TOPBOTTOM;
    /* the outline: fewer, longer steps when the loops left cannot hold every node */
    uint32_t loops = pw->outline_cap > pw->outline_used && pw->ops->set_outline && pw->outline_verts >= 5u &&
                     pw->outline_verts <= SB_POOL_MAX_OUTLINE_VERTS ? (uint32_t)(pw->outline_cap - pw->outline_used) : 0u;
    uint32_t m = pw->outline_verts, per = !loops ? 0u : under ? m / 2u - 1u : m - 3u;
    if (mode != SB_SOLID_DECO && loops) {
        uint32_t stride = (n + loops * per - 1u) / (loops * per);
        for (uint32_t at = 0; at < n;) {
            float pts[SB_POOL_MAX_OUTLINE_VERTS][2], down[SB_POOL_MAX_OUTLINE_VERTS];
            uint32_t c = 0, first = at, off = 0, v; /* c edges along the top, off: the edges that are no ground */
            float low = bottom[at];
            pts[0][0] = x[at]; pts[0][1] = y[at];
            down[0] = bottom[at];
            while (c < per && at < n) {
                uint32_t to = at + stride < n ? at + stride : n;
                bool hole = gone != NULL;
                for (uint32_t j = at; j < to; j++) {
                    if (bottom[j] < low) low = bottom[j];
                    if (gone && !gone[j]) hole = false;
                }
                if (hole) off |= 1u << c;
                at = to;
                c++;
                pts[c][0] = x[at]; pts[c][1] = y[at];
                down[c] = bottom[at - 1u];
            }
            v = c + 1u;
            uint32_t back = under ? c + 1u : 2u; /* corners along the bottom, right to left */
            for (uint32_t k = 1; v + back < m; k++, v++) { /* the corners left over go on the wall at its right */
                float u = (float)k / (float)(m - back - c);
                pts[v][0] = x[at];
                pts[v][1] = y[at] + ((under ? down[c] : low) - y[at]) * u;
            }
            if (under) {
                for (uint32_t k = 0; k <= c; k++, v++) {
                    pts[v][0] = pts[c - k][0];
                    pts[v][1] = down[c - k];
                    if (k < c && ((off >> (c - 1u - k)) & 1u)) off |= 1u << v;
                }
            } else {
                pts[v][0] = x[at]; pts[v++][1] = low;
                pts[v][0] = x[first]; pts[v++][1] = low;
            }
            pw->solidity = mode == SB_SOLID_FULL ? (uint8_t)SB_SOLID_TOPBOTTOM : mode;
            /* its ledges: the far ends of the field's first and last top edges, no others */
            uint32_t edge = !ledges ? 0u : (first == 0u ? 1u : 0u) | (at >= n ? 1u << (c - 1u) : 0u);
            pw->ledges = edge != 0u;
            uint8_t slot = pw->outline_used;
            put_outline_loop(pw, pts, (uint8_t)v);
            if (pw->ops->set_outline_edges) pw->ops->set_outline_edges(pw->ctx, slot, off, edge);
        }
        pw->solidity = mode;
        pw->ledges = false;
        for (uint32_t k = 0; mode == SB_SOLID_FULL && k < 2u; k++) { /* its walls: an unseen box under each end */
            uint32_t i = k ? n - 1u : 0u;
            float w = x[i + 1] - x[i], h = (y[i] < y[i + 1] ? y[i] : y[i + 1]) - 0.5f - bottom[i];
            pw->mode = (gone && gone[i]) || h < 0.5f ? SB_POOL_RESERVE : SB_POOL_SOLID_ONLY;
            put_block(pw, (x[i] + x[i + 1]) * 0.5f, bottom[i] + h * 0.5f, w, h, 0.0f, true);
            pw->mode = SB_POOL_DRAW;
        }
    } else if (mode != SB_SOLID_DECO) { /* no loops: a bar a segment, its top on the surface */
        for (uint32_t k = 0; k < n; k++) {
            float dx = x[k + 1] - x[k], dy = y[k + 1] - y[k], l = sqrtf(dx * dx + dy * dy);
            float t = SB_POOL_SOLID_EDGE;
            if (l < 0.01f) continue;
            if (gone && gone[k]) pw->mode = SB_POOL_RESERVE;
            put_block(pw, (x[k] + x[k + 1]) * 0.5f + dy / l * t * 0.5f, (y[k] + y[k + 1]) * 0.5f - dx / l * t * 0.5f, l, t,
                      atan2f(dy, dx), true);
            pw->mode = SB_POOL_DRAW;
        }
    }
    pw->ledges = false;
    pw->solidity = (uint8_t)SB_SOLID_DECO;
    uint32_t tint = pw->tint;
    float z = pw->z;
    for (uint32_t k = 0; k < n; k++) {
        float lo = y[k] < y[k + 1] ? y[k] : y[k + 1];
        /* a hair wider and higher than its segment, so no sky shows through where two meet, and every other one a hair
         * nearer, so that their faces do not share a plane */
        float w = x[k + 1] - x[k] + 0.08f, h = lo - bottom[k] + 0.04f, cx = (x[k] + x[k + 1]) * 0.5f, cy = bottom[k] + h * 0.5f;
        bool here = !(gone && gone[k]);
        pw->tint = dug && dug[k] ? earth : tint;
        pw->z = z + (k & 1u ? 0.04f : 0.0f);
        if (here && w > 0.01f && h > 0.05f && boxes_left(pw, false)) {
            struct SbPoolSkin skin = { SB_POOL_TEX_REPEAT / w, SB_POOL_TEX_REPEAT / h, -wrap_repeat(cx) / w,
                                       wrap_repeat(cy) / h, 1.0f };
            pw->skin = &skin;
            put_block(pw, cx, cy, w, h, 0.0f, false);
            pw->skin = NULL;
        } else if (pw->split && boxes_left(pw, false)) {
            park_slot(pw, (uint16_t)(pw->box_cap - ++pw->box_back));
        }
        uint32_t hi = y[k] > y[k + 1] ? k : k + 1u, lw = hi == k ? k + 1u : k;
        uint16_t tri = pw->tri_used;
        pw->z = z + (k & 1u ? 0.12f : 0.08f);
        if (here) put_right_tri(pw, x[hi], lo, x[lw] - x[hi], 0.0f, 0.0f, y[hi] - lo);
        if (pw->split && pw->tri_used == tri && tri < pw->tri_end) {
            pw->ops->set_tri_transform(pw->ctx, tri, 0.0f, -9500.0f, 1.0f, 1.0f, 0.0f, false);
            pw->tri_used++;
        }
    }
    pw->z = z;
    pw->tint = tint;
    pw->solidity = mode;
    pw->ledges = ledges;
}

/* Whether shape i is part of a field of ground the engine has (a crater's or a pit's), and how many segments it draws:
 * the first of a field's shapes draws all of it. */
static bool ground_segments(const SbEditor* ed, uint16_t i, const SbPoolLive* live, uint16_t* segs) {
    const SbEdShape* s = &ed->doc.shapes[i];
    bool crater = s->behav_kind == SB_BH_CRATER && !(s->behav_cw & SB_CRATER_FLAG_SWITCH);
    *segs = 0;
    if (!crater && s->behav_kind != SB_BH_SAND) return false;
    int pit = crater ? 0 : (int)(s->behav_a + 0.5f);
    if (crater ? (!live->ground || !live->ground->n || live->ground->n > SB_CRATER_MAX_SEGS)
               : (!live->sands || pit < 0 || pit >= (int)SB_MAX_SANDS || !live->sands[pit].n ||
                  live->sands[pit].n > SB_SAND_MAX_SEGS)) return false;
    for (uint16_t j = 0; j < i; j++) {
        const SbEdShape* o = &ed->doc.shapes[j];
        if (crater ? o->behav_kind == SB_BH_CRATER && !(o->behav_cw & SB_CRATER_FLAG_SWITCH)
                   : o->behav_kind == SB_BH_SAND && (int)(o->behav_a + 0.5f) == pit) return true;
    }
    *segs = crater ? live->ground->n : live->sands[pit].n;
    return true;
}

/* Draws the field shape i is part of, once. False: no field to draw, so it is drawn as it is. */
static bool put_ground(PoolWriter* pw, const SbEditor* ed, uint16_t i, const SbPoolLive* live) {
    const SbEdShape* s = &ed->doc.shapes[i];
    uint16_t segs;
    if (!ground_segments(ed, i, live, &segs)) return false;
    if (!segs) return true;
    bool crater = s->behav_kind == SB_BH_CRATER;
    int pit = crater ? 0 : (int)(s->behav_a + 0.5f);
    pw->z = s->z;
    pw->depth = s->depth > 0.0f ? s->depth : SB_ED_DEFAULT_DEPTH;
    pw->texture = (uint8_t)(s->texture % 16u);
    pw->solidity = s->solidity < SB_SOLIDITY_COUNT ? s->solidity : (uint8_t)SB_SOLID_FULL;
    pw->ledges = s->solidity != SB_SOLID_DECO && (s->flags & SB_SHAPE_LEDGES) != 0u;
    float y[SB_POOL_FIELD_MAX + 1u], bottom[SB_POOL_FIELD_MAX];
    if (crater) {
        const SbCraterState* c = live->ground;
        bool dug[SB_POOL_FIELD_MAX], gone[SB_POOL_FIELD_MAX];
        for (uint32_t k = 0; k <= c->n; k++) y[k] = c->ry[k] - c->d[k];
        for (uint32_t k = 0; k < c->n; k++) dug[k] = c->d[k] + c->d[k + 1] > 2.0f * SB_CRATER_DUG_LEVEL;
        for (uint32_t k = 0; k < c->n; k++) gone[k] = sb_crater_hole(c, k);
        put_field(pw, c->rx, y, c->bottom, c->n, dug, gone, SB_CRATER_EARTH_TINT);
    } else {
        const SbSandState* q = &live->sands[pit];
        for (uint32_t k = 0; k <= q->n; k++) y[k] = q->ry[k] + s->h * 0.5f - q->d[k];
        for (uint32_t k = 0; k < q->n; k++) bottom[k] = (q->ry[k] + q->ry[k + 1]) * 0.5f - s->h * 0.5f;
        put_field(pw, q->rx, y, bottom, q->n, NULL, NULL, 0u);
    }
    return true;
}

/* A bridge plank's floor: a box whose top runs from right above one of its nodes to right above the other, so that
 * neighbours' tops always meet, however they are turned, and the outer ones meet the cliffs. What is seen of the plank
 * turns about its middle, and opens and closes gaps at its corners. */
static void put_plank_floor(PoolWriter* pw, const SbEdShape* s, float x, float y, float rot) {
    pw->solidity = s->solidity < SB_SOLIDITY_COUNT ? s->solidity : (uint8_t)SB_SOLID_FULL;
    pw->ledges = (s->flags & SB_SHAPE_LEDGES) != 0u;
    float hh = s->h * 0.5f;
    put_block(pw, x + sinf(rot) * hh, y + hh - cosf(rot) * hh, s->w, s->h, rot, true);
}

/* ghost: drawn like a decoration (filled, no collision), as a falling worn crumble. */
static void put_shape(PoolWriter* pw, const SbEdShape* s, bool live, uint32_t frame, float pend_angle, float ox,
                      float oy, bool ghost) {
    float sx = s->x + ox, sy = s->y + oy, rot = s->rot_deg * SB_POOL_DEG2RAD;
    if (live) animate(s, frame, pend_angle, &sx, &sy, &rot);
    pw->z = s->z;
    put_rope(pw, s, ox, oy, sx, sy);
    put_rails(pw, s, sx, sy, rot);
    pw->z = s->z;
    pw->depth = s->depth > 0.0f ? s->depth : SB_ED_DEFAULT_DEPTH;
    float c = cosf(rot), sn = sinf(rot);
    bool solid = s->solidity != SB_SOLID_DECO && !ghost;
    bool coll = live && solid;
    pw->ledges = solid && (s->flags & SB_SHAPE_LEDGES) != 0u;
    pw->solidity = s->solidity < SB_SOLIDITY_COUNT ? s->solidity : (uint8_t)SB_SOLID_FULL;
    float local[SB_ED_MAX_POLY_PTS][2];
    uint8_t n = 0;
    pw->texture = (uint8_t)(s->texture % 16u);
    if ((s->behav_kind == SB_BH_WATER || s->behav_kind == SB_BH_LAVA) && put_liquid(pw, s, live ? frame : 0u)) return;
    if (s->behav_kind == SB_BH_CONVEYOR && put_conveyor(pw, s, sx, sy, rot, coll, live ? frame : 0u)) return;
    if (s->kind == 4u && s->poly_count >= 3u) {
        n = s->poly_count > SB_ED_MAX_POLY_PTS ? (uint8_t)SB_ED_MAX_POLY_PTS : s->poly_count;
        for (uint8_t i = 0; i < n; i++) { local[i][0] = s->poly_pts[i][0]; local[i][1] = s->poly_pts[i][1]; }
        n = prune_spikes(local, n);
        if (n < 3u) return;
    } else if (s->kind == 1u) { /* wedge rising to the right; mirror: to the left */
        float hw = s->w * 0.5f, hh = s->h * 0.5f;
        bool mirror = (s->flags & 2u) != 0u;
        local[0][0] = -hw; local[0][1] = -hh;
        local[1][0] = mirror ? -hw : hw; local[1][1] = hh;
        local[2][0] = hw; local[2][1] = -hh;
        n = 3;
    } else if (s->kind == 2u && pw->tri_cap > 0u) { /* circle: the baker's 16-gon with a flat top, clockwise */
        for (uint8_t i = 0; i < 16u; i++) {
            float a = 3.14159265f / 2.0f + 3.14159265f / 16.0f - (float)i * 3.14159265f / 8.0f;
            local[i][0] = s->w * 0.5f * cosf(a);
            local[i][1] = s->h * 0.5f * sinf(a);
        }
        n = 16;
    } else if (solid || pw->tri_cap == 0u || (pw->split && ghost && boxes_left(pw, false))) {
        put_block(pw, sx, sy, s->w, s->h, rot, coll);
        if (coll && pw->solidity == SB_SOLID_BELOW && pw->ledges) {
            float hw = s->w * 0.5f, hh = s->h * 0.5f;
            float box[4][2] = { { -hw, hh }, { hw, hh }, { hw, -hh }, { -hw, -hh } }; /* clockwise */
            float wb[4][2];
            for (uint8_t i = 0; i < 4u; i++) {
                wb[i][0] = sx + box[i][0] * c - box[i][1] * sn;
                wb[i][1] = sy + box[i][0] * sn + box[i][1] * c;
            }
            put_ledge_stubs(pw, wb, 4u);
        }
        return;
    } else { /* decoration box or slab: filled, no collision (a rectangle: two triangle slots) */
        float hw = s->w * 0.5f, hh = s->h * 0.5f;
        local[0][0] = -hw; local[0][1] = -hh;
        local[1][0] = -hw; local[1][1] = hh;
        local[2][0] = hw; local[2][1] = hh;
        local[3][0] = hw; local[3][1] = -hh;
        n = 4;
    }
    float world[SB_ED_MAX_POLY_PTS][2];
    for (uint8_t i = 0; i < n; i++) {
        world[i][0] = sx + local[i][0] * c - local[i][1] * sn;
        world[i][1] = sy + local[i][0] * sn + local[i][1] * c;
    }
    if (n == 4u && s->kind != 4u && s->kind != 1u && s->kind != 2u) put_rect(pw, world);
    else put_fill(pw, world, n);
    if (!(solid && pw->tri_cap > 0u && put_outline_loop(pw, world, n)) && (solid || pw->tri_cap == 0u))
        put_outline_bars(pw, world, n, coll);
    if (coll && pw->solidity == SB_SOLID_BELOW && pw->ledges) put_ledge_stubs(pw, world, n);
}

/* The shape is written: what it left of its drawn-only slots is parked, and the next one's start after them. */
static void end_shape(PoolWriter* pw) {
    if (!pw->split) return;
    while (pw->box_back < pw->back_end) park_slot(pw, (uint16_t)(pw->box_cap - ++pw->box_back));
    for (; pw->tri_used < pw->tri_end; pw->tri_used++)
        if (pw->ops->set_tri_transform) pw->ops->set_tri_transform(pw->ctx, pw->tri_used, 0.0f, -9500.0f, 1.0f, 1.0f, 0.0f, false);
}

/* The gravity orb's state, so it can be read at a glance: a ring of ticks round it and a number on it. Ready: a green
 * ring that empties as it is hit, and the damage it still takes. Resting: a red ring that fills, and the seconds left.
 * While the match is drawn upside down so is this, to be read the right way up. */
static void put_gauge(PoolWriter* pw, const SbEdShape* s, uint16_t value) {
    bool rest = (value & SB_COUNTER_AMBER) != 0u;
    float up = (value & SB_COUNTER_FLIP) ? -1.0f : 1.0f, full = rest ? SB_ORB_COOLDOWN / 60.0f : SB_ORB_CHARGE;
    float part = (float)(value & SB_COUNTER_VALUE) / full, r = (s->w > s->h ? s->w : s->h) * 0.5f + SB_POOL_GAUGE_GAP;
    if (rest) part = 1.0f - part;
    uint32_t lit = (uint32_t)(part * (float)SB_POOL_GAUGE_TICKS + 0.999f);
    float depth = s->depth > 0.0f ? s->depth : SB_ED_DEFAULT_DEPTH;
    pw->texture = (uint8_t)SB_POOL_COUNTER_TEXTURE;
    pw->ledges = false;
    pw->solidity = (uint8_t)SB_SOLID_DECO;
    float z = pw->z; /* the orb's */
    pw->depth = 4.0f;
    for (uint32_t k = 0; k < SB_POOL_GAUGE_TICKS; k++) { /* clockwise from the top */
        float a = 6.2831853f * ((float)k + 0.5f) / (float)SB_POOL_GAUGE_TICKS, sn = sinf(a), c = cosf(a) * up;
        pw->tint = k < lit ? (rest ? SB_POOL_GAUGE_REST : SB_POOL_GAUGE_READY) : SB_POOL_GAUGE_OFF;
        put_block(pw, s->x + sn * r, s->y + c * r, r * 0.4f, 2.0f, atan2f(-sn, c), false);
    }
    pw->z = z + depth * 0.5f + 1.0f; /* the number, in front of the orb */
    pw->depth = 1.0f;
    pw->tint = rest ? SB_POOL_COUNTER_AMBER : SB_POOL_GAUGE_NUMBER;
    put_digits(pw, s->x, s->y, value, up);
    pw->tint = 0u;
}

/* What a fighter throws up going into or out of water (SbSplash): drops that fly apart and fall back, and a ring of foam
 * that spreads on the surface. */
static void put_splashes(PoolWriter* pw, const SbEdShape* s, uint16_t shape, const SbSplash* list) {
    float top = s->y + s->h * 0.5f - SB_POOL_WATER_AMP;
    pw->texture = (uint8_t)SB_POOL_COUNTER_TEXTURE;
    pw->ledges = false;
    pw->solidity = (uint8_t)SB_SOLID_DECO;
    for (uint32_t i = 0; i < SB_SPLASHES; i++) {
        const SbSplash* sp = &list[i];
        uint16_t end = (uint16_t)(pw->box_back + SB_POOL_SPLASH_BOXES); /* each splash has its own slots too */
        bool on = sp->age && sp->age <= SB_SPLASH_FRAMES && sp->shape == shape;
        float t = (float)sp->age, u = t / (float)SB_SPLASH_FRAMES, size = sp->size;
        for (uint32_t k = 0; k + 1u < SB_POOL_SPLASH_BOXES && pw->box_back < pw->back_end; k++) {
            /* each drop's speed aside and up, its size and its place in depth */
            static const float drop[SB_POOL_SPLASH_BOXES - 1u][4] = {
                { -0.12f, 1.95f, 2.6f, 2.0f }, { 0.24f, 1.7f, 3.2f, -3.0f }, { -0.42f, 1.45f, 2.9f, 5.0f }, { 0.52f, 1.6f, 2.1f, 4.0f },
                { -0.7f, 1.2f, 2.2f, -4.0f }, { 0.8f, 1.05f, 2.7f, 1.0f }, { -0.3f, 1.0f, 3.4f, -1.0f }, { 0.05f, 1.35f, 3.6f, 0.0f } };
            const float* p = drop[k];
            float dx = p[0] * t * size, dy = (p[1] * t - 0.055f * t * t) * size, d = p[2] * size * (1.0f - 0.6f * u);
            pw->tint = SB_POOL_SPLASH_TINT;
            pw->z = p[3];
            pw->depth = d;
            if (on && dy > -d) put_block(pw, sp->x + dx, top + dy, d, d, p[0] * t * 0.3f, false);
            else park_slot(pw, (uint16_t)(pw->box_cap - ++pw->box_back));
        }
        if (on && pw->box_back < pw->back_end) {
            struct SbPoolSkin foam = { 1.0f, 1.0f, 0.0f, 0.0f, 0.75f * (1.0f - u) };
            pw->skin = &foam;
            pw->z = 0.0f;
            pw->depth = (10.0f + 1.1f * t) * size;
            put_block(pw, sp->x, top + SB_POOL_WATER_SKIN * 0.5f + 0.4f, (10.0f + 1.1f * t) * size, 0.6f, 0.0f, false);
            pw->skin = NULL;
        }
        while (pw->box_back < end && pw->box_back < pw->back_end) park_slot(pw, (uint16_t)(pw->box_cap - ++pw->box_back));
    }
    pw->tint = 0u;
}

uint16_t sb_live_pool_sync2(const SbEditor* ed, uint16_t box_capacity, uint16_t tri_capacity,
                            const SbLivePoolOps* ops, void* ctx, uint16_t* tris_used) {
    return sb_live_pool_sync_live(ed, box_capacity, tri_capacity, ops, ctx, tris_used, NULL);
}

uint16_t sb_live_pool_sync_frame(const SbEditor* ed, uint16_t box_capacity, uint16_t tri_capacity,
                                 const SbLivePoolOps* ops, void* ctx, uint16_t* tris_used, uint32_t frame) {
    SbPoolLive live;
    memset(&live, 0, sizeof(live));
    live.frame = frame;
    return sb_live_pool_sync_live(ed, box_capacity, tri_capacity, ops, ctx, tris_used, &live);
}

uint16_t sb_live_pool_sync_live(const SbEditor* ed, uint16_t box_capacity, uint16_t tri_capacity,
                                const SbLivePoolOps* ops, void* ctx, uint16_t* tris_used, const SbPoolLive* live) {
    if (!ed || !ops) return 0u;
    PoolWriter pw = { ops, ctx, box_capacity, 0u, ops->set_tri_transform ? tri_capacity : 0u, 0u,
                      (uint8_t)SB_POOL_EDIT_TEXTURE, SB_POOL_NO_OWNER, 0.0f, SB_POOL_DRAFT_DEPTH,
                      live ? live->outlines : 0u, 0u, live ? live->outline_verts : 0u, false, (uint8_t)SB_SOLID_FULL, 0u, NULL,
                      false, 0u, 0u, 0u, (uint8_t)SB_POOL_DRAW };
    pw.tri_end = pw.tri_cap;
    if (ed->active) {
        for (uint8_t p = 0; p < SB_ED_MAX_PLAYERS; p++) {
            const SbPlayerState* pl = &ed->players[p];
            pw.texture = (uint8_t)SB_POOL_EDIT_TEXTURE;
            if (pl->joined && pl->tool == SB_TOOL_POLYGON) put_draft(&pw, pl);
        }
    }
    bool playing = !ed->active;
    pw.split = playing && live;
    for (uint16_t i = 0; i < ed->doc.shape_count && i < SB_ED_MAX_SHAPES; i++) {
        /* In playtest, a crumbled or broken shape is gone (its slots stay hidden, and with them its collision)
         * and a crumbling one shakes or falls by its offset. */
        /* A baked shape left as baked is drawn (and collides) as baked: the pool only draws it once changed. */
        if (sb_editor_shape_pristine(ed, i)) continue;
        const SbEdShape* at = &ed->doc.shapes[i];
        if (pw.split) {
            uint16_t segs = 0;
            bool field = ground_segments(ed, i, live, &segs);
            uint32_t nb, nt;
            drawn_need(at, live, field, segs, &nb, &nt);
            uint32_t room = (uint32_t)(pw.box_cap - pw.box_used - pw.box_back);
            if (nb > room) {
                nb = room;
                if (at->solidity != SB_SOLID_DECO) nt += 2u; /* no box left to draw it falling: triangles */
            }
            pw.back_end = (uint16_t)(pw.box_back + nb);
            pw.tri_end = nt < (uint32_t)(pw.tri_cap - pw.tri_used) ? (uint16_t)(pw.tri_used + nt) : pw.tri_cap;
            pw.owner = i;
        }
        bool gone = playing && live && ((live->hidden >> i) & 1u), ghost = playing && live && ((live->ghost >> i) & 1u);
        if (gone || ghost) { /* its slots stay its own until it is back */
            pw.mode = SB_POOL_RESERVE;
            put_shape(&pw, &ed->doc.shapes[i], true, live->frame, 0.0f, 0.0f, 0.0f, false);
            pw.mode = SB_POOL_DRAW;
            if (gone) { end_shape(&pw); continue; }
        }
        float ox = (playing && live) ? live->offset[i][0] : 0.0f, oy = (playing && live) ? live->offset[i][1] : 0.0f;
        pw.owner = i;
        pw.tint = (playing && live && (live->tint[i] >> 24) == 1u) ? live->tint[i] : 0u;
        if (playing && live && put_ground(&pw, ed, i, live)) { end_shape(&pw); continue; }
        const SbEdShape* sh = &ed->doc.shapes[i];
        SbEdShape scaled;
        float k = (playing && live) ? live->scale_x[i] : 0.0f;
        bool narrowed = k == k && k > 0.0f && k != 1.0f;
        if (playing && live && !ghost && sh->behav_kind == SB_BH_CRUMBLE && (narrowed || pw.tint || ox != 0.0f || oy != 0.0f)) {
            /* A crumble shakes and unfolds to look at only: until it falls its floor is whole and where it was. */
            pw.mode = SB_POOL_SOLID_ONLY;
            put_shape(&pw, sh, true, live->frame, 0.0f, 0.0f, 0.0f, false);
            pw.mode = SB_POOL_DRAW;
            ghost = true;
        }
        if (playing && live && !ghost && sh->behav_kind == SB_BH_BRIDGE && sh->solidity != SB_SOLID_DECO &&
            sh->kind != 1u && sh->kind != 2u && sh->kind != 4u && boxes_left(&pw, false)) {
            float sx = sh->x + ox, sy = sh->y + oy, rot = sh->rot_deg * SB_POOL_DEG2RAD;
            animate(sh, live->frame, live->angle[i], &sx, &sy, &rot);
            scaled = *sh;
            if (narrowed) scaled.w *= k < 0.01f ? 0.01f : k > 4.0f ? 4.0f : k;
            pw.mode = SB_POOL_SOLID_ONLY;
            put_plank_floor(&pw, &scaled, sx, sy, rot);
            pw.mode = SB_POOL_DRAW;
            ghost = true;
        }
        if (narrowed) { /* narrowed or stretched about its centre */
            if (k < 0.01f) k = 0.01f;
            if (k > 4.0f) k = 4.0f;
            scaled = *sh;
            scaled.w *= k;
            for (uint8_t p = 0; p < SB_ED_MAX_POLY_PTS; p++) scaled.poly_pts[p][0] *= k;
            sh = &scaled;
        }
        if (playing && live && sh->behav_kind == SB_BH_TOPPLE && sh->solidity == SB_SOLID_FULL &&
            fabsf(live->angle[i]) > 1.5f) { /* a tower lying down is a bridge: jump up through it, stand on it */
            if (sh != &scaled) scaled = *sh;
            scaled.solidity = (uint8_t)SB_SOLID_ABOVE;
            sh = &scaled;
        }
        put_shape(&pw, sh, playing, live ? live->frame : 0u, (playing && live) ? live->angle[i] : 0.0f,
                  ox, oy, ghost);
        if (playing && live && at->behav_kind == SB_BH_ORB && live->counter[i]) put_gauge(&pw, at, live->counter[i]);
        if (playing && live && at->behav_kind == SB_BH_WATER && live->splash) put_splashes(&pw, at, i, live->splash);
        end_shape(&pw);
    }
    pw.back_end = pw.box_back;
    pw.tri_end = pw.tri_cap;
    if (playing && live) {
        /* Worn crumbles' countdowns, under each shape where it rests, in front, after every shape. */
        pw.owner = SB_POOL_NO_OWNER;
        pw.ledges = false;
        pw.solidity = (uint8_t)SB_SOLID_DECO;
        pw.texture = (uint8_t)SB_POOL_COUNTER_TEXTURE;
        pw.tint = SB_POOL_COUNTER_TINT;
        pw.depth = 1.0f;
        for (uint16_t i = 0; i < ed->doc.shape_count && i < SB_ED_MAX_SHAPES; i++) {
            if (!live->counter[i] || ((live->hidden >> i) & 1u) || ed->doc.shapes[i].behav_kind == SB_BH_ORB) continue;
            const SbEdShape* sh = &ed->doc.shapes[i];
            pw.z = sh->z + (sh->depth > 0.0f ? sh->depth : SB_ED_DEFAULT_DEPTH) * 0.5f + 2.0f;
            put_counter(&pw, sh->x, sh->y - sh->h * 0.5f - SB_POOL_COUNTER_GAP, live->counter[i]);
        }
    }
    pw.owner = SB_POOL_NO_OWNER;
    pw.tint = 0u;
    pw.ledges = false;
    pw.solidity = (uint8_t)SB_SOLID_FULL;
    pw.z = 0.0f;
    pw.depth = SB_POOL_DRAFT_DEPTH;
    if (ed->active) {
        /* Flippers and item spawners are game objects that appear in playtest; while editing, a diamond marks
         * each one (metal for flippers, lava for item spawners) so it can be seen, grabbed and moved. */
        for (uint16_t i = 0; i < ed->doc.obj_count; i++) {
            const SbEdObject* ob = &ed->doc.objects[i];
            float r = SB_POOL_OBJECT_MARKER;
            float d[4][2] = { { ob->x, ob->y + r }, { ob->x + r, ob->y }, { ob->x, ob->y - r }, { ob->x - r, ob->y } };
            pw.texture = (uint8_t)(ob->kind == SB_OBJ_FLIPPER ? SB_POOL_FLIPPER_TEXTURE : SB_POOL_ITEM_TEXTURE);
            put_fill(&pw, d, 4);
        }
    }
    for (uint16_t i = pw.box_used; i + pw.box_back < box_capacity; i++) park_slot(&pw, i);
    if (ops->set_tri_transform) {
        for (uint16_t i = pw.tri_used; i < pw.tri_cap; i++) {
            ops->set_tri_transform(ctx, i, 0.0f, -9500.0f, 1.0f, 1.0f, 0.0f, false);
        }
    }
    if (ops->set_outline) {
        for (uint8_t i = pw.outline_used; i < pw.outline_cap; i++) {
            if (ops->set_ledges) ops->set_ledges(ctx, true, i, false);
            if (ops->set_one_way) ops->set_one_way(ctx, true, i, (uint8_t)SB_SOLID_FULL);
            ops->set_outline(ctx, i, NULL, 0u, SB_POOL_NO_OWNER, false);
        }
    }
    if (ops->set_cursor_pos) {
        for (uint8_t p = 0; p < SB_ED_MAX_PLAYERS; p++) {
            const SbPlayerState* pl = &ed->players[p];
            ops->set_cursor_pos(ctx, p, pl->cursor_x, pl->cursor_y, ed->active && pl->joined);
        }
    }
    if (tris_used) *tris_used = pw.tri_used;
    return (uint16_t)(pw.box_used + pw.box_back);
}

uint16_t sb_live_pool_sync(const SbEditor* ed, uint16_t pool_capacity,
                           const SbLivePoolOps* ops, void* ctx) {
    return sb_live_pool_sync2(ed, pool_capacity, 0u, ops, ctx, NULL);
}
