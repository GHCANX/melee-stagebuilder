// Stage Builder UI helpers for takeover-stage blobs (relocation-free, header-only, always_inline):
//   - embedded constant data (floats, strings) inside .text, found PC-relatively (SB_EMBED)
//   - in-match text through the game's SIS text library (HSD_SisLib, MexTK "Text_*")
//   - raw pad reading + input takeover (HSD_PadGameStatus) and freezing/hiding a fighter (Build mode)
//   - an async memory card job (CARD API) driven one step per frame
// Spikes S3/S4/S5 of docs/stage_builder.md (tested in the S3-S5 spike); used by the Stage
// Builder editor, engine/builder.c.
// All addresses: GALE01 1.02, names from doldecomp/melee config/GALE01/symbols.txt (MexTK names in
// brackets where the decomp still uses an address name).
#ifndef SB_UI_H
#define SB_UI_H
#include "takeover.h"

typedef signed short s16;
typedef int s32;

// ── Embedded data ──
// Constant data (floats, words, strings) can't go in .rodata, so it is assembled into .text right
// after a 'bl' and its address read back from LR. Use it at exactly one call site per blob (it is
// inlined), e.g.
//     const SbK* k; SB_EMBED(k, ".float 0.5\n .long 0xFFFFFFFF\n .asciz \"t=%%d\"\n");
// Inside the asm text '%' must be written '%%'; strings are .asciz (NUL-terminated).
#define SB_EMBED(ptr, body) \
    __asm__ volatile("bl 1f\n" body "\n .balign 4\n1: mflr %0" : "=r"(ptr) : : "lr")

// n-th string of a NUL-separated string table.
AI const char* sbStr(const char* tab, int n)
{
    while (n-- > 0) { while (*tab) tab++; tab++; }
    return tab;
}

// ── Text (HSD_SisLib) ──
// A canvas is a SIS "camera entry": with parent 0 the library makes its own orthographic camera
// GObj (0..640 x 0..480, y down on screen) that draws only GX link gxlink. Text objects created on
// that canvas get their own GObj (freed with the scene) and are drawn by HSD_SisLib_803A84BC.
// The match setup re-initialises the SIS heap (HSD_SisLib_803A6048, called at 0x80160004), so
// canvases and texts live exactly one match; create them on the stage's first frame.
#define FN_TEXT_CANVAS     0x803A611C   // HSD_SisLib_803A611C [Text_CreateCanvas](font, parent gobj, class, p_link, p_prio, gx_link, gx_prio, cam_prio) -> canvas idx
#define FN_TEXT_CREATE     0x803A6754   // HSD_SisLib_803A6754 [Text_CreateText](font, canvas idx) -> HSD_Text*
#define FN_TEXT_DESTROY    0x803A5CC4   // HSD_SisLib_803A5CC4 [Text_Destroy](text)
#define FN_TEXT_ADDSUB     0x803A6B98   // HSD_SisLib_803A6B98 [Text_AddSubtext](text, f32 x, f32 y, fmt, ...) -> subtext idx
#define FN_TEXT_SETTEXT    0x803A70A0   // HSD_SisLib_803A70A0 [Text_SetText](text, idx, fmt, ...)
#define FN_TEXT_SETCOLOR   0x803A74F0   // HSD_SisLib_803A74F0 [Text_SetColor](text, idx, GXColor*)
#define FN_TEXT_SETSCALE   0x803A7548   // HSD_SisLib_803A7548 [Text_SetScale](text, idx, f32 sx, f32 sy)
#define FN_TEXT_SETPOS     0x803A746C   // HSD_SisLib_803A746C [Text_SetPosition](text, idx, f32 x, f32 y)

