// Stage Builder Canvas core: the StageDoc layout engine shared by the exported runtime
// (engine/canvas.c) and the builder ISO's editor (engine/builder.c).
// Plan: docs/stage_builder.md; pools / joint layout: hsdtool/Canvas.cs;
// doc format: canvas_doc.h. Header-only and always_inline: each blob stays one relocation-free function.
// The including .c defines YP_R13 / GP_STATE / INIT_CALL (takeover.py reads them from the .c file).
#ifndef CANVAS_CORE_H
#define CANVAS_CORE_H
#include "takeover.h"
#include "canvas_doc.h"
#include "sb_ui.h"

#define NSHAPE        48
#define NKIND        4
#define NTEX         16
#define NBG          3
#define NPROP        32
#define PROP_GROUP0  (NSHAPE * NKIND + 1)   // collision group of prop slot 0 (Canvas.cs PROP_GROUP0)
#define NPOLY        DOC_MAX_POLY
#define POLY_GROUP0  (PROP_GROUP0 + NPROP)  // collision group of polygon slot 0 (Canvas.cs POLY_GROUP0)
#define POLY_TRI     (2 * (POLY_MAXV - 2) + 2 * POLY_MAXV)   // display list triangles (Canvas.cs PTRI)
#define FN_DCFLUSH   0x8034480C             // DCFlushRange(addr, bytes)
#define FN_GX_INVVTX 0x8033C898             // GXInvalidateVtxCache()
#define FN_ITEM_SPAWN 0x80268B18            // Item_80268B18(SpawnItem*) -> item GObj
#define FN_ITEM_DESTROY 0x8026A8EC          // Item_8026A8EC(item GObj)
#define FN_FLIPPER_FIXED 0x80290938         // itFlipper_Spawn(jobj): a stage-fixed flipper (no lifetime) at jobj
#define PLINK_ITEM   9                      // item GObjs: HSD_GObjPLinkHead[9]
#define IT_KIND      0x10                   // Item: kind; +4C pos; +518 owner (the fighter holding it)
#define IT_FLIPPER   0x14
#define FP_HIT0      0x914                  // fp->x914[4] HitCapsule (0x138): +0 state (0 = off), +1C radius, +4C pos
#define HIT_SIZE     0x138

#define STAGE_INFO      0x8049E6C8    // stage_info
#define SI_POINTS       (STAGE_INFO + 0x280)   // HSD_JObj* x280[type]: general point joints
#define FN_CAMRANGE     0x801C39C0    // Ground_801C39C0: camera range from points 0x94..0x96
#define FN_DEADRANGE    0x801C3BB4    // Ground_801C3BB4: blast zones from points 0x97, 0x98
#define FN_UPDATE_MAPCOLL 0x801C2FE0  // Ground_UpdateMapColl(gobj)
#define FN_UPDATE_DYN   0x80055C5C    // mpJointUpdateDynamics(collision joint id)
#define COLL_VTX        0x804D64B8    // CollVtx* groundCollVtx (0x18: base x,y; pos x,y; prev x,y)
#define COLL_LINE       0x804D64BC    // CollLine* groundCollLine (8: MapLine* inner, u32 flags)
#define COLL_JOINT      0x804D64C0    // CollJoint* groundCollJoint (0x34: +4 MapJoint* inner)
#define FN_CHECK_FLOOR  0x8004F008    // mpCheckFloor (debug probes)
#define FN_FIND_LEDGE   0x80051BA8    // mpLib_80051BA8_Floor: ledge-flagged floor in a box (debug probes)
#define FN_JOINT_OF_LINE 0x80056B6C   // mpJointFromLine
#define LINE_PLATFORM   0x100u        // CollLine.flags bit (runtime copy of "drop-through")
#define TEX_MTX_DIRTY   0x80000000u   // HSD_TObj.flags: rebuild the texture matrix from scale
#define FN_LIGHT_GOBJ   0x801C498C    // Ground_801C498C: the stage's light GObj (hsd_obj = HSD_LObj list)
#define FN_BGM_PLAY     0x80023F28    // lbAudioAx_80023F28(bgm): switch the streamed music (no-op if playing)
#define FN_BGM_SET      0x801C5A84    // Ground_801C5A84(bgm): stage_info.x98, the match's current music
#define SI_PARAM        (STAGE_INFO + 0x6B0)   // GroundParam* (grGroundParam): +B0 StageParam[], +B4 count
#define STAGEPARAM_SIZE 0x64          // StageParam: +04 bgm, +08 alt bgm, +0C, +10 (other modes' bgm)

#define PROP_SOLID      0x00
#define PROP_LEDGE      0x02
#define PROP_PLATFORM   0x05          // drop-through + enabled only while it is a floor

typedef struct {
    float zero, one, half, pad0c;           // +00
    double magic;                           // +10
    float rotK;                             // +18 rot16 -> radians
    float minSize, maxSize, maxCoord;       // +1C clamps (bad sizes would make zero-length lines)
    float zStep, zNudge, defTile;           // +28
    int docOff;                             // +34 StageDoc offset in yakumono_param
    char fmt[24];                           // +38 heartbeat
    u8 mat[NTEX];                           // +50 collision material per texture
    char fmtV[32];                          // +60 debug: collision vertex vs expected
    float hundred, inv256, decoZ;           // +80 debug scale; (unused); z offset of decoration
    char fmtT[24];                          // +8C debug: timings, grounded
    char fmtP[24];                          // +A4 debug: points, camera / blast zone, fighters
} Tb;                                       // 0xBC bytes (Canvas.cs TB_SIZE 0xC0)

typedef struct {
    int init;                               // +00 zeroed by the takeover init code
    int frame;                              // +04
    u32 headSum;                            // +08 checksum of the doc header as last applied
    u8 bg, nOn, pad[2];                     // +0C shown backdrop; slots with collision on
    u16 sig[NSHAPE];                        // +10 per slot: what was last applied (see slotSig)
    u16 crum[NSHAPE];                       // +70 crumble state per shape: frames
                                            //     stood on (0..CRUMBLE_FRAMES); CRUM_FELL | n = fell n frames ago (Phase 5)
    int tLayout, tColl;                     // +D0 debug timings (time base ticks)
} St;                                       // 0xD8 bytes: 0x110 + 0xD8 = 0x1E8 <= 0x204 (Ground union end)
// Everything that changes during a match (frame counter, collision signatures, crumble timers) lives here,
// in the main group's Ground struct (restored by Slippi rollback); moving / spinning poses are derived from
// the frame counter.

