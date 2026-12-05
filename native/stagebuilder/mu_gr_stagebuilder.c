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

#include <melee/cm/camera.h>
#include <melee/cm/types.h>
#include <melee/ft/fighter.h>
#include <melee/ft/ft_081B.h>
#include <melee/ft/ftlib.h>
#include <melee/ft/kinds/ftCommon/ftCo_Fall.h>
#include <melee/gr/ground.h>
#include <melee/gr/grdatfiles.h>
#include <melee/gr/grlib.h>
#include <melee/gr/inlines.h>
#include <melee/gr/types.h>
#include <melee/if/ifall.h>
#include <melee/it/inlines.h>
#include <melee/it/it_26B1.h>
#include <melee/it/item.h>
#include <melee/it/kinds/itflipper.h>
#include <melee/it/types.h>
#include <melee/mp/mplib.h>
#include <sysdolphin/baselib/controller.h>
#include <sysdolphin/baselib/gobj.h>
#include <sysdolphin/baselib/gobjproc.h>
#include <sysdolphin/baselib/gobjuserdata.h>
#include <sysdolphin/baselib/jobj.h>
#include <sysdolphin/baselib/memory.h>
#include <sysdolphin/baselib/sislib.h>

#define SB_HUD_MAX_LINES 6
#define SB_LIVE_POOL_SLOTS 16