// HSD_Text fields (decomp sislib.h / MexTK text.h)
#define TX_POS        0x00   // f32 x, y, z: screen position of the text's origin (pixels, y down)
#define TX_BOX        0x0C   // f32 w, h: box size (fit with TX_FIT; the TX_BGCOLOR background's size)
#define TX_BGCOLOR    0x2C   // RGBA: background box behind the text over TX_BOX (drawn when alpha != 0)
#define TX_SCALE      0x34   // f32 sx, sy: glyph scale (1.0 = 32 px glyphs); subtext offsets are NOT scaled
#define TX_FIT        0x48   // u8: fit to box
#define TX_KERNING    0x49   // u8: proportional spacing
#define TX_ALIGN      0x4A   // u8: 0 left, 1 centre, 2 right
#define TX_HIDDEN     0x4D   // u8
#define TX_GOBJ       0x54   // HSD_GObj* (0 for texts without a canvas)

#define SB_FONT       2      // SIS font slot used for the canvas key (TM uses 2 for its in-match menus);
                             // plain ASCII is drawn from the built-in atlas (HSD_SisLib_FontAtlas)
#define SB_GXLINK     14     // GX link our text camera draws (TM's watermark uses the same values)

AI int sbCanvas(void)
{
    return ((int (*)(int, void*, int, int, int, int, int, int))FN_TEXT_CANVAS)(SB_FONT, 0, 9, 13, 0, SB_GXLINK, 0, 19);
}

// New text object at (x, y) pixels, glyphs scaled by scale (1.0 ~ 32 px), kerning on.
AI char* sbText(int canvas, float x, float y, float scale)
{
    char* t = ((char* (*)(int, int))FN_TEXT_CREATE)(SB_FONT, canvas);
    if (!t) return 0;
    *(float*)(t + TX_POS) = x; *(float*)(t + TX_POS + 4) = y;
    *(float*)(t + TX_SCALE) = scale; *(float*)(t + TX_SCALE + 4) = scale;
    *(u8*)(t + TX_KERNING) = 1;
    *(u8*)(t + TX_ALIGN) = 0;
    return t;
}

// Add a line at (dx, dy) pixels from the text origin; returns its subtext index.
AI int sbAddLine(char* t, float dx, float dy, const char* s)
{
    return ((int (*)(char*, float, float, const char*, ...))FN_TEXT_ADDSUB)(t, dx, dy, s);
}

// Re-format a line (printf-style; up to 4 int / pointer arguments). Safe every frame.
AI void sbSetLine(char* t, int idx, const char* fmt, int a, int b, int c, int d)
{
    ((void (*)(char*, int, const char*, ...))FN_TEXT_SETTEXT)(t, idx, fmt, a, b, c, d);
}

AI void sbLineColor(char* t, int idx, u32 rgba)
{
    u32 c = rgba;
    ((void (*)(char*, int, u32*))FN_TEXT_SETCOLOR)(t, idx, &c);
}

AI void sbTextShow(char* t, int on) { *(u8*)(t + TX_HIDDEN) = on ? 0 : 1; }
AI void sbTextDestroy(char* t) { ((void (*)(char*))FN_TEXT_DESTROY)(t); }

// ── Pads / input takeover ──
// HSD_PadGameStatus[4] (stride 0x44) is refreshed once per logic frame before the GObj procs run.
// Fighter_procInput (fighter proc s_link 3) copies it into fp->input (fp+0x620..0x66F). The stage's
// main-group frame callback runs from Ground_801C1CD0 (proc s_link 1), so it runs *before* the
// fighter reads its pad: reading the status and then zeroing it hands the input to the blob alone.
#define PAD_GAME      0x804C21CC   // HSD_PadGameStatus[4]   (what fighters read)
#define PAD_MASTER    0x804C1FAC   // HSD_PadMasterStatus[4] (untouched by sbPadRead)
#define PAD_STRIDE    0x44
#define PS_BUTTON     0x00         // u32 held (PAD_BUTTON_* bits)
#define PS_STICK      0x18         // s8 stickX, stickY, substickX, substickY; u8 analogL, analogR
#define PS_NML        0x20         // f32 nml_stickX .. nml_analogB (8 floats), then u8 cross_dir, s8 err
#define FP_PAD_PORT   0x618        // u8 physical controller port of a fighter