// Phase 4 parameters (Canvas.cs TBP_OFF: Tb + 0xE0, after the builder's TbX).
typedef struct {
    int stxOff;                             // +00 StX offset in yakumono_param
    float titleX, titleY, titleScale;       // +04 title card: centre (px), glyph scale
    float box[NPKIND][4];                   // +10 prop collision box per kind at scale 1: cx, cy, w, h
    u8 mat[NPKIND], solidOk[NPKIND];        // +90 collision material; may be solid
    u8 partKind[16];                        // +A0 kind of each DObj in a prop slot
    u8 nPart, nMusic, pad[2];               // +B0
    u8 bgm[12];                             // +B4 doc.music -> BGM id (entry 0: the stage's own)
    float minScale, maxScale;               // +C0 prop scale clamp
} TbP;                                      // 0xC8 (Canvas.cs TBP_SIZE)
#define TBP(t) ((TbP*)((char*)(t) + 0xE0))

// Phase 5 behaviour parameters (Canvas.cs TBB_OFF: Tb + 0x1A8, after TbP; ends at Tb + 0x1C0 = CODE_OFF).
typedef struct {
    float shake, fallG, bounceDef, clear;   // +00 crumble: shake amplitude, fall acceleration; default bounce
                                            //     speed; regrow clearance around the shape
    float convDef, maxSpeed;                // +10 default conveyor speed; bounce / conveyor speed clamp
} TbB;                                      // 0x18 (Canvas.cs TBB_SIZE)
#define CRUMBLE_FRAMES  90                // frames stood on before a crumble shape falls (~1.5 s)
#define REGROW_FRAMES   240               // frames until it returns (~4 s), once no fighter is in its space
#define MOVE_PERIOD     240               // default periods (DocBehav.period 0)
#define SPIN_PERIOD     360
#define TBB(t) ((TbB*)((char*)(t) + 0x1A8))

// Per-match state in yakumono_param (TbP.stxOff; the .dat is reloaded every match; zeroed at init).
typedef struct {
    u32 psig[NPROP];                        // +00 per prop slot: what was last applied (0 = nothing yet)
    u8 lightSaved, musicNow, pad82[2];      // +80
    u8 light0[4][4];                        // +84 the stage lights' own colours
    char* title; s32 titleCanvas;           // +94 title card text; SIS canvas + 1 (canvas.c)
    char name[24];                          // +9C title card string (letters, digits, spaces, ':')
    u32 gsig[NPOLY];                        // +B4 per polygon slot: what was last applied (like psig)
    u32 gvsig[NPOLY];                       // +D4 hash of the points last built into its mesh / collision
    char* og[DOC_MAX_OBJ];                  // +F4 per object: its live item (0 = none)
    s32 ot[DOC_MAX_OBJ];                    // +124 frames until it is made again
    u32 osig[DOC_MAX_OBJ];                  // +154 hash of the object as last applied
} StX;                                      // 0x184 (Canvas.cs STX_SIZE 0x1A0)

#define SIG_EMPTY 0xFFFFFFFEu
#define SIG_NONE  0xFFFFFFFFu
#define SSIG_EMPTY 0xFFFEu                // shape slots (u16 signatures)
#define SSIG_NONE  0xFFFFu
#define CRUM_FELL  0x8000u

AI u32 ticks(void) { u32 t; __asm__ volatile("mftb %0" : "=r"(t)); return t; }

AI char* child(char* j) { return *(char**)(j + 0x10); }
AI char* next(char* j) { return *(char**)(j + 0x08); }

// Clamp to [lo, hi]; NaN -> lo.
AI float clampNaN(float v, float lo, float hi)
{
    if (!(v >= lo)) return lo;
    if (!(v <= hi)) return hi;
    return v;
}

AI void setPoint(int type, float x, float y)
{
    char* j = ((char**)SI_POINTS)[type];
    if (!j) return;
    *(float*)(j + 0x38) = x;
    *(float*)(j + 0x3C) = y;
    ((void (*)(char*))FN_DIRTYSUB)(j);
}

// Spawns, respawn, item spawns, camera range and blast zones from the doc.
AI void applyPoints(Tb* t, StageDoc* d)
{
    for (int i = 0; i < 4; i++) setPoint(i, d->spawn[i][0], d->spawn[i][1]);
    for (int i = 4; i < 8; i++) setPoint(i, d->respawn[0], d->respawn[1]);
    int ni = d->itemCount > DOC_MAX_ITEMS ? DOC_MAX_ITEMS : d->itemCount;
    for (int i = 0; i < DOC_MAX_ITEMS; i++) {
        if (ni) setPoint(127 + i, d->items[i % ni][0], d->items[i % ni][1]);
        else setPoint(127 + i, d->respawn[0], d->respawn[1]);
    }
    float* b = d->blast;
    float* c = d->camera;
    setPoint(0x94, t->zero, t->zero);
    setPoint(0x95, c[0], c[2]);
    setPoint(0x96, c[1], c[3]);
    setPoint(0x97, b[0], b[2]);
    setPoint(0x98, b[1], b[3]);
    ((void (*)(void))FN_CAMRANGE)();
    ((void (*)(void))FN_DEADRANGE)();
}

// 5.0 from the table's 1.0 (a literal float would land in .rodata, which the blob does not carry).
AI float fiveOf(Tb* t) { float o = t->one, two = o + o; return two + two + o; }

// Matrix T(x, y, z) R(c, s) S(w, h, zs), marked user-defined (drawing and joint-linked collision).
AI void setShapeMtx(char* j, float c, float s, float w, float h, float x, float y, float z, float zs, float zero)
{
    float* m = (float*)(j + 0x44);
    m[0] = c * w;  m[1] = -s * h; m[2] = zero;  m[3] = x;
    m[4] = s * w;  m[5] = c * h;  m[6] = zero;  m[7] = y;
    m[8] = zero;   m[9] = zero;   m[10] = zs;   m[11] = z;
    *(u32*)(j + 0x14) = (*(u32*)(j + 0x14) | JOBJ_USER_MTX) & ~JOBJ_MTX_DIRTY;
}

// Write a collision group's line properties / material (MapLine lo_flags: property byte, material byte).
AI void setLineProps(int group, int prop, int mat)
{
    char* cj = *(char**)COLL_JOINT + 0x34 * group;
    char* mj = *(char**)(cj + 0x04);                   // MapJoint
    int start = *(short*)(mj + 0x10), count = *(short*)(mj + 0x12);   // ranges[Dynamic]
    char* cl = *(char**)COLL_LINE + 8 * start;
    for (int i = 0; i < count; i++, cl += 8) {
        u8* ml = *(u8**)cl;
        ml[0x0E] = (u8)prop;
        ml[0x0F] = (u8)mat;
        if (!(prop & 0x01)) *(u32*)(cl + 4) &= ~LINE_PLATFORM;
    }
}

