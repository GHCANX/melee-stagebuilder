/*
 * PowerPC / MexTK grFunction adapter for Stage Builder stages (Dolphin & Static Recomp).
 *
 * Build with devkitPPC + MexTK (see Makefile.mextk) to produce a grFunction .dat block
 * that runs the exact same rollback-safe SBB2 engine (gr_stagebuilder.c) on Dolphin and
 * Melee Unlocked's Static Recomp engine.
 */

#ifdef MEXTK_PPC

#include "gr_stagebuilder.h"
#include "mex.h"

static SbStageState s_state;

void OnInit(void) {
    /* Battlefield map gobjs are initialized by the host MxDt row; load SBB2 if present. */
    HSD_Archive* archive = GrDatFiles_GetMainArchive();
    const uint8_t* sbb = archive ? (const uint8_t*)HSD_ArchiveGetPublicAddress(archive, "sb_behaviours") : NULL;
    if (sbb) {
        sb_load_table(&s_state, sbb, 0x10000u);
    }
}

void OnLoad(void) {}
void OnStart(void) {}

#endif /* MEXTK_PPC */
