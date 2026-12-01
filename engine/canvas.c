// Stage Builder "Canvas" engine (takeover stage, see takeover.py): Mute City (GrMc.dat), Flat Zone (GrFz.dat) or
// Poke Floats (GrPu.dat); one build per slot, differing only in YP_R13 (passed by build.py).
// Plan: docs/stage_builder.md. Pools / joint layout: hsdtool/Canvas.cs.
// Doc format: canvas_doc.h (mirror of stagebuilder/stagedoc.py). The layout engine itself is
// canvas_core.h, shared with the builder ISO's editor (builder.c); this file is the lean export runtime.
//
// The stage is described by a StageDoc stored in the .dat (yakumono_param + Tb.docOff, 4096 bytes).
// Every frame this blob reads the doc and lays out the pools:
//  - shape slot s (s < shapeCount): its joint gets the user matrix T(x, y) R(rot) S(w, h); the DObj of
//    the shape's kind is shown (the other three hidden); that DObj's TObj gets the doc's texture (image
//    descriptor copied from the texture bank) and repeat scale, its material the tint
//  - the slot's collision: kind joint k (collision group 4s + k) gets the same matrix and is shown /
//    switched on only for the shape's kind and only if the shape is solid or a platform. mpLib applies
//    the joint's whole matrix (scale included) to the group's vertices (mpLib_80055E9C), so a unit
//    outline becomes the scaled shape. The lines' property byte is set from the doc: solid (ledges
//    optional) or drop-through (0x05: platform + "floor only while it faces up", as Barrel Roll)
//  - collision changes (collOn/collOff, line properties) happen only when a slot's kind, solidity,
//    flags or texture change (per-slot signature in the Ground struct); matrices are written every frame
//  - unused slots: joint and collision hidden / off
//  - the doc's background picks one backdrop joint
//  - prop slot p (p < propCount): the kind's DObjs, matrix T R S(scale); solid props (rock, crate, pipe,
//    column with solid = 1) switch on the slot's collision box (group PROP_GROUP0 + p)
//  - Phase 5 behaviours per shape (canvas_core.h behavPose / behavStep): move and spin poses derived from the
//    frame counter (rollback-safe), crumble timers in the Ground struct, bounce / conveyor on grounded fighters
//  - light tint: the stage's LObj colours x doc tint; music: at load the stage's music table gets the
//    doc's track; title card: the doc's name, centred, fading in and out over the first 3 s
// When the stage loads (the takeover init code calls entry(gobj, 1, 0), INIT_CALL below) and whenever
// the doc's header changes, the spawn / respawn / item / camera / blast-zone point joints are moved to
// the doc's values and the game's camera range and blast zones are recomputed from them
// (Ground_801C39C0 / Ground_801C3BB4, as Mute City's OnLoad does).
//
// Entry (first function in .text): void* cv_entry(char* gobj, char* fgobj, void** out)
//   fgobj = 0 -> per-frame update (then the stub updates the collision); fgobj = 1 -> load time
#include "canvas_core.h"

#ifndef YP_R13                        // the build passes -DYP_R13=<slot's> (takeover.py SLOTS[...]["yp_r13"])
#define YP_R13       (-0x4CD0)        // grMuteCity yakumono_param (r13-relative)
#endif
#define GP_STATE     0x110            // Ground union 0x110..0x203 (0xFC..0x10F: jobj pointers Mute City's
                                      // shadow callback grMuteCity_801F2C10 still compares; zeroed at init;
                                      // the same offset on Flat Zone and Poke Floats, where nothing else
                                      // reads the main group's union)
#define INIT_CALL    1                // takeover.py: the init code also runs entry(gobj, 1, 0) at load