#define BTN_DLEFT 0x0001u
#define BTN_DRIGHT 0x0002u
#define BTN_DDOWN 0x0004u
#define BTN_DUP   0x0008u
#define BTN_Z     0x0010u
#define BTN_R     0x0020u
#define BTN_L     0x0040u
#define BTN_A     0x0100u
#define BTN_B     0x0200u
#define BTN_X     0x0400u
#define BTN_Y     0x0800u
#define BTN_START 0x1000u

typedef struct {
    u32 held, pressed;        // pressed = newly held this frame (computed here, not from the game)
    s8 sx, sy, cx, cy;        // raw sticks (-128..127, ~+-80 at the rim)
    u8 l, r; u16 pad;         // raw analog triggers
} SbPad;                      // 0x10

// Read port's game pad into p (pressed against p's previous held); consume = zero the game's copy
// so the fighter (and anything else reading HSD_PadGameStatus later this frame) sees no input.
AI void sbPadRead(int port, SbPad* p, int consume)
{
    char* s = (char*)PAD_GAME + PAD_STRIDE * (port & 3);
    u32 h = *(u32*)(s + PS_BUTTON);
    p->pressed = h & ~p->held;
    p->held = h;
    p->sx = *(s8*)(s + PS_STICK);     p->sy = *(s8*)(s + PS_STICK + 1);
    p->cx = *(s8*)(s + PS_STICK + 2); p->cy = *(s8*)(s + PS_STICK + 3);
    p->l = *(u8*)(s + PS_STICK + 4);  p->r = *(u8*)(s + PS_STICK + 5);
    if (consume)
        for (int i = 0; i < 0x40; i += 4) *(u32*)(s + i) = 0;   // buttons, triggers, raw + nml sticks
}

// ── Fighter freeze (Build mode) ──
#define FN_INTANG_ON   0x8007B6A0   // ftColl_8007B6A0(gobj): x2221_b0 = 1, x198C = 2 (intangible until cleared)
#define FN_INTANG_OFF  0x8007B6EC   // ftColl_8007B6EC(gobj): clear it (keeps any timed intangibility)
#define FN_MODEL_SCALE 0x80067BB4   // Fighter_UpdateModelScale(gobj): root jobj scale from x34_scale / model_scaling
#define FP_INVISIBLE   0x221E       // bit 0x80: not drawn (ftDrawCommon); cleared by Fighter_ChangeMotionState
#define FP_SLEEPING    0x221F       // bit 0x10: is_sleeping (all fighter procs skip); bit 0x08: Nana

// The main fighter (not Nana) whose port is port.
AI char* sbFighterOfPort(int port)
{
    for (char* f = firstFighter(); f; f = nextGObj(f)) {
        char* fp = userData(f);
        if (fp && *(u8*)(fp + FP_PORT) == port && !(*(u8*)(fp + FP_SUBFLAGS) & 0x08)) return f;
    }
    return 0;
}

AI void sbZeroVel(char* fp, float zero)
{
    *(float*)(fp + FP_VEL_X) = zero;   *(float*)(fp + FP_VEL_Y) = zero;
    *(float*)(fp + FP_KBVEL_X) = zero; *(float*)(fp + FP_KBVEL_Y) = zero;
    *(float*)(fp + FP_GR_VEL) = zero;
}

// Can Build mode take this fighter now? (not dead / reviving / on a ledge / grabbed, and not in the
// match-start entrance Entry / EntryStart / EntryEnd: it grows the model's height from ~0 with its own
// HSD_JObjSetScale, and interrupting it left fighters flat until they respawned)
#define MS_ENTRY       0x142
#define MS_ENTRY_END   0x144
AI int sbCanFreeze(char* fp)
{
    int mid = *(int*)(fp + FP_MOTION);
    return !stateOwnsPosition(fp) && !(mid >= MS_ENTRY && mid <= MS_ENTRY_END);
}

