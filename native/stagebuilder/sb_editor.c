#include "sb_editor.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static const char* const k_kinds[] = { "box", "wedge", "circle", "slab" };
static const char* const k_solidity[] = { "deco", "solid", "platform" };
static const char* const k_textures[] = {
    "grass", "dirt", "stone", "brick", "wood", "metal", "ice", "lava",
    "sand", "checker", "white", "water", "tile", "grate", "cloud", "space"
};
static const char* const k_behaviours[] = {
    "none", "move", "spin", "crumble", "bounce", "conveyor", "breakable"
};
static const char* const k_props[] = {
    "tree", "bush", "rock", "crate", "pipe", "column", "flag", "torch"
};
static const char* const k_items[] = {
    "capsule", "crate", "barrel", "egg", "party_ball", "barrel_cannon", "bob_omb", "mr_saturn", "heart",
    "tomato", "starman", "bat", "beam_sword", "parasol", "green_shell", "red_shell", "ray_gun", "freezie", "food",
    "mine", "flipper", "super_scope", "star_rod", "lips_stick", "fan", "fire_flower", "mushroom",
    "poison_mushroom", "hammer", "warp_star", "screw_attack", "bunny_hood", "metal_box", "cloaking_device",
    "poke_ball"
};

static float snap_val(float v, bool snap) {
    return snap ? floorf(v / 5.0f + 0.5f) * 5.0f : v;
}

static void push_undo(SbEditor* ed) {
    if (ed->undo_count < SB_ED_UNDO_DEPTH) {
        ed->undo_stack[ed->undo_count++] = ed->doc;
    } else {
        memmove(&ed->undo_stack[0], &ed->undo_stack[1], sizeof(SbEdDoc) * (SB_ED_UNDO_DEPTH - 1u));
        ed->undo_stack[SB_ED_UNDO_DEPTH - 1u] = ed->doc;
    }
}

void sb_editor_init(SbEditor* ed, const char* name) {
    memset(ed, 0, sizeof(*ed));
    ed->active = false;
    ed->snap = true;
    ed->tool = SB_TOOL_BOX;
    ed->sel_kind = SB_SEL_NONE;
    ed->sel_index = -1;

    const char* nm = (name && name[0]) ? name : "InGame Stage";
    strncpy(ed->doc.name, nm, 23);
    ed->doc.name[23] = '\0';

    ed->doc.spawns[0][0] = -60.0f; ed->doc.spawns[0][1] = 10.0f;
    ed->doc.spawns[1][0] =  60.0f; ed->doc.spawns[1][1] = 10.0f;
    ed->doc.spawns[2][0] = -20.0f; ed->doc.spawns[2][1] = 10.0f;
    ed->doc.spawns[3][0] =  20.0f; ed->doc.spawns[3][1] = 10.0f;
    ed->doc.respawn[0] = 0.0f; ed->doc.respawn[1] = 80.0f;
    ed->doc.camera[0] = -170.0f; ed->doc.camera[1] = 170.0f;
    ed->doc.camera[2] =  130.0f; ed->doc.camera[3] = -70.0f;
    ed->doc.blast[0]  = -240.0f; ed->doc.blast[1]  = 240.0f;
    ed->doc.blast[2]  =  200.0f; ed->doc.blast[3]  = -140.0f;
    ed->doc.title_card = 1;

    /* Default starter main platform so fighters can stand immediately. */
    ed->doc.shape_count = 1;
    SbEdShape* s = &ed->doc.shapes[0];
    s->kind = 0; s->solidity = 1; s->texture = 0; s->flags = 1; /* grass box with ledges */
    s->x = 0.0f; s->y = -15.0f; s->w = 180.0f; s->h = 30.0f;
}

bool sb_editor_undo(SbEditor* ed) {
    if (ed->undo_count == 0) return false;
    ed->doc = ed->undo_stack[--ed->undo_count];
    ed->sel_kind = SB_SEL_NONE;
    ed->sel_index = -1;
    ed->grabbing = false;
    return true;
}

