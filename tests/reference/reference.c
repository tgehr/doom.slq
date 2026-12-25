// SPDX-License-Identifier: GPL-2.0-or-later
//
// The original game logic, without screen, sound hardware or clock, as a reference.
//
// This links the Doom source as distributed with doomgeneric (Copyright (C)
// 1993-1996 id Software, Inc.; Copyright (C) 2005-2014 Simon Howard) and runs
// it on a list of commands, one per tic.  After every tic it describes the
// state of the game as a list of integers, the same list that src/trace.slq
// makes from the state of the port, and prints a digest of it, or the list.
//
// Usage: reference WAD NUMBERING EPISODE MAP SKILL COMMANDS [FIRST LAST [MOST]]
//
// All of Doom II, whose maps are called MAP01 and so on, is episode 1.
//
// COMMANDS has "forward side turn buttons" per line.  It can start with lines
// "special LINE NUMBER", which change the special of a line before the first
// tic.  If EPISODE is 0, the program starts with its title instead of a level,
// and each line of COMMANDS is an input word of the port: the keys that are held.
//
// If the environment variable NET is "PLAYERS SEAT DEATHMATCH OPTIONS MINUTES", this is a
// network game of so many players, and what comes out is what the computer of one of them
// shows, counted from 0.  The options are 1 for monsters that come back, 2 for fast ones and
// 4 for none, and a level of a deathmatch ends after so many minutes, unless that is 0.
// COMMANDS then has the commands of all of them in each line, or, if KEYS is set, their
// input words.  With those there is a process for each player, and they exchange their
// commands.  If the first of them types key number 128, which there is not, all go on with what
// they have saved in the first slot, as the original can only at the start of such a game.
// If the port has been built for SEVERAL players, the list says more about them.
//
// NUMBERING names the flats and textures in the order in which the generated
// module numbers them, and the messages for the player.
// With FIRST and LAST, the states of those tics are listed, at most MOST
// numbers of each.
//
// After the digest of a state comes one of what is on the screen.  With an EPISODE of 0 it
// takes in every frame that is shown while the screen melts.  If the environment variable SCREENS
// names a file, the screens of the tics from FIRST to LAST are written there, one byte per pixel.
//
// If the environment variable EYES names a file, nothing is played, and the screens are views at the beginning
// from places in the level, each of which has a line there: x, y, how far above the usual height, all 16.16,
// and angle.
//
// If VIEW_ONLY is defined, a screen is the view alone, in black.  This is for the original with a screen
// of another size, which it can only fill with that.

// The sound logic belongs to this file: what it does can be seen from here, and
// starting a sound or a level goes through the functions below first.
#define S_Start original_S_Start
#define S_StartSound original_S_StartSound
#include "s_sound.c"
#undef S_Start
#undef S_StartSound

#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include "d_event.h"
#include "d_loop.h"
#include "d_player.h"
#include "deh_main.h"
#include "doomdef.h"
#include "doomkeys.h"
#include "doomstat.h"
#include "g_game.h"
#include "hu_lib.h"
#include "hu_stuff.h"
#include "i_system.h"
#include "i_video.h"
#include "m_controls.h"
#include "m_argv.h"
#include "m_menu.h"
#include "m_random.h"
#include "p_local.h"
#include "p_setup.h"
#include "p_spec.h"
#include "r_local.h"
#include "sounds.h"
#include "st_stuff.h"
#include "v_video.h"
#include "w_wad.h"
#include "z_zone.h"

extern int numflats, numtextures, prndindex, rndindex;
extern gameaction_t gameaction;
extern void T_FireFlicker(fireflicker_t *flick);
extern int leveltime;
extern switchlist_t alphSwitchList[];
extern void P_Init(void);
extern void M_Init(void);
extern void D_Display(void);
extern gamestate_t wipegamestate;
extern int skytexture;
extern void D_StartTitle(void);
extern void D_DoAdvanceDemo(void);
extern void M_Ticker(void);
extern boolean chat_on, advancedemo, sendpause, messageNeedsInput, inhelpscreens, netdemo;
extern int messageToPrint, screenblocks, screenSize, detailLevel, mouseSensitivity, showMessages;
extern short itemOn;
extern int saveStringEnter, quickSaveSlot, usegamma;
extern char *savegamedir;
extern char *P_SaveGameFile(int slot);

// --- What doomgeneric asks of a platform.
void DG_Init(void) {}
void DG_DrawFrame(void) {}
static uint32_t clock_ms = 1; // waiting takes time, and every tic that is not over at once
void DG_SleepMs(uint32_t ms) { clock_ms += ms; }
uint32_t DG_GetTicksMs(void) { return clock_ms; }
int DG_GetKey(int *pressed, unsigned char *key) { (void)pressed; (void)key; return 0; }
void DG_SetWindowTitle(const char *title) { (void)title; }

// --- Numbering of flats and textures.
static int *flat_number, *texture_number; // by the original's number
static int flats_known, textures_known;
static char messages[120][60]; // what the player can read, from number 1 on
static int messages_known;

static void read_numbering(const char *path)
{
    FILE *file = fopen(path, "r");
    char kind, name[16];
    if (!file) I_Error("cannot read %s", path);
    flat_number = calloc(numflats, sizeof(int));
    texture_number = calloc(numtextures, sizeof(int));
    for (int i = 0; i < numflats; i++) flat_number[i] = 65535;
    for (int i = 0; i < numtextures; i++) texture_number[i] = 65535;
    while (fscanf(file, " %c %15s", &kind, name) == 2)
    {
        if (kind == 'F') flat_number[R_FlatNumForName(name)] = flats_known++;
        else if (kind == 'T') texture_number[R_TextureNumForName(name)] = textures_known++;
        else if (fscanf(file, " %59[^\n]", messages[++messages_known]) != 1) I_Error("bad message");
    }
    fclose(file);
}