// Enter: cancel the current action (Fall: drops hitboxes, grabs, specials), then put the fighter to
// sleep (fp->is_sleeping: Fighter_procHitlag/Anim/Cpu/Input/Update/Map/IK/Dynamics/Camera/Player all
// return early, other fighters / CPUs ignore it), intangible (ftColl_8007B6A0) and hidden.
// Sleeping also stops Slippi playback's input injection from moving it.
AI void sbFreezeEnter(char* f, char* fp, float zero)
{
    ((void (*)(char*))FN_FALL)(f);
    ((void (*)(char*))FN_INTANG_ON)(f);
    sbZeroVel(fp, zero);
    *(u8*)(fp + FP_SLEEPING) |= 0x10;
    *(u8*)(fp + FP_INVISIBLE) |= 0x80;
}

// Every frame while frozen: pinned at (x, y), no speed, asleep, hidden. (Run with the pad consumed.)
AI void sbFreezeHold(char* fp, float x, float y, float zero)
{
    shiftFighter(fp, x - *(float*)(fp + FP_POS_X), y - *(float*)(fp + FP_POS_Y));
    sbZeroVel(fp, zero);
    *(u8*)(fp + FP_SLEEPING) |= 0x10;
    *(u8*)(fp + FP_INVISIBLE) |= 0x80;
}

// Leave: awake, visible, tangible, placed at (x, y) in Fall (lands into Wait).
AI void sbFreezeExit(char* f, char* fp, float x, float y, float zero)
{
    *(u8*)(fp + FP_SLEEPING) &= ~0x10;
    ((void (*)(char*))FN_INTANG_OFF)(f);
    *(u8*)(fp + FP_INVISIBLE) &= ~0x80;
    shiftFighter(fp, x - *(float*)(fp + FP_POS_X), y - *(float*)(fp + FP_POS_Y));
    sbZeroVel(fp, zero);
    ((void (*)(char*))FN_FALL)(f);
    ((void (*)(char*))FN_MODEL_SCALE)(f);   // the normal height, whatever the fighter was frozen in
}

// ── Heap ──
#define FN_HSD_GETHEAP   0x80375404   // HSD_GetHeap() -> OSHeapHandle (the heap HSD_MemAlloc uses)
#define FN_OSALLOC       0x80343EF0   // OSAllocFromHeap(heap, size): 32-byte aligned, 0 on failure
#define FN_OSFREE        0x80343FEC   // OSFreeToHeap(heap, ptr)
#define FN_OSCHECKHEAP   0x80344168   // OSCheckHeap(heap) -> free bytes (walks the heap; -1 if corrupt)
// (HSD_MemAlloc 0x8037F1E4 asserts/halts when the heap is full - don't use it for big buffers.)

AI int sbHeap(void) { return ((int (*)(void))FN_HSD_GETHEAP)(); }
AI char* sbAlloc(u32 n) { return ((char* (*)(int, u32))FN_OSALLOC)(sbHeap(), n); }
AI void sbFree(char* p) { if (p) ((void (*)(int, char*))FN_OSFREE)(sbHeap(), p); }
AI int sbHeapFree(void) { return ((int (*)(int))FN_OSCHECKHEAP)(sbHeap()); }

// ── Memory card (Dolphin SDK CARD, async, one step per frame) ──
#define FN_CARD_PROBEEX  0x80355F94   // CARDProbeEx(chan, s32* memSize, s32* sectorSize)
#define FN_CARD_MOUNT    0x80356688   // CARDMountAsync(chan, work[0xA000], detachCb, attachCb)
#define FN_CARD_UNMOUNT  0x803568C4   // CARDUnmount(chan)
#define FN_CARD_CHECK    0x80355F34   // CARDCheckAsync(chan, cb)
#define FN_CARD_OPEN     0x80357534   // CARDOpen(chan, name, CARDFileInfo*)        (no I/O)
#define FN_CARD_CLOSE    0x803576AC   // CARDClose(CARDFileInfo*)                   (no I/O)
#define FN_CARD_CREATE   0x80357838   // CARDCreateAsync(chan, name, size, CARDFileInfo*, cb)
#define FN_CARD_READ     0x80357D40   // CARDReadAsync(fi, buf, len, offset, cb)   len/offset: 512-byte multiples
#define FN_CARD_WRITE    0x803580F0   // CARDWriteAsync(fi, buf, len, offset, cb)  len/offset: 8 KB (sector) multiples
#define FN_CARD_DELETE   0x803582F0   // CARDDeleteAsync(chan, name, cb)
#define FN_CARD_GETSTAT  0x803585F8   // CARDGetStatus(chan, fileNo, CARDStat*)
#define FN_CARD_SETSTAT  0x80358724   // CARDSetStatusAsync(chan, fileNo, CARDStat*, cb)
#define FN_CARD_FREEBLK  0x803532D4   // CARDFreeBlocks(chan, s32* bytesNotUsed, s32* filesNotUsed)
#define FN_CARD_NOCB     0x80352270   // __CARDDefaultApiCallback (empty) - a safe detach callback
#define CARD_BLOCK       0x804A8B38   // __CARDBlock[2] (CARDControl, stride 0x110); +0 attached, +4 result
#define CARD_WORK_SIZE   0xA000
#define CARD_SECTOR      0x2000

