// SPDX-License-Identifier: GPL-2.0-or-later
//
// The music of the original on an AdLib card, as a reference.
//
// This links the music driver of Chocolate Doom, which does what the DMX library
// of the original does (i_oplmusic.c, mus2mid.c and midifile.c, Copyright (C)
// 1993-1996 id Software, Inc.; Copyright (C) 2005-2014 Simon Howard), and the
// emulator of the chip there (opl3.c, Copyright (C) 2013-2020 Nuke.YKT and
// Copyright (C) 2026 Tony Gies).
//
// Usage: music GENMIDI SAMPLES COMMANDS SONG...
//
// COMMANDS has a line "TIC WHAT VALUE" for everything that happens at the start of
// a tic: "song N" plays the Nth song in a loop, "once N" only once, "volume V" sets
// the volume from 0 to 127, "pause 1" and "pause 0" stop and go on, and "end 0"
// ends the run.  After every tic this prints a digest of its samples, and with
// DUMP in the environment also writes the samples to that file.
//
// Time runs in ticks of 1/140 s, four to a tic, instead of microseconds.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "i_oplmusic.c"
#include "opl3.h"

int snd_samplerate = 49716;

// --- The timer: what is due at which tick.
enum { WAITING = 16 };
static struct { long tick; opl_callback_t callback; void *data; } queue[WAITING];
static int queued;
static long now;
static int paused;

void OPL_SetCallback(uint64_t us, opl_callback_t callback, void *data)
{
    if (queued == WAITING) abort();
    queue[queued].tick = now + (us * 140 + 999999) / 1000000;
    queue[queued].callback = callback;
    queue[queued++].data = data;
}
void OPL_ClearCallbacks(void) { queued = 0; }
void OPL_AdjustCallbacks(float value) { (void)value; }
void OPL_SetPaused(int value) { paused = value; }
void OPL_Lock(void) {}
void OPL_Unlock(void) {}
void OPL_SetSampleRate(unsigned int rate) { (void)rate; }
void OPL_Shutdown(void) {}

static void tick(void)
{
    for (int i = 0; i < queued;)
    {
        if (queue[i].tick > now) { i++; continue; }
        opl_callback_t callback = queue[i].callback;
        void *data = queue[i].data;
        memmove(&queue[i], &queue[i + 1], (--queued - i) * sizeof(queue[0]));
        callback(data);
        i = 0;
    }
    now++;
}

// --- The chip.
static opl3_chip chip;
static int let_go[9]; // keys that have gone up since the last sample

// All registers are written between two samples.  A real chip gets them one after
// the other, so that it sees a key which goes up and down again; here a key
// that does starts its note anew as well.
void OPL_WriteRegister(int reg, int value)
{
    OPL3_WriteReg(&chip, reg, value);
    if (reg >= 0xb0 && reg <= 0xb8)
    {
        if (!(value & 0x20)) let_go[reg - 0xb0] = 1;
        else if (let_go[reg - 0xb0])
        {
            for (int i = 0; i < 2; i++) chip.channel[reg - 0xb0].slotz[i]->eg_gen = 3; // released
            let_go[reg - 0xb0] = 0;
        }
    }
}

static int chip_sample(void)
{
    int16_t out[4];
    memset(let_go, 0, sizeof(let_go));
    OPL3_Generate4Ch(&chip, out);
    int sum = chip.mixbuff[1]; // all channels, none of them delayed
    return sum > 32767 ? 32767 : sum < -32768 ? -32768 : sum;
}

opl_init_result_t OPL_Init(unsigned int port) { (void)port; OPL3_Reset(&chip, 49716); return OPL_INIT_OPL2; }
void OPL_InitRegisters(int opl3) // of opl.c, for an OPL2
{
    (void)opl3;
    for (int r = OPL_REGS_LEVEL; r <= OPL_REGS_LEVEL + OPL_NUM_OPERATORS; r++) OPL_WriteRegister(r, 0x3f);
    for (int r = OPL_REGS_ATTACK; r <= OPL_REGS_WAVEFORM + OPL_NUM_OPERATORS; r++) OPL_WriteRegister(r, 0);
    for (int r = 1; r < OPL_REGS_LEVEL; r++) OPL_WriteRegister(r, 0);
    OPL_WriteRegister(OPL_REG_TIMER_CTRL, 0x60);
    OPL_WriteRegister(OPL_REG_TIMER_CTRL, 0x80);
    OPL_WriteRegister(OPL_REG_WAVEFORM_ENABLE, 0x20);
    OPL_WriteRegister(OPL_REG_FM_MODE, 0x40);
}