AI u32 slotSig(int kind, int solid, int flags, int tex, int gone)
{
    return (u32)kind | ((u32)gone << 3) | ((u32)solid << 4) | ((u32)(flags & SHAPE_LEDGES) << 8) | ((u32)tex << 12);
}

// Behaviour pose at phase frame ph (Phase 5; ph < 0: the base pose, no behaviour): move / spin offsets derived
// from ph alone (rollback-safe), crumble shake / fall from the shape's crumble state. *gone = collision off.
AI void behavPose(Tb* t, DocBehav* bh, int ph, u32 crum, float* x, float* y, int* r16, int* gone)
{
    TbB* b = TBB(t);
    int ty = bh->type;
    if (ph < 0) return;
    if (ty == BH_MOVE || ty == BH_SPIN) {
        u32 P = bh->period ? bh->period : (ty == BH_MOVE ? MOVE_PERIOD : SPIN_PERIOD);
        u32 u = (((u32)ph % P) << 16) / P;                 // 0..65535 = one period
        if (ty == BH_SPIN) { *r16 += (bh->flags & BHF_CW) ? -(int)u : (int)u; return; }
        float f = (t->one - ((fnf)FN_COSF)(i2f(opaque((int)u), t->magic) * t->rotK)) * t->half;
        *x += bh->a * f;
        *y += bh->b * f;
    } else if (ty == BH_BREAK) {
        if (crum & CRUM_FELL) *gone = 1;
    } else if (ty == BH_CRUMBLE) {
        if (crum & CRUM_FELL) {
            float k = i2f(opaque((int)(crum & 0x7FFF)), t->magic);
            *y -= b->fallG * k * k;
            *gone = 1;
        } else if (crum * 3 > CRUMBLE_FRAMES * 2) *x += (ph & 2) ? b->shake : -b->shake;
    }
}

// Prop slots (the NPROP joints after the backdrops): matrix T(x, y, z) R(rot) S(scale) every frame; on a
// change of kind / solidity the kind's DObjs are shown (others hidden) and the slot's collision box is
// switched on (scaled to the kind's box, rotated with the prop) only for solid props.
AI void propLayout(char* slot, Tb* t, TbP* p, StageDoc* d, int np, StX* x)
{
    fnf fsin = (fnf)FN_SINF, fcos = (fnf)FN_COSF;
    for (int s = 0; s < NPROP && slot; s++, slot = next(slot)) {
        DocProp* pr = &d->props[s];
        int kind = s < np ? pr->kind : -1;
        if (kind >= NPKIND) kind = -1;
        char* cj = child(slot);
        int g = PROP_GROUP0 + s;
        if (kind < 0) {
            if (x->psig[s] != SIG_EMPTY) {
                showJObj(slot, 0);
                if (cj) showJObj(cj, 0);
                collOff(g);
                x->psig[s] = SIG_EMPTY;
            }
            continue;
        }
        int solid = pr->solid && p->solidOk[kind];
        float sc = clampNaN(pr->scale, p->minScale, p->maxScale);
        float px = clampNaN(pr->x, -t->maxCoord, t->maxCoord), py = clampNaN(pr->y, -t->maxCoord, t->maxCoord);
        float a = i2f(pr->rot, t->magic) * t->rotK;
        float c = fcos(a), sn = fsin(a);
        float z = t->zStep * i2f(s, t->magic);
        if (!solid) z += t->decoZ;
        float zs = t->one;
        if (c * sc == zs) zs = t->zNudge;
        float h8 = t->half * t->half * t->half;                        // depth is in eighths
        setShapeMtx(slot, c, sn, sc, sc, px, py, z + i2f(pr->z, t->magic) * fiveOf(t),
                    pr->depth ? i2f(pr->depth, t->magic) * h8 : zs, t->zero);
        u32 sig = 0x10000u | (u32)kind | ((u32)solid << 8);
        int changed = sig != x->psig[s];
        if (changed) {
            showJObj(slot, 1);
            char* dobj = *(char**)(slot + 0x18);
            for (int i = 0; dobj && i < p->nPart; i++, dobj = *(char**)(dobj + 0x04)) {
                if (p->partKind[i] == kind) *(u32*)(dobj + 0x14) &= ~1u;
                else *(u32*)(dobj + 0x14) |= 1;
            }
        }
        if (cj) {
            if (solid) {
                float* b = p->box[kind];
                float ox = b[0] * sc, oy = b[1] * sc, bw = b[2] * sc, bh = b[3] * sc;
                float zb = t->one;
                if (c * bw == zb && c * bh == zb) zb = t->zNudge;
                setShapeMtx(cj, c, sn, bw, bh, px + c * ox - sn * oy, py + sn * ox + c * oy, z, zb, t->zero);
            }
            if (changed) {
                collOff(g);
                if (solid) {
                    setLineProps(g, PROP_SOLID, p->mat[kind]);
                    showJObj(cj, 1);
                    collOn(g);
                    ((void (*)(int))FN_UPDATE_DYN)(g);
                } else showJObj(cj, 0);
            }
        }
        x->psig[s] = sig;
    }
}

// A shape DObj's look: tint (ambient 3/4), the bank texture's image, repeat scale over w x h.
AI void paintDObj(char* dobj, DocShape* sh, int tex, float w, float h, char* bank, Tb* t)
{
    char* mobj = *(char**)(dobj + 0x08);
    if (!mobj) return;
    u8* mat = *(u8**)(mobj + 0x0C);
    if (mat) {
        mat[0] = (u8)(sh->r * 3 / 4); mat[1] = (u8)(sh->g * 3 / 4); mat[2] = (u8)(sh->b * 3 / 4);
        mat[4] = sh->r; mat[5] = sh->g; mat[6] = sh->b;
    }
    char* tobj = *(char**)(mobj + 0x08);
    if (!tobj || !bank) return;
    char* bd = *(char**)(bank + 0x18);
    for (int i = 0; bd && i < tex; i++) bd = *(char**)(bd + 0x04);
    char* bm = bd ? *(char**)(bd + 0x08) : 0;
    char* bt = bm ? *(char**)(bm + 0x08) : 0;
    if (bt) *(u32*)(tobj + 0x58) = *(u32*)(bt + 0x58);          // imagedesc
    float tile = sh->uvscale ? i2f(sh->uvscale, t->magic) : t->defTile;
    float su = tile / w, sv = tile / h;
    float* sc = (float*)(tobj + 0x28);
    if (sc[0] != su || sc[1] != sv) { sc[0] = su; sc[1] = sv; *(u32*)(tobj + 0x4C) |= TEX_MTX_DIRTY; }
}