static void hit_test(SbEditor* ed, float x, float y) {
    for (int i = 0; i < 4; i++) {
        if (fabsf(ed->doc.spawns[i][0] - x) <= 8.0f && fabsf(ed->doc.spawns[i][1] - y) <= 8.0f) {
            ed->sel_kind = SB_SEL_SPAWN;
            ed->sel_index = i;
            return;
        }
    }
    if (fabsf(ed->doc.respawn[0] - x) <= 8.0f && fabsf(ed->doc.respawn[1] - y) <= 8.0f) {
        ed->sel_kind = SB_SEL_RESPAWN;
        ed->sel_index = 0;
        return;
    }
    for (int i = (int)ed->doc.obj_count - 1; i >= 0; i--) {
        if (fabsf(ed->doc.objects[i].x - x) <= 10.0f && fabsf(ed->doc.objects[i].y - y) <= 10.0f) {
            ed->sel_kind = SB_SEL_OBJECT;
            ed->sel_index = i;
            return;
        }
    }
    for (int i = (int)ed->doc.prop_count - 1; i >= 0; i--) {
        if (fabsf(ed->doc.props[i].x - x) <= 14.0f && fabsf(ed->doc.props[i].y + 8.0f - y) <= 16.0f) {
            ed->sel_kind = SB_SEL_PROP;
            ed->sel_index = i;
            return;
        }
    }
    for (int i = (int)ed->doc.shape_count - 1; i >= 0; i--) {
        const SbEdShape* s = &ed->doc.shapes[i];
        if (fabsf(s->x - x) <= s->w * 0.5f && fabsf(s->y - y) <= s->h * 0.5f) {
            ed->sel_kind = SB_SEL_SHAPE;
            ed->sel_index = i;
            return;
        }
    }
    ed->sel_kind = SB_SEL_NONE;
    ed->sel_index = -1;
}

static void place_active_tool(SbEditor* ed) {
    float x = snap_val(ed->cursor_x, ed->snap);
    float y = snap_val(ed->cursor_y, ed->snap);
    push_undo(ed);
    if (ed->tool <= SB_TOOL_SLAB) {
        if (ed->doc.shape_count >= SB_ED_MAX_SHAPES) return;
        uint16_t idx = ed->doc.shape_count++;
        SbEdShape* s = &ed->doc.shapes[idx];
        memset(s, 0, sizeof(*s));
        s->kind = ed->tool;
        s->solidity = (ed->tool == SB_TOOL_SLAB) ? 2 : 1;
        s->texture = (ed->tool == SB_TOOL_SLAB) ? 4 : 2;
        s->x = x; s->y = y;
        s->w = (ed->tool == SB_TOOL_SLAB) ? 50.0f : 40.0f;
        s->h = (ed->tool == SB_TOOL_SLAB) ? 4.0f : 20.0f;
        ed->sel_kind = SB_SEL_SHAPE;
        ed->sel_index = (int32_t)idx;
    } else if (ed->tool == SB_TOOL_PROP) {
        if (ed->doc.prop_count >= SB_ED_MAX_PROPS) return;
        uint16_t idx = ed->doc.prop_count++;
        SbEdProp* p = &ed->doc.props[idx];
        memset(p, 0, sizeof(*p));
        p->kind = 3; /* crate */
        p->x = x; p->y = y; p->scale = 1.0f;
        ed->sel_kind = SB_SEL_PROP;
        ed->sel_index = (int32_t)idx;
    } else if (ed->tool == SB_TOOL_FLIPPER || ed->tool == SB_TOOL_ITEM_SPAWNER) {
        if (ed->doc.obj_count >= SB_ED_MAX_OBJECTS) return;
        uint16_t idx = ed->doc.obj_count++;
        SbEdObject* ob = &ed->doc.objects[idx];
        memset(ob, 0, sizeof(*ob));
        ob->kind = (ed->tool == SB_TOOL_FLIPPER) ? SB_OBJ_FLIPPER : SB_OBJ_ITEM;
        ob->item_kind = 9; /* tomato */
        ob->period = 600;
        ob->x = x; ob->y = y;
        ed->sel_kind = SB_SEL_OBJECT;
        ed->sel_index = (int32_t)idx;
    }
}