// --- The sounds of a tic.
typedef struct { int id, x, y; } sound_t;
static sound_t sounds[256];
static int sound_count;

void S_StartSound(void *origin, int id)
{
    static mobj_t nowhere[MAXBUTTONS];
    mobj_t *from = origin; // sector origins start with a thinker, x and y as well
    // A button that pops back passes the address of a pointer in the list of
    // buttons as its origin.  What that means depends on the machine; on the
    // original's the position is next to (0, 0).
    if ((void *)buttonlist <= origin && origin < (void *)(buttonlist + MAXBUTTONS))
    {
        from = &nowhere[((char *)origin - (char *)buttonlist) / sizeof(buttonlist[0])];
    }
    if (sound_count < 256) sounds[sound_count++] = (sound_t){id, from ? from->x : 0, from ? from->y : 0};
    original_S_StartSound(from, id);
}

// --- The sound hardware: it plays 315 samples with every picture.
enum { TIC_SAMPLES = 315, RATE = 11025, HARDWARE = 8 };
static struct { int sound, volume, side, place; } playing[HARDWARE];
static byte *samples_of[NUMSFX];
static int length_of[NUMSFX];
static uint32_t noise; // a digest of all samples since the last tic

// I_SDL_PrecacheSounds, but for the rate: every sound is brought to 11025 a second.
static void prepare(int sound)
{
    if (samples_of[sound]) return;
    samples_of[sound] = calloc(1, 1);
    int lump = S_sfx[sound].lumpnum;
    if (lump < 0) return;
    byte *data = W_CacheLumpNum(lump, PU_STATIC);
    int size = W_LumpLength(lump);
    if (size < 8 || data[0] != 3 || data[1]) return;
    int rate = data[2] | data[3] << 8;
    unsigned length = data[4] | data[5] << 8 | data[6] << 16 | (unsigned)data[7] << 24;
    if (!rate || length > size - 8 || length <= 48) return;
    length -= 32;
    length_of[sound] = (long long)length * RATE / rate;
    samples_of[sound] = malloc(length_of[sound] + 1);
    for (int i = 0; i < length_of[sound]; i++)
    {
        int first = (long long)i * rate / RATE, last = (long long)(i + 1) * rate / RATE, sum = 0;
        if (last <= first) last = first + 1;
        for (int j = first; j < last; j++) sum += data[24 + j];
        samples_of[sound][i] = sum / (last - first);
    }
}

int __wrap_I_GetSfxLumpNum(sfxinfo_t *sound)
{
    char name[9];
    snprintf(name, sizeof(name), "ds%s", DEH_String((sound->link ? sound->link : sound)->name));
    return W_CheckNumForName(name);
}

int __wrap_I_StartSound(sfxinfo_t *sound, int channel, int volume, int side)
{
    int number = sound - S_sfx;
    prepare(number);
    if (!length_of[number]) return -1;
    playing[channel].sound = number;
    playing[channel].volume = volume;
    playing[channel].side = side;
    playing[channel].place = 0;
    return channel;
}
void __wrap_I_StopSound(int channel) { if (channel >= 0) playing[channel].sound = 0; }
boolean __wrap_I_SoundIsPlaying(int channel)
{
    return channel >= 0 && playing[channel].sound && playing[channel].place < length_of[playing[channel].sound];
}
void __wrap_I_UpdateSoundParams(int channel, int volume, int side)
{
    playing[channel].volume = volume;
    playing[channel].side = side;
}

// What SDL_mixer does with the volumes of I_SDL_UpdateSoundParams, in whole numbers.
static void play_samples(void)
{
    int sums[2 * TIC_SAMPLES] = {0};
    uint32_t value = 2166136261u;
    for (int i = 0; i < HARDWARE; i++) if (playing[i].sound)
    {
        int left = (254 - playing[i].side) * playing[i].volume / 127, right = playing[i].side * playing[i].volume / 127;
        for (int j = 0; j < TIC_SAMPLES && playing[i].place + j < length_of[playing[i].sound]; j++)
        {
            int sample = samples_of[playing[i].sound][playing[i].place + j] - 128;
            sums[2 * j] += sample * (left > 255 ? 255 : left);
            sums[2 * j + 1] += sample * (right > 255 ? 255 : right);
        }
        playing[i].place += TIC_SAMPLES;
    }
    for (int j = 0; j < 2 * TIC_SAMPLES; j++)
    {
        value = value * 257u + (uint32_t)(sums[j] > 32767 ? 32767 : sums[j] < -32768 ? -32768 : sums[j]) + 1u;
    }
    noise = noise * 16777619u + value + 1u;
}

// Fields that the original leaves as it finds them in memory are 0 here, and so is what follows, where it
// reads beyond the end of a patch.  What takes the pixels of a texture for the heads of posts goes farther,
// until something is an end; so that comes next.
void *__real_Z_Malloc(int size, int tag, void *user);
void *__wrap_Z_Malloc(int size, int tag, void *user)
{
    byte *block = memset(__real_Z_Malloc(size + 396, tag, user), 0, size + 128);
    memset(block + size + 128, 1, 4);
    memset(block + size + 132, 255, 264);
    return block;
}