#define CARD_READY       0
#define CARD_BUSY        (-1)
#define CARD_NOFILE      (-4)
#define CARD_BROKEN      (-6)
#define CARD_ENCODING    (-13)

// Result of the last async CARD call on chan (CARDGetResultCode is inlined in the SDK).
AI int sbCardResult(int chan) { return *(s32*)(CARD_BLOCK + 0x110 * chan + 4); }

enum {
    SBC_IDLE, SBC_PROBE, SBC_MOUNT, SBC_MOUNT_WAIT, SBC_CHECK_WAIT, SBC_DELETE_WAIT, SBC_CREATE_WAIT,
    SBC_FILL,        // caller: fill buf with bytes [off, off + chunk) and call sbCardFilled
    SBC_WRITE, SBC_WRITE_WAIT, SBC_OPEN, SBC_READ, SBC_READ_WAIT,
    SBC_GOT,         // caller: consume buf = bytes [off, off + chunk) and call sbCardConsumed
    SBC_DONE, SBC_FAIL
};

typedef struct {
    u8 state, op, chan, flags;   // op 1 save, 2 load; flags 1 mounted, 2 open
    s32 err;                     // last failing CARD result (0 = none)
    char* work;                  // CARD_WORK_SIZE mount work area (32-byte aligned, alive until unmount)
    char* buf;                   // chunk buffer (32-byte aligned)
    u32 size, chunk, off;        // file size, bytes per CARDWrite/Read, current offset
    s32 fi[5];                   // CARDFileInfo {chan, fileNo, offset, length, iBlock}
    s32 frames;                  // frames spent in the job
} SbCard;                        // 0x38

// Start a save (delete + create + write size bytes in chunk pieces) or a load (open + read size bytes;
// the caller must know the size, e.g. a fixed doc size or a header read first with chunk = 512). work / buf
// come from the caller (sbAlloc). size and chunk must be multiples of CARD_SECTOR.
AI void sbCardStart(SbCard* c, int op, int chan, char* work, char* buf, u32 size, u32 chunk)
{
    c->state = SBC_PROBE; c->op = (u8)op; c->chan = (u8)chan; c->flags = 0;
    c->err = 0; c->work = work; c->buf = buf; c->size = size; c->chunk = chunk; c->off = 0; c->frames = 0;
}
AI void sbCardEnd(SbCard* c, int st, int err)
{
    if (c->flags & 2) ((s32 (*)(s32*))FN_CARD_CLOSE)(c->fi);
    if (c->flags & 1) ((s32 (*)(int))FN_CARD_UNMOUNT)(c->chan);
    c->flags = 0;
    c->err = err;
    c->state = (u8)st;
}

AI void sbCardFilled(SbCard* c) { c->state = SBC_WRITE; }
AI void sbCardConsumed(SbCard* c)
{
    c->off += c->chunk;
    if (c->off >= c->size) sbCardEnd(c, SBC_DONE, 0);
    else c->state = SBC_READ;
}