#ifdef TB_DEBUG
// Ask mpLib itself what the doc's shapes are: the top floor under each shape's centre (line, owning
// collision joint, line flags) and, for shapes with ledges, the ledge-flagged floor ends it reports.
AI void probes(Tb* t, StageDoc* d, int n)
{
    for (int s = 0; s < n; s++) {
        DocShape* sh = &d->shapes[s];
        if (sh->kind >= NKIND || sh->solidity == SOLID_DECO) continue;
        float r = (sh->w + sh->h) * t->half + t->one;      // covers any rotation
        float vec[3], nrm[3];
        int line = -1;
        u32 fl = 0;
        int hit = ((CheckFloorFn)FN_CHECK_FLOOR)(sh->x, sh->y + r, sh->x, sh->y - r, t->zero, vec, &line, &fl, nrm,
                                                  -1, -1, -1, 0, 0);
        int j = hit ? ((int (*)(int))FN_JOINT_OF_LINE)(line) : -1;
        CALL_OSREPORT(t->fmtV, 1000 + s, hit, hit ? (int)(vec[1] * t->hundred) : 0, line, j, (int)(fl & 0xFFFF));
        if (!(sh->flags & SHAPE_LEDGES) || sh->solidity != SOLID_SOLID) continue;
        int g = NKIND * s + sh->kind;
        float l = sh->x - r, b = sh->y - r, rr = sh->x + r, tp = sh->y + r;
        float v1[3], v2[3];
        int a1 = ((FindLedgeFn)FN_FIND_LEDGE)(v1, -1, -1, g, 1, l, b, rr, tp);
        int a2 = ((FindLedgeFn)FN_FIND_LEDGE)(v2, -1, -1, g, -1, l, b, rr, tp);
        CALL_OSREPORT(t->fmtV, 2000 + s, a1, a1 >= 0 ? (int)(v1[0] * t->hundred) : 0, a1 >= 0 ? (int)(v1[1] * t->hundred) : 0,
                      a2, a2 >= 0 ? (int)(v2[0] * t->hundred) : 0);
        CALL_OSREPORT(t->fmtV, 3000 + s, a2 >= 0 ? (int)(v2[1] * t->hundred) : 0, 0, 0, 0, 0);
    }
}
#endif