// What refers to a thing that has been removed finds it as it was, until its memory is used for something
// else.  When that is depends on all that is in the memory, so here it does not happen before the level ends.
void __real_Z_Free(void *block);
void __wrap_Z_Free(void *block)
{
    if (((thinker_t *) block)->function.acv != (actionf_v)(-1)) __real_Z_Free(block);
}

// EV_BuildStairs is one that leaves fields: Chocolate Doom has found that
// things on the stairs are then hurt, but do not stop them for good.
int __real_EV_BuildStairs(line_t *line, stair_e type);
int __wrap_EV_BuildStairs(line_t *line, stair_e type)
{
    thinker_t *last = thinkercap.prev;
    int built = __real_EV_BuildStairs(line, type);
    for (thinker_t *each = last->next; each != &thinkercap; each = each->next) ((floormove_t *)each)->crush = 10;
    return built;
}

// Whoever opens a door by hand changes the direction of whatever moves the sector behind it.  On the
// machines of the time, where a pointer had 32 bits, that was another member of what is no door: the
// waiting time of a platform, the speed of a ceiling, and the special that a floor will give to its sector.
void __real_EV_VerticalDoor(line_t *line, mobj_t *thing);
void __wrap_EV_VerticalDoor(line_t *line, mobj_t *thing)
{
    sector_t *sector = line->sidenum[1] == -1 ? NULL : sides[line->sidenum[1]].sector;
    thinker_t *mover = sector ? sector->specialdata : NULL;
    int *member = NULL;
    if (mover)
    {
        actionf_p1 function = mover->function.acp1;
        if (function == (actionf_p1) T_PlatRaise) member = &((plat_t *) mover)->wait;
        if (function == (actionf_p1) T_MoveCeiling) member = &((ceiling_t *) mover)->speed;
        if (function == (actionf_p1) T_MoveFloor) member = &((floormove_t *) mover)->newspecial;
        for (int i = 0; i < MAXPLATS; i++) if ((void *) activeplats[i] == mover) member = &((plat_t *) mover)->wait;
        for (int i = 0; i < MAXCEILINGS; i++) if ((void *) activeceilings[i] == mover) member = &((ceiling_t *) mover)->speed;
    }
    if (member)
    {
        vldoor_t door = {0};
        door.thinker.function.acp1 = (actionf_p1) T_VerticalDoor;
        door.direction = *member;
        sector->specialdata = &door;
        __real_EV_VerticalDoor(line, thing);
        *member = door.direction;
        if (sector->specialdata == &door) sector->specialdata = mover;
    }
    else __real_EV_VerticalDoor(line, thing);
}

// Starting a level stops all sounds, also those that have just been started.
void S_Start(void)
{
    sound_count = 0;
    original_S_Start();
}

// Songs are played by tests/reference/music.c; here it is enough to know which one
// plays, and whether it waits.
static boolean song_waits;
void *__wrap_I_RegisterSong(void *data, int length) { (void)length; return data; }
void __wrap_I_PlaySong(void *song, boolean looping) { (void)song; (void)looping; song_waits = false; }
void __wrap_I_PauseSong(void) { song_waits = true; }
void __wrap_I_ResumeSong(void) { song_waits = false; }
static int song_number(void)
{
    int number = mus_playing ? mus_playing - S_music : 0;
    // The title of Doom has a version for this kind of sound card, which has no number of its own.
    return number == mus_introa ? mus_intro : number > mus_introa ? number - 1 : number;
}

// Whoever has hurt the player in the last level is not there any more.
static void remember_textures(void);
void __real_P_SetupLevel(int episode, int map, int playermask, skill_t skill);
void __wrap_P_SetupLevel(int episode, int map, int playermask, skill_t skill)
{
    __real_P_SetupLevel(episode, map, playermask, skill);
    for (int i = 0; i < MAXPLAYERS; i++) players[i].attacker = NULL;
    remember_textures();
}

// The original makes commands ahead of time while it draws; here they come from a
// list.
void __wrap_NetUpdate(void) {}

static int quit;
void __wrap_I_Quit(void) { quit = 1; }

// --- The message of a tic: one that waits, or else one that HU_Ticker has begun to show.
extern hu_stext_t w_message;
extern int message_counter;
static const char *message;
static int reader; // whose messages are shown, which stays so in the last tic of a demo
void __real_HU_Start(void);
void __wrap_HU_Start(void)
{
    reader = consoleplayer;
    __real_HU_Start();
}
void __real_HU_Ticker(void);
void __wrap_HU_Ticker(void)
{
    __real_HU_Ticker();
    message = players[reader].message;
    if (!message && message_counter == HU_MSGTIMEOUT) message = w_message.l[w_message.cl].l;
}

// --- The screen.
static uint32_t screen; // a digest of all since the last tic
static int palette;
static boolean melting; // let the screen melt

static boolean fresh; // draw the status bar anew, as when the screen melts
void __real_ST_Drawer(boolean fullscreen, boolean refresh);
void __wrap_ST_Drawer(boolean fullscreen, boolean refresh)
{
#ifndef VIEW_ONLY
    __real_ST_Drawer(fullscreen, refresh || fresh);
#endif
}

static void show(void)
{
    fresh = wipegamestate != gamestate;
    if (!melting) wipegamestate = gamestate;
    screen = noise = 0;
    D_Display();
}

#ifdef VIEW_ONLY
static byte shown[SCREENWIDTH * SCREENHEIGHT];
#else
#define shown I_VideoBuffer
#endif