void sb_editor_step(SbEditor* ed, const SbEditorInput* in) {
    if (!ed || !in) return;

    /* Toggle in-game editor with L + R + D-Pad Up (same combo as ISO edition). */
    if ((in->held & SB_BTN_L) && (in->held & SB_BTN_R) && (in->pressed & SB_BTN_DUP)) {
        ed->active = !ed->active;
        ed->grabbing = false;
        return;
    }
    if (!ed->active) return;

    /* Start toggles live playtest mode. */
    if (in->pressed & SB_BTN_START) {
        ed->active = false;
        ed->grabbing = false;
        return;
    }

    /* Z toggles 5-unit grid snap. */
    if (in->pressed & SB_BTN_Z) ed->snap = !ed->snap;

    /* D-Pad Left / Right cycles placement tool. */
    if (in->pressed & SB_BTN_DRIGHT) ed->tool = (uint8_t)((ed->tool + 1u) % SB_TOOL_COUNT);
    if (in->pressed & SB_BTN_DLEFT)  ed->tool = (uint8_t)((ed->tool + SB_TOOL_COUNT - 1u) % SB_TOOL_COUNT);

    /* Move cursor with Left Stick (deadzone 0.18). */
    if (fabsf(in->stick_x) > 0.18f) ed->cursor_x += in->stick_x * 3.0f;
    if (fabsf(in->stick_y) > 0.18f) ed->cursor_y += in->stick_y * 3.0f;

    /* Drag grabbed selection. */
    if (ed->grabbing && ed->sel_index >= 0) {
        float gx = snap_val(ed->cursor_x, ed->snap), gy = snap_val(ed->cursor_y, ed->snap);
        if (ed->sel_kind == SB_SEL_SHAPE) { ed->doc.shapes[ed->sel_index].x = gx; ed->doc.shapes[ed->sel_index].y = gy; }
        else if (ed->sel_kind == SB_SEL_PROP) { ed->doc.props[ed->sel_index].x = gx; ed->doc.props[ed->sel_index].y = gy; }
        else if (ed->sel_kind == SB_SEL_OBJECT) { ed->doc.objects[ed->sel_index].x = gx; ed->doc.objects[ed->sel_index].y = gy; }
        else if (ed->sel_kind == SB_SEL_SPAWN && ed->sel_index < 4) { ed->doc.spawns[ed->sel_index][0] = gx; ed->doc.spawns[ed->sel_index][1] = gy; }
        else if (ed->sel_kind == SB_SEL_RESPAWN) { ed->doc.respawn[0] = gx; ed->doc.respawn[1] = gy; }
    }

    /* A: release grab, or select+grab under cursor, or place new item. */
    if (in->pressed & SB_BTN_A) {
        if (ed->grabbing) {
            ed->grabbing = false;
        } else {
            hit_test(ed, ed->cursor_x, ed->cursor_y);
            if (ed->sel_kind != SB_SEL_NONE) {
                push_undo(ed);
                ed->grabbing = true;
            } else {
                place_active_tool(ed);
            }
        }
    }

    /* B: delete selected item, or undo if nothing selected. */
    if (in->pressed & SB_BTN_B) {
        ed->grabbing = false;
        if (ed->sel_kind == SB_SEL_SHAPE && ed->sel_index >= 0 && ed->sel_index < (int32_t)ed->doc.shape_count) {
            push_undo(ed);
            for (uint16_t i = (uint16_t)ed->sel_index; i + 1u < ed->doc.shape_count; i++)
                ed->doc.shapes[i] = ed->doc.shapes[i + 1u];
            ed->doc.shape_count--;
            ed->sel_kind = SB_SEL_NONE; ed->sel_index = -1;
        } else if (ed->sel_kind == SB_SEL_PROP && ed->sel_index >= 0 && ed->sel_index < (int32_t)ed->doc.prop_count) {
            push_undo(ed);
            for (uint16_t i = (uint16_t)ed->sel_index; i + 1u < ed->doc.prop_count; i++)
                ed->doc.props[i] = ed->doc.props[i + 1u];
            ed->doc.prop_count--;
            ed->sel_kind = SB_SEL_NONE; ed->sel_index = -1;
        } else if (ed->sel_kind == SB_SEL_OBJECT && ed->sel_index >= 0 && ed->sel_index < (int32_t)ed->doc.obj_count) {
            push_undo(ed);
            for (uint16_t i = (uint16_t)ed->sel_index; i + 1u < ed->doc.obj_count; i++)
                ed->doc.objects[i] = ed->doc.objects[i + 1u];
            ed->doc.obj_count--;
            ed->sel_kind = SB_SEL_NONE; ed->sel_index = -1;
        } else {
            sb_editor_undo(ed);
        }
    }

    /* Property edits on selected shape. */
    if (ed->sel_kind == SB_SEL_SHAPE && ed->sel_index >= 0 && ed->sel_index < (int32_t)ed->doc.shape_count) {
        SbEdShape* s = &ed->doc.shapes[ed->sel_index];
        if (fabsf(in->cstick_x) > 0.2f) {
            s->w += in->cstick_x * 2.0f;
            if (s->w < 4.0f) s->w = 4.0f;
        }
        if (fabsf(in->cstick_y) > 0.2f) {
            s->h += in->cstick_y * 2.0f;
            if (s->h < 2.0f) s->h = 2.0f;
        }
        if (in->pressed & SB_BTN_L) s->rot_deg += 15.0f;
        if (in->pressed & SB_BTN_R) s->rot_deg -= 15.0f;
        if (in->pressed & SB_BTN_X) s->solidity = (uint8_t)((s->solidity + 1u) % 3u);
        if (in->pressed & SB_BTN_DDOWN) s->texture = (uint8_t)((s->texture + 1u) % 16u);
        if (in->pressed & SB_BTN_Y) {
            s->behav_kind = (uint8_t)((s->behav_kind + 1u) % 7u);
            s->behav_period = 0;
            s->behav_a = (s->behav_kind == SB_BH_MOVE) ? 30.0f :
                         (s->behav_kind == SB_BH_BOUNCE) ? SB_DEFAULT_BOUNCE_POWER :
                         (s->behav_kind == SB_BH_CONVEYOR) ? SB_DEFAULT_CONVEYOR_SPEED : 0.0f;
            s->behav_b = 0.0f;
        }
    } else if (ed->sel_kind == SB_SEL_OBJECT && ed->sel_index >= 0 && ed->sel_index < (int32_t)ed->doc.obj_count) {
        SbEdObject* ob = &ed->doc.objects[ed->sel_index];
        if (in->pressed & SB_BTN_X) {
            if (ob->kind == SB_OBJ_ITEM) ob->item_kind = (uint8_t)((ob->item_kind + 1u) % 35u);
        }
    }
}

