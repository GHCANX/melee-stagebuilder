#include "gr_stagebuilder.h"

#include <math.h>
#include <string.h>

static uint16_t read_be16(const uint8_t* p) {
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

static uint32_t read_be32(const uint8_t* p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8)  | (uint32_t)p[3];
}

static float read_bef32(const uint8_t* p) {
    uint32_t bits = read_be32(p);
    float f = 0.0f;
    memcpy(&f, &bits, sizeof(f));
    return f;
}

static float clampf_nan(float v, float lo, float hi) {
    if (!(v == v)) return 0.0f;
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static void sanitize_title(char dst[24], const uint8_t* src) {
    int n = 0;
    for (int i = 0; i < 23 && src[i]; i++) {
        char ch = (char)src[i];
        if ((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
            (ch >= '0' && ch <= '9') || ch == ' ' || ch == ':' || ch == '-' || ch == '\'') {
            dst[n++] = ch;
        }
    }
    while (n > 0 && dst[n - 1] == ' ') n--;
    dst[n] = '\0';
}

uint8_t sb_title_alpha(uint32_t age) {
    if (age >= SB_TITLE_DURATION) return 0u;
    if (age < 15u) return (uint8_t)(age * 17u);
    if (age > 150u) return (uint8_t)((SB_TITLE_DURATION - age) * 8u);
    return 255u;
}

int sb_load_table(SbStageState* st, const uint8_t* data, uint32_t len) {
    memset(st, 0, sizeof(*st));
    if (!data || len < SB_BEHAV_HEADER_SIZE) {
        return -1;
    }
    uint32_t magic = read_be32(data + 0);
    uint16_t version = read_be16(data + 4);
    uint16_t nbh = read_be16(data + 6);
    uint16_t nob = read_be16(data + 8);
    uint16_t flags = read_be16(data + 10);
    if (magic != SB_BEHAV_MAGIC || version != SB_BEHAV_VERSION) {
        return -1;
    }
    uint32_t need = SB_BEHAV_HEADER_SIZE + (uint32_t)nbh * SB_BEHAV_ENTRY_SIZE + (uint32_t)nob * SB_OBJ_ENTRY_SIZE;
    if (len < need) {
        return -1;
    }
    sanitize_title(st->name, data + 12);
    st->flags = flags;
    st->title_age = 0;

    uint16_t keep_bh = nbh > SB_MAX_BEHAVIOURS ? SB_MAX_BEHAVIOURS : nbh;
    st->behav_count = keep_bh;
    for (uint16_t i = 0; i < keep_bh; i++) {
        const uint8_t* e = data + SB_BEHAV_HEADER_SIZE + (uint32_t)i * SB_BEHAV_ENTRY_SIZE;
        SbBehaviourState* bs = &st->behaviours[i];
        bs->desc.kind      = e[0];
        bs->desc.flags     = e[1];
        bs->desc.group_idx = read_be16(e + 2);
        bs->desc.jobj_idx  = read_be16(e + 4);
        bs->desc.period    = read_be16(e + 6);
        bs->desc.x         = read_bef32(e + 8);
        bs->desc.y         = read_bef32(e + 12);
        bs->desc.w         = read_bef32(e + 16);
        bs->desc.h         = read_bef32(e + 20);
        bs->desc.rot       = read_bef32(e + 24);
        bs->desc.param_a   = read_bef32(e + 28);
        bs->desc.param_b   = read_bef32(e + 32);
        bs->phase = SB_PHASE_IDLE;
        bs->timer = 0;
        bs->cooldown = 0;
        bs->fall_y = 0.0f;
    }

    uint32_t obj_base = SB_BEHAV_HEADER_SIZE + (uint32_t)nbh * SB_BEHAV_ENTRY_SIZE;
    uint16_t keep_ob = nob > SB_MAX_OBJECTS ? SB_MAX_OBJECTS : nob;
    st->obj_count = keep_ob;
    for (uint16_t j = 0; j < keep_ob; j++) {
        const uint8_t* o = data + obj_base + (uint32_t)j * SB_OBJ_ENTRY_SIZE;
        SbObjectState* os = &st->objects[j];
        os->desc.kind      = o[0];
        os->desc.item_kind = o[1];
        os->desc.jobj_idx  = read_be16(o + 2);
        os->desc.period    = read_be16(o + 4);
        os->desc.reserved  = read_be16(o + 6);
        os->desc.x         = read_bef32(o + 8);
        os->desc.y         = read_bef32(o + 12);
        os->live_gobj      = NULL;
        os->timer          = 0;
    }
    return (int)(keep_bh + keep_ob);
}

/* Oriented bounding box hit check against active fighter hitboxes (matches canvas_core.h struck()). */
static bool shape_struck(const SbBehaviourDesc* d, const SbFighterSnapshot* fighters, uint32_t fighter_count) {
    float c = cosf(d->rot), s = sinf(d->rot);
    float hw = d->w * 0.5f, hh = d->h * 0.5f;
    for (uint32_t f = 0; f < fighter_count; f++) {
        uint8_t nh = fighters[f].hitbox_count;
        if (nh > SB_MAX_HITBOXES) nh = SB_MAX_HITBOXES;
        for (uint8_t h = 0; h < nh; h++) {
            const SbHitboxSnapshot* hb = &fighters[f].hitboxes[h];
            float dx = hb->x - d->x, dy = hb->y - d->y;
            float lx = c * dx + s * dy;
            float ly = -s * dx + c * dy;
            if (fabsf(lx) <= hw + hb->radius && fabsf(ly) <= hh + hb->radius) {
                return true;
            }
        }
    }
    return false;
}

/* Check that no fighter overlaps the shape's regrow clearance radius (matches canvas_core.h behavStep()). */
static bool shape_clear_of_fighters(const SbBehaviourDesc* d, const SbFighterSnapshot* fighters, uint32_t fighter_count) {
    float rx = d->w * 0.5f + SB_CRUMBLE_CLEAR_MARGIN;
    float ry = d->h * 0.5f + SB_CRUMBLE_CLEAR_MARGIN;
    float r = rx > ry ? rx : ry;
    for (uint32_t f = 0; f < fighter_count; f++) {
        if (fabsf(fighters[f].x - d->x) < r && fabsf(fighters[f].y - d->y) < r) {
            return false;
        }
    }
    return true;
}

static void step_behaviours(SbStageState* st, const SbFighterSnapshot* fighters, uint32_t fighter_count,
                            const SbHostOps* ops, void* ctx) {
    bool stood[SB_MAX_BEHAVIOURS];
    memset(stood, 0, sizeof(stood));

    /* 1. Fighter floor interactions (crumble contact, bounce launch, conveyor slide). */
    for (uint32_t f = 0; f < fighter_count; f++) {
        const SbFighterSnapshot* ft = &fighters[f];
        if (!ft->grounded || ft->floor_group < 0) continue;
        for (uint16_t i = 0; i < st->behav_count; i++) {
            SbBehaviourState* bs = &st->behaviours[i];
            if ((int32_t)bs->desc.group_idx != ft->floor_group) continue;
            if (bs->phase == SB_PHASE_GONE) continue;

            if (bs->desc.kind == SB_BH_CRUMBLE) {
                stood[i] = true;
            } else if (bs->desc.kind == SB_BH_BOUNCE) {
                if (!ft->state_owns_pos && bs->cooldown == 0 && ops && ops->apply_bounce) {
                    float v = clampf_nan(bs->desc.param_a, 0.0f, SB_MAX_SPEED);
                    if (v == 0.0f) v = SB_DEFAULT_BOUNCE_POWER;
                    ops->apply_bounce(ctx, ft->gobj, v);
                    bs->cooldown = 6;
                }
            } else if (bs->desc.kind == SB_BH_CONVEYOR) {
                if (ops && ops->apply_conveyor) {
                    float v = clampf_nan(bs->desc.param_a, -SB_MAX_SPEED, SB_MAX_SPEED);
                    if (v == 0.0f) v = SB_DEFAULT_CONVEYOR_SPEED;
                    ops->apply_conveyor(ctx, ft->gobj, v * cosf(bs->desc.rot), v * sinf(bs->desc.rot));
                }
            }
        }
    }

    /* 2. Crumble & breakable timers, shake/fall offsets, and fighter-safe regrow. */
    for (uint16_t i = 0; i < st->behav_count; i++) {
        SbBehaviourState* bs = &st->behaviours[i];
        if (bs->cooldown > 0) bs->cooldown--;
        uint8_t ty = bs->desc.kind;
        if (ty != SB_BH_CRUMBLE && ty != SB_BH_BREAKABLE) continue;
        uint16_t regrow = (ty == SB_BH_BREAKABLE && bs->desc.period) ? bs->desc.period : SB_REGROW_FRAMES;

        if (bs->phase == SB_PHASE_GONE) {
            if (bs->timer < regrow) {
                bs->timer++;
                if (ty == SB_BH_CRUMBLE && bs->desc.jobj_idx != SB_NO_INDEX && ops && ops->set_joint_offset) {
                    float t = (float)bs->timer;
                    bs->fall_y = -0.5f * SB_CRUMBLE_FALL_G * t * t;
                    ops->set_joint_offset(ctx, bs->desc.jobj_idx, 0.0f, bs->fall_y);
                }
            } else if (shape_clear_of_fighters(&bs->desc, fighters, fighter_count)) {
                bs->phase = SB_PHASE_IDLE;
                bs->timer = 0;
                bs->fall_y = 0.0f;
                if (bs->desc.jobj_idx != SB_NO_INDEX) {
                    if (ops && ops->set_joint_offset) ops->set_joint_offset(ctx, bs->desc.jobj_idx, 0.0f, 0.0f);
                    if (ops && ops->set_joint_hidden) ops->set_joint_hidden(ctx, bs->desc.jobj_idx, false);
                }
                if (bs->desc.group_idx != SB_NO_INDEX && ops && ops->set_group_enabled) {
                    ops->set_group_enabled(ctx, bs->desc.group_idx, true);
                }
            }
        } else if (ty == SB_BH_BREAKABLE) {
            if (shape_struck(&bs->desc, fighters, fighter_count)) {
                bs->phase = SB_PHASE_GONE;
                bs->timer = 0;
                if (bs->desc.jobj_idx != SB_NO_INDEX && ops && ops->set_joint_hidden) {
                    ops->set_joint_hidden(ctx, bs->desc.jobj_idx, true);
                }
                if (bs->desc.group_idx != SB_NO_INDEX && ops && ops->set_group_enabled) {
                    ops->set_group_enabled(ctx, bs->desc.group_idx, false);
                }
            }
        } else if (ty == SB_BH_CRUMBLE) {
            if (stood[i]) {
                bs->phase = SB_PHASE_SHAKING;
                bs->timer++;
                if (bs->timer >= SB_CRUMBLE_FRAMES) {
                    bs->phase = SB_PHASE_GONE;
                    bs->timer = 0;
                    bs->fall_y = 0.0f;
                    if (bs->desc.jobj_idx != SB_NO_INDEX && ops && ops->set_joint_hidden) {
                        ops->set_joint_hidden(ctx, bs->desc.jobj_idx, true);
                    }
                    if (bs->desc.group_idx != SB_NO_INDEX && ops && ops->set_group_enabled) {
                        ops->set_group_enabled(ctx, bs->desc.group_idx, false);
                    }
                } else if (bs->desc.jobj_idx != SB_NO_INDEX && ops && ops->set_joint_offset) {
                    float sign = (bs->timer & 2u) ? 1.0f : -1.0f;
                    ops->set_joint_offset(ctx, bs->desc.jobj_idx, sign * SB_CRUMBLE_SHAKE_AMP, 0.0f);
                }
            } else if (bs->phase == SB_PHASE_SHAKING) {
                /* Hold accumulated crumble progress (like ISO) and stop jittering while nobody stands on it. */
                if (bs->desc.jobj_idx != SB_NO_INDEX && ops && ops->set_joint_offset) {
                    ops->set_joint_offset(ctx, bs->desc.jobj_idx, 0.0f, 0.0f);
                }
            }
        }
    }
}

static void step_objects(SbStageState* st, const SbHostOps* ops, void* ctx) {
    for (uint16_t j = 0; j < st->obj_count; j++) {
        SbObjectState* os = &st->objects[j];
        if (os->live_gobj && ops && ops->query_item) {
            SbItemStatus s = { false, false, 0.0f, 0.0f };
            ops->query_item(ctx, os->live_gobj, &s);
            bool lost = !s.alive;
            if (!lost && os->desc.kind == SB_OBJ_ITEM) {
                float dx = s.x - os->desc.x, dy = s.y - os->desc.y;
                if (s.held || dx * dx + dy * dy > SB_ITEM_LOST_DIST * SB_ITEM_LOST_DIST) {
                    lost = true;
                }
            }
            if (lost) {
                os->live_gobj = NULL;
                os->timer = os->desc.period ? os->desc.period : SB_DEFAULT_ITEM_RESPAWN;
            }
        }
        if (!os->live_gobj) {
            if (os->timer > 0) {
                os->timer--;
            } else if (os->desc.kind == SB_OBJ_FLIPPER) {
                if (ops && ops->spawn_flipper) {
                    os->live_gobj = ops->spawn_flipper(ctx, os->desc.jobj_idx, os->desc.x, os->desc.y);
                }
            } else if (os->desc.kind == SB_OBJ_ITEM) {
                if (ops && ops->spawn_item) {
                    os->live_gobj = ops->spawn_item(ctx, os->desc.item_kind, os->desc.x, os->desc.y);
                }
            }
        }
    }
}

static void step_title_card(SbStageState* st, const SbHostOps* ops, void* ctx) {
    if (!(st->flags & SB_HDR_FLAG_TITLE_CARD) || st->name[0] == '\0') return;
    if (st->title_age <= SB_TITLE_DURATION) {
        uint8_t a = sb_title_alpha(st->title_age);
        if (ops && ops->update_title_card) {
            ops->update_title_card(ctx, st->name, a, a > 0);
        }
        if (st->title_age < SB_TITLE_DURATION) {
            st->title_age++;
        }
    }
}

void sb_step_frame(SbStageState* st, const SbFighterSnapshot* fighters, uint32_t fighter_count,
                   const SbHostOps* ops, void* ctx) {
    step_behaviours(st, fighters, fighter_count, ops, ctx);
    step_objects(st, ops, ctx);
    step_title_card(st, ops, ctx);
}