// Where the original draws nothing, its screen shows what has been there before.  If it is about the view
// alone, that is black.
void __real_R_RenderPlayerView(player_t *player);
void __wrap_R_RenderPlayerView(player_t *player)
{
#ifdef VIEW_ONLY
    for (int y = 0; y < viewheight; y++) memset(I_VideoBuffer + (viewwindowy + y) * SCREENWIDTH + viewwindowx, 0, scaledviewwidth);
#endif
    __real_R_RenderPlayerView(player);
#ifdef VIEW_ONLY
    for (int y = 0; y < viewheight; y++)
    {
        int row = (viewwindowy + y) * SCREENWIDTH + viewwindowx;
        memcpy(shown + row, I_VideoBuffer + row, scaledviewwidth);
    }
#endif
}

void __wrap_I_SetPalette(byte *colors)
{
    byte *all = W_CacheLumpName("PLAYPAL", PU_CACHE);
    for (palette = 0; palette < 13 && memcmp(all + 768 * palette, colors, 768); palette++);
}

void __wrap_I_FinishUpdate(void)
{
    uint32_t value = 2166136261u + palette;
    for (int i = 0; i < SCREENWIDTH * SCREENHEIGHT; i++) value = value * 257u + shown[i] + 1u;
    screen = screen * 16777619u + value + 1u;
    play_samples();
}

// --- The state as a list.
static int32_t list[1 << 20];
static int length;
static void put(int32_t value) { list[length++] = value; }

static thinker_t *order[1 << 14];
static int order_count;

static boolean removed(thinker_t *thinker) { return thinker->function.acv == (actionf_v)(-1); }

// Position in the running order from 1 on, 0 for none, -1 for something removed.
static int32_t place(void *thinker)
{
    if (!thinker) return 0;
    for (int i = 0; i < order_count; i++) if (order[i] == thinker) return i + 1;
    return -1;
}

static int sector_number(sector_t *sector) { return sector - sectors; }

static boolean several; // whether the port has been built for more than one player

static short *first_upper, *first_middle, *first_lower;

static void remember_textures(void)
{
    free(first_upper); free(first_middle); free(first_lower);
    first_upper = malloc(numlines * sizeof(short));
    first_middle = malloc(numlines * sizeof(short));
    first_lower = malloc(numlines * sizeof(short));
    for (int i = 0; i < numlines; i++)
    {
        side_t *side = &sides[lines[i].sidenum[0]];
        first_upper[i] = side->toptexture;
        first_middle[i] = side->midtexture;
        first_lower[i] = side->bottomtexture;
    }
}

static void describe_player(player_t *player)
{
    put(player->playerstate); put(player->viewz); put(player->viewheight); put(player->deltaviewheight);
    put(player->bob); put(player->health); put(player->armorpoints); put(player->armortype);
    for (int i = 0; i < NUMPOWERS; i++) put(player->powers[i]);
    for (int i = 0; i < NUMCARDS; i++) put(player->cards[i] != 0);
    put(player->backpack != 0); put(player->readyweapon);
    put(player->pendingweapon == wp_nochange ? -1 : (int)player->pendingweapon);
    for (int i = 0; i < NUMWEAPONS; i++) put(player->weaponowned[i] != 0);
    for (int i = 0; i < NUMAMMO; i++) { put(player->ammo[i]); put(player->maxammo[i]); }
    put(player->attackdown != 0); put(player->usedown != 0); put(player->refire);
    put(player->killcount); put(player->itemcount); put(player->secretcount);
    put(player->damagecount); put(player->bonuscount); put(place(player->attacker));
    put(player->extralight); put(player->fixedcolormap);
    for (int i = 0; i < NUMPSPRITES; i++)
    {
        pspdef_t *sprite = &player->psprites[i];
        put(sprite->state ? sprite->state - states : 0);
        put(sprite->state ? sprite->tics : 0); put(sprite->state ? sprite->sx : 0); put(sprite->state ? sprite->sy : 0);
    }
    // Everybody's computer keeps in mind for himself whether he has been in the secret level.
    put(player->didsecret && player == &players[consoleplayer]);
    put(player->cheats);
}

