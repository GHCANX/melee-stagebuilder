// Shared toolkit for physics stages (Rope Bridge, Gravity Flip), distilled from Pendulum Pit
// (tools/tetherball_physics/physics.c). Everything here is header-only and always_inline so each
// stage compiles to one relocation-free blob whose entry point is the first function in .text.
//
// Rules for blobs (see build.py):
//  - no globals, no literal floats/doubles (they become .rodata): every float constant comes from
//    the stage's parameter block in yakumono_param
//  - all match state lives in a Ground struct's gv area (per match, restored by Slippi rollback)
//  - game functions are called through absolute addresses (GALE01 1.02, doldecomp names)
#ifndef STAGEKIT_H
#define STAGEKIT_H

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef signed char s8;
typedef float (*fnf)(float);

#define AI __attribute__((always_inline)) static inline

// ── Game functions ──
#define PLINK_HEAD      0x804D782C   // HSD_GObj** HSD_GObjPLinkHead; fighters are list 8
#define PLINK_FIGHTER   8
#define FN_SINF         0x803263D4
#define FN_COSF         0x80326240
#define FN_SQRTF        0x8000D5BC
#define FN_ATAN2F       0x80022C30
#define FN_OSREPORT     0x803456A8
#define FN_GETJOBJ      0x801C3FA4   // Ground_801C3FA4(map gobj, joint index)
#define FN_GETMAPGOBJ   0x801C2BA4   // Ground_GetMapGObj(map id)
#define FN_HITSFX       0x80005BB0   // lbColl_80005BB0(HitCapsule*, -1): an attack's own hit sound
#define FN_PLAYSFX      0x800237A8   // lbAudioAx_800237A8(id, volume, pan)
#define FN_STAGESFX     0x801C53EC   // Ground_801C53EC(stage sound id)
#define FN_REGDEVICE    0x800C07F8   // ftCo_800C07F8(ground gobj, type, cb): per-fighter hazard callback
#define FN_DIRTYSUB     0x803732E8   // HSD_JObjSetMtxDirtySub(jobj): mark jobj + children for recompute
#define FN_COLLREMOVE   0x80057BC0   // mpLib_80057BC0(collision joint id): drop a joint's collision
#define FN_COLLADD      0x80057638   // mpJointListAdd(collision joint id): bring it back
#define FN_GR_EFFECT    0x801C97DC   // grLib_801C97DC(effect id, bank, jobj): stage particle effect on a joint
#define FN_CAM_QUAKE    0x80030E44   // Camera_RequestQuake(kind, Vec3* pos); 1 = looping rumble

#define JOBJ_HIDDEN     0x10u
#define JOBJ_MTX_DIRTY  0x40u
#define JOBJ_USER_MTX   0x00800000u

// ── Fighter fields ──
#define FP_PORT         0x0C         // u8 player index
#define FP_KIND         0x04         // internal FighterKind
#define FP_FACING       0x2C
#define FP_SCALE_Y      0x38
#define FP_VEL_Y        0x84         // self_vel.y
#define FP_POS_X        0xB0
#define FP_POS_Y        0xB4
#define FP_GROUND_AIR   0xE0         // 0 = grounded
#define FP_WEIGHT       0x198        // co_attrs.weight
#define FP_COSTUME      0x619
#define FP_HIT0         0x914        // HitCapsule[4], stride 0x138
#define FP_DMG_X1924    0x1924       // damage dealt to a non-fighter this frame -> attacker hitlag
#define FP_DMG_X1928    0x1928
#define FP_SUBFLAGS     0x221F       // bit 0x08: Nana

// HitCapsule fields
#define HC_STATE        0x00
#define HC_DAMAGE       0x0C         // float
#define HC_SCALE        0x1C         // radius
#define HC_ANGLE        0x20
#define HC_KBG          0x24
#define HC_BKB          0x2C
#define HC_FLAGS43      0x43         // bit 0x40: radius is absolute (not scaled by the attacker)
#define HC_POS          0x4C         // this frame
#define HC_PREV         0x58         // last frame

// Stage launch struct (lbColl_80008D30_arg1, 0x24 bytes). Maps onto a HitCapsule as:
// +0C -> knockback growth, +10 -> set (weight-dependent) knockback, +14 -> base knockback.
#define LS_STATE        0x00
#define LS_DAMAGE       0x04
#define LS_ANGLE        0x08
#define LS_KBG          0x0C
#define LS_WDSK         0x10
#define LS_BKB          0x14
#define LS_ELEMENT      0x18
#define LS_SFX_SEV      0x1C
#define LS_SFX_KIND     0x20

