#include <stdlib.h>
// The allocation-failure path exits before any pointer access.
int main(void) {
    int *p = malloc(4 * sizeof *p);
    if (p == NULL) {
        return 0;
    }
    // Four iterations initialize every element, including p[3] below.
    int i = 0;
    while (i < 4) {
        p[i] = i;
        i++;
    }
    int result = p[3]; // Keep the value in a local so it can be returned after free.
    free(p);
    return result;
}