static void describe_thinker(thinker_t *thinker)
{
    actionf_v run = thinker->function.acv;
    int start = length;
    put(0);
    if (run == (actionf_v)P_MobjThinker)
    {
        mobj_t *mobj = (mobj_t *)thinker;
        put(1);
        put(mobj->type); put(mobj->x); put(mobj->y); put(mobj->z); put(mobj->angle);
        put(mobj->momx); put(mobj->momy); put(mobj->momz); put(mobj->floorz); put(mobj->ceilingz);
        put(mobj->radius); put(mobj->height); put(mobj->state - states); put(mobj->tics); put(mobj->flags);
        put(mobj->health); put(mobj->movedir); put(mobj->movecount); put(place(mobj->target));
        put(mobj->reactiontime); put(mobj->threshold); put(mobj->lastlook);
        put(sector_number(mobj->subsector->sector));
        put((mobj->flags & MF_NOBLOCKMAP) ? 0 : place(mobj->bnext));
        put((mobj->flags & MF_NOSECTOR) ? 0 : place(mobj->snext));
        // Few have one.  An arch-vile keeps the address of its last fire, where something else can be by now.
        if (mobj->tracer && mobj->type != MT_VILE) put(place(mobj->tracer));
        if (several) put(mobj->player ? mobj->player - players + 1 : 0);
    }
    else if (run == (actionf_v)T_VerticalDoor)
    {
        vldoor_t *door = (vldoor_t *)thinker;
        put(2);
        put(sector_number(door->sector)); put(door->type); put(door->topheight); put(door->speed);
        put(door->direction); put(door->topwait); put(door->topcountdown);
    }
    else if (run == (actionf_v)T_MoveFloor)
    {
        floormove_t *floor = (floormove_t *)thinker;
        put(3);
        put(sector_number(floor->sector)); put(floor->type); put(floor->crush); put(floor->direction);
        put(floor->floordestheight); put(floor->speed);
        // Set only where they are used.
        put(floor->type == donutRaise || floor->type == lowerAndChange ? floor->newspecial : 0);
        put(floor->type == donutRaise || floor->type == lowerAndChange ? flat_number[floor->texture] : 0);
    }
    else if (run == (actionf_v)T_MoveCeiling)
    {
        ceiling_t *ceiling = (ceiling_t *)thinker;
        put(4);
        put(sector_number(ceiling->sector)); put(ceiling->type); put(ceiling->crush != 0);
        put(ceiling->direction); put(ceiling->bottomheight);
        put(ceiling->type == lowerToFloor || ceiling->type == lowerAndCrush ? 0 : ceiling->topheight);
        put(ceiling->speed); put(ceiling->tag);
    }
    else if (run == (actionf_v)T_PlatRaise)
    {
        plat_t *plat = (plat_t *)thinker;
        put(5);
        put(sector_number(plat->sector)); put(plat->type); put(plat->crush != 0); put(plat->status);
        put(plat->low); put(plat->high); put(plat->speed); put(plat->wait); put(plat->count); put(plat->tag);
    }
    else if (run == (actionf_v)T_FireFlicker)
    {
        fireflicker_t *light = (fireflicker_t *)thinker;
        put(6); put(sector_number(light->sector)); put(light->count); put(light->maxlight); put(light->minlight);
    }
    else if (run == (actionf_v)T_LightFlash)
    {
        lightflash_t *light = (lightflash_t *)thinker;
        put(7); put(sector_number(light->sector)); put(light->count); put(light->maxlight); put(light->minlight);
        put(light->maxtime); put(light->mintime);
    }
    else if (run == (actionf_v)T_StrobeFlash)
    {
        strobe_t *light = (strobe_t *)thinker;
        put(8); put(sector_number(light->sector)); put(light->count); put(light->maxlight); put(light->minlight);
        put(light->darktime); put(light->brighttime);
    }
    else if (run == (actionf_v)T_Glow)
    {
        glow_t *light = (glow_t *)thinker;
        put(9); put(sector_number(light->sector)); put(light->maxlight); put(light->minlight); put(light->direction);
    }
    else if (run == NULL)
    {
        // In stasis: a platform or a ceiling that waits to be started again.
        for (int i = 0; i < MAXPLATS; i++) if ((void *)activeplats[i] == (void *)thinker)
        {
            plat_t *plat = (plat_t *)thinker;
            put(-5);
            put(sector_number(plat->sector)); put(plat->type); put(plat->oldstatus);
        }
        for (int i = 0; i < MAXCEILINGS; i++) if ((void *)activeceilings[i] == (void *)thinker)
        {
            ceiling_t *ceiling = (ceiling_t *)thinker;
            put(-4);
            put(sector_number(ceiling->sector)); put(ceiling->type); put(ceiling->olddirection);
        }
    }
    list[start] = length - start - 1;
}

static void describe_level(void);

static void describe(void)
{
    boolean level = gamestate == GS_LEVEL;
    length = 0;
    put(gamestate); put(gameaction);
    // Doom II has no episodes, but skies that are not always those of their maps.
    put(!level ? 0 : gamemode == commercial ? texture_number[skytexture] : gameepisode); put(level ? gamemap : 0); put(level ? gameskill : 0); put(level ? leveltime : 0);
    put(prndindex); put(rndindex);
    put(menuactive); put(itemOn); put(saveStringEnter); put(quickSaveSlot); put(chat_on); put(messageToPrint); put(paused); put(usergame != 0); put(demoplayback); put(automapactive);
    put(showMessages); put(detailLevel); put(screenblocks); put(mouseSensitivity); put(sfxVolume); put(musicVolume); put(usegamma);
    put(song_number()); put(song_waits); put(mus_paused); put(quit);
    int number = 0;
    for (int i = 1; message && i <= messages_known; i++) if (!strcmp(messages[i], message)) number = i;
    put(message && !number ? -1 : number);
    put(noise);
    for (int i = 0; i < HARDWARE; i++)
    {
        boolean busy = channels[i].sfxinfo != NULL;
        put(busy ? playing[i].sound : 0); put(busy ? playing[i].volume : 0);
        put(busy ? playing[i].side : 0); put(busy ? playing[i].place : 0);
    }
    put(sound_count);
    for (int i = 0; i < sound_count; i++)
    {
        put(sounds[i].id); put(sounds[i].x); put(sounds[i].y);
    }
    if (level) describe_level();
}

