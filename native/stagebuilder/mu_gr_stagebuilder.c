/*
 * Melee Unlocked Source Port integration for Stage Builder stages.
 *
 * Drop this directory into:
 *   sourceport/game/mexstages/stagebuilder/
 * and register `mu_gr_stagebuilder` in Melee Unlocked's mexstages registry.
 *
 * This file delegates map gobj setup, moving/spinning animations, and background
 * cycling to Battlefield's standard callbacks, then attaches a per-frame proc that
 * drives `gr_stagebuilder.c` from the baked `sb_behaviours` (SBB2) root symbol.
 */

#ifdef MU_NATIVE

#include "../common/mu_gr_common.h"
#include "gr_stagebuilder.h"
#include "sb_editor.h"
#include "sb_live_pool.h"

#include <melee/ft/fighter.h>
#include <melee/ft/ft_081B.h>
#include <melee/ft/ftlib.h>
#include <melee/gr/ground.h>
#include <melee/gr/grdatfiles.h>
#include <melee/gr/grlib.h>
#include <melee/gr/types.h>
#include <melee/it/it_26B1.h>
#include <melee/it/item.h>
#include <melee/it/items/itflipper.h>
#include <melee/mp/mplib.h>
#include <sysdolphin/baselib/controller.h>
#include <sysdolphin/baselib/gobj.h>
#include <sysdolphin/baselib/jobj.h>
#include <sysdolphin/baselib/sislib.h>

typedef struct SbRuntimeCtx {
    HSD_GObj*    mover_gobj;   /* map gobj 6: movers, crumble/breakable joints, object anchors */
    HSD_Text*    title_text;
    SbStageState state;
    SbEditor     editor;       /* in-game controller stage editor (L+R+D-Pad Up to toggle) */
} SbRuntimeCtx;

static HSD_JObj* sb_get_joint(HSD_GObj* gobj, uint16_t idx) {
    if (!gobj || idx == SB_NO_INDEX) return NULL;
    HSD_JObj* root = GET_JOBJ(gobj);
    if (!root) return NULL;
    /* DFS walk matching HSDRaw TreeList order (0 = root). */
    HSD_JObj* stack[128];
    int sp = 0;
    stack[sp++] = root;
    uint16_t cur_idx = 0;
    while (sp > 0) {
        HSD_JObj* j = stack[--sp];
        if (cur_idx == idx) return j;
        cur_idx++;
        if (j->next && sp < 128) stack[sp++] = j->next;
        if (j->child && sp < 128) stack[sp++] = j->child;
    }
    return NULL;
}

static void host_set_group_enabled(void* ctx, uint16_t group_idx, bool enabled) {
    (void)ctx;
    if (group_idx == SB_NO_INDEX) return;
    if (enabled) mpJointListAdd(group_idx);
    else mpJointListRemove(group_idx);
}

static void host_set_joint_hidden(void* ctx, uint16_t jobj_idx, bool hidden) {
    SbRuntimeCtx* rc = (SbRuntimeCtx*)ctx;
    HSD_JObj* j = sb_get_joint(rc->mover_gobj, jobj_idx);
    if (!j) return;
    if (hidden) HSD_JObjSetFlagsAll(j, JOBJ_HIDDEN);
    else HSD_JObjClearFlagsAll(j, JOBJ_HIDDEN);
}

static void host_set_joint_offset(void* ctx, uint16_t jobj_idx, float dx, float dy) {
    SbRuntimeCtx* rc = (SbRuntimeCtx*)ctx;
    HSD_JObj* j = sb_get_joint(rc->mover_gobj, jobj_idx);
    if (!j) return;
    /* Base pivot is stored in the corresponding behaviour entry. */
    for (uint16_t i = 0; i < rc->state.behav_count; i++) {
        if (rc->state.behaviours[i].desc.jobj_idx == jobj_idx) {
            HSD_JObjSetTranslateX(j, rc->state.behaviours[i].desc.x + dx);
            HSD_JObjSetTranslateY(j, rc->state.behaviours[i].desc.y + dy);
            return;
        }
    }
}