AI u32 polyHash(const DocPoly* P)
{
    const u8* b = (const u8*)P;
    u32 h = 0x811C9DC5u;
    for (u32 i = 0; i < sizeof(DocPoly); i++) h = (h ^ b[i]) * 0x01000193u;
    return h | 1;
}

// The polygon's points in clockwise order, shape-local units (1 = w or h); returns the count (3..MAXV).
AI int polyPoints(const DocPoly* P, float* px, float* py, Tb* t)
{
    int n = P->n < 3 ? 3 : P->n > POLY_MAXV ? POLY_MAXV : P->n;
    float u = t->inv256 * t->inv256 * (t->one + t->one + t->one + t->one);     // 1 / 16384
    float area = t->zero;
    for (int i = 0; i < n; i++) {
        int j = i + 1 < n ? i + 1 : 0;
        area += i2f(P->v[i][0], t->magic) * i2f(P->v[j][1], t->magic) - i2f(P->v[j][0], t->magic) * i2f(P->v[i][1], t->magic);
    }
    for (int i = 0; i < n; i++) {
        int s = area > t->zero ? n - 1 - i : i;                    // counter-clockwise: walk it backwards
        px[i] = i2f(P->v[s][0], t->magic) * u; py[i] = i2f(P->v[s][1], t->magic) * u;
    }
    return n;
}

AI void dlVert(u8* p, int pos, int nrm, int uv)
{
    p[0] = (u8)(pos >> 8); p[1] = (u8)pos; p[2] = (u8)(nrm >> 8); p[3] = (u8)nrm; p[4] = (u8)(uv >> 8); p[5] = (u8)uv;
}

// Rewrite polygon slot DObj dobj's POBJ (Canvas.cs PolyMesh layout) for the clockwise points px, py (n of them):
// caps by ear clipping (any simple polygon), one quad per edge; unused triangles are degenerate.
AI void polyMesh(char* dobj, const float* px, const float* py, int n, Tb* t)
{
    char* pobj = *(char**)(dobj + 0x0C);
    if (!pobj) return;
    float *pos = 0, *nrm = 0, *uv = 0;
    for (char* vd = *(char**)(pobj + 0x08); vd && *(u32*)vd != 0xFF; vd += 0x18) {
        u32 a = *(u32*)vd;
        if (a == 9) pos = *(float**)(vd + 0x14);
        else if (a == 10) nrm = *(float**)(vd + 0x14);
        else if (a == 13) uv = *(float**)(vd + 0x14);
    }
    u8* dl = *(u8**)(pobj + 0x10);
    if (!pos || !nrm || !uv || !dl) return;
    fnf fsqrt = (fnf)FN_SQRTF;
    float zh = fiveOf(t) + fiveOf(t), half = t->half;
    float per = t->zero;
    for (int i = 0; i < n; i++) {
        float* f = pos + 3 * i; float* b = pos + 3 * (POLY_MAXV + i);
        f[0] = px[i]; f[1] = py[i]; f[2] = zh;
        b[0] = px[i]; b[1] = py[i]; b[2] = -zh;
        uv[2 * i] = px[i] + half; uv[2 * i + 1] = half - py[i];
        int j = i + 1 < n ? i + 1 : 0;
        float dx = px[j] - px[i], dy = py[j] - py[i];
        float len = fsqrt(dx * dx + dy * dy);
        float inv = len > t->zero ? t->one / len : t->zero;
        float* e = nrm + 3 * (2 + i);
        e[0] = dy * inv; e[1] = -dx * inv; e[2] = t->zero;          // outward for a clockwise outline
        float* s0 = uv + 2 * (POLY_MAXV + 2 * i);
        s0[0] = per; s0[1] = t->one; s0[2] = per; s0[3] = t->zero;
        per += len;
    }
    float* sn = uv + 2 * (POLY_MAXV + 2 * n);
    sn[0] = per; sn[1] = t->one; sn[2] = per; sn[3] = t->zero;
    nrm[0] = t->zero; nrm[1] = t->zero; nrm[2] = t->one;
    nrm[3] = t->zero; nrm[4] = t->zero; nrm[5] = -t->one;

    u8* v = dl + 3;
    int tri = 0;
    // Caps: ear clipping on the clockwise outline (front emitted a, b, c; back a, c, b; as Canvas.cs Prism).
    u8 idx[POLY_MAXV];
    int m = n;
    for (int i = 0; i < n; i++) idx[i] = (u8)i;
    int guard = 0;
    while (m > 3 && guard++ < 64) {
        int ear = -1;
        for (int k = 0; k < m && ear < 0; k++) {
            int ia = idx[k ? k - 1 : m - 1], ib = idx[k], ic = idx[k + 1 < m ? k + 1 : 0];
            float abx = px[ib] - px[ia], aby = py[ib] - py[ia], bcx = px[ic] - px[ib], bcy = py[ic] - py[ib];
            if (abx * bcy - aby * bcx >= t->zero) continue;          // reflex (clockwise turns are negative)
            int inside = 0;
            for (int q = 0; q < m && !inside; q++) {
                int iq = idx[q];
                if (iq == ia || iq == ib || iq == ic) continue;
                float qx = px[iq], qy = py[iq];
                float d1 = (px[ib] - px[ia]) * (qy - py[ia]) - (py[ib] - py[ia]) * (qx - px[ia]);
                float d2 = (px[ic] - px[ib]) * (qy - py[ib]) - (py[ic] - py[ib]) * (qx - px[ib]);
                float d3 = (px[ia] - px[ic]) * (qy - py[ic]) - (py[ia] - py[ic]) * (qx - px[ic]);
                inside = d1 <= t->zero && d2 <= t->zero && d3 <= t->zero;
            }
            if (!inside) ear = k;
        }
        if (ear < 0) ear = 0;                                         // not simple: clip anyway
        int ia = idx[ear ? ear - 1 : m - 1], ib = idx[ear], ic = idx[ear + 1 < m ? ear + 1 : 0];
        dlVert(v, ia, 0, ia); dlVert(v + 6, ib, 0, ib); dlVert(v + 12, ic, 0, ic); v += 18;
        dlVert(v, POLY_MAXV + ia, 1, ia); dlVert(v + 6, POLY_MAXV + ic, 1, ic); dlVert(v + 12, POLY_MAXV + ib, 1, ib); v += 18;
        tri += 2;
        for (int k = ear; k < m - 1; k++) idx[k] = idx[k + 1];
        m--;
    }
    dlVert(v, idx[0], 0, idx[0]); dlVert(v + 6, idx[1], 0, idx[1]); dlVert(v + 12, idx[2], 0, idx[2]); v += 18;
    dlVert(v, POLY_MAXV + idx[0], 1, idx[0]); dlVert(v + 6, POLY_MAXV + idx[2], 1, idx[2]); dlVert(v + 12, POLY_MAXV + idx[1], 1, idx[1]); v += 18;
    tri += 2;
    // Sides: quad (a top, c top, c bottom, a bottom) as Kit.AddQuad: triangles (0, 2, 1), (0, 3, 2).
    for (int i = 0; i < n; i++) {
        int j = i + 1 < n ? i + 1 : 0, e = 2 + i;
        int ua = POLY_MAXV + 2 * i, uc = POLY_MAXV + 2 * (i + 1);
        dlVert(v, i, e, ua); dlVert(v + 6, POLY_MAXV + j, e, uc + 1); dlVert(v + 12, j, e, uc); v += 18;
        dlVert(v, i, e, ua); dlVert(v + 6, POLY_MAXV + i, e, ua + 1); dlVert(v + 12, POLY_MAXV + j, e, uc + 1); v += 18;
        tri += 2;
    }
    for (; tri < POLY_TRI; tri++, v += 18)
        for (int q = 0; q < 18; q++) v[q] = 0;
    void (*flush)(void*, u32) = (void (*)(void*, u32))FN_DCFLUSH;
    flush(pos, 4 * 3 * 2 * POLY_MAXV);
    flush(nrm, 4 * 3 * (2 + POLY_MAXV));
    flush(uv, 4 * 2 * (3 * POLY_MAXV + 2));
    flush(dl, 3 + 18 * POLY_TRI);
    ((void (*)(void))FN_GX_INVVTX)();
}