void* cv_entry(char* gobj, char* fgobj, void** out)
{
    char* yp = *(char**)(readR13() + YP_R13);
    if (!yp) return 0;
    if (fgobj && fgobj != (char*)1) return 0;   // no hazard device on this stage
    Tb* t = (Tb*)(yp + TB_OFFSET);
    StageDoc* d = (StageDoc*)(yp + t->docOff);
    char* gp = userData(gobj);
    if (!gp) return 0;
    St* st = (St*)(gp + GP_STATE);
    StX* x = (StX*)(yp + TBP(t)->stxOff);
    int load = fgobj == (char*)1;

    if (!load) ((void (*)(void))FN_WIND_UPDATE)();
    if (st->init == 0) { initState(st); initStX(x); }

    int np;
    int n = docStep(t, d, st, &np);
    musicStep(TBP(t), d, x, load);
#ifdef TB_DEBUG
    // S2: every 10 s re-apply every slot's collision from scratch (collOff/props/collOn) and time it.
    if (!load && (st->frame % 600) == 300)
        for (int s = 0; s < NSHAPE; s++) st->sig[s] = SSIG_NONE;
    u32 t0 = ticks();
#endif
    if (!load) behavStep(t, d, st, n);                // Phase 5: bounce, conveyor, crumble timers
    layout(gobj, t, d, n, st, x, np, st->frame);   // move / spin poses from the frame counter (0 at load)
#ifdef TB_DEBUG
    if (load) {
        char** pts = (char**)SI_POINTS;
        for (int i = 0; i < 4; i++)
            if (pts[i]) CALL_OSREPORT(t->fmtP, i, (int)*(float*)(pts[i] + 0x38), (int)*(float*)(pts[i] + 0x3C), 0);
        float* si = (float*)STAGE_INFO;
        CALL_OSREPORT(t->fmtP, 100, (int)si[0], (int)si[1], (int)si[2]);          // camera l, r, t
        CALL_OSREPORT(t->fmtP, 101, (int)si[3], (int)si[0x74 / 4], (int)si[0x78 / 4]);  // camera b, blast l, r
        CALL_OSREPORT(t->fmtP, 102, (int)si[0x7C / 4], (int)si[0x80 / 4], pts[134] != 0);  // blast t, b, item 8 joint
    }
    if (!load && st->frame == 2) {
        // Phase 4: lights (colour word, AObj, flags), the current music (stage_info.x98), title text
        char* lg = ((char* (*)(void))FN_LIGHT_GOBJ)();
        char* lo = lg ? *(char**)(lg + 0x28) : 0;
        for (int i = 0; lo && i < 4; i++, lo = *(char**)(lo + 0x0C))
            CALL_OSREPORT(t->fmtP, 300 + i, *(int*)(lo + 0x10), *(int*)(lo + 0x48), *(u16*)(lo + 0x08));
        CALL_OSREPORT(t->fmtP, 310, *(int*)(STAGE_INFO + 0x98), (int)x->title, np);
        char** pts = (char**)SI_POINTS;
        for (int i = 0; i < 4; i++)                     // spawn joints' world positions (HSD world matrix)
            if (pts[i]) CALL_OSREPORT(t->fmtP, 400 + i, (int)*(float*)(pts[i] + 0x50), (int)*(float*)(pts[i] + 0x60), 0);
    }
    if (!load && st->frame < 3)
        for (char* f = firstFighter(); f; f = nextGObj(f)) {
            char* fp = userData(f);
            if (fp) CALL_OSREPORT(t->fmtP, 200 + *(u8*)(fp + FP_PORT), (int)*(float*)(fp + FP_POS_X),
                                  (int)*(float*)(fp + FP_POS_Y), *(int*)(fp + FP_GROUND_AIR));
        }
#endif
    if (load) {
        // So fighters spawn onto the laid-out shapes. Twice: the second pass makes every moved line's previous
        // position equal its current one (live test: with one pass, a line swept from its .dat position across a
        // spawn point could carry that fighter away at the first frame).
        ((void (*)(char*))FN_UPDATE_MAPCOLL)(gobj);
        ((void (*)(char*))FN_UPDATE_MAPCOLL)(gobj);
        return 0;
    }
    lightStep(d, x);
    if (st->frame == 0) x->titleCanvas = sbCanvas() + 1;
    titleStep(t, d, x, x->titleCanvas - 1, st->frame);
    st->frame++;
#ifdef TB_DEBUG
    u32 t1 = ticks();
    // Ground_UpdateMapColl is not called here: the stub runs it once after the blob returns, and a second call
    // per frame would set every line's previous position to its current one, so mpGetSpeed would return 0 and
    // moving shapes would stop carrying fighters (Phase 5 live test).
    if ((st->frame % 600) == 301) st->tLayout = (int)(t1 - t0);   // the forced full re-apply
    if ((st->frame % 600) == 120) probes(t, d, n);
    // Live test (no replay): every fighter every 20 frames: port, x, y (x100), motion state, ground/air
    // (0 = grounded), collision joint of the floor line it stands on (group: shape 4s + k, prop 193 + p).
    if ((st->frame % 20) == 5) {
        // Phase 5: frame and the crumble states of the first crumble shapes (shape index * 100000 + state)
        int cs[3] = { -1, -1, -1 }, nc = 0;
        for (int s = 0; s < n && nc < 3; s++)
            if (d->behav[s].type == BH_CRUMBLE) cs[nc++] = s * 100000 + st->crum[s];
        CALL_OSREPORT(t->fmtV, 7000, st->frame, cs[0], cs[1], cs[2], st->nOn);
    }
    if ((st->frame % 20) == 5)
        for (char* f = firstFighter(); f; f = nextGObj(f)) {
            char* fp = userData(f);
            if (!fp) continue;
            int ga = *(int*)(fp + FP_GROUND_AIR), line = *(int*)(fp + 0x83C);   // coll_data.floor.index
            int j = (ga == 0 && line >= 0) ? ((int (*)(int))FN_JOINT_OF_LINE)(line) : -1;
            CALL_OSREPORT(t->fmtV, 5000 + *(u8*)(fp + FP_PORT), (int)(*(float*)(fp + FP_POS_X) * t->hundred),
                          (int)(*(float*)(fp + FP_POS_Y) * t->hundred), *(int*)(fp + FP_MOTION), ga, j);
        }
    if ((st->frame % 60) == 1) {
        // Heartbeat: shapes, slots with collision, first fighter's y (x100), frame; then the timings
        // (layout, Ground_UpdateMapColl, last forced full re-apply; time base ticks) and grounded.
        char* f = firstFighter();
        char* fp = f ? userData(f) : 0;
        int fy = fp ? (int)(*(float*)(fp + FP_POS_Y) * t->hundred) : -1;
        int fg = fp ? (*(int*)(fp + FP_GROUND_AIR) == 0) : -1;
        CALL_OSREPORT(t->fmt, n, st->nOn, fy, st->frame);
        CALL_OSREPORT(t->fmtT, (int)(t1 - t0), 0, st->tLayout, fg);
        // S1: one shape's collision vertices against the joint matrix (x100). For each vertex print
        // the world position mpLib computed and the one the matrix gives for its unit (base) position.
        int s = n ? (st->frame / 60) % n : 0;
        int kind = d->shapes[s].kind;
        if (n && kind < NKIND && d->shapes[s].solidity != SOLID_DECO) {
            int g = NKIND * s + kind;
            char* mj = *(char**)(*(char**)COLL_JOINT + 0x34 * g + 4);
            int v0 = *(short*)(mj + 0x24), nv = *(short*)(mj + 0x26);
            char* kj = child(jointOf(gobj, 1 + 5 * s));
            for (int k = 0; kj && k < kind; k++) kj = next(kj);
            float* m = (float*)(kj + 0x44);
            for (int i = 0; i < nv && i < 4; i++) {
                float* v = (float*)(*(char**)COLL_VTX + 0x18 * (v0 + i));
                float ex = m[0] * v[0] + m[1] * v[1] + m[3], ey = m[4] * v[0] + m[5] * v[1] + m[7];
                CALL_OSREPORT(t->fmtV, s * 100 + i, kind, (int)(v[2] * t->hundred), (int)(v[3] * t->hundred),
                              (int)(ex * t->hundred), (int)(ey * t->hundred));
            }
        }
    }
#endif
    return 0;
}