static void host_apply_bounce(void* ctx, void* fighter_gobj, float vel_y) {
    (void)ctx;
    HSD_GObj* fg = (HSD_GObj*)fighter_gobj;
    if (!fg) return;
    Fighter* fp = GET_FIGHTER(fg);
    ftCo_800CC730(fg); /* Fall enter */
    fp->self_vel.y = vel_y;
}

static void host_apply_conveyor(void* ctx, void* fighter_gobj, float dx, float dy) {
    (void)ctx;
    HSD_GObj* fg = (HSD_GObj*)fighter_gobj;
    if (!fg) return;
    Fighter* fp = GET_FIGHTER(fg);
    fp->cur_pos.x += dx;
    fp->cur_pos.y += dy;
}

static void* host_spawn_flipper(void* ctx, uint16_t jobj_idx, float x, float y) {
    (void)x; (void)y;
    SbRuntimeCtx* rc = (SbRuntimeCtx*)ctx;
    HSD_JObj* j = sb_get_joint(rc->mover_gobj, jobj_idx);
    if (!j) return NULL;
    return it_80290938(j); /* stage-fixed flipper */
}

static void* host_spawn_item(void* ctx, uint8_t item_kind, float x, float y) {
    (void)ctx;
    SpawnItem sp;
    memset(&sp, 0, sizeof(sp));
    sp.kind = (ItemKind)item_kind;
    sp.pos.x = x;
    sp.pos.y = y;
    sp.prev_pos.x = x;
    sp.prev_pos.y = y;
    sp.facing_dir = 1.0f;
    sp.x48_ground_or_air = GA_Air;
    return Item_80268B18(&sp);
}

static void host_query_item(void* ctx, void* item_gobj, SbItemStatus* out) {
    (void)ctx;
    out->alive = false;
    out->held = false;
    out->x = 0.0f;
    out->y = 0.0f;
    /* Verify item_gobj is still in the item GObj list before dereferencing. */
    for (HSD_GObj* g = HSD_GObj_Entities->items; g != NULL; g = g->next) {
        if (g == (HSD_GObj*)item_gobj) {
            Item* ip = GET_ITEM(g);
            out->alive = true;
            out->held = ip->owner != NULL;
            out->x = ip->pos.x;
            out->y = ip->pos.y;
            break;
        }
    }
}

static void host_update_title_card(void* ctx, const char* name, uint8_t alpha, bool visible) {
    SbRuntimeCtx* rc = (SbRuntimeCtx*)ctx;
    if (!visible) {
        if (rc->title_text) rc->title_text->hidden = true;
        return;
    }
    if (!rc->title_text) {
        rc->title_text = HSD_SisLib_803A5ACC(0, 1, 320.0f, 110.0f, 0.0f, 400.0f, 64.0f);
        if (!rc->title_text) return;
        rc->title_text->default_alignment = 1;
        rc->title_text->font_size.x = 0.75f;
        rc->title_text->font_size.y = 0.75f;
        HSD_SisLib_803A6B98(rc->title_text, 2.0f, 2.0f, "%s", name);
        HSD_SisLib_803A6B98(rc->title_text, 0.0f, 0.0f, "%s", name);
    }
    GXColor shadow = { 0, 0, 0, alpha };
    GXColor fg = { 255, 255, 255, alpha };
    HSD_SisLib_803A74F0(rc->title_text, 0, &shadow);
    HSD_SisLib_803A74F0(rc->title_text, 1, &fg);
    rc->title_text->hidden = false;
}