// Polygon collision group g: its MAXV base vertices = the clockwise points; the rest spread along the closing
// edge (no zero-length line).
AI void polyColl(int g, const float* px, const float* py, int n, Tb* t)
{
    char* cj = *(char**)COLL_JOINT + 0x34 * g;
    char* mj = *(char**)(cj + 0x04);
    int vs = *(short*)(mj + 0x24);
    float* vb = (float*)(*(char**)COLL_VTX + 0x18 * vs);
    for (int i = 0; i < POLY_MAXV; i++, vb += 6) {
        if (i < n) { vb[0] = px[i]; vb[1] = py[i]; continue; }
        float f = i2f(i - n + 1, t->magic) / i2f(POLY_MAXV - n + 1, t->magic);
        vb[0] = px[n - 1] + (px[0] - px[n - 1]) * f;
        vb[1] = py[n - 1] + (py[0] - py[n - 1]) * f;
    }
}

// Polygon slot j (joint pj, collision child) placed like a shape slot: same pose, look and collision rules.
AI void polyPlace(char* pj, int j, DocShape* sh, DocPoly* P, float c, float sn, float w, float h, float x, float y,
                  float z, float zs, int solid, int tex, int gone, int on, char* bank, Tb* t, StX* xs)
{
    char* pcj = child(pj);
    int g = POLY_GROUP0 + j;
    setShapeMtx(pj, c, sn, w, h, x, y, z + i2f(sh->z, t->magic) * fiveOf(t),
                sh->depth ? i2f(sh->depth, t->magic) * t->half * t->half : zs, t->zero);
    u32 vh = polyHash(P);
    int rebuilt = vh != xs->gvsig[j];
    if (rebuilt) {
        float px[POLY_MAXV], py[POLY_MAXV];
        int n = polyPoints(P, px, py, t);
        char* dobj = *(char**)(pj + 0x18);
        if (dobj) polyMesh(dobj, px, py, n, t);
        polyColl(g, px, py, n, t);
        xs->gvsig[j] = vh;
    }
    char* dobj = *(char**)(pj + 0x18);
    if (dobj) paintDObj(dobj, sh, tex, w, h, bank, t);
    u32 sig = 0x10000u | slotSig(KIND_POLY, solid, sh->flags & 0x0F, tex, gone);
    int changed = sig != xs->gsig[j];
    if (changed) showJObj(pj, 1);
    if (!pcj) { xs->gsig[j] = sig; return; }
    if (on) setShapeMtx(pcj, c, sn, w, h, x, y, z, zs, t->zero);
    if (changed) {
        collOff(g);
        if (!on) showJObj(pcj, 0);
        else {
            int prop = solid == SOLID_PLATFORM ? PROP_PLATFORM : ((sh->flags & SHAPE_LEDGES) ? PROP_LEDGE : PROP_SOLID);
            setLineProps(g, prop, t->mat[tex]);
            showJObj(pcj, 1);
            collOn(g);
        }
    }
    if (on && (changed || rebuilt)) ((void (*)(int))FN_UPDATE_DYN)(g);
    xs->gsig[j] = sig;
}

AI int itemLive(char* g)
{
    for (char* i = *(*(char***)PLINK_HEAD + PLINK_ITEM); i; i = nextGObj(i)) if (i == g) return 1;
    return 0;
}