static void describe_level(void)
{
    order_count = 0;
    for (thinker_t *each = thinkercap.next; each != &thinkercap; each = each->next)
    {
        if (!removed(each)) order[order_count++] = each;
    }
    if (!several) describe_player(&players[0]);
    else for (int i = 0; i < MAXPLAYERS; i++) if (playeringame[i])
    {
        put(i + 1);
        describe_player(&players[i]);
        for (int j = 0; j < MAXPLAYERS; j++) put(players[i].frags[j]);
    }
    put(order_count);
    for (int i = 0; i < order_count; i++) describe_thinker(order[i]);
    put(numsectors);
    for (int i = 0; i < numsectors; i++)
    {
        sector_t *sector = &sectors[i];
        put(sector->floorheight); put(sector->ceilingheight); put(sector->lightlevel);
        put(flat_number[sector->floorpic]); put(sector->special); put(place(sector->specialdata));
        put(place(sector->soundtarget));
    }
    put(numlines);
    for (int i = 0; i < numlines; i++)
    {
        side_t *side = &sides[lines[i].sidenum[0]];
        put(lines[i].special < 0 || lines[i].special > 141 ? 78 : lines[i].special); // those of other programs do nothing
        put((side->toptexture != first_upper[i]) + 2 * (side->midtexture != first_middle[i])
            + 4 * (side->bottomtexture != first_lower[i]) + 8 * !!(lines[i].flags & ML_MAPPED));
    }
    int busy = 0;
    for (int i = 0; i < MAXBUTTONS; i++) busy += buttonlist[i].btimer != 0;
    put(busy);
    for (int i = 0; i < MAXBUTTONS; i++) if (buttonlist[i].btimer)
    {
        put(i); put(buttonlist[i].line - lines); put(1 << buttonlist[i].where); put(buttonlist[i].btimer);
    }
}

static uint32_t digest(void)
{
    uint32_t value = 2166136261u;
    for (int i = 0; i < length; i++) value = value * 257u + (uint32_t)list[i] + 1u;
    return value;
}

// P_InitSwitchList stops at the first switch texture that a WAD lacks; the
// synthetic ones have few.  Keep those that exist, in their order.
static void keep_known_switches(void)
{
    int episode = gamemode == shareware ? 1 : gamemode == commercial ? 3 : 2, kept = 0, i;
    for (i = 0; alphSwitchList[i].episode; i++)
    {
        if (alphSwitchList[i].episode <= episode && R_CheckTextureNumForName(alphSwitchList[i].name1) >= 0
            && R_CheckTextureNumForName(alphSwitchList[i].name2) >= 0)
        {
            alphSwitchList[kept++] = alphSwitchList[i];
        }
    }
    alphSwitchList[kept] = alphSwitchList[i];
}

// --- Keys.
extern boolean gamekeydown[]; // of g_game.c: the keys that count for the player

// A key is typed; those from 1 to 10 are the digits from 0 to 9 together with Alt.  The
// result says whether something has used it.
static boolean type(int key)
{
    if (key <= 10)
    {
        event_t alt = {ev_keydown, KEY_RALT, 0}, digit = {ev_keydown, '0' - 1 + key, '0' - 1 + key};
        if (M_Responder(&digit)) return true;
        HU_Responder(&alt);
        boolean used = G_Responder(&digit) && !gamekeydown[digit.data1];
        gamekeydown[digit.data1] = false;
        alt.type = ev_keyup;
        HU_Responder(&alt);
        return used;
    }
    event_t event = {ev_keydown, key, key};
    if (M_Responder(&event)) return true;
    // The automap and the player do not know it by this name: what it is for them is
    // in other bits of the word.
    if (key != key_message_refresh) event.data1 = 1;
    gamekeydown[event.data1] = false;
    G_Responder(&event);
    boolean used = !gamekeydown[event.data1];
    gamekeydown[event.data1] = false;
    return used;
}

// A key goes down or up.  The menu and the rest know it by different names if
// it is a weapon key that works on the automap.  One that is used up is not noticed.
static boolean used_up;
static void press(int key, int map_key, boolean down)
{
    event_t event = {down ? ev_keydown : ev_keyup, key, key == KEY_PAUSE ? 0 : key};
    if (down && used_up) { gamekeydown[map_key] = false; return; }
    if (M_Responder(&event)) return;
    event.data1 = map_key;
    event.data2 = 0; // characters are only typed
    gamekeydown[map_key] = false;
    G_Responder(&event);
}

// The time that menus go by.
static void pass_tic(void)
{
    for (int now = I_GetTime(); I_GetTime() == now;) clock_ms++;
}

// If a key has been typed, that is what the cheats notice of a word, or else what goes down.
static boolean typed;
int __real_cht_CheckCheat(void *cheat, char key);
int __wrap_cht_CheckCheat(void *cheat, char key) { return typed ? 0 : __real_cht_CheckCheat(cheat, key); }

// The options as src/state.slq has them in a word.
static void set_options(int word)
{
    showMessages = word & 1;
    detailLevel = word >> 1 & 1;
    screenblocks = word >> 2 & 15;
    screenSize = screenblocks - 3;
    mouseSensitivity = word >> 6 & 15;
    sfxVolume = word >> 10 & 15;
    musicVolume = word >> 14 & 15;
    usegamma = word >> 18 & 7;
    R_SetViewSize(screenblocks, detailLevel);
    S_SetSfxVolume(sfxVolume * 8);
    S_SetMusicVolume(musicVolume * 8);
}