static void put_be16(uint8_t* p, uint16_t v) { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }
static void put_be32(uint8_t* p, uint32_t v) {
    p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16); p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v;
}
static void put_bef32(uint8_t* p, float f) { uint32_t b = 0; memcpy(&b, &f, 4); put_be32(p, b); }

int sb_editor_build_sbb2(const SbEditor* ed, uint8_t* out, uint32_t cap) {
    uint16_t nbh = 0;
    for (uint16_t i = 0; i < ed->doc.shape_count; i++) {
        uint8_t k = ed->doc.shapes[i].behav_kind;
        if (k >= SB_BH_CRUMBLE && k <= SB_BH_BREAKABLE) nbh++;
    }
    uint16_t nob = ed->doc.obj_count;
    uint32_t need = SB_BEHAV_HEADER_SIZE + (uint32_t)nbh * SB_BEHAV_ENTRY_SIZE + (uint32_t)nob * SB_OBJ_ENTRY_SIZE;
    if (!out || cap < need) return -1;
    memset(out, 0, need);
    put_be32(out + 0, SB_BEHAV_MAGIC);
    put_be16(out + 4, SB_BEHAV_VERSION);
    put_be16(out + 6, nbh);
    put_be16(out + 8, nob);
    put_be16(out + 10, ed->doc.title_card ? SB_HDR_FLAG_TITLE_CARD : 0u);
    memcpy(out + 12, ed->doc.name, 23);

    uint32_t off = SB_BEHAV_HEADER_SIZE;
    for (uint16_t i = 0; i < ed->doc.shape_count; i++) {
        const SbEdShape* s = &ed->doc.shapes[i];
        if (s->behav_kind < SB_BH_CRUMBLE || s->behav_kind > SB_BH_BREAKABLE) continue;
        out[off + 0] = s->behav_kind;
        out[off + 1] = s->behav_cw ? 1u : 0u;
        put_be16(out + off + 2, i);
        put_be16(out + off + 4, (uint16_t)(1u + 2u * i));
        put_be16(out + off + 6, s->behav_period);
        put_bef32(out + off + 8, s->x);
        put_bef32(out + off + 12, s->y);
        put_bef32(out + off + 16, s->w);
        put_bef32(out + off + 20, s->h);
        put_bef32(out + off + 24, s->rot_deg * 3.14159265f / 180.0f);
        put_bef32(out + off + 28, s->behav_a);
        put_bef32(out + off + 32, s->behav_b);
        off += SB_BEHAV_ENTRY_SIZE;
    }
    for (uint16_t j = 0; j < nob; j++) {
        const SbEdObject* ob = &ed->doc.objects[j];
        out[off + 0] = ob->kind;
        out[off + 1] = ob->item_kind;
        put_be16(out + off + 2, SB_NO_INDEX);
        put_be16(out + off + 4, ob->period);
        put_be16(out + off + 6, 0);
        put_bef32(out + off + 8, ob->x);
        put_bef32(out + off + 12, ob->y);
        off += SB_OBJ_ENTRY_SIZE;
    }
    return (int)need;
}