AI char* readR13(void)
{
    char* r13;
    __asm__ volatile("mr %0, 13" : "=r"(r13));
    return r13;
}

AI float i2f(int v, double magic)
{
    union { double d; u32 w[2]; } u;
    u.w[0] = 0x43300000;
    u.w[1] = (u32)v ^ 0x80000000u;
    return (float)(u.d - magic);
}

AI float absf(float v, float zero) { return v < zero ? -v : v; }
AI float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

AI char* firstFighter(void) { return *(*(char***)PLINK_HEAD + PLINK_FIGHTER); }
AI char* nextGObj(char* g) { return *(char**)(g + 0x08); }
AI char* userData(char* g) { return *(char**)(g + 0x2C); }
AI int fighterSlot(char* fp)   // 0..11: port * 2 + Nana
{
    return (*(u8*)(fp + FP_PORT)) * 2 + ((*(u8*)(fp + FP_SUBFLAGS) & 0x08) ? 1 : 0);
}

// Squared 2D distance from (px,py) to segment a-b; writes the closest point.
AI float segDist2(float px, float py, float ax, float ay, float bx, float by,
                  float zero, float one, float* cx, float* cy)
{
    float ux = bx - ax, uy = by - ay;
    float uu = ux * ux + uy * uy;
    float k = zero;
    if (uu > zero) {
        k = ((px - ax) * ux + (py - ay) * uy) / uu;
        if (k < zero) k = zero;
        if (k > one) k = one;
    }
    *cx = ax + ux * k;
    *cy = ay + uy * k;
    float dx = px - *cx, dy = py - *cy;
    return dx * dx + dy * dy;
}

// An attack hitbox's radius as the game measures it.
AI float hitRadius(char* hc, char* fp)
{
    float r = *(float*)(hc + HC_SCALE);
    if (!(*(u8*)(hc + HC_FLAGS43) & 0x40)) r = r * *(float*)(fp + FP_SCALE_Y);
    return r;
}

// Strength of an attack (damage plus weighted base knockback and growth), as Pendulum Pit uses.
AI float hitStrength(char* hc, double magic, float bkbScale, float kbgScale)
{
    return *(float*)(hc + HC_DAMAGE)
         + i2f(*(int*)(hc + HC_BKB), magic) * bkbScale
         + i2f(*(int*)(hc + HC_KBG), magic) * kbgScale;
}

// Attacker hitlag the way the game does it for hits on items / shields.
AI void attackerHitlag(char* fp, int idmg, float zero)
{
    if (idmg < 1) idmg = 1;
    if (idmg > *(int*)(fp + FP_DMG_X1924)) {
        *(int*)(fp + FP_DMG_X1924) = idmg;
        *(float*)(fp + FP_DMG_X1928) = zero;
    }
}

// Joint material (jobj -> dobj -> mobj -> material); tint = ambient 3/4, diffuse full.
AI void tintJObj(char* jobj, int r, int g, int b)
{
    char* dobj = *(char**)(jobj + 0x18);
    if (!dobj) return;
    char* mobj = *(char**)(dobj + 0x08);
    if (!mobj) return;
    u8* mat = *(u8**)(mobj + 0x0C);
    if (!mat) return;
    mat[0] = (u8)(r * 3 / 4); mat[1] = (u8)(g * 3 / 4); mat[2] = (u8)(b * 3 / 4);
    mat[4] = (u8)r;           mat[5] = (u8)g;           mat[6] = (u8)b;
}

// Write a joint's world matrix directly (rotation about Z, x-scale, translation) and mark it as a
// user-defined matrix: the engine then uses it for both drawing and joint-linked collision.
AI void setUserMtx(char* jobj, float c, float s, float sx, float tx, float ty, float zero, float one)
{
    float* m = (float*)(jobj + 0x44);
    m[0] = c * sx; m[1] = -s;  m[2]  = zero; m[3]  = tx;
    m[4] = s * sx; m[5] = c;   m[6]  = zero; m[7]  = ty;
    m[8] = zero;   m[9] = zero; m[10] = one; m[11] = zero;
    *(u32*)(jobj + 0x14) = (*(u32*)(jobj + 0x14) | JOBJ_USER_MTX) & ~JOBJ_MTX_DIRTY;
}

#define CALL_OSREPORT(...) ((void (*)(const char*, ...))FN_OSREPORT)(__VA_ARGS__)

#endif