// The key that has been typed, then every key that has changed since the last word, in the order
// of the bits, and then the mouse, as I_GetEvent and I_ReadMouse of Chocolate Doom report it: first
// its buttons, and then how far it has moved.
static void press_keys(long long before, long long now)
{
    static const int keys[15] = {KEY_UPARROW, KEY_DOWNARROW, KEY_STRAFE_L, KEY_STRAFE_R, KEY_LEFTARROW, KEY_RIGHTARROW, KEY_FIRE, KEY_USE,
                                 KEY_RSHIFT, 0, 0, 0, KEY_ESCAPE, KEY_TAB, KEY_PAUSE};
    static int name; // of the weapon key that is down
    typed = false;
    used_up = now >> 54 & 255 && type(now >> 54 & 255);
    typed = now >> 54 & 255;
    for (int bit = 0; bit < 15; bit++)
    {
        if (bit == 9 && (before >> 9 & 7) != (now >> 9 & 7))
        {
            for (int down = 0; down < 2; down++)
            {
                int number = (down ? now : before) >> 9 & 7;
                if (!number) continue;
                if (down) name = automapactive && now >> 15 & 1 ? "fgmc=-0"[number - 1] : '0' + number;
                press('0' + number, name, down);
            }
        }
        if (bit >= 9 && bit < 12) continue;
        boolean down = now >> bit & 1;
        if ((before >> bit & 1) == down) continue;
        int key = keys[bit];
        if (key == KEY_FIRE && menuactive) key = messageToPrint && messageNeedsInput ? 'y' : KEY_ENTER;
        if (key == KEY_USE && menuactive) key = messageToPrint && messageNeedsInput ? 'n' : KEY_BACKSPACE;
        press(key, keys[bit], down);
    }
    if ((before ^ now) >> 48 & 1) press(key_strafe, key_strafe, now >> 48 & 1);
    if ((before ^ now) >> 52 & 1) press(KEY_F12, KEY_F12, now >> 52 & 1);
    int buttons = now >> 49 & 7;
    for (int motion = 0; motion < 2; motion++)
    {
        event_t used = {ev_mouse, buttons, motion ? (short)(now >> 16) : 0, motion ? (short)(now >> 32) : 0};
        if (motion ? !used.data2 && !used.data3 : (before >> 49 & 7) == buttons) continue;
        if (!M_Responder(&used)) G_Responder(&used);
    }
}

// --- Several players.
extern int timelimit; // of g_game.c
static int present = 1, seat; // of those of a network game, whose computer this is
static struct { pthread_barrier_t barrier; ticcmd_t commands[MAXPLAYERS]; } *shared; // by all of them