int sb_editor_save_json(const SbEditor* ed, const char* path) {
    if (!ed || !path) return -1;
    FILE* f = fopen(path, "wb");
    if (!f) return -1;
    const SbEdDoc* d = &ed->doc;
    fprintf(f, "{\n");
    fprintf(f, "  \"name\": \"%s\",\n", d->name);
    fprintf(f, "  \"host\": \"battlefield\",\n");
    fprintf(f, "  \"backgrounds\": [\"sky\"],\n");
    fprintf(f, "  \"title_card\": %s,\n", d->title_card ? "true" : "false");
    fprintf(f, "  \"blast\": [%.2f, %.2f, %.2f, %.2f],\n", d->blast[0], d->blast[1], d->blast[2], d->blast[3]);
    fprintf(f, "  \"camera\": [%.2f, %.2f, %.2f, %.2f],\n", d->camera[0], d->camera[1], d->camera[2], d->camera[3]);
    fprintf(f, "  \"spawns\": [[%.2f, %.2f], [%.2f, %.2f], [%.2f, %.2f], [%.2f, %.2f]],\n",
            d->spawns[0][0], d->spawns[0][1], d->spawns[1][0], d->spawns[1][1],
            d->spawns[2][0], d->spawns[2][1], d->spawns[3][0], d->spawns[3][1]);
    fprintf(f, "  \"respawn\": [%.2f, %.2f],\n", d->respawn[0], d->respawn[1]);
    fprintf(f, "  \"shapes\": [\n");
    for (uint16_t i = 0; i < d->shape_count; i++) {
        const SbEdShape* s = &d->shapes[i];
        fprintf(f, "    {\"kind\": \"%s\", \"solidity\": \"%s\", \"texture\": \"%s\", \"x\": %.2f, \"y\": %.2f, \"w\": %.2f, \"h\": %.2f, \"rot\": %.2f",
                k_kinds[s->kind % 4u], k_solidity[s->solidity % 3u], k_textures[s->texture % 16u],
                s->x, s->y, s->w, s->h, s->rot_deg);
        if (s->flags & 1u) fprintf(f, ", \"ledges\": true");
        if (s->flags & 2u) fprintf(f, ", \"mirror\": true");
        if (s->behav_kind > 0 && s->behav_kind < 7u) {
            fprintf(f, ", \"behaviour\": {\"type\": \"%s\"", k_behaviours[s->behav_kind]);
            if (s->behav_period) fprintf(f, ", \"period\": %u", s->behav_period);
            if (s->behav_kind == SB_BH_MOVE) fprintf(f, ", \"dx\": %.2f, \"dy\": %.2f", s->behav_a, s->behav_b);
            else if (s->behav_kind == SB_BH_SPIN) fprintf(f, ", \"clockwise\": %s", s->behav_cw ? "true" : "false");
            else if (s->behav_kind == SB_BH_BOUNCE) fprintf(f, ", \"power\": %.2f", s->behav_a);
            else if (s->behav_kind == SB_BH_CONVEYOR) fprintf(f, ", \"speed\": %.2f", s->behav_a);
            fprintf(f, "}");
        }
        fprintf(f, "}%s\n", (i + 1u < d->shape_count) ? "," : "");
    }
    fprintf(f, "  ],\n");
    fprintf(f, "  \"props\": [\n");
    for (uint16_t i = 0; i < d->prop_count; i++) {
        const SbEdProp* p = &d->props[i];
        fprintf(f, "    {\"kind\": \"%s\", \"solid\": %s, \"x\": %.2f, \"y\": %.2f, \"scale\": %.2f, \"rot\": %.2f}%s\n",
                k_props[p->kind % 8u], p->solid ? "true" : "false", p->x, p->y, p->scale, p->rot_deg,
                (i + 1u < d->prop_count) ? "," : "");
    }
    fprintf(f, "  ],\n");
    fprintf(f, "  \"objects\": [\n");
    for (uint16_t i = 0; i < d->obj_count; i++) {
        const SbEdObject* ob = &d->objects[i];
        if (ob->kind == SB_OBJ_ITEM) {
            fprintf(f, "    {\"kind\": \"item\", \"item\": \"%s\", \"respawn\": %.2f, \"x\": %.2f, \"y\": %.2f}%s\n",
                    k_items[ob->item_kind % 35u], ob->period / 60.0f, ob->x, ob->y,
                    (i + 1u < d->obj_count) ? "," : "");
        } else {
            fprintf(f, "    {\"kind\": \"flipper\", \"x\": %.2f, \"y\": %.2f}%s\n",
                    ob->x, ob->y, (i + 1u < d->obj_count) ? "," : "");
        }
    }
    fprintf(f, "  ]\n");
    fprintf(f, "}\n");
    fclose(f);
    return 0;
}