static const SbHostOps k_host_ops = {
    .set_group_enabled = host_set_group_enabled,
    .set_joint_hidden  = host_set_joint_hidden,
    .set_joint_offset  = host_set_joint_offset,
    .apply_bounce      = host_apply_bounce,
    .apply_conveyor    = host_apply_conveyor,
    .spawn_flipper     = host_spawn_flipper,
    .spawn_item        = host_spawn_item,
    .query_item        = host_query_item,
    .update_title_card = host_update_title_card,
};

/* Client-local port index for rendering ONLY this player's private text menu online.
 * Defaults to port 0 locally; Melee Unlocked online hooks can override via sb_set_local_port(). */
static uint8_t s_local_port = 0u;

void sb_set_local_port(uint8_t port) {
    if (port < SB_ED_MAX_PLAYERS) s_local_port = port;
}

static void pool_set_slot_transform(void* ctx, uint16_t slot, float x, float y, float w, float h, float rot_rad, bool visible) {
    (void)w; (void)h;
    SbRuntimeCtx* rc = (SbRuntimeCtx*)ctx;
    HSD_JObj* j = sb_get_joint(rc->mover_gobj, (uint16_t)(1u + 2u * slot));
    if (!j) return;
    HSD_JObjSetTranslateX(j, x);
    HSD_JObjSetTranslateY(j, y);
    HSD_JObjSetRotationZ(j, rot_rad);
    if (visible) HSD_JObjClearFlagsAll(j, JOBJ_HIDDEN);
    else HSD_JObjSetFlagsAll(j, JOBJ_HIDDEN);
}

static void pool_set_slot_coll_enabled(void* ctx, uint16_t slot, bool enabled) {
    host_set_group_enabled(ctx, slot, enabled);
}

static const SbLivePoolOps k_pool_ops = {
    .set_slot_transform    = pool_set_slot_transform,
    .set_slot_coll_enabled = pool_set_slot_coll_enabled,
    .set_cursor_pos        = NULL,
};

static void sb_proc(HSD_GObj* gobj) {
    SbRuntimeCtx* rc = (SbRuntimeCtx*)gobj->user_data;
    if (!rc) return;

    /* Feed all 4 player controllers deterministically in port order (rollback-safe online). */
    SbEditorInput inputs[SB_ED_MAX_PLAYERS];
    for (uint32_t p = 0; p < SB_ED_MAX_PLAYERS; p++) {
        const HSD_PadStatus* pad = &HSD_PadMasterStatus[p];
        inputs[p].stick_x  = pad->nml_stickX;
        inputs[p].stick_y  = pad->nml_stickY;
        inputs[p].cstick_x = pad->nml_subStickX;
        inputs[p].cstick_y = pad->nml_subStickY;
        inputs[p].held     = pad->button;
        inputs[p].pressed  = pad->trigger;
    }
    bool was_active = rc->editor.active;
    sb_editor_step_multi(&rc->editor, inputs, SB_ED_MAX_PLAYERS);
    if (rc->editor.active) {
        /* Render ONLY this client's private text menu (never visible to the other online player). */
        char hud[192];
        if (sb_editor_hud_text_for_player(&rc->editor, s_local_port, hud, sizeof(hud)) > 0) {
            host_update_title_card(rc, hud, 255, true);
        }
        sb_live_pool_sync(&rc->editor, SB_ED_MAX_SHAPES, &k_pool_ops, rc);
        return;
    }
    if (was_active && !rc->editor.active) {
        /* Leaving edit mode: hide private HUD, sync live geometry/collision, save JSON, and rebuild SBB2. */
        host_update_title_card(rc, "", 0, false);
        sb_live_pool_sync(&rc->editor, SB_ED_MAX_SHAPES, &k_pool_ops, rc);
        sb_editor_save_json(&rc->editor, "Mods/StageBuilder/ingame_stage.json");
        uint8_t sbb_buf[4096];
        int n = sb_editor_build_sbb2(&rc->editor, sbb_buf, sizeof(sbb_buf));
        if (n > 0) sb_load_table(&rc->state, sbb_buf, (uint32_t)n);
    }

    SbFighterSnapshot snaps[SB_MAX_FIGHTERS];
    uint32_t nf = 0;
    for (HSD_GObj* fg = HSD_GObj_Entities->fighters; fg != NULL && nf < SB_MAX_FIGHTERS; fg = fg->next) {
        Fighter* fp = GET_FIGHTER(fg);
        if (!fp) continue;
        SbFighterSnapshot* sn = &snaps[nf++];
        sn->gobj = fg;
        sn->x = fp->cur_pos.x;
        sn->y = fp->cur_pos.y;
        sn->grounded = (fp->ground_or_air == GA_Ground);
        sn->state_owns_pos = (fp->motion_id == ftCo_MS_Rebirth || fp->motion_id == ftCo_MS_RebirthWait);
        sn->floor_group = (sn->grounded && fp->coll_data.floor.index >= 0)
            ? mpLib_80054C6C(fp->coll_data.floor.index) : -1;
        sn->hitbox_count = 0;
        for (int h = 0; h < SB_MAX_HITBOXES; h++) {
            if (fp->x914[h].state != HitCapsule_Disabled) {
                SbHitboxSnapshot* hb = &sn->hitboxes[sn->hitbox_count++];
                hb->x = fp->x914[h].b_offset.x;
                hb->y = fp->x914[h].b_offset.y;
                hb->radius = fp->x914[h].scale;
            }
        }
    }
    sb_step_frame(&rc->state, snaps, nf, &k_host_ops, rc);
}