// --- What the driver needs of the rest of the game.
static byte *read_file(const char *name, int *size)
{
    FILE *file = fopen(name, "rb");
    if (!file) { fprintf(stderr, "cannot read %s\n", name); exit(1); }
    fseek(file, 0, SEEK_END);
    *size = ftell(file);
    rewind(file);
    byte *data = malloc(*size + 1);
    if (fread(data, 1, *size, file) != (size_t)*size) exit(1);
    fclose(file);
    return data;
}

static byte *genmidi;
void *W_CacheLumpName(const char *name, int tag) { (void)name; (void)tag; return genmidi; }
void W_ReleaseLumpName(const char *name) { (void)name; }
char *M_TempFile(const char *name)
{
    char *path = malloc(4096);
    snprintf(path, 4096, "%s/%s", getenv("TEMPORARY") ? getenv("TEMPORARY") : "/tmp", name);
    return path;
}
boolean M_WriteFile(const char *name, const void *data, int length)
{
    FILE *file = fopen(name, "wb");
    fwrite(data, 1, length, file);
    fclose(file);
    return true;
}
void *I_Realloc(void *data, size_t size) { return realloc(data, size); }
void *Z_Malloc(int size, int tag, void *user) { (void)tag; (void)user; return malloc(size); }
void Z_Free(void *data) { free(data); }
const char *DEH_String(const char *text) { return text; }
int M_remove(const char *name) { return remove(name); }
FILE *M_fopen(const char *name, const char *mode) { return fopen(name, mode); }
int M_snprintf(char *text, size_t size, const char *format, ...) { (void)text; (void)size; (void)format; return 0; }
boolean M_StringConcat(char *to, const char *from, size_t size) { (void)to; (void)from; (void)size; return true; }

int main(int argc, char **argv)
{
    int size, samples = atoi(argv[2]), at = 0, value, left = 0, last = 0;
    char what[16] = "";
    genmidi = read_file(argv[1], &size);
    FILE *script = fopen(argv[3], "r");
    FILE *dump = getenv("DUMP") ? fopen(getenv("DUMP"), "wb") : NULL;
    int16_t *out = calloc(samples, sizeof(*out));
    I_OPL_InitMusic();
    // The first two samples of the chip are unlike all others: let them pass.
    for (int i = 0; i < 2; i++) chip_sample();
    if (fscanf(script, "%d %15s %d", &at, what, &value) != 3) return 1;
    for (int tic = 0;; tic++)
    {
        while (tic == at)
        {
            if (!strcmp(what, "end")) return 0;
            if (!strcmp(what, "volume")) I_OPL_SetMusicVolume(value);
            if (!strcmp(what, "pause")) { if (value) I_OPL_PauseSong(); else I_OPL_ResumeSong(); }
            if (!strcmp(what, "song") || !strcmp(what, "once"))
            {
                byte *data = read_file(argv[4 + value], &size);
                if (num_tracks) I_OPL_StopSong();
                I_OPL_PlaySong(I_OPL_RegisterSong(data, size), !strcmp(what, "song"));
            }
            if (fscanf(script, "%d %15s %d", &at, what, &value) != 3) return 1;
        }
        // The chip makes 49716 samples a second.  In units of which it takes
        // 35 * samples to make one, a sample that comes out lasts 49716, and is
        // the mean of what the chip does in that time.
        uint32_t digest = 2166136261u;
        int ticks = 0;
        for (int i = 0; i < samples; i++)
        {
            for (; ticks < 4 && ticks * samples <= 4 * i; ticks++) if (!paused) tick();
            long sum = 0;
            for (int need = 49716, part; need; need -= part, left -= part)
            {
                if (!left)
                {
                    last = chip_sample();
                    left = 35 * samples;
                }
                part = left < need ? left : need;
                sum += (long)last * part;
            }
            out[i] = sum >= 0 ? sum / 49716 : -((-sum + 49715) / 49716);
            digest = digest * 257u + (uint32_t)(int32_t)out[i] + 1u;
        }
        printf("%u\n", digest);
        if (dump) fwrite(out, sizeof(*out), samples, dump);
    }
}