// Objects: anchor joint j (after the polygon slots) at the object's point (builder.c shows it in Build). In play
// each object keeps one live item: the stage-fixed flipper, or the spawner's item until it is taken, knocked
// more than 30 units away or gone; then it is made again after the period. Leaving play (Build) or changing the
// object removes its item.
AI void objStep(char* aj, Tb* t, StageDoc* d, StX* x, int play)
{
    int no = d->objCount > DOC_MAX_OBJ ? DOC_MAX_OBJ : d->objCount;
    float five = fiveOf(t);
    for (int j = 0; j < DOC_MAX_OBJ; j++, aj = aj ? next(aj) : 0) {
        DocObj* o = &d->obj[j];
        int on = j < no && o->kind < NOBJK && (o->kind != OBJ_ITEM || o->item < NITEMK);
        u32 sig = 0;
        if (on) {
            const u8* b = (const u8*)o;
            sig = 0x811C9DC5u;
            for (int i = 0; i < (int)sizeof(DocObj); i++) sig = (sig ^ b[i]) * 0x01000193u;
            sig |= 1;
            if (aj) setShapeMtx(aj, t->one, t->zero, five, five, o->x, o->y, t->zero, t->one, t->zero);
        }
        char* g = x->og[j];
        if (g && (!play || sig != x->osig[j])) {
            if (itemLive(g)) ((void (*)(char*))FN_ITEM_DESTROY)(g);
            g = 0; x->ot[j] = 0;
        }
        x->osig[j] = sig;
        if (!on || !play) { x->og[j] = 0; continue; }
        if (g) {
            int lost = !itemLive(g);
            char* ip = lost ? 0 : userData(g);
            if (!ip) lost = 1;
            else if (o->kind == OBJ_ITEM) {
                float dx = *(float*)(ip + 0x4C) - o->x, dy = *(float*)(ip + 0x50) - o->y, far = five * (five + t->one);
                if (*(char**)(ip + 0x518) || dx * dx + dy * dy > far * far) lost = 1;
            }
            if (lost) { g = 0; x->ot[j] = o->period ? o->period : 600; }
        }
        if (!g) {
            if (x->ot[j] > 0) x->ot[j]--;
            else if (o->kind == OBJ_FLIPPER) { if (aj) g = ((char* (*)(char*))FN_FLIPPER_FIXED)(aj); }
            else {
                u32 sp[0x4C / 4];                           // SpawnItem
                for (int i = 0; i < 0x4C / 4; i++) { u32 zz = 0; __asm__("" : "+r"(zz)); sp[i] = zz; }
                sp[2] = o->item;
                float* f = (float*)sp;
                f[5] = o->x; f[6] = o->y;                   // pos
                f[8] = o->x; f[9] = o->y;                   // prev_pos
                f[14] = t->one;                             // facing
                sp[0x48 / 4] = 1;                           // in the air: it falls onto what is below
                g = ((char* (*)(void*))FN_ITEM_SPAWN)(sp);
            }
        }
        x->og[j] = g;
    }
}

AI void layout(char* gobj, Tb* t, StageDoc* d, int n, St* st, StX* x, int np, int ph)
{
    fnf fsin = (fnf)FN_SINF, fcos = (fnf)FN_COSF;
    StX* x_ = x;                                       // (the loop's shape x shadows x)
    char* root = jointOf(gobj, 0);
    if (!root) return;
    // Bank: the joint after the 48 slots; its DObjs carry one texture each.
    char* slot = child(root);
    char* bank = slot;
    for (int s = 0; s < NSHAPE && bank; s++) bank = next(bank);
    // Polygon slots follow the props (bank, backdrops, props).
    char* poly0 = bank;
    for (int i = 0; poly0 && i < 1 + NBG + NPROP; i++) poly0 = next(poly0);
    u32 polyUsed = 0;
    int nOn = 0;
    for (int s = 0; s < NSHAPE && slot; s++, slot = next(slot)) {
        DocShape* sh = &d->shapes[s];
        int kind = s < n ? sh->kind : -1;
        int pj = -1;
        if (kind == KIND_POLY) {                       // drawn by its polygon slot; the shape slot stays empty
            pj = SHAPE_POLY(sh);
            if (polyUsed & (1u << pj)) pj = -1;        // two shapes on one entry: the first wins
            kind = -1;
        }
        if (kind >= NKIND) kind = -1;
        char* kj = child(slot);
        if (kind < 0) {
            if (st->sig[s] != SSIG_EMPTY) {
                showJObj(slot, 0);
                for (int k = 0; kj && k < NKIND; k++, kj = next(kj)) { showJObj(kj, 0); collOff(NKIND * s + k); }
                st->sig[s] = SSIG_EMPTY;
            }
            if (pj < 0) continue;
        }
        int solid = sh->solidity > SOLID_PLATFORM ? SOLID_SOLID : sh->solidity;
        int flags = sh->flags, tex = sh->texture & (NTEX - 1);
        float w = clampNaN(sh->w, t->minSize, t->maxSize), h = clampNaN(sh->h, t->minSize, t->maxSize);
        float x = clampNaN(sh->x, -t->maxCoord, t->maxCoord), y = clampNaN(sh->y, -t->maxCoord, t->maxCoord);
        int r16 = sh->rot, gone = 0;
        behavPose(t, &d->behav[s], ph, st->crum[s], &x, &y, &r16, &gone);
        x = clampNaN(x, -t->maxCoord, t->maxCoord); y = clampNaN(y, -t->maxCoord, t->maxCoord);
        // A mirrored wedge is the same wedge turned a quarter clockwise with w and h swapped.
        if (kind == KIND_WEDGE && (flags & SHAPE_MIRROR)) { r16 -= 16384; float tmp = w; w = h; h = tmp; }
        float a = i2f(r16, t->magic) * t->rotK;
        float c = fcos(a), sn = fsin(a);
        float z = t->zStep * i2f(s, t->magic);
        if (sh->solidity == SOLID_DECO) z += t->decoZ;     // decoration sits behind the fighters (z = 0)
        // mpLib_80055E9C treats m[0] == m[5] == m[10] as "uniform scale + translation" and ignores the
        // rotation; keep m[10] off that value.
        float zs = t->one;
        if (c * w == zs && c * h == zs) zs = t->zNudge;
        // Mesh only: depth (5-unit steps over the 20-unit mesh = steps / 4) and z offset; the collision joints
        // below keep z / zs (mpLib reads them as 2D, and zs must stay off the uniform-scale case).
        int on = solid != SOLID_DECO && !gone;
        if (pj >= 0) {
            char* pslot = poly0;
            for (int i = 0; pslot && i < pj; i++) pslot = next(pslot);
            if (pslot) {
                polyPlace(pslot, pj, sh, &d->poly[pj], c, sn, w, h, x, y, z, zs, solid, tex, gone, on, bank, t, x_);
                polyUsed |= 1u << pj;
                nOn += on;
            }
            continue;
        }
        setShapeMtx(slot, c, sn, w, h, x, y, z + i2f(sh->z, t->magic) * fiveOf(t),
                    sh->depth ? i2f(sh->depth, t->magic) * t->half * t->half : zs, t->zero);

        u32 sig = slotSig(kind, solid, flags, tex, gone);
        int changed = sig != st->sig[s];
        if (changed) showJObj(slot, 1);

        // Mesh: the kind's DObj (tint, texture, repeat scale); hide the others.
        char* dobj = *(char**)(slot + 0x18);
        for (int k = 0; dobj && k < NKIND; k++, dobj = *(char**)(dobj + 0x04)) {
            if (k != kind) { *(u32*)(dobj + 0x14) |= 1; continue; }
            *(u32*)(dobj + 0x14) &= ~1u;
            paintDObj(dobj, sh, tex, w, h, bank, t);
        }

        // Collision: kind joint k = group 4s + k.
        for (int k = 0; kj && k < NKIND; k++, kj = next(kj)) {
            int g = NKIND * s + k;
            int mine = k == kind && on;
            if (mine) setShapeMtx(kj, c, sn, w, h, x, y, z, zs, t->zero);
            if (!changed) continue;
            if (!mine) { showJObj(kj, 0); collOff(g); continue; }
            int prop = solid == SOLID_PLATFORM ? PROP_PLATFORM : ((flags & SHAPE_LEDGES) ? PROP_LEDGE : PROP_SOLID);
            collOff(g);                       // re-add below so every line is enabled again
            setLineProps(g, prop, t->mat[tex]);
            showJObj(kj, 1);
            collOn(g);
            ((void (*)(int))FN_UPDATE_DYN)(g);
        }
        st->sig[s] = sig;
        nOn += on;
    }
    st->nOn = (u8)nOn;
    // Objects: the anchor joints follow the polygon slots.
    char* aj = poly0;
    for (int i = 0; aj && i < NPOLY; i++) aj = next(aj);
    objStep(aj, t, d, x_, ph >= 0);
    // Polygon slots no shape names: hidden, no collision.
    char* pslot = poly0;
    for (int j = 0; j < NPOLY && pslot; j++, pslot = next(pslot)) {
        if ((polyUsed & (1u << j)) || x_->gsig[j] == SIG_EMPTY) continue;
        showJObj(pslot, 0);
        if (child(pslot)) showJObj(child(pslot), 0);
        collOff(POLY_GROUP0 + j);
        x_->gsig[j] = SIG_EMPTY;
    }

    // Backdrops follow the bank.
    int bgw = d->background < NBG ? d->background : 0;
    if (bank && bgw != st->bg) {
        char* bj = next(bank);
        for (int i = 0; bj && i < NBG; i++, bj = next(bj)) showJObj(bj, i == bgw);
        st->bg = (u8)bgw;
    }
    // Props follow the backdrops.
    char* ps = bank;
    for (int i = 0; ps && i <= NBG; i++) ps = next(ps);
    if (ps) propLayout(ps, t, TBP(t), d, np, x);
}