static int find_name_idx(const char* val, const char* const* table, int count) {
    for (int i = 0; i < count; i++) {
        if (strcmp(val, table[i]) == 0) return i;
    }
    return -1;
}

static bool json_extract_str(const char* obj, const char* key, char* out, size_t cap) {
    char pat[48];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char* p = strstr(obj, pat);
    if (!p) return false;
    p = strchr(p + strlen(pat), ':');
    if (!p) return false;
    p = strchr(p + 1, '"');
    if (!p) return false;
    p++;
    size_t n = 0;
    while (*p && *p != '"' && n + 1 < cap) out[n++] = *p++;
    out[n] = '\0';
    return true;
}

static bool json_extract_num(const char* obj, const char* key, float* out) {
    char pat[48];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char* p = strstr(obj, pat);
    if (!p) return false;
    p = strchr(p + strlen(pat), ':');
    if (!p) return false;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    float v = 0.0f;
    if (sscanf(p, "%f", &v) != 1) return false;
    *out = v;
    return true;
}

static bool json_extract_bool(const char* obj, const char* key, bool* out) {
    char pat[48];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char* p = strstr(obj, pat);
    if (!p) return false;
    p = strchr(p + strlen(pat), ':');
    if (!p) return false;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    if (strncmp(p, "true", 4) == 0) { *out = true; return true; }
    if (strncmp(p, "false", 5) == 0) { *out = false; return true; }
    return false;
}

