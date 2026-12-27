/* Fuzz harness for loading shared stages (.sbstage), the path an online opponent's stage takes into the game:
 * sb_editor_import_sbstage (zip reader, meta.json, stage.json parser and its limits), then the live pool that turns
 * the loaded stage into slots and collision every frame. Built with AddressSanitizer and UndefinedBehaviorSanitizer
 * by tests/test_fuzz.py; any out-of-bounds access, overflow or undefined conversion aborts the run.
 *
 * usage: fuzz_sbstage <seed> <iterations>   (run in an empty folder: it writes fuzz.sbstage and Mods/...)
 *
 * Inputs start from the editor's own presets, exported as real .sbstage files, and are mutated two ways:
 *   - the stage.json text (hostile numbers, structure bytes, cut and duplicated runs), packed into a valid zip with
 *     correct CRCs so the mutation reaches the JSON parser;
 *   - the zip bytes themselves (flipped bytes, random 16/32-bit header fields, truncation).
 * Every float the live pool hands the game must be finite. */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sb_editor.h"
#include "sb_live_pool.h"

static uint64_t rng;
static uint32_t rnd(void) {
    rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
    return (uint32_t)(rng >> 16);
}
static uint32_t rndn(uint32_t n) { return n ? rnd() % n : 0u; }

static void need_finite(const char* what, int n, const float* v) {
    for (int i = 0; i < n; i++) {
        if (!isfinite(v[i])) {
            fprintf(stderr, "non-finite %s value %d: %f\n", what, i, (double)v[i]);
            abort();
        }
    }
}

static void op_slot(void* c, uint16_t s, float x, float y, float w, float h, float r, bool v) {
    (void)c; (void)s; (void)v; float f[5] = { x, y, w, h, r }; need_finite("slot", 5, f);
}
static void op_coll(void* c, uint16_t s, bool e) { (void)c; (void)s; (void)e; }
static void op_cursor(void* c, uint8_t p, float x, float y, bool v) {
    (void)c; (void)p; (void)v; float f[2] = { x, y }; need_finite("cursor", 2, f);
}
static void op_tri(void* c, uint16_t s, float x, float y, float sx, float sy, float r, bool v) {
    (void)c; (void)s; (void)v; float f[5] = { x, y, sx, sy, r }; need_finite("tri", 5, f);
}
static void op_tex(void* c, bool t, uint16_t s, uint8_t x) {
    (void)c; (void)t; (void)s;
    if (x > 15u) { fprintf(stderr, "texture %u out of range\n", x); abort(); }
}
static void op_owner(void* c, uint16_t s, uint16_t o) {
    (void)c; (void)s;
    if (o != SB_POOL_NO_OWNER && o >= SB_ED_MAX_SHAPES) { fprintf(stderr, "owner %u out of range\n", o); abort(); }
}
static void op_depth(void* c, bool t, uint16_t s, float z, float d) {
    (void)c; (void)t; (void)s; float f[2] = { z, d }; need_finite("depth", 2, f);
}
static void op_outline(void* c, uint8_t idx, const float* xy, uint8_t m, uint16_t shape, bool v) {
    (void)c; (void)idx; (void)shape;
    if (m > SB_POOL_MAX_OUTLINE_VERTS) { fprintf(stderr, "outline with %u corners\n", m); abort(); }
    if (v) need_finite("outline", 2 * m, xy);
}
static void op_ledges(void* c, bool o, uint16_t i, bool l) { (void)c; (void)o; (void)i; (void)l; }
static void op_oneway(void* c, bool o, uint16_t i, uint8_t s) { (void)c; (void)o; (void)i; (void)s; }
static void op_tint(void* c, bool t, uint16_t i, uint32_t rgb) {
    (void)c; (void)t; (void)i;
    if (rgb && (rgb >> 24) != 1u) { fprintf(stderr, "slot tint %x\n", rgb); abort(); }
}

