/* Loads each .sbstage given and prints "<file> <result> <shape count>": tests/test_load_rules.py checks the loader's
 * rules for hand-edited stages (a polygon no editor makes is left out; a file holding an entry twice is refused). */
#include <stdio.h>
#include "sb_editor.h"

int main(int argc, char** argv) {
    static SbEditor ed;
    for (int i = 1; i < argc; i++) {
        char err[48];
        sb_editor_init(&ed, "x");
        int r = sb_editor_import_sbstage(&ed, argv[i], err, sizeof(err));
        printf("%s %d %u\n", argv[i], r, (unsigned)ed.doc.shape_count);
    }
    return 0;
}