typedef struct SbRuntimeCtx {
    HSD_GObj*    mover_gobj;   /* map gobj 6 (BF) / 3 (FD): movers, crumble/breakable joints, object anchors, live pool */
    uint16_t     live_pool_base;
    uint16_t     cursor_jobj_idx;
    CmSubject*   cam_subject;
    HSD_Text*    title_text;
    HSD_Text*    cursor_text;
    int          text_canvas;
    char         last_text[512];
    bool         has_saved_pos[SB_MAX_FIGHTERS];
    Vec3         saved_pos[SB_MAX_FIGHTERS];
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
    if (group_idx == SB_NO_INDEX || group_idx >= 256) return;
    CollJoint* joints = mpGetGroundCollJoint();
    if (!joints || !joints[group_idx].inner) return;
    if (enabled) mpJointUnhide(group_idx);
    else mpJointHide(group_idx);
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
    ftCo_Fall_Enter(fg); /* Fall enter */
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
    return itFlipper_Spawn(j); /* stage-fixed flipper */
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
    for (HSD_GObj* g = HSD_GObjPLinkHead[HSD_GOBJ_PLINK_ITEM]; g != NULL; g = g->next) {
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
        HSD_GObj* hud_cam = ifAll_GetHUDGObj();
        if (!hud_cam) return;
        if (rc->text_canvas < 0) {
            rc->text_canvas = HSD_SisLib_803A611C(0, hud_cam, 14, 15, 0, 11, 0, 19);
        }
        if (rc->text_canvas < 0) return;
        rc->title_text = HSD_SisLib_803A6754(0, rc->text_canvas);
        if (!rc->title_text) return;
        rc->title_text->default_alignment = 0;
        rc->title_text->font_size.x = 0.024f;
        rc->title_text->font_size.y = 0.024f;
        rc->title_text->pos_x = -26.5f;
        rc->title_text->pos_y = -21.0f;
        rc->title_text->pos_z = 0.0f;
        for (int li = 0; li < SB_HUD_MAX_LINES; li++) {
            float y = li * 42.0f;
            HSD_SisLib_803A6B98(rc->title_text, 2.0f, y + 2.0f, "%s", "");
            HSD_SisLib_803A6B98(rc->title_text, 0.0f, y, "%s", "");
        }
        rc->last_text[0] = '\0';
    }
    if (strcmp(rc->last_text, name) != 0) {
        const char* p = name;
        for (int li = 0; li < SB_HUD_MAX_LINES; li++) {
            char line[128];
            int n = 0;
            while (*p && *p != '\n' && n < (int)sizeof(line) - 1) {
                char c = *p++;
                /* SisLib treats '[' / ']' as control sequences and eats the following char. */
                if (c == '[' || c == ']') c = ' ';
                line[n++] = c;
            }
            line[n] = '\0';
            if (*p == '\n') p++;
            HSD_SisLib_803A70A0(rc->title_text, li * 2 + 0, "%s", line);
            HSD_SisLib_803A70A0(rc->title_text, li * 2 + 1, "%s", line);
        }
        strncpy(rc->last_text, name, sizeof(rc->last_text) - 1);
        rc->last_text[sizeof(rc->last_text) - 1] = '\0';
    }
    GXColor shadow = { 0, 0, 0, alpha };
    GXColor fg = { 255, 255, 255, alpha };
    for (int li = 0; li < SB_HUD_MAX_LINES; li++) {
        HSD_SisLib_803A74F0(rc->title_text, li * 2 + 0, &shadow);
        HSD_SisLib_803A74F0(rc->title_text, li * 2 + 1, &fg);
    }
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

static uint16_t sb_count_joints(HSD_GObj* gobj) {
    if (!gobj) return 0;
    HSD_JObj* root = GET_JOBJ(gobj);
    if (!root) return 0;
    HSD_JObj* stack[128];
    int sp = 0;
    stack[sp++] = root;
    uint16_t n = 0;
    while (sp > 0) {
        HSD_JObj* j = stack[--sp];
        n++;
        if (j->next && sp < 128) stack[sp++] = j->next;
        if (j->child && sp < 128) stack[sp++] = j->child;
    }
    return n;
}

static void pool_set_slot_transform(void* ctx, uint16_t slot, float x, float y, float w, float h, float rot_rad, bool visible) {
    SbRuntimeCtx* rc = (SbRuntimeCtx*)ctx;
    if (rc->live_pool_base == SB_NO_INDEX || slot >= SB_LIVE_POOL_SLOTS) return;
    HSD_JObj* j = sb_get_joint(rc->mover_gobj, (uint16_t)(rc->live_pool_base + slot));
    if (!j) return;
    HSD_JObjSetTranslateX(j, x);
    HSD_JObjSetTranslateY(j, y);
    HSD_JObjSetScaleX(j, w > 1.0f ? w : 1.0f);
    HSD_JObjSetScaleY(j, h > 1.0f ? h : 1.0f);
    HSD_JObjSetRotationZ(j, rot_rad);
    if (visible) HSD_JObjClearFlags(j, JOBJ_HIDDEN);
    else HSD_JObjSetFlags(j, JOBJ_HIDDEN);
}

static void host_update_cursor_3d(SbRuntimeCtx* rc, float cx, float cy, bool visible) {
    if (rc->cursor_jobj_idx == SB_NO_INDEX) return;
    HSD_JObj* j = sb_get_joint(rc->mover_gobj, rc->cursor_jobj_idx);
    if (!j) return;
    HSD_JObjSetTranslateX(j, cx);
    HSD_JObjSetTranslateY(j, cy);
    HSD_JObjSetTranslateZ(j, 2.0f);
    if (visible) HSD_JObjClearFlags(j, JOBJ_HIDDEN);
    else HSD_JObjSetFlags(j, JOBJ_HIDDEN);
}

static void host_update_editor_camera(SbRuntimeCtx* rc, float cx, float cy, bool active) {
    if (!active) {
        if (rc->cam_subject) {
            Camera_800290D4(rc->cam_subject);
            rc->cam_subject = NULL;
        }
        return;
    }
    if (!rc->cam_subject) {
        rc->cam_subject = Camera_80029020();
    }
    if (!rc->cam_subject) return;
    rc->cam_subject->pos.x = cx;
    rc->cam_subject->pos.y = cy;
    rc->cam_subject->pos.z = 0.0f;
    rc->cam_subject->bone_pos = rc->cam_subject->pos;
    rc->cam_subject->facing_dir = 1.0f;
    rc->cam_subject->target_ext.h.x = -95.0f;
    rc->cam_subject->target_ext.h.y = 95.0f;
    rc->cam_subject->target_ext.v.x = 65.0f;
    rc->cam_subject->target_ext.v.y = -55.0f;
    rc->cam_subject->target_ext.v.z = 0.0f;
    rc->cam_subject->ext = rc->cam_subject->target_ext;
}

static void host_update_cursor_hud(SbRuntimeCtx* rc, float cx, float cy, bool visible) {
    if (!visible) {
        if (rc->cursor_text) rc->cursor_text->hidden = true;
        return;
    }
    if (!rc->cursor_text) {
        HSD_GObj* hud_cam = ifAll_GetHUDGObj();
        if (!hud_cam) return;
        if (rc->text_canvas < 0) {
            rc->text_canvas = HSD_SisLib_803A611C(0, hud_cam, 14, 15, 0, 11, 0, 19);
        }
        if (rc->text_canvas < 0) return;
        rc->cursor_text = HSD_SisLib_803A6754(0, rc->text_canvas);
        if (!rc->cursor_text) return;
        rc->cursor_text->default_alignment = 0;
        rc->cursor_text->font_size.x = 0.080f;
        rc->cursor_text->font_size.y = 0.080f;
        HSD_SisLib_803A6B98(rc->cursor_text, 3.0f, 3.0f, "%s", "X");
        HSD_SisLib_803A6B98(rc->cursor_text, 0.0f, 0.0f, "%s", "X");
        GXColor shadow = { 0, 0, 0, 255 };
        GXColor fg = { 255, 235, 40, 255 };
        HSD_SisLib_803A74F0(rc->cursor_text, 0, &shadow);
        HSD_SisLib_803A74F0(rc->cursor_text, 1, &fg);
    }
    /* Map stage world coordinates onto HUD space, clamped inside the viewport. */
    float hx = cx * 0.18f - 0.6f;
    float hy = -cy * 0.18f - 0.6f;
    if (hx < -25.0f) hx = -25.0f;
    if (hx > 25.0f) hx = 25.0f;
    if (hy < -18.0f) hy = -18.0f;
    if (hy > 18.0f) hy = 18.0f;
    rc->cursor_text->pos_x = hx;
    rc->cursor_text->pos_y = hy;
    rc->cursor_text->pos_z = 0.0f;
    rc->cursor_text->hidden = false;
}

static void pool_set_slot_coll_enabled(void* ctx, uint16_t slot, bool enabled) {
    /* Do not hide baked stage collision groups while editing; crumble/breakable behaviours
     * manage their own collision groups through host_set_group_enabled directly. */
    (void)ctx; (void)slot; (void)enabled;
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
        /* Freeze fighters safely at their saved positions while editing so controller inputs
         * never walk them off stage or make them fall/SD during editing. */
        uint32_t fi = 0;
        for (HSD_GObj* fg = HSD_GObjPLinkHead[HSD_GOBJ_PLINK_FIGHTER]; fg != NULL && fi < SB_MAX_FIGHTERS; fg = fg->next, fi++) {
            Fighter* fp = GET_FIGHTER(fg);
            if (!fp) continue;
            if (!was_active || !rc->has_saved_pos[fi]) {
                rc->saved_pos[fi] = fp->cur_pos;
                rc->has_saved_pos[fi] = true;
            }
            fp->cur_pos = rc->saved_pos[fi];
            fp->pos_delta.x = 0.0f;
            fp->pos_delta.y = 0.0f;
            fp->self_vel.x = 0.0f;
            fp->self_vel.y = 0.0f;
        }
        /* Render ONLY this client's private text menu + live crosshair. */
        char hud[512];
        if (sb_editor_hud_text_for_player(&rc->editor, s_local_port, hud, sizeof(hud)) > 0) {
            host_update_title_card(rc, hud, 255, true);
        }
        float cx = rc->editor.players[s_local_port].cursor_x;
        float cy = rc->editor.players[s_local_port].cursor_y;
        host_update_editor_camera(rc, cx, cy, true);
        sb_live_pool_sync(&rc->editor, SB_LIVE_POOL_SLOTS, &k_pool_ops, rc);
        host_update_cursor_3d(rc, cx, cy, true);
        host_update_cursor_hud(rc, cx, cy, true);
        return;
    }
    if (was_active && !rc->editor.active) {
        /* Leaving edit mode: hide private HUD & cursor, restore camera, unfreeze fighters, and rebuild SBB2. */
        for (uint32_t fi = 0; fi < SB_MAX_FIGHTERS; fi++) rc->has_saved_pos[fi] = false;
        host_update_editor_camera(rc, 0.0f, 0.0f, false);
        host_update_cursor_3d(rc, 0.0f, 0.0f, false);
        host_update_title_card(rc, "", 0, false);
        host_update_cursor_hud(rc, 0.0f, 0.0f, false);
        sb_live_pool_sync(&rc->editor, SB_LIVE_POOL_SLOTS, &k_pool_ops, rc);
        sb_editor_save_json(&rc->editor, "Mods/StageBuilder/ingame_stage.json");
        uint8_t sbb_buf[4096];
        int n = sb_editor_build_sbb2(&rc->editor, sbb_buf, sizeof(sbb_buf));
        if (n > 0) sb_load_table(&rc->state, sbb_buf, (uint32_t)n);
    }

    SbFighterSnapshot snaps[SB_MAX_FIGHTERS];
    uint32_t nf = 0;
    for (HSD_GObj* fg = HSD_GObjPLinkHead[HSD_GOBJ_PLINK_FIGHTER]; fg != NULL && nf < SB_MAX_FIGHTERS; fg = fg->next) {
        Fighter* fp = GET_FIGHTER(fg);
        if (!fp) continue;
        SbFighterSnapshot* sn = &snaps[nf++];
        sn->gobj = fg;
        sn->x = fp->cur_pos.x;
        sn->y = fp->cur_pos.y;
        sn->grounded = (fp->ground_or_air == GA_Ground);
        sn->state_owns_pos = (fp->motion_id == ftCo_MS_Rebirth || fp->motion_id == ftCo_MS_RebirthWait);
        sn->floor_group = (sn->grounded && fp->coll_data.floor.index >= 0)
            ? mpJointFromLine(fp->coll_data.floor.index) : -1;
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

static void sb_attach_common(int mover_map_id, bool always_attach) {
    HSD_Archive* archive = grDatFiles_801C6330(0)->unk0;
    const uint8_t* sbb = archive ? (const uint8_t*)HSD_ArchiveGetPublicAddress(archive, "sb_behaviours") : NULL;
    if (!always_attach && !sbb) {
        int stage = -1, kind[6], cpu[6], level[6], costume[6];
        extern int mu_match_request(int* stage, int* kind, int* cpu, int* level, int* costume, int count);
        if (!mu_match_request(&stage, kind, cpu, level, costume, 6)) return;
    }

    HSD_GObj* ctrl = GObj_Create(HSD_GOBJ_CLASS_STAGE, 5, 0);
    if (!ctrl) return;
    SbRuntimeCtx* rc = (SbRuntimeCtx*)HSD_MemAlloc(sizeof(SbRuntimeCtx));
    if (!rc) return;
    memset(rc, 0, sizeof(*rc));
    rc->text_canvas = -1;
    rc->live_pool_base = SB_NO_INDEX;
    rc->cursor_jobj_idx = SB_NO_INDEX;
    if (sb_editor_load_json(&rc->editor, "Mods/StageBuilder/ingame_stage.json") < 0) {
        sb_editor_init(&rc->editor, "Stage Builder");
    }

    /* Locate the mover map gobj (6 on Battlefield, 3 on Final Destination).
     * Ground_GetStageGObj creates stage GObjs on p_link 5 (NOT 3). */
    for (HSD_GObj* g = HSD_GObjPLinkHead[5]; g != NULL; g = g->next) {
        if (g == ctrl || g->classifier != HSD_GOBJ_CLASS_STAGE || g->user_data_kind != 3) continue;
        Ground* gp = GET_GROUND(g);
        if (gp && gp->map_id == mover_map_id) { rc->mover_gobj = g; break; }
    }
    if (rc->mover_gobj) {
        uint16_t nj = sb_count_joints(rc->mover_gobj);
        if (nj >= (uint16_t)(1 + SB_LIVE_POOL_SLOTS + 1)) {
            rc->live_pool_base = (uint16_t)(nj - (SB_LIVE_POOL_SLOTS + 1));
            rc->cursor_jobj_idx = (uint16_t)(nj - 1);
        }
        OSReport("sb_attach: mover_gobj=%p joints=%u pool=%u cursor=%u\n",
                 (void*)rc->mover_gobj, (unsigned)nj,
                 (unsigned)rc->live_pool_base, (unsigned)rc->cursor_jobj_idx);
    } else {
        OSReport("sb_attach: mover_gobj NOT FOUND (map_id=%d)\n", mover_map_id);
    }

    if (sbb) {
        sb_load_table(&rc->state, sbb, 0x10000u);
    }
    GObj_InitUserData(ctrl, 0, HSD_Free, rc);
    HSD_GObj_SetupProc(ctrl, sb_proc, 4);
}

void sb_attach_runtime(int mover_map_id) {
    sb_attach_common(mover_map_id, false);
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
    sb_attach_common(6, true);
}

const MuGrStage mu_gr_stagebuilder = { .name = "Stage Builder", .file = "GrNBa.dat", .map_gobjs = NULL, .on_init = sb_on_init, .on_demo_init = mu_gr_demo_nop, .on_load = mu_gr_event_nop, .on_start = mu_gr_event_nop, .callback4 = mu_gr_false, .on_touch_line = mu_gr_no_touch_line, .on_check_shadow_render = mu_gr_shadow_always, .flags = MU_GR_READY };

#endif /* MU_NATIVE */