int sb_editor_load_json(SbEditor* ed, const char* path) {
    if (!ed || !path) return -1;
    FILE* f = fopen(path, "rb");
    if (!f) return -1;
    char buf[32768];
    size_t nread = fread(buf, 1, sizeof(buf) - 1, f);
    fclose(f);
    buf[nread] = '\0';

    char name[24] = "InGame Stage";
    json_extract_str(buf, "name", name, sizeof(name));
    sb_editor_init(ed, name);
    bool tc = true;
    if (json_extract_bool(buf, "title_card", &tc)) ed->doc.title_card = tc ? 1u : 0u;

    /* Parse shapes array (one JSON object per line as written by sb_editor_save_json). */
    const char* shapes_sec = strstr(buf, "\"shapes\"");
    const char* props_sec = strstr(buf, "\"props\"");
    const char* objs_sec = strstr(buf, "\"objects\"");
    if (shapes_sec) {
        ed->doc.shape_count = 0;
        const char* end = props_sec ? props_sec : (objs_sec ? objs_sec : buf + nread);
        const char* cur = strchr(shapes_sec, '[');
        while (cur && cur < end && ed->doc.shape_count < SB_ED_MAX_SHAPES) {
            const char* ob = strchr(cur, '{');
            if (!ob || ob >= end) break;
            /* Match closing brace accounting for nested "behaviour": {...}. */
            int depth = 0;
            const char* p = ob;
            while (p < end && *p) {
                if (*p == '{') depth++;
                else if (*p == '}') { if (--depth == 0) break; }
                p++;
            }
            if (depth != 0 || p >= end) break;
            char item[512];
            size_t ilen = (size_t)(p - ob + 1);
            if (ilen >= sizeof(item)) ilen = sizeof(item) - 1;
            memcpy(item, ob, ilen);
            item[ilen] = '\0';

            SbEdShape* s = &ed->doc.shapes[ed->doc.shape_count++];
            memset(s, 0, sizeof(*s));
            s->solidity = 1; s->w = 40.0f; s->h = 20.0f;
            char tmp[32];
            int idx;
            if (json_extract_str(item, "kind", tmp, sizeof(tmp)) && (idx = find_name_idx(tmp, k_kinds, 4)) >= 0) s->kind = (uint8_t)idx;
            if (json_extract_str(item, "solidity", tmp, sizeof(tmp)) && (idx = find_name_idx(tmp, k_solidity, 3)) >= 0) s->solidity = (uint8_t)idx;
            if (json_extract_str(item, "texture", tmp, sizeof(tmp)) && (idx = find_name_idx(tmp, k_textures, 16)) >= 0) s->texture = (uint8_t)idx;
            json_extract_num(item, "x", &s->x);
            json_extract_num(item, "y", &s->y);
            json_extract_num(item, "w", &s->w);
            json_extract_num(item, "h", &s->h);
            json_extract_num(item, "rot", &s->rot_deg);
            bool bval = false;
            if (json_extract_bool(item, "ledges", &bval) && bval) s->flags |= 1u;
            if (json_extract_bool(item, "mirror", &bval) && bval) s->flags |= 2u;
            const char* bh = strstr(item, "\"behaviour\"");
            if (bh && json_extract_str(bh, "type", tmp, sizeof(tmp)) && (idx = find_name_idx(tmp, k_behaviours, 7)) >= 0) {
                s->behav_kind = (uint8_t)idx;
                float fv = 0.0f;
                if (json_extract_num(bh, "period", &fv)) s->behav_period = (uint16_t)fv;
                if (s->behav_kind == SB_BH_MOVE) { json_extract_num(bh, "dx", &s->behav_a); json_extract_num(bh, "dy", &s->behav_b); }
                else if (s->behav_kind == SB_BH_SPIN) { if (json_extract_bool(bh, "clockwise", &bval)) s->behav_cw = bval ? 1u : 0u; }
                else if (s->behav_kind == SB_BH_BOUNCE) json_extract_num(bh, "power", &s->behav_a);
                else if (s->behav_kind == SB_BH_CONVEYOR) json_extract_num(bh, "speed", &s->behav_a);
            }
            cur = p + 1;
        }
    }

    if (props_sec) {
        ed->doc.prop_count = 0;
        const char* end = objs_sec ? objs_sec : buf + nread;
        const char* cur = strchr(props_sec, '[');
        while (cur && cur < end && ed->doc.prop_count < SB_ED_MAX_PROPS) {
            const char* ob = strchr(cur, '{');
            if (!ob || ob >= end) break;
            const char* cl = strchr(ob, '}');
            if (!cl || cl >= end) break;
            char item[256];
            size_t ilen = (size_t)(cl - ob + 1);
            if (ilen >= sizeof(item)) ilen = sizeof(item) - 1;
            memcpy(item, ob, ilen);
            item[ilen] = '\0';

            SbEdProp* pr = &ed->doc.props[ed->doc.prop_count++];
            memset(pr, 0, sizeof(*pr));
            pr->scale = 1.0f;
            char tmp[32];
            int idx;
            if (json_extract_str(item, "kind", tmp, sizeof(tmp)) && (idx = find_name_idx(tmp, k_props, 8)) >= 0) pr->kind = (uint8_t)idx;
            bool bval = false;
            if (json_extract_bool(item, "solid", &bval)) pr->solid = bval ? 1u : 0u;
            json_extract_num(item, "x", &pr->x);
            json_extract_num(item, "y", &pr->y);
            json_extract_num(item, "scale", &pr->scale);
            json_extract_num(item, "rot", &pr->rot_deg);
            cur = cl + 1;
        }
    }

    if (objs_sec) {
        ed->doc.obj_count = 0;
        const char* end = buf + nread;
        const char* cur = strchr(objs_sec, '[');
        while (cur && cur < end && ed->doc.obj_count < SB_ED_MAX_OBJECTS) {
            const char* ob = strchr(cur, '{');
            if (!ob || ob >= end) break;
            const char* cl = strchr(ob, '}');
            if (!cl || cl >= end) break;
            char item[256];
            size_t ilen = (size_t)(cl - ob + 1);
            if (ilen >= sizeof(item)) ilen = sizeof(item) - 1;
            memcpy(item, ob, ilen);
            item[ilen] = '\0';

            SbEdObject* o = &ed->doc.objects[ed->doc.obj_count++];
            memset(o, 0, sizeof(*o));
            char tmp[32];
            int idx;
            if (json_extract_str(item, "kind", tmp, sizeof(tmp)) && strcmp(tmp, "item") == 0) o->kind = SB_OBJ_ITEM;
            if (json_extract_str(item, "item", tmp, sizeof(tmp)) && (idx = find_name_idx(tmp, k_items, 35)) >= 0) o->item_kind = (uint8_t)idx;
            float resp = 10.0f;
            if (json_extract_num(item, "respawn", &resp)) o->period = (uint16_t)(resp * 60.0f + 0.5f);
            json_extract_num(item, "x", &o->x);
            json_extract_num(item, "y", &o->y);
            cur = cl + 1;
        }
    }
    return (int)ed->doc.shape_count;
}

