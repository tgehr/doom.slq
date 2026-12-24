// SPDX-License-Identifier: GPL-2.0-or-later
//
// What Chocolate Doom's option -merge makes of the directories of some WADs: its w_merge.c
// with what that needs around it.  Every argument is a file with the names of lumps, one in a
// line, and all but the first one are merged into that.  The output are the numbers of the lumps
// that are left, counted through all files.

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "doomtype.h"
#include "w_merge.h"
#include "w_wad.h"

#define MOST 100000

lumpinfo_t **lumpinfo;
unsigned int numlumps;
static int known;

void I_Error(const char *error, ...)
{
    va_list list;
    va_start(list, error);
    vfprintf(stderr, error, list);
    exit(1);
}
void *Z_Malloc(int size, int tag, void *user) { return malloc(size); }
void Z_Free(void *pointer) { free(pointer); }
boolean M_StringCopy(char *to, const char *from, size_t size) { strncpy(to, from, size); return true; }
void W_CloseFile(wad_file_t *file) {}

wad_file_t *W_AddFile(const char *name)
{
    static char open;
    char line[80];
    FILE *file = fopen(name, "r");
    if (!file) I_Error("cannot read %s", name);
    // The merge replaces this list with one of just that length.
    lumpinfo = realloc(lumpinfo, MOST * sizeof(lumpinfo_t *));
    while (fscanf(file, "%79s", line) == 1) {
        lumpinfo_t *lump = calloc(1, sizeof(lumpinfo_t));
        memcpy(lump->name, line, strnlen(line, 8));
        lump->position = known++;
        lumpinfo[numlumps++] = lump;
    }
    fclose(file);
    return (wad_file_t *)&open;
}

int main(int count, char **names)
{
    W_AddFile(names[1]);
    for (int k = 2; k < count; k++) W_MergeFile(names[k]);
    for (unsigned int k = 0; k < numlumps; k++) printf("%d\n", lumpinfo[k]->position);
    return 0;
}