// Light tint: the stage's lights (ambient and diffuse) get their own colour x doc tint / 255, every frame
// (cheap; nothing else writes them: the light set has no colour animation). Tint 0,0,0 = none.
AI void lightStep(StageDoc* d, StX* x)
{
    char* lg = ((char* (*)(void))FN_LIGHT_GOBJ)();
    if (!lg) return;
    char* lo = *(char**)(lg + 0x28);
    int none = !(d->tint[0] | d->tint[1] | d->tint[2]);
    for (int i = 0; lo && i < 4; i++, lo = *(char**)(lo + 0x0C)) {
        u8* c = (u8*)(lo + 0x10);
        if (!x->lightSaved) for (int j = 0; j < 4; j++) x->light0[i][j] = c[j];
        for (int j = 0; j < 3; j++) c[j] = none ? x->light0[i][j] : (u8)((x->light0[i][j] * d->tint[j] + 127) / 255);
    }
    x->lightSaved = 1;
}

// Music: at load, the stage's music table (every StageParam row) gets the doc's track, so the match starts
// with it (Stage_80225074 reads the table after the stage is set up); later (builder) the playing track is
// switched at once. doc.music 0 keeps the stage's own table.
AI void musicStep(TbP* p, StageDoc* d, StX* x, int load)
{
    int m = d->music < p->nMusic ? d->music : 0;
    if (m == x->musicNow) return;
    int bgm = p->bgm[m];
    if (load) {
        char* gp = *(char**)SI_PARAM;
        if (gp) {
            char* row = *(char**)(gp + 0xB0);
            int nr = *(int*)(gp + 0xB4);
            for (int i = 0; row && i < nr; i++, row += STAGEPARAM_SIZE)
                for (int k = 1; k <= 4; k++) *(int*)(row + 4 * k) = bgm;
        }
    } else {
        ((int (*)(int))FN_BGM_PLAY)(bgm);
        ((void (*)(int))FN_BGM_SET)(bgm);
    }
    x->musicNow = (u8)m;
}