static void sb_on_init(void) {
    /* Create all map gobjs with plain collision + animation (same pattern as template106.c). */
    const int count = mu_gr_map_count();
    for (int i = 0; i < count; i++) {
        mu_gr_map_create_plain(i);
    }
    mu_gr_wind_gobj();
    Ground_801C39C0();
    Ground_801C3BB4();

    HSD_GObj* ctrl = GObj_Create(HSD_GOBJ_CLASS_STAGE, 5, 0);
    if (!ctrl) return;
    SbRuntimeCtx* rc = (SbRuntimeCtx*)HSD_MemAlloc(sizeof(SbRuntimeCtx));
    if (!rc) return;
    memset(rc, 0, sizeof(*rc));
    if (sb_editor_load_json(&rc->editor, "Mods/StageBuilder/ingame_stage.json") < 0) {
        sb_editor_init(&rc->editor, "Stage Builder");
    }

    /* Locate map gobj 6 (movers / crumble / breakable / object anchors). */
    for (HSD_GObj* g = HSD_GObj_Entities->stages; g != NULL; g = g->next) {
        Ground* gp = GET_GROUND(g);
        if (gp && gp->map_id == 6) { rc->mover_gobj = g; break; }
    }

    /* Load optional sb_behaviours (SBB2) root symbol from the stage archive. */
    HSD_Archive* archive = grDatFiles_801C6330(0)->unk0;
    const uint8_t* sbb = archive ? (const uint8_t*)HSD_ArchiveGetPublicAddress(archive, "sb_behaviours") : NULL;
    if (sbb) {
        sb_load_table(&rc->state, sbb, 0x10000u);
    }
    GObj_InitUserData(ctrl, 0, HSD_Free, rc);
    HSD_GObj_SetupProc(ctrl, sb_proc, 4);
}

const MuGrStage mu_gr_stagebuilder = { .name = "Stage Builder", .file = "GrNBa.dat", .map_gobjs = NULL, .on_init = sb_on_init, .on_demo_init = mu_gr_demo_nop, .on_load = mu_gr_event_nop, .on_start = mu_gr_event_nop, .callback4 = mu_gr_false, .on_touch_line = mu_gr_no_touch_line, .on_check_shadow_render = mu_gr_shadow_always, .flags = MU_GR_READY };

#endif /* MU_NATIVE */