// One process for each player; the first one goes on as the one that is asked for.
static void meet(void)
{
    pthread_barrierattr_t among_processes;
    shared = mmap(NULL, sizeof(*shared), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    pthread_barrierattr_init(&among_processes);
    pthread_barrierattr_setpshared(&among_processes, PTHREAD_PROCESS_SHARED);
    pthread_barrier_init(&shared->barrier, &among_processes, present);
    for (int i = 0, wanted = seat; i < present; i++) if (i != wanted && !fork()) { seat = i; return; }
}
static void exchange(ticcmd_t *commands)
{
    shared->commands[seat] = commands[seat];
    pthread_barrier_wait(&shared->barrier);
    memcpy(commands, shared->commands, present * sizeof(ticcmd_t));
    pthread_barrier_wait(&shared->barrier);
}

// PlayerQuitGame of d_net.c.
static void leave(int player)
{
    static char text[] = "Player 1 left the game";
    if (!playeringame[player]) return;
    text[7] = '1' + player;
    playeringame[player] = false;
    players[consoleplayer].message = text;
}

// The view from places in a level at its beginning: from a list of x, y, how far above the usual height,
// all 16.16, and angle.
extern int fuzzpos;
static void draw_from(const char *name, FILE *out)
{
    FILE *list = fopen(name, "r");
    player_t *player = &players[displayplayer];
    int x, y, up, angle;
    R_SetViewSize(10, 0);
    R_ExecuteSetViewSize();
    P_UpdateSpecials(); // for what is animated
    while (list && fscanf(list, "%d %d %d %d", &x, &y, &up, &angle) == 4)
    {
        mobj_t *body = player->mo;
        body->x = x;
        body->y = y;
        body->angle = angle;
        body->subsector = R_PointInSubsector(x, y);
        player->viewz = body->subsector->sector->floorheight + VIEWHEIGHT + up;
        memset(I_VideoBuffer, 0, SCREENWIDTH * SCREENHEIGHT);
        fuzzpos = 0; // or the blur would go on from one to the next
        R_RenderPlayerView(player);
        fwrite(I_VideoBuffer, SCREENWIDTH, SCREENHEIGHT, out);
    }
    fclose(out);
}

int main(int argc, char **argv)
{
    static ticcmd_t commands[MAXPLAYERS];
    int first = 0, last = -1, most = 1 << 20, tic = 0, wanted;
    if (argc < 7) { fprintf(stderr, "usage: reference WAD NUMBERING EPISODE MAP SKILL COMMANDS [FIRST LAST [MOST]]\n"); return 2; }
    if (argc > 8) { first = atoi(argv[7]); last = atoi(argv[8]); }
    if (argc > 9) most = atoi(argv[9]);
    static char *enough[] = {"doom", "-mb", "256"}; // more memory than it has had, for the largest levels
    myargc = 3; myargv = enough;
    several = getenv("SEVERAL") && atoi(getenv("SEVERAL")) > 1;
    int against = 0, options = 0, minutes = 0;
    boolean net = getenv("NET") && sscanf(getenv("NET"), "%d %d %d %d %d", &present, &seat, &against, &options, &minutes) == 5;
    boolean keys = atoi(argv[3]) == 0 || getenv("KEYS");
    wanted = seat;
    if (net && keys) meet();
    // The original talks while it starts; the results go to the real output.
    FILE *out = seat == wanted ? fdopen(dup(1), "w") : fopen("/dev/null", "w");
    freopen("/dev/null", "w", stdout);
    FILE *screens = getenv("SCREENS") && seat == wanted ? fopen(getenv("SCREENS"), "wb") : NULL;

    Z_Init();
    V_Init();
    if (!W_AddFile(argv[1])) I_Error("cannot read %s", argv[1]);
    unsigned int own = numlumps;
#ifdef FEATURE_DEHACKED
    if (W_CheckNumForName("FREEDOOM") >= 0) DEH_LoadLumpByName("DEHACKED", false, true);
#endif
    for (char *each = getenv("ADDED") ? strtok(strdup(getenv("ADDED")), "\n") : NULL; each; each = strtok(NULL, "\n"))
        if (modifiedgame = true, !W_AddFile(each)) I_Error("cannot read %s", each);
    W_GenerateHashTable();
#ifdef FEATURE_DEHACKED
    if (getenv("PATCH")) DEH_LoadFile(getenv("PATCH"));
    for (unsigned int i = own; i < numlumps; i++) if (!strncmp(lumpinfo[i].name, "DEHACKED", 8)) DEH_LoadLump(i, false, false);
#endif
    gamemission = W_CheckNumForName("MAP01") < 0 ? doom : W_CheckNumForName("FREEDOOM") >= 0 ? doom2
        : W_CheckNumForName("REDTNT2") >= 0 ? pack_tnt : W_CheckNumForName("CAMO1") >= 0 ? pack_plut : doom2;
    gamemode = gamemission != doom ? commercial
        : W_CheckNumForName("E4M1") >= 0 ? retail : W_CheckNumForName("E3M1") >= 0 ? registered : shareware;
    gameversion = gamemode == retail ? exe_ultimate : gamemission > doom2 ? exe_final : exe_doom_1_9;
    I_VideoBuffer = Z_Malloc(SCREENWIDTH * SCREENHEIGHT, PU_STATIC, NULL);
    V_RestoreBuffer();
    R_Init();
    keep_known_switches();
    P_Init();
    netgame = netdemo = net; // nobody checks whether the games of the players are the same
    deathmatch = against;
    respawnparm = options & 1;
    fastparm = options >> 1 & 1;
    nomonsters = options >> 2 & 1;
    timelimit = minutes;
    for (int i = 0; i < present; i++) playeringame[i] = true;
    consoleplayer = displayplayer = seat;
    S_Init(sfxVolume * 8, musicVolume * 8);
    HU_Init();
    ST_Init();
    read_numbering(argv[2]);

    netcmds = commands;
    ticdup = 1;
    precache = false;
    // As in D_DoomMain.  The key for steps to the side is another one, since Alt counts for messages, too.
    for (int i = 0; i < MAXPLAYERS; i++) key_multi_msgplayer[i] = "gibr"[i];
    key_strafe = 129;
    // Next to the list of commands, one for each player.
    savegamedir = malloc(strlen(argv[6]) + 16);
    sprintf(savegamedir, "%.*s/%d/", (int)(strrchr(argv[6], '/') - argv[6]), argv[6], seat);
    mkdir(savegamedir, 0700);
    M_Init();
    melting = keys;
    if (atoi(argv[3]) == 0)
    {
        D_StartTitle();
        gamestate = GS_DEMOSCREEN; // which the first tic does, too
    }
    else
    {
        G_InitNew(atoi(argv[5]) - 1, atoi(argv[3]), atoi(argv[4]));
        wipegamestate = GS_LEVEL;
    }

    if (getenv("EYES") && screens) return draw_from(getenv("EYES"), screens), 0;
    FILE *script = fopen(argv[6], "r");
    int forward, side, turn, buttons, read;
    long long input = 0, before_input = 0;
    if (!script) I_Error("cannot read %s", argv[6]);
    while (fscanf(script, " special %d %d", &forward, &side) == 2) lines[forward].special = side;
    for (;;)
    {
        if (tic) show();
        describe();
        fprintf(out, "%d %u %u", tic, digest(), screen);
        if (screens && tic && first <= tic && tic <= last)
        {
            fwrite(shown, SCREENWIDTH, SCREENHEIGHT, screens);
        }
        if (first <= tic && tic <= last) for (int i = 0; i < length && i < most; i++) fprintf(out, " %d", list[i]);
        fprintf(out, "\n");
        boolean gone[MAXPLAYERS] = {false}, again = false;
        for (read = 0; read < present; read++)
        {
            long long word;
            if (keys)
            {
                if (fscanf(script, "%lld", &word) != 1) break;
                if (read == seat) input = word;
                if (!read) again = (word >> 54 & 255) == 128;
                gone[read] = word >> 53 & 1;
                continue;
            }
            if (fscanf(script, "%d %d %d %d", &forward, &side, &turn, &buttons) != 4) break;
            commands[read].forwardmove = forward;
            commands[read].sidemove = side;
            commands[read].angleturn = turn;
            commands[read].buttons = buttons;
        }
        if (read < present) break;
        pass_tic();
        sound_count = 0;
        message = NULL;
        quit = 0;
        if (again)
        {
            input = 0;
            G_LoadGame(P_SaveGameFile(0));
        }
        if (keys)
        {
            if (input >> 62 & 1) set_options(input & 0x1FFFFF);
            else
            {
                press_keys(before_input, input);
                before_input = input;
            }
            M_Ticker();
            G_BuildTiccmd(&commands[seat], 0);
            if (shared) exchange(commands);
        }
        for (int i = 0; i < present; i++) if (gone[i]) leave(i);
        if (advancedemo) D_DoAdvanceDemo();
        G_Ticker();
        S_UpdateSounds(players[consoleplayer].mo);
        gametic++;
        tic++;
    }
    fclose(out);
    if (screens) fclose(screens);
    return 0;
}