/* The behaviour engine's host: what it hands the game must be finite too. */
static SbPoolLive* s_live;
static void hop_rot(void* c, uint16_t j, float px, float py, float th) {
    (void)c; float f[3] = { px, py, th }; need_finite("pendulum", 3, f);
    if (th < -3.2f || th > 3.2f) { fprintf(stderr, "pendulum angle %f past a half turn\n", (double)th); abort(); }
    if (s_live && (j & 0x8000u) && (j & 0x7FFFu) < SB_ED_MAX_SHAPES) s_live->angle[j & 0x7FFFu] = th;
}
static void hop_attacker(void* c, void* f, uint8_t h, int32_t lag) {
    (void)c; (void)f;
    if (h >= SB_MAX_HITBOXES || lag < 0 || lag > 10000) { fprintf(stderr, "attacker hit %u %d\n", h, lag); abort(); }
}
static void hop_shield(void* c, void* f, int32_t dmg, float dir, float x, float y) {
    (void)c; (void)f; float v[3] = { dir, x, y }; need_finite("shield", 3, v);
    if (dmg < 1 || dmg > 10000) { fprintf(stderr, "shield damage %d\n", dmg); abort(); }
}
static void hop_owner(void* c, uint16_t j, void* f, uint8_t port) {
    (void)c; (void)f;
    if (!(j & 0x8000u) || port >= 4u) { fprintf(stderr, "pendulum owner %x port %u\n", j, port); abort(); }
    if (s_live && (j & 0x7FFFu) < SB_ED_MAX_SHAPES) s_live->tint[j & 0x7FFFu] = 0x01000000u | port;
}
static int shape_of(uint16_t j) { return (j & 0x8000u) && (j & 0x7FFFu) < SB_ED_MAX_SHAPES ? (int)(j & 0x7FFFu) : -1; }
static void hop_offset(void* c, uint16_t j, float dx, float dy) {
    (void)c; float f[2] = { dx, dy }; need_finite("offset", 2, f);
    int i = shape_of(j);
    if (s_live && i >= 0) { s_live->offset[i][0] = dx; s_live->offset[i][1] = dy; }
}
static void hop_hidden(void* c, uint16_t j, bool h) {
    (void)c; int i = shape_of(j);
    if (s_live && i >= 0) { if (h) s_live->hidden |= 1ull << i; else s_live->hidden &= ~(1ull << i); }
}
static void hop_tint(void* c, uint16_t j, uint32_t rgb) {
    (void)c;
    if (rgb && (rgb >> 24) != 1u) { fprintf(stderr, "crumble tint %x\n", rgb); abort(); }
    int i = shape_of(j);
    if (s_live && i >= 0) s_live->tint[i] = rgb;
}
static void hop_solid(void* c, uint16_t g, bool s) {
    (void)c; int i = shape_of(g);
    if (s_live && i >= 0) { if (s) s_live->ghost &= ~(1ull << i); else s_live->ghost |= 1ull << i; }
}
static void hop_sound(void* c, int32_t sfx) {
    (void)c;
    if (sfx < 0 || sfx > 0xFFFF) { fprintf(stderr, "sound %d\n", sfx); abort(); }
}
static void hop_conveyor(void* c, void* f, float dx, float dy) {
    (void)c; (void)f;
    if (!(dx == dx) || !(dy == dy) || fabsf(dx) > 1000.0f || fabsf(dy) > 1000.0f) {
        fprintf(stderr, "conveyor %f %f\n", dx, dy);
        abort();
    }
}
static void hop_scale(void* c, uint16_t j, float sx) {
    (void)c; need_finite("scale", 1, &sx);
    if (!(sx > 0.0f && sx <= 4.0f)) { fprintf(stderr, "scale %f\n", sx); abort(); }
    int i = shape_of(j);
    if (s_live && i >= 0) s_live->scale_x[i] = sx;
}
static void hop_counter(void* c, uint16_t j, uint16_t v) {
    (void)c;
    if ((v & SB_COUNTER_VALUE) > 99u || (v & ~(SB_COUNTER_VALUE | SB_COUNTER_WHOLE | SB_COUNTER_WHITE | SB_COUNTER_AMBER |
                                                     SB_COUNTER_FLIP))) {
        fprintf(stderr, "counter %u\n", v);
        abort();
    }
    int i = shape_of(j);
    if (s_live && i >= 0) s_live->counter[i] = v;
}
static void hop_camera(void* c, uint8_t idx, bool active, float x, float y, float ext) {
    (void)c; (void)active; float v[3] = { x, y, ext }; need_finite("camera", 3, v);
    if (idx >= SB_MAX_CAMERAS || ext < 0.0f || ext > 1000.0f) { fprintf(stderr, "camera %u %f\n", idx, ext); abort(); }
}
static void hop_command(void* c, void* f, const SbFighterCommand* cmd) {
    (void)c;
    float v[10] = { cmd->dx, cmd->dy, cmd->vx, cmd->vy, cmd->facing, cmd->scale, cmd->turn[0], cmd->turn[1], cmd->turn[2],
                    cmd->turn[3] };
    need_finite("command", 10, v);
    for (int i = 0; i < 4; i++)
        if (fabsf(cmd->turn[i]) > 1.001f) { fprintf(stderr, "turn %f\n", cmd->turn[i]); abort(); }
    bool lean = (cmd->flags & SB_FC_LEAN) != 0u; /* scale is then an angle */
    if (!f || cmd->flags > 0x1FFFu || fabsf(cmd->dx) > 1000.0f || fabsf(cmd->dy) > 1000.0f || fabsf(cmd->vx) > 50.0f ||
        fabsf(cmd->vy) > 50.0f || cmd->scale < (lean ? -1.6f : 0.0f) ||
        cmd->scale > (lean ? 1.6f : 1.0f)) {
        fprintf(stderr, "command %x %f %f %f %f %f\n", cmd->flags, cmd->dx, cmd->dy, cmd->vx, cmd->vy, cmd->scale);
        abort();
    }
}
static void* hop_drop(void* c, uint8_t kind, float x, float y, float vy) {
    (void)c; (void)kind; float v[3] = { x, y, vy }; need_finite("drop", 3, v);
    return NULL; /* the item limit: the field asks again later */
}
static void hop_view(void* c, bool flipped, float axis2, uint8_t quake) {
    (void)c; (void)flipped; need_finite("view", 1, &axis2);
    if (fabsf(axis2) > 40000.0f || quake > 30u) { fprintf(stderr, "view %f %u\n", axis2, quake); abort(); }
}
static const SbHostOps k_host = { .apply_conveyor = hop_conveyor, .set_joint_hidden = hop_hidden, .set_joint_offset = hop_offset,
                                  .set_joint_rotation = hop_rot, .attacker_hit = hop_attacker, .shield_hit = hop_shield,
                                  .set_owner = hop_owner, .set_tint = hop_tint, .set_solid = hop_solid,
                                  .play_sound = hop_sound, .set_joint_scale = hop_scale, .set_counter = hop_counter,
                                  .set_camera = hop_camera, .command_fighter = hop_command,
                                  .spawn_drop = hop_drop, .set_view_flip = hop_view };