int sb_editor_save_slot(const SbEditor* ed, const char* dir, uint32_t slot) {
    char path[512];
    if (!ed || !dir) return -1;
    snprintf(path, sizeof(path), "%s/slot_%u.json", dir, slot);
    return sb_editor_save_json(ed, path);
}

int sb_editor_load_slot(SbEditor* ed, const char* dir, uint32_t slot) {
    char path[512];
    if (!ed || !dir) return -1;
    snprintf(path, sizeof(path), "%s/slot_%u.json", dir, slot);
    return sb_editor_load_json(ed, path);
}

int sb_editor_hud_text(const SbEditor* ed, char* buf, uint32_t cap) {
    static const char* const k_tools[] = { "BOX", "WEDGE", "CIRCLE", "SLAB", "PROP", "FLIPPER", "ITEM" };
    if (!ed || !buf || cap == 0) return -1;
    if (!ed->active) {
        buf[0] = '\0';
        return 0;
    }
    const char* tool_name = k_tools[ed->tool % SB_TOOL_COUNT];
    if (ed->sel_kind == SB_SEL_SHAPE && ed->sel_index >= 0 && ed->sel_index < (int32_t)ed->doc.shape_count) {
        const SbEdShape* s = &ed->doc.shapes[ed->sel_index];
        return snprintf(buf, cap,
            "EDIT [%s] (%.0f,%.0f) SNAP:%s | SHAPE#%d %s %s %s BH:%s (%.0fx%.0f %.0fdeg)",
            tool_name, ed->cursor_x, ed->cursor_y, ed->snap ? "ON" : "OFF",
            ed->sel_index + 1, k_kinds[s->kind % 4u], k_solidity[s->solidity % 3u],
            k_textures[s->texture % 16u], k_behaviours[s->behav_kind % 7u], s->w, s->h, s->rot_deg);
    }
    return snprintf(buf, cap,
        "EDIT [%s] (%.0f,%.0f) SNAP:%s | %u SHAPES %u PROPS %u OBJS | A:Place B:Del/Undo Start:Play",
        tool_name, ed->cursor_x, ed->cursor_y, ed->snap ? "ON" : "OFF",
        ed->doc.shape_count, ed->doc.prop_count, ed->doc.obj_count);
}