// Title card: the doc's name, centred, fading in and out over 3 s (age = frames since it started; < 0 or
// >= 180: hidden). Text is created on the given SIS canvas the first time it shows; age 0 re-reads the name.
AI void titleStep(Tb* t, StageDoc* d, StX* x, int canvas, int age)
{
    if (age < 0 || age >= 180) { if (x->title) sbTextShow(x->title, 0); return; }
    if (!x->title || age == 0) {
        int n = 0;
        for (int i = 0; i < 23 && d->name[i]; i++) {
            char ch = d->name[i];
            if ((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') || ch == ' ' || ch == ':')
                x->name[n++] = ch;
        }
        while (n > 0 && x->name[n - 1] == ' ') n--;
        x->name[n] = 0;
        TbP* p = TBP(t);
        if (!x->title) {
            if (canvas < 0) return;
            char* tx = sbText(canvas, p->titleX, p->titleY, p->titleScale);
            if (!tx) return;
            *(u8*)(tx + TX_ALIGN) = 1;
            float two = t->one + t->one;
            sbAddLine(tx, two, two, x->name);          // shadow
            sbAddLine(tx, t->zero, t->zero, x->name);
            x->title = tx;
        } else {
            sbSetLine(x->title, 0, x->name, 0, 0, 0, 0);
            sbSetLine(x->title, 1, x->name, 0, 0, 0, 0);
        }
    }
    int a = age < 15 ? age * 17 : age > 150 ? (180 - age) * 8 : 255;
    sbLineColor(x->title, 0, (u32)a);                   // black shadow
    sbLineColor(x->title, 1, 0xFFFFFF00u | (u32)a);
    sbTextShow(x->title, x->name[0] != 0);
}


typedef int (*CheckFloorFn)(float ax, float ay, float bx, float by, float yoff, float* vec, int* line,
                            u32* flags, float* nrm, int lineSkip, int jointSkip, int jointOnly, void* cb, void* gobj);
typedef int (*FindLedgeFn)(float* vec, int lineSkip, int jointSkip, int jointOnly, int dir,
                           float left, float bottom, float right, float top);

AI void initStX(StX* x)
{
    u32* w = (u32*)x;
    for (u32 i = 0; i < sizeof(StX) / 4; i++) { u32 z = 0; __asm__("" : "+r"(z)); w[i] = z; }
}

AI void initState(St* st)
{
    st->init = 1;
    st->frame = 0;
    st->headSum = 0;
    st->bg = 0xFF;
    st->nOn = 0;
    for (int s = 0; s < NSHAPE; s++) { st->sig[s] = SSIG_NONE; st->crum[s] = 0; }
    st->tLayout = 0; st->tColl = 0;
}

AI u32 headerSum(StageDoc* d)
{
    u32 sum = 0x9E3779B9u;
    u32* w = (u32*)d;
    for (int i = 0; i < DOC_OFF_SHAPES / 4; i++) sum = ((sum << 5) | (sum >> 27)) ^ w[i];
    return sum | 1;                           // never 0 (the "not applied yet" value)
}

// The per-frame doc step both blobs run before layout(): a valid doc's header (spawns, bounds) is
// re-applied whenever it changed; returns the number of shapes to lay out (0 for an invalid doc) and sets
// *np to the number of props.
AI int docStep(Tb* t, StageDoc* d, St* st, int* np)
{
    int valid = d->magic == DOC_MAGIC && d->version == DOC_VERSION;
    int n = valid ? (d->shapeCount > NSHAPE ? NSHAPE : d->shapeCount) : 0;
    *np = valid ? (d->propCount > NPROP ? NPROP : d->propCount) : 0;
    if (valid) {
        u32 sum = headerSum(d);
        if (sum != st->headSum) { applyPoints(t, d); st->headSum = sum; }
    }
    return n;
}

#define FP_FLOOR_LINE   0x83C         // coll_data.floor.index: the line a grounded fighter stands on

// Phase 5, once per play frame before layout(): what fighters standing on behaviour shapes get (bounce: launched
// up through Fall with a vertical speed; conveyor: moved along the shape's top) and the crumble timers (stood on
// for CRUMBLE_FRAMES -> falls; REGROW_FRAMES later it returns once no fighter is within its space). A fighter's
// shape comes from the collision joint of its floor line (shape s owns groups 4s..4s+3). Moving and spinning
// shapes need nothing here: their lines move with the joint and the fighter's own ground step carries it
// (mpGetSpeed in the fighter physics).
// Does any fighter's active hitbox touch shape sh (its turned box, grown by the hitbox radius)?
AI int struck(DocShape* sh, Tb* t)
{
    fnf fsin = (fnf)FN_SINF, fcos = (fnf)FN_COSF;
    float a = i2f(sh->rot, t->magic) * t->rotK;
    float c = fcos(a), s = fsin(a);
    float hw = sh->w * t->half, hh = sh->h * t->half;
    for (char* f = firstFighter(); f; f = nextGObj(f)) {
        char* fp = userData(f);
        if (!fp) continue;
        for (int i = 0; i < 4; i++) {
            char* hb = fp + FP_HIT0 + HIT_SIZE * i;
            if (!*(u32*)hb) continue;
            float r = *(float*)(hb + 0x1C);
            float dx = *(float*)(hb + 0x4C) - sh->x, dy = *(float*)(hb + 0x50) - sh->y;
            float lx = c * dx + s * dy, ly = -s * dx + c * dy;
            if (absf(lx, t->zero) <= hw + r && absf(ly, t->zero) <= hh + r) return 1;
        }
    }
    return 0;
}

AI void behavStep(Tb* t, StageDoc* d, St* st, int n)
{
    TbB* b = TBB(t);
    fnf fsin = (fnf)FN_SINF, fcos = (fnf)FN_COSF;
    u32 stood[2] = { 0, 0 };
    for (char* f = firstFighter(); f; f = nextGObj(f)) {
        char* fp = userData(f);
        if (!fp || *(int*)(fp + FP_GROUND_AIR) != 0) continue;
        int line = *(int*)(fp + FP_FLOOR_LINE);
        if (line < 0) continue;
        int s = ((int (*)(int))FN_JOINT_OF_LINE)(line);
        if (s >= POLY_GROUP0 && s < POLY_GROUP0 + NPOLY) {     // a polygon: the shape that names its entry
            int pj = s - POLY_GROUP0;
            s = -1;
            for (int q = 0; q < n && s < 0; q++)
                if (d->shapes[q].kind == KIND_POLY && SHAPE_POLY(&d->shapes[q]) == pj) s = q;
            if (s < 0) continue;
        } else if (s < 0 || s >= NKIND * n) continue;
        else s >>= 2;                                   // NKIND = 4
        DocBehav* bh = &d->behav[s];
        float v = bh->a;
        if (bh->type == BH_CRUMBLE) stood[s >> 5] |= 1u << (s & 31);
        else if (bh->type == BH_BOUNCE) {
            if (stateOwnsPosition(fp)) continue;
            v = clampNaN(v, t->zero, b->maxSpeed);
            if (v == t->zero) v = b->bounceDef;
            ((void (*)(char*))FN_FALL)(f);
            *(float*)(fp + FP_VEL_Y) = v;
        } else if (bh->type == BH_CONVEYOR) {
            v = clampNaN(v, -b->maxSpeed, b->maxSpeed);
            if (v == t->zero) v = b->convDef;
            float a = i2f(d->shapes[s].rot, t->magic) * t->rotK;
            *(float*)(fp + FP_POS_X) += v * fcos(a);
            *(float*)(fp + FP_POS_Y) += v * fsin(a);
        }
    }
    for (int s = 0; s < n; s++) {
        u32 c = st->crum[s];
        int ty = d->behav[s].type;
        u32 regrow = ty == BH_BREAK && d->behav[s].period ? d->behav[s].period : REGROW_FRAMES;
        if (ty != BH_CRUMBLE && ty != BH_BREAK) c = 0;
        else if (c & CRUM_FELL) {
            if ((c & 0x7FFF) < regrow) c++;
            else {
                // Back only once no fighter is inside its space (base pose, with a margin)
                DocShape* sh = &d->shapes[s];
                float rx = sh->w * t->half + b->clear, ry = sh->h * t->half + b->clear;
                float r = rx > ry ? rx : ry;
                int clear = 1;
                for (char* f = firstFighter(); f; f = nextGObj(f)) {
                    char* fp = userData(f);
                    if (fp && absf(*(float*)(fp + FP_POS_X) - sh->x, t->zero) < r &&
                        absf(*(float*)(fp + FP_POS_Y) - sh->y, t->zero) < r) clear = 0;
                }
                if (clear) c = 0;
            }
        } else if (ty == BH_BREAK) { if (struck(&d->shapes[s], t)) c = CRUM_FELL; }
        else if ((stood[s >> 5] >> (s & 31)) & 1) { if (++c >= CRUMBLE_FRAMES) c = CRUM_FELL; }
        st->crum[s] = (u16)c;
    }
}

#endif
