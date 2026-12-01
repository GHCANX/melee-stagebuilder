// Shared pieces for the "takeover" stages (Crumble Tiles, Seesaw, Portal Gap, Topple Towers, Barrel
// Roll): the blob runs as the slot's main map group's frame callback, entry(M gobj, 0, 0), right before
// the stub's Ground_UpdateMapColl(M); as the hazard device callback it gets entry(M gobj, fighter, out).
// State lives at gp + GP_STATE of the main group; the init code in main.dol (engine/
// takeover.py) zeroes the int there, so it doubles as the first-frame flag.
#ifndef TAKEOVER_H
#define TAKEOVER_H
#include "stagekit.h"

#define FN_WIND_UPDATE   0x800115F4   // lb_800115F4: per-frame update of the stage's light/wind sources
                                      // (every vanilla main-group frame callback calls it)
#define FN_FALL          0x800CC730   // ftCo_Fall_Enter(gobj)

#define NSLOT            12
#define LAUNCH_OFF       0x100        // per-port launch structs in yakumono_param (6 x 0x24)

// Fighter fields beyond stagekit.h
#define FP_MOTION        0x10
#define FP_VEL_X         0x80
#define FP_KBVEL_X       0x8C
#define FP_KBVEL_Y       0x90
#define FP_PREV_X        0xBC
#define FP_PREV_Y        0xC0
#define FP_GR_VEL        0xEC
#define FP_COLL_CUR      0x6F4        // coll_data.cur_pos (x, y)
#define FP_COLL_PREV     0x700        // coll_data.prev_pos
#define FP_COLL_LAST     0x70C        // coll_data.last_pos
#define FP_ECB_TOP       0x798
#define FP_ECB_BOT       0x7A0
#define FP_VICTIM        0x1A58
#define FP_GRABBER       0x1A5C

#define MS_WAIT          14           // ftCo_MS_Wait

// Dead / reviving, hanging on a ledge, or in a grab: the fighter's state owns its position.
AI int stateOwnsPosition(char* fp)
{
    int mid = *(int*)(fp + FP_MOTION);
    if (mid <= 13 || (mid >= 0xFC && mid <= 0x107)) return 1;
    return *(char**)(fp + FP_VICTIM) || *(char**)(fp + FP_GRABBER);
}

// Move a fighter by (dx, dy) keeping its collision history consistent (a teleport, not a sweep).
AI void shiftFighter(char* fp, float dx, float dy)
{
    *(float*)(fp + FP_POS_X) += dx;  *(float*)(fp + FP_POS_Y) += dy;
    *(float*)(fp + FP_PREV_X) += dx; *(float*)(fp + FP_PREV_Y) += dy;
    float x = *(float*)(fp + FP_POS_X), y = *(float*)(fp + FP_POS_Y);
    *(float*)(fp + FP_COLL_CUR) = x;  *(float*)(fp + FP_COLL_CUR + 4) = y;
    *(float*)(fp + FP_COLL_PREV) = x; *(float*)(fp + FP_COLL_PREV + 4) = y;
    *(float*)(fp + FP_COLL_LAST) = x; *(float*)(fp + FP_COLL_LAST + 4) = y;
}

// Keep a literal int out of constant folding (i2f of a constant would become a .rodata double).
AI int opaque(int v) { __asm__("" : "+r"(v)); return v; }

AI char* jointOf(char* mgobj, int idx)
{
    return ((char* (*)(char*, int))FN_GETJOBJ)(mgobj, idx);
}

AI void collOn(int group)  { ((void (*)(int))FN_COLLADD)(group); }
AI void collOff(int group) { ((void (*)(int))FN_COLLREMOVE)(group); }

AI void showJObj(char* j, int on)
{
    if (on) *(u32*)(j + 0x14) &= ~JOBJ_HIDDEN;
    else *(u32*)(j + 0x14) |= JOBJ_HIDDEN;
}

// Drive a Takeover.Counter (hsdtool/Takeover.cs): its children are nd digits (most
// significant first, segments a..g each) and, if dot, a decimal-point joint. Shows value (clamped to
// nd digits) with leading zeros blank down to minDigits; value < 0 hides everything. seg7 = the 10
// seven-segment masks (Takeover.Seg7, copied into the stage's parameter block).
AI void showCounter(char* c, int value, int nd, int minDigits, int dot, const u8* seg7)
{
    char* s = *(char**)(c + 0x10);
    int div = 1;
    for (int i = 1; i < nd; i++) div *= 10;
    if (value >= div * 10) value = div * 10 - 1;
    for (int d = 0; d < nd; d++) {
        int show = value >= 0 && (value >= div || nd - d <= minDigits);
        int m = show ? seg7[(value / div) % 10] : 0;
        for (int i = 0; i < 7 && s; i++, s = *(char**)(s + 0x08)) showJObj(s, (m >> i) & 1);
        div /= 10;
    }
    if (dot && s) showJObj(s, value >= 0);
}

// Tint every segment of a Takeover.Counter.
AI void tintCounter(char* c, int r, int g, int b)
{
    for (char* s = *(char**)(c + 0x10); s; s = *(char**)(s + 0x08)) tintJObj(s, r, g, b);
}

// Fill this port's launch struct and hand it to the hazard device: set knockback kb, angle deg.
AI void* giveLaunch(char* yp, char* fp, int kb, int angle, void** out)
{
    char* ls = yp + LAUNCH_OFF + 0x24 * (*(u8*)(fp + FP_PORT) % 6);
    *(int*)(ls + LS_STATE) = 1;
    *(int*)(ls + LS_DAMAGE) = 1;
    *(int*)(ls + LS_ANGLE) = angle;
    *(int*)(ls + LS_KBG) = 100;
    *(int*)(ls + LS_WDSK) = kb;
    *(int*)(ls + LS_BKB) = 0;
    *(int*)(ls + LS_ELEMENT) = 0;
    *(int*)(ls + LS_SFX_SEV) = 0;
    *(int*)(ls + LS_SFX_KIND) = 0;
    *out = ls;
    return (void*)1;
}

#endif
