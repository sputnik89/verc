#include <stdlib.h>
// Free in a separate call so the trace shows the change crossing a call boundary.
void release(int *p) {
    free(p);
}
// The invalid read is reachable when malloc succeeds and read_after_release is 1.
int verify(int read_after_release) {
    int *original = malloc(sizeof *original);
    if (!original) { // Set aside the allocation-failure path.
        return 0;
    }
    *original = 42;
    int *alias = original; // Both pointers refer to the allocation release() frees.
    release(original);
    if (read_after_release == 1) {
        return *alias; // This alias still names the allocation that was freed.
    }
    return 0;
}