// Abort (e.g. the match is ending): only safe when no async call is in flight (state not *_WAIT).
AI void sbCardAbort(SbCard* c) { if (c->state != SBC_IDLE && c->state < SBC_DONE) sbCardEnd(c, SBC_FAIL, -14); }

// Advance the job by at most one CARD call; never blocks. Returns the state.
AI int sbCardStep(SbCard* c, const char* name)
{
    int ch = c->chan, r;
    if (c->state == SBC_IDLE || c->state >= SBC_DONE) return c->state;
    c->frames++;
    switch (c->state) {
    case SBC_PROBE: {
        s32 mem, sec;
        r = ((s32 (*)(int, s32*, s32*))FN_CARD_PROBEEX)(ch, &mem, &sec);
        if (r == CARD_BUSY) break;
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->state = SBC_MOUNT;
        break;
    }
    case SBC_MOUNT:
        r = ((s32 (*)(int, char*, u32, u32))FN_CARD_MOUNT)(ch, c->work, FN_CARD_NOCB, 0);
        if (r == CARD_BUSY) break;
        if (r != CARD_READY && r != CARD_BROKEN && r != CARD_ENCODING) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->flags |= 1;
        c->state = SBC_MOUNT_WAIT;
        break;
    case SBC_MOUNT_WAIT:
    case SBC_CHECK_WAIT:
        r = sbCardResult(ch);
        if (r == CARD_BUSY) break;
        if ((r == CARD_BROKEN || r == CARD_ENCODING) && c->state == SBC_MOUNT_WAIT) {
            ((s32 (*)(int, u32))FN_CARD_CHECK)(ch, 0);
            c->state = SBC_CHECK_WAIT;
            break;
        }
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        if (c->op == 1) {
            r = ((s32 (*)(int, const char*, u32))FN_CARD_DELETE)(ch, name, 0);
            if (r == CARD_NOFILE) goto create;       // no old copy: the call fails at once
            if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
            c->state = SBC_DELETE_WAIT;
        } else c->state = SBC_OPEN;
        break;
    case SBC_DELETE_WAIT:
        r = sbCardResult(ch);
        if (r == CARD_BUSY) break;
        if (r != CARD_READY && r != CARD_NOFILE) { sbCardEnd(c, SBC_FAIL, r); break; }
    create:
        r = ((s32 (*)(int, const char*, u32, s32*, u32))FN_CARD_CREATE)(ch, name, c->size, c->fi, 0);
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->state = SBC_CREATE_WAIT;
        break;
    case SBC_CREATE_WAIT:
        r = sbCardResult(ch);
        if (r == CARD_BUSY) break;
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->flags |= 2;
        c->off = 0;
        c->state = SBC_FILL;
        break;
    case SBC_WRITE:
        r = ((s32 (*)(s32*, char*, u32, u32, u32))FN_CARD_WRITE)(c->fi, c->buf, c->chunk, c->off, 0);
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->state = SBC_WRITE_WAIT;
        break;
    case SBC_WRITE_WAIT:
        r = sbCardResult(ch);
        if (r == CARD_BUSY) break;
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->off += c->chunk;
        if (c->off >= c->size) sbCardEnd(c, SBC_DONE, 0);
        else c->state = SBC_FILL;
        break;
    case SBC_OPEN:
        r = ((s32 (*)(int, const char*, s32*))FN_CARD_OPEN)(ch, name, c->fi);
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->flags |= 2;                         // (CARDOpen leaves fi.length 0: size comes from the caller)
        c->off = 0;
        c->state = SBC_READ;
        break;
    case SBC_READ:
        r = ((s32 (*)(s32*, char*, u32, u32, u32))FN_CARD_READ)(c->fi, c->buf, c->chunk, c->off, 0);
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->state = SBC_READ_WAIT;
        break;
    case SBC_READ_WAIT:
        r = sbCardResult(ch);
        if (r == CARD_BUSY) break;
        if (r != CARD_READY) { sbCardEnd(c, SBC_FAIL, r); break; }
        c->state = SBC_GOT;
        break;
    default:
        break;
    }
    return c->state;
}

#endif