static void op_skin(void* c, uint16_t i, const struct SbPoolSkin* sk) {
    (void)c; (void)i;
    if (!sk) return;
    float v[5] = { sk->scale_u, sk->scale_v, sk->move_u, sk->move_v, sk->alpha };
    need_finite("skin", 5, v);
}

static void op_edges(void* c, uint8_t i, uint32_t off, uint32_t ledges) {
    (void)c;
    if (i >= 6u || ((off | ledges) >> 16 && ledges != 0xFFFFFFFFu)) { fprintf(stderr, "outline edges %u %x %x\n", i, off, ledges); abort(); }
}
static const SbLivePoolOps k_ops = { op_slot, op_coll, op_cursor, op_tri, op_tex, op_owner, op_depth,
                                     op_outline, op_ledges, op_oneway, op_tint, op_skin, op_edges };

/* ---- a stored zip, as the game's export writes it ---- */

static uint32_t crc32(const uint8_t* p, size_t n) {
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) {
        c ^= p[i];
        for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
    }
    return ~c;
}
static void le16(uint8_t* p, uint32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void le32(uint8_t* p, uint32_t v) { le16(p, v & 0xFFFFu); le16(p + 2, v >> 16); }

static size_t zip2(uint8_t* out, const char* n0, const uint8_t* d0, size_t s0, const char* n1, const uint8_t* d1,
                   size_t s1) {
    const char* names[2] = { n0, n1 };
    const uint8_t* data[2] = { d0, d1 };
    size_t sizes[2] = { s0, s1 }, off[2];
    size_t at = 0;
    for (int i = 0; i < 2; i++) {
        uint8_t h[30] = { 0 };
        size_t nl = strlen(names[i]);
        off[i] = at;
        le32(h, 0x04034b50u); le16(h + 4, 20); le32(h + 14, crc32(data[i], sizes[i]));
        le32(h + 18, (uint32_t)sizes[i]); le32(h + 22, (uint32_t)sizes[i]); le16(h + 26, (uint32_t)nl);
        memcpy(out + at, h, 30); at += 30;
        memcpy(out + at, names[i], nl); at += nl;
        memcpy(out + at, data[i], sizes[i]); at += sizes[i];
    }
    size_t cd = at;
    for (int i = 0; i < 2; i++) {
        uint8_t h[46] = { 0 };
        size_t nl = strlen(names[i]);
        le32(h, 0x02014b50u); le16(h + 4, 20); le16(h + 6, 20); le32(h + 16, crc32(data[i], sizes[i]));
        le32(h + 20, (uint32_t)sizes[i]); le32(h + 24, (uint32_t)sizes[i]); le16(h + 28, (uint32_t)nl);
        le32(h + 42, (uint32_t)off[i]);
        memcpy(out + at, h, 46); at += 46;
        memcpy(out + at, names[i], nl); at += nl;
    }
    uint8_t e[22] = { 0 };
    le32(e, 0x06054b50u); le16(e + 8, 2); le16(e + 10, 2); le32(e + 12, (uint32_t)(at - cd)); le32(e + 16, (uint32_t)cd);
    memcpy(out + at, e, 22);
    return at + 22;
}

/* A stage that uses every field the loader reads (the presets have no effects, props, objects or polygons). */
static const char k_rich[] =
    "{\"name\": \"Rich\", \"host\": \"finaldestination\", \"music\": \"battlefield\", \"light\": \"day\", \"title_card\": false,\n"
    " \"shapes\": [\n"
    "  {\"kind\": \"box\", \"solidity\": \"solid\", \"texture\": \"grass\", \"x\": 0, \"y\": -15, \"w\": 112, \"h\": 30, \"rot\": 0, \"ledges\": true},\n"
    "  {\"kind\": \"wedge\", \"solidity\": \"platform\", \"texture\": \"ice\", \"x\": 40, \"y\": 20, \"w\": 30, \"h\": 12, \"rot\": 15, \"depth\": 40, \"mirror\": true,\n"
    "   \"behaviour\": {\"type\": \"move\", \"period\": 240, \"dx\": 30, \"dy\": -12}},\n"
    "  {\"kind\": \"circle\", \"solidity\": \"solid\", \"texture\": \"metal\", \"x\": -40, \"y\": 30, \"w\": 20, \"h\": 20,\n"
    "   \"behaviour\": {\"type\": \"spin\", \"period\": 360, \"clockwise\": true, \"pivot\": [-20, 300]}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"above\", \"texture\": \"wood\", \"x\": 0, \"y\": 50, \"w\": 40, \"h\": 4,\n"
    "   \"behaviour\": {\"type\": \"bounce\", \"power\": 3.5}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"below\", \"texture\": \"lava\", \"x\": 70, \"y\": -5, \"w\": 20, \"h\": 6,\n"
    "   \"behaviour\": {\"type\": \"conveyor\", \"speed\": -1.5}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"topbottom\", \"texture\": \"brick\", \"x\": -70, \"y\": -5, \"w\": 20, \"h\": 6,\n"
    "   \"behaviour\": {\"type\": \"crumble\", \"period\": 90}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"solid\", \"texture\": \"stone\", \"x\": -70, \"y\": 25, \"w\": 10, \"h\": 10,\n"
    "   \"behaviour\": {\"type\": \"breakable\"}, \"baked\": 3},\n"
    "  {\"kind\": \"polygon\", \"solidity\": \"solid\", \"texture\": \"sand\", \"x\": 0, \"y\": -60, \"w\": 60, \"h\": 30,\n"
    "   \"points\": [[-30, -15], [30, -15], [20, 15], [0, 5], [-20, 15]]},\n"
    "  {\"kind\": \"polygon\", \"solidity\": \"deco\", \"texture\": \"cloud\", \"x\": 0, \"y\": 80, \"w\": 10, \"h\": 10,\n"
    "   \"points\": [[0, 0], [10, 0], [0, 10]], \"behaviour\": {\"type\": \"spin\", \"period\": 2}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"platform\", \"texture\": \"wood\", \"x\": -20, \"y\": 10, \"w\": 11, \"h\": 3,\n"
    "   \"behaviour\": {\"type\": \"bridge\"}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"platform\", \"texture\": \"wood\", \"x\": -9, \"y\": 8, \"w\": 11, \"h\": 3,\n"
    "   \"behaviour\": {\"type\": \"bridge\"}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"platform\", \"texture\": \"wood\", \"x\": 2, \"y\": 10, \"w\": 11, \"h\": 3,\n"
    "   \"behaviour\": {\"type\": \"bridge\", \"chain\": 1}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"deco\", \"texture\": \"wood\", \"x\": 30, \"y\": 40, \"w\": 22, \"h\": 26,\n"
    "   \"behaviour\": {\"type\": \"cannon\", \"apex\": [-25, 65], \"hold\": 3, \"flight\": 9}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"platform\", \"texture\": \"cloud\", \"x\": 32, \"y\": -51, \"w\": 24, \"h\": 3,\n"
    "   \"behaviour\": {\"type\": \"loop\", \"width\": 64, \"height\": -25, \"period\": 7}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"solid\", \"texture\": \"stone\", \"x\": 6, \"y\": 4, \"w\": 12, \"h\": 60,\n"
    "   \"behaviour\": {\"type\": \"topple\", \"damage\": 3, \"falls\": \"right\", \"period\": 9}},\n"
    "  {\"kind\": \"circle\", \"solidity\": \"deco\", \"texture\": \"lava\", \"x\": -20, \"y\": -10, \"w\": 44, \"h\": 44,\n"
    "   \"behaviour\": {\"type\": \"portal\", \"pair\": 1}},\n"
    "  {\"kind\": \"circle\", \"solidity\": \"deco\", \"texture\": \"water\", \"x\": 20, \"y\": 30, \"w\": 44, \"h\": 44, \"rot\": 90,\n"
    "   \"behaviour\": {\"type\": \"portal\", \"pair\": 1, \"mirror\": true}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"deco\", \"texture\": \"grass\", \"x\": 12, \"y\": 60, \"w\": 2, \"h\": 66, \"rot\": 20,\n"
    "   \"behaviour\": {\"type\": \"vine\"}},\n"
    "  {\"kind\": \"circle\", \"solidity\": \"solid\", \"texture\": \"wood\", \"x\": -40, \"y\": -30, \"w\": 40, \"h\": 40,\n"
    "   \"behaviour\": {\"type\": \"log\"}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"above\", \"texture\": \"sand\", \"x\": 50, \"y\": -20, \"w\": 8, \"h\": 3,\n"
    "   \"behaviour\": {\"type\": \"sand\"}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"above\", \"texture\": \"sand\", \"x\": 58, \"y\": -20, \"w\": 8, \"h\": 3,\n"
    "   \"behaviour\": {\"type\": \"sand\"}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"solid\", \"texture\": \"grass\", \"x\": -34, \"y\": -40, \"w\": 8, \"h\": 40,\n"
    "   \"behaviour\": {\"type\": \"crater\"}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"solid\", \"texture\": \"grass\", \"x\": -26, \"y\": -40, \"w\": 8, \"h\": 40,\n"
    "   \"behaviour\": {\"type\": \"crater\"}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"deco\", \"texture\": \"metal\", \"x\": 30, \"y\": 38, \"w\": 10, \"h\": 9,\n"
    "   \"behaviour\": {\"type\": \"crater\", \"switch\": true}},\n"
    "  {\"kind\": \"circle\", \"solidity\": \"solid\", \"texture\": \"tile\", \"x\": 28, \"y\": 40, \"w\": 21, \"h\": 21,\n"
    "   \"behaviour\": {\"type\": \"bumper\"}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"solid\", \"texture\": \"metal\", \"x\": 30, \"y\": 30, \"w\": 18, \"h\": 2, \"rot\": 30,\n"
    "   \"behaviour\": {\"type\": \"bumper\", \"up\": true}},\n"
    "  {\"kind\": \"circle\", \"solidity\": \"deco\", \"texture\": \"white\", \"x\": 30, \"y\": 38, \"w\": 14, \"h\": 14,\n"
    "   \"behaviour\": {\"type\": \"orb\"}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"deco\", \"texture\": \"lava\", \"x\": 0, \"y\": -90, \"w\": 300, \"h\": 40,\n"
    "   \"behaviour\": {\"type\": \"lava\"}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"deco\", \"texture\": \"water\", \"x\": 0, \"y\": -80, \"w\": 300, \"h\": 40,\n"
    "   \"behaviour\": {\"type\": \"water\"}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"deco\", \"texture\": \"metal\", \"x\": 60, \"y\": 0, \"w\": 4, \"h\": 30,\n"
    "   \"behaviour\": {\"type\": \"ram\", \"dir\": \"left\"}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"platform\", \"texture\": \"wood\", \"x\": -30, \"y\": 60, \"w\": 30, \"h\": 4,\n"
    "   \"behaviour\": {\"type\": \"swing\", \"angle\": 30, \"length\": 50, \"period\": 200}},\n"
    "  {\"kind\": \"circle\", \"solidity\": \"solid\", \"texture\": \"metal\", \"x\": 30, \"y\": 38, \"w\": 20.4, \"h\": 20.4,\n"
    "   \"behaviour\": {\"type\": \"pendulum\", \"angle\": 90, \"length\": 58}},\n"
    "  {\"kind\": \"slab\", \"solidity\": \"solid\", \"texture\": \"wood\", \"x\": 0, \"y\": 20, \"w\": 90, \"h\": 4,\n"
    "   \"behaviour\": {\"type\": \"seesaw\", \"tilt\": 30}},\n"
    "  {\"kind\": \"box\", \"solidity\": \"solid\", \"texture\": \"stone\", \"x\": 30, \"y\": 37, \"w\": 24, \"h\": 6, \"ledges\": true,\n"
    "   \"behaviour\": {\"type\": \"crumble\", \"wear\": 12, \"meteor\": 0.5, \"period\": 20}}\n"
    " ],\n"
    " \"props\": [\n"
    "  {\"kind\": \"tree\", \"solid\": false, \"x\": -50, \"y\": 0, \"scale\": 1.5, \"rot\": 0},\n"
    "  {\"kind\": \"crate\", \"solid\": true, \"x\": 50, \"y\": 0, \"scale\": 0.5, \"rot\": 45}\n"
    " ],\n"
    " \"objects\": [\n"
    "  {\"kind\": \"item\", \"item\": \"tomato\", \"respawn\": 10, \"x\": 0, \"y\": 40},\n"
    "  {\"kind\": \"flipper\", \"x\": 30, \"y\": 40}\n"
    " ]}\n";

/* ---- mutations ---- */

#define JSON_CAP 40000
#define ZIP_CAP 48000

static const char* const k_hostile[] = {
    "1e999999999", "-1e999999999", "1e30", "-1e30", "3.4e38", "99999999999999999999999", "-99999999999999999999",
    "nan", "inf", "-inf", "1e-45", "-0", "0", "65535", "65536", "-1", "-65536", "4294967296", "0.0000001", "1.5",
    "\"x\"", "[]", "{}", "null", "true", "18446744073709551616", "1e", "-", ".", "1.2.3",
};

static size_t mutate_json(char* s, size_t n) {
    int rounds = 1 + (int)rndn(6);
    for (int r = 0; r < rounds && n > 2; r++) {
        uint32_t op = rndn(6), at = rndn((uint32_t)n);
        if (op <= 1) {                                    /* a number token becomes a hostile value */
            uint32_t tries = 64;
            while (tries-- && !((s[at] >= '0' && s[at] <= '9') || s[at] == '-')) at = rndn((uint32_t)n);
            size_t end = at;
            while (end < n && ((s[end] >= '0' && s[end] <= '9') || s[end] == '.' || s[end] == '-' || s[end] == 'e' ||
                               s[end] == 'E' || s[end] == '+')) end++;
            const char* h = k_hostile[rndn(sizeof(k_hostile) / sizeof(k_hostile[0]))];
            size_t hl = strlen(h);
            if (n - (end - at) + hl >= JSON_CAP) continue;
            memmove(s + at + hl, s + end, n - end);
            memcpy(s + at, h, hl);
            n = n - (end - at) + hl;
        } else if (op == 2) {                             /* a structure byte in */
            static const char k_struct[] = "{}[]\":,-.0123456789eE \\";
            if (n + 1 >= JSON_CAP) continue;
            memmove(s + at + 1, s + at, n - at);
            s[at] = k_struct[rndn(sizeof(k_struct) - 1)];
            n++;
        } else if (op == 3) {                             /* a run out */
            size_t len = 1 + rndn(64);
            if (at + len > n) len = n - at;
            memmove(s + at, s + at + len, n - at - len);
            n -= len;
        } else if (op == 4) {                             /* a run doubled (more shapes, longer lists) */
            size_t len = 1 + rndn(2048);
            if (at + len > n) len = n - at;
            if (n + len >= JSON_CAP) continue;
            memmove(s + at + len, s + at, n - at); /* the run now stands twice: at.. and at + len.. */
            n += len;
        } else {                                          /* cut short */
            n = at;
        }
    }
    s[n] = '\0';
    return n;
}

static size_t mutate_zip(uint8_t* z, size_t n) {
    int rounds = 1 + (int)rndn(4);
    for (int r = 0; r < rounds && n > 4; r++) {
        uint32_t op = rndn(4), at = rndn((uint32_t)n);
        if (op == 0) z[at] ^= (uint8_t)(1u << rndn(8));
        else if (op == 1) z[at] = (uint8_t)rnd();
        else if (op == 2 && at + 4 <= n) le32(z + at, rndn(3) == 0 ? 0xFFFFFFFFu : rnd());
        else n = at + 1;
    }
    return n;
}

static uint8_t s_zip[ZIP_CAP];
static char s_json[JSON_CAP];

static void write_file(const char* path, const void* p, size_t n) {
    FILE* f = fopen(path, "wb");
    if (!f) { perror(path); exit(2); }
    if (fwrite(p, 1, n, f) != n) { perror(path); exit(2); }
    fclose(f);
}

static size_t read_file(const char* path, void* p, size_t cap) {
    FILE* f = fopen(path, "rb");
    if (!f) { perror(path); exit(2); }
    size_t n = fread(p, 1, cap - 1, f);
    fclose(f);
    return n;
}

int main(int argc, char** argv) {
    if (argc < 3) { fprintf(stderr, "usage: %s <seed> <iterations>\n", argv[0]); return 2; }
    rng = strtoull(argv[1], NULL, 10) * 0x9E3779B97F4A7C15ull + 1u;
    const long iters = strtol(argv[2], NULL, 10);
    SbEditor* ed = (SbEditor*)malloc(sb_editor_size());
    SbEditor* src = (SbEditor*)malloc(sb_editor_size());
    if (!ed || !src) return 2;

    /* the seeds: every preset, as the editor writes it */
    enum { PRESETS = 4, SEEDS = PRESETS + 1 };
    static char seeds[SEEDS][JSON_CAP];
    size_t seed_len[SEEDS];
    seed_len[PRESETS] = strlen(k_rich);
    memcpy(seeds[PRESETS], k_rich, seed_len[PRESETS] + 1);
    for (int p = 0; p < PRESETS; p++) {
        sb_editor_init(src, "Fuzz");
        sb_editor_load_preset(src, (uint8_t)p);
        if (sb_editor_save_json(src, "seed.json") != 0) { fprintf(stderr, "cannot save preset %d\n", p); return 2; }
        seed_len[p] = read_file("seed.json", seeds[p], JSON_CAP);
        seeds[p][seed_len[p]] = '\0';
    }
    static const char k_meta[] = "{\"format\": \"sbstage\", \"format_version\": 1, \"name\": \"Fuzz\"}";
    long loaded = 0;
    for (long i = 0; i < iters; i++) {
        const int p = (int)rndn(SEEDS);
        memcpy(s_json, seeds[p], seed_len[p] + 1);
        size_t jn = seed_len[p], zn;
        if (rndn(4) != 0) {
            jn = mutate_json(s_json, jn);
            zn = zip2(s_zip, "stage.json", (const uint8_t*)s_json, jn, "meta.json", (const uint8_t*)k_meta,
                      sizeof(k_meta) - 1);
        } else {
            zn = zip2(s_zip, "stage.json", (const uint8_t*)s_json, jn, "meta.json", (const uint8_t*)k_meta,
                      sizeof(k_meta) - 1);
            zn = mutate_zip(s_zip, zn);
        }
        write_file("fuzz.sbstage", s_zip, zn);
        char err[64];
        sb_editor_init(ed, "Mine");
        if (sb_editor_import_sbstage(ed, "fuzz.sbstage", err, sizeof(err)) != 0) continue;
        loaded++;
        if (sb_editor_save_json(ed, "out.json") != 0) { fprintf(stderr, "iteration %ld: cannot save\n", i); abort(); }
        SbPoolLive live;
        memset(&live, 0, sizeof(live));
        live.outlines = 6;
        live.outline_verts = 16;
        /* the effects a match runs: pendulums swing, get hit by a fighter swinging at them, and hit fighters */
        static uint8_t sbb[65536];
        static SbStageState st;
        int nsbb = sb_editor_build_sbb2(ed, sbb, sizeof(sbb));
        if (nsbb > 0 && sb_load_table(&st, sbb, (uint32_t)nsbb) >= 0) {
            s_live = &live;
            SbFighterSnapshot ft[2];
            memset(ft, 0, sizeof(ft));
            for (int k = 0; k < 2; k++) {
                ft[k].gobj = &ft[k];
                ft[k].slot = (uint8_t)(k * 2);
                ft[k].port = (uint8_t)k;
                ft[k].hitbox_count = 1;
                ft[k].hitboxes[0] = (SbHitboxSnapshot){ 30.0f, 38.0f, 6.0f, 20.0f, 38.0f, 14.0f, k ? 361 : 45, 100, 40, 0 };
                ft[k].floor_group = -1;
                ft[k].shield = k == 1;
                ft[k].shield_x = 40.0f; ft[k].shield_y = 38.0f; ft[k].shield_r = 10.0f;
            }
            SbHurtCapsule cap = { 25.0f, 30.0f, 35.0f, 46.0f, 4.0f };
            SbStageHit hit;
            /* and the worn crumble (the last shape): stood on, hung from and hit downwards, falls and comes back;
             * P1 stands on, lands on and leaves the seesaw before it */
            for (int f = 0; f < 120; f++) {
                ft[0].x = (float)(f % 7) * 10.0f - 30.0f;
                ft[0].grounded = (f % 3) != 0;
                ft[0].floor_group = ft[0].grounded && ed->doc.shape_count >= 2u
                    ? (int32_t)(0x8000u | (ed->doc.shape_count - 2u)) : -1;
                ft[0].weight = (f & 32) ? 1e30f : 100.0f;
                ft[0].vel_y = (f & 1) ? -9.0f : (float)f;
                ft[0].kb_vel_y = (f & 16) ? -1e30f : (f & 8) ? -12.0f : 0.0f; /* meteors into the crater field */
                ft[0].idle = (f & 4) != 0;
                ft[0].hitboxes[0].angle = (f & 2) ? 270 : 45;
                ft[1].grounded = (f & 8) != 0;
                ft[1].floor_group = ft[1].grounded ? (int32_t)(0x8000u | (ed->doc.shape_count - 1u)) : -1;
                ft[1].on_ledge = (f & 4) != 0;
                ft[1].facing = (f & 16) ? -1.0f : 1.0f;
                ft[1].x = ft[1].on_ledge ? 12.0f : 30.0f;
                ft[1].y = ft[1].on_ledge ? 30.0f : 40.0f;
                ft[1].mid_y = (f & 64) ? 1e30f : ft[1].y + 8.0f; /* in the cannon's reach, or hostile */
                ft[1].busy = (f % 17) == 0;
                ft[1].damaged = (f % 23) == 0;
                ft[0].mid_y = ft[0].y;
                /* vines: shield held while jumping or falling (grab), riding, jumping off */
                ft[1].motion = (uint16_t)((f & 3) == 0 ? 0x19u : (f & 3) == 1 ? 0x1Du : (f & 3) == 2 ? 0x1Bu : 0x155u);
                ft[1].held = (f & 1) ? 0x40u : 0x400u;
                ft[1].stick_x = (f & 8) ? 1.0f : -1.0f;
                ft[1].stick_y = (f % 11) == 0 ? -1.0f : 0.0f;
                sb_step_frame(&st, ft, 2, &k_host, NULL);
                if (sb_pendulum_contact(&st, (uint8_t)(f % 12), 3, false, f & 1 ? 1.0f : -1.0f, &cap, 1, &hit) &&
                    (hit.damage < 0 || hit.damage > 10000 || hit.angle < 0 || hit.angle >= 361 || hit.kbg < 0 ||
                     hit.kbg > 10000 || hit.wdsk < 0 || hit.wdsk > 10000)) {
                    fprintf(stderr, "iteration %ld: pendulum hit %d %d %d %d\n", i, hit.damage, hit.angle, hit.kbg,
                            hit.wdsk);
                    abort();
                }
                if (sb_hazard_contact(&st, (uint8_t)(f % 12), false, f & 1 ? 1.0f : -1.0f, &cap, 1, &hit) &&
                    (hit.damage < 0 || hit.damage > 100 || hit.angle < 0 || hit.angle >= 361 || hit.kbg < 0 || hit.kbg > 200)) {
                    fprintf(stderr, "iteration %ld: hazard hit %d %d %d\n", i, hit.damage, hit.angle, hit.kbg);
                    abort();
                }
                if (sb_seesaw_launch(&st, (uint8_t)(f % 13), &hit) &&
                    (hit.angle != 90 || hit.wdsk < 0 || hit.wdsk > 255 || hit.damage != 1)) {
                    fprintf(stderr, "iteration %ld: seesaw launch %d %d %d\n", i, hit.damage, hit.angle, hit.wdsk);
                    abort();
                }
            }
            s_live = NULL;
            live.ground = &st.crater;
            live.sands = st.sands;
            live.splash = st.splash;
        }
        static const uint32_t k_frames[] = { 0u, 1u, 120u, 359u, 100000u, 0xFFFFFFF0u };
        for (size_t f = 0; f < sizeof(k_frames) / sizeof(k_frames[0]); f++) {
            uint16_t tris = 0;
            live.frame = k_frames[f];
            (void)sb_live_pool_sync_live(ed, 64, 112, &k_ops, NULL, &tris, &live);
            (void)sb_live_pool_sync_frame(ed, 64, 112, &k_ops, NULL, &tris, k_frames[f]);
        }
    }
    printf("fuzz_sbstage: seed %s, %ld inputs, %ld loaded\n", argv[1], iters, loaded);
    free(ed);
    free(src);
    return 0;
}
