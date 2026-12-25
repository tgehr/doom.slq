// SPDX-License-Identifier: GPL-2.0-or-later
//
// The rules of Boom, without screen, sound hardware or clock, as a reference.
//
// This links the source of PrBoom+ (Copyright (C) 1993-1996 id Software, Inc.;
// Copyright (C) 1999 id Software, Chi Hoang, Lee Killough, Jim Flynn, Rand
// Phares, Ty Halderman; Copyright (C) 1999-2006 Colin Phipps, Florian Schulze,
// Andrey Budko and others), which can keep to what Boom 2.02 does
// (compatibility level 9), and runs it on a list of commands, one per tic.
// After every tic it describes the state of the game as a list of integers, the
// same list that src/trace.slq makes from the state of the port, and prints a
// digest of it, or the list.
//
// Usage: boom WAD NUMBERING EPISODE MAP SKILL COMMANDS [FIRST LAST [MOST]]
//
// This is as for reference.c, and so are the environment variables ADDED, NET,
// PATCH, SEVERAL, SCREENS and EYES; but EPISODE cannot be 0.  PREDEFINED names
// prboom-plus.wad.  Only with DRAW, there is something on the screens: the view.

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "doomdef.h"
#include "doomstat.h"
#include "d_main.h"
#include "d_player.h"
#include "d_deh.h"
#include "e6y.h"
#include "g_game.h"
#include "hu_stuff.h"
#include "i_main.h"
#include "i_sound.h"
#include "i_system.h"
#include "i_video.h"
#include "lprintf.h"
#include "m_argv.h"
#include "m_menu.h"
#include "m_misc.h"
#include "m_random.h"
#include "p_enemy.h"
#include "p_map.h"
#include "p_mobj.h"
#include "p_saveg.h"
#include "p_setup.h"
#include "p_spec.h"
#include "p_tick.h"
#include "r_data.h"
#include "r_fps.h"
#include "r_main.h"
#include "r_sky.h"
#include "r_state.h"
#include "s_sound.h"
#include "sounds.h"
#include "st_stuff.h"
#include "v_video.h"
#include "w_wad.h"
#include "z_zone.h"

extern int numflats, numtextures;
extern int basetic;
extern dboolean netdemo, setsizeneeded;

static char **arguments;
static int argument_count;
static int first, last = -1, most = 1 << 20;

// --- What the source asks of a platform.  Nothing is shown or heard, and time stands still.
ticcmd_t netcmds[MAXPLAYERS][BACKUPTICS];
int maketic, ticdup = 1, solo_net;
int realtic_clock_rate = 100, renderW = 320, renderH = 200, process_priority, integer_scaling, exclusive_fullscreen;
int desired_fullscreen, use_fullscreen, render_vsync, render_screen_multiply = 1, gl_colorbuffer_bits, gl_depthbuffer_bits;
int endoom_mode, usejoystick, joyup, joydown, joyleft, joyright, vanilla_keymap, snd_pcspeaker, snd_samplecount, lowpass_filter;
int snd_card, mus_card, snd_samplerate = 11025;
int mus_fluidsynth_chorus, mus_fluidsynth_reverb, mus_fluidsynth_gain, mus_opl_gain, mus_portmidi_reset_delay, mus_portmidi_filter_sysex;
int mus_portmidi_reverb_level, mus_portmidi_chorus_level;
const char *snd_midiplayer = "", *snd_mididev = "", *snd_soundfont = "", *mus_portmidi_reset_type = "", *sdl_video_window_pos = "", *screen_resolution = "";
const char *screen_resolutions_list[] = {"640x480", NULL}, *midiplayers[] = {"", NULL};
dboolean window_focused = true;
SDL_Surface *screen;
dboolean realframe = true;

int I_GetTime_RealTime(void) { return gametic; }
int (*I_GetTime)(void) = I_GetTime_RealTime;
fixed_t I_GetTimeFrac(void) { return FRACUNIT; }
unsigned long I_GetRandomTimeSeed(void) { return 0; }
void I_uSleep(unsigned long time) { (void)time; }
void I_Init(void) {}
void I_Init2(void) {}
void I_StartTic(void) {}
void I_StartFrame(void) {}
void I_InitGraphics(void) {}
void I_UpdateVideoMode(void) {}
void I_UpdateRenderSize(void) {}
void I_UpdateNoBlit(void) {}
void I_FinishUpdate(void) {}
dboolean I_StartDisplay(void) { return true; }
void I_EndDisplay(void) {}
int I_ScreenShot(const char *name) { (void)name; return -1; }
unsigned char *I_GrabScreen(void) { return NULL; }
void I_AtExit(atexit_func_t function, dboolean always) { (void)function; (void)always; }
void I_SafeExit(int status) { fflush(stderr); _exit(status); }
const char *I_GetTempDir(void) { return "/tmp"; }
const char *I_DoomExeDir(void) { return "/nonexistent"; }
dboolean HasTrailingSlash(const char *name) { return name[strlen(name) - 1] == '/'; }
char *I_FindFile(const char *name, const char *extension)
{
    const char *path = !strcmp(name, "prboom-plus.wad") ? getenv("PREDEFINED") : name;
    (void)extension;
    return path && !access(path, F_OK) ? strdup(path) : NULL;
}
const char *I_FindFile2(const char *name, const char *extension) { return I_FindFile(name, extension); }
int I_Filelength(int handle)
{
    off_t here = lseek(handle, 0, SEEK_CUR), length = lseek(handle, 0, SEEK_END);
    lseek(handle, here, SEEK_SET);
    return length;
}
void I_Read(int handle, void *buffer, size_t size)
{
    for (ssize_t done; size && (done = read(handle, buffer, size)) > 0; size -= done) buffer = (char *)buffer + done;
    if (size) I_Error("a file is too short");
}
void I_InitSound(void) {}
void I_SetChannels(void) {}
void I_SetSoundCap(void) {}
unsigned char *I_GrabSound(int length) { (void)length; return NULL; }
int I_GetSfxLumpNum(sfxinfo_t *sound)
{
    char name[9];
    snprintf(name, sizeof(name), "ds%s", (sound->link ? sound->link : sound)->name);
    return W_CheckNumForName(name);
}
int I_StartSound(int id, int channel, int volume, int side, int pitch, int priority) { return -1; }
void I_StopSound(int handle) { (void)handle; }
dboolean I_SoundIsPlaying(int handle) { (void)handle; return false; }
dboolean I_AnySoundStillPlaying(void) { return false; }
void I_UpdateSoundParams(int handle, int volume, int side, int pitch) {}
void PCSound_Init(void) {}
int I_RegisterSong(const void *data, size_t length) { (void)data; (void)length; return 0; }
int I_RegisterMusic(const char *name, musicinfo_t *music) { (void)name; (void)music; return 1; }
void I_PlaySong(int song, int looping) { (void)song; (void)looping; }
void I_PauseSong(int song) { (void)song; }
void I_ResumeSong(int song) { (void)song; }
void I_StopSong(int song) { (void)song; }
void I_UnRegisterSong(int song) { (void)song; }
void I_SetMusicVolume(int volume) { (void)volume; }
void M_ChangeMIDIPlayer(void) {}
void I_SetPalette(int palette) { (void)palette; }
void D_BuildNewTiccmds(void) {}
static void set_up_net_game(int several);
void D_InitNetGame(void) { set_up_net_game(0); }

// The screen has a byte per pixel, as the original's.
void I_InitScreenResolution(void)
{
    desired_screenwidth = SCREENWIDTH = 320;
    desired_screenheight = SCREENHEIGHT = 200;
    SCREENPITCH = 320;
    V_InitMode(VID_MODE8);
    SetRatio(SCREENWIDTH, SCREENHEIGHT);
    V_FreeScreens();
    for (int i = 0; i < NUM_SCREENS; i++)
    {
        screens[i].width = SCREENWIDTH;
        screens[i].height = SCREENHEIGHT;
        screens[i].byte_pitch = SCREENPITCH;
        screens[i].short_pitch = SCREENPITCH / 2;
        screens[i].int_pitch = SCREENPITCH / 4;
    }
    V_AllocScreens();
    R_InitMeltRes();
    R_InitSpritesRes();
    R_InitBuffersRes();
    R_InitPlanesRes();
    R_InitVisplanesRes();
    R_InitBuffer(SCREENWIDTH, SCREENHEIGHT);
}

// --- Numbering of flats and textures.
static int *flat_number, *texture_number; // by the number that they have there
static int flats_known, textures_known;
static char messages[200][60]; // what the player can read, from number 1 on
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

void __wrap_S_StartSound(void *origin, int id)
{
    if (!(id & ~PICKUP_SOUND)) return; // which a patch can ask for, and what comes with sound would end there
    mobj_t *from = origin; // sector origins start with a thinker, x and y as well
    // A button that pops back passes the address of a pointer in the list of buttons, as the original does.
    if ((void *)buttonlist <= origin && origin < (void *)(buttonlist + MAXBUTTONS)) from = NULL;
    // Buttons are heard where their lines are, but in Boom they were in the middle of the sector in front, as in the original.
    for (int i = 0; i < numlines; i++) if (origin == (void *)&lines[i].soundorg) from = (mobj_t *)&lines[i].frontsector->soundorg;
    if (sound_count < 256) sounds[sound_count++] = (sound_t){id & ~PICKUP_SOUND, from ? from->x : 0, from ? from->y : 0};
}

// --- The state as a list.
static int32_t list[1 << 21];
static int length;
static void put(int32_t value) { list[length++] = value; }

static thinker_t *order[1 << 15];
static int order_count;

static dboolean removed(thinker_t *thinker) { return thinker->function == P_RemoveThinkerDelayed; }

// Position in the running order from 1 on, 0 for none, -1 for something removed.
static int32_t place(void *thinker)
{
    if (!thinker) return 0;
    for (int i = 0; i < order_count; i++) if (order[i] == thinker) return i + 1;
    return -1;
}

static int sector_number(sector_t *sector) { return sector - sectors; }

static dboolean several; // whether the port has been built for more than one player

static short *first_upper, *first_middle, *first_lower;

void __real_P_SetupLevel(int episode, int map, int playermask, skill_t skill);
void __wrap_P_SetupLevel(int episode, int map, int playermask, skill_t skill)
{
    __real_P_SetupLevel(episode, map, playermask, skill);
    for (int i = 0; i < MAXPLAYERS; i++) players[i].attacker = NULL;
    free(first_upper); free(first_middle); free(first_lower);
    first_upper = malloc(numlines * sizeof(short));
    first_middle = malloc(numlines * sizeof(short));
    first_lower = malloc(numlines * sizeof(short));
    for (int i = 0; i < numlines; i++) if (lines[i].sidenum[0] != NO_INDEX)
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
    put(player->didsecret && player == &players[consoleplayer]);
    put(player->cheats);
}

// The kinds of floors, ceilings and what pushes, by their numbers there, as src/trace.slq has them.
static const int floors[] = {0, 1, 2, 3, 4, 13, -1, -1, 5, 6, 7, -1, 8, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19};
static const int ceilings[] = {0, 1, 6, 7, 2, 3, 4, 5, 8, 9, 10, 11, 12, 13};
static const int pushers[] = {5, 5, 6, 7};

static void describe_thinker(thinker_t *thinker)
{
    void *run = thinker->function;
    int start = length;
    put(0);
    if (run == P_MobjThinker)
    {
        mobj_t *mobj = (mobj_t *)thinker;
        put(1);
        put(mobj->type); put(mobj->x); put(mobj->y); put(mobj->z); put(mobj->angle);
        put(mobj->momx); put(mobj->momy); put(mobj->momz); put(mobj->floorz); put(mobj->ceilingz);
        put(mobj->radius); put(mobj->height); put(mobj->state - states); put(mobj->tics); put((int32_t)(mobj->flags & 0x0FFFFFFF));
        put(mobj->health); put(mobj->movedir); put(mobj->movecount); put(place(mobj->target));
        put(mobj->reactiontime); put(mobj->threshold); put(mobj->lastlook);
        put(sector_number(mobj->subsector->sector));
        put((mobj->flags & MF_NOBLOCKMAP) ? 0 : place(mobj->bnext));
        put((mobj->flags & MF_NOSECTOR) ? 0 : place(mobj->snext));
        put(mobj->friction); put(mobj->movefactor); put(place(mobj->lastenemy));
        // The sectors that it touches, in their order, as a digest.
        uint32_t touched = 2166136261u;
        for (msecnode_t *node = mobj->touching_sectorlist; node; node = node->m_tnext) touched = touched * 257u + sector_number(node->m_sector) + 1u;
        put(touched);
        // Few have one.  An arch-vile keeps the address of its last fire, where something else can be by now.
        if (mobj->tracer && mobj->type != MT_VILE) put(place(mobj->tracer));
        if (several) put(mobj->player ? mobj->player - players + 1 : 0);
    }
    else if (run == T_VerticalDoor)
    {
        vldoor_t *door = (vldoor_t *)thinker;
        put(2);
        put(sector_number(door->sector)); put(door->type); put(door->topheight); put(door->speed);
        put(door->direction); put(door->topwait); put(door->topcountdown);
        put(door->lighttag ? door->line - lines + 1 : 0);
    }
    else if (run == T_MoveFloor)
    {
        floormove_t *floor = (floormove_t *)thinker;
        dboolean changes = floor->type == donutRaise || floor->type == lowerAndChange || (genFloorChg0 <= floor->type && floor->type <= genFloorChgT) || floor->type == genFloorChg;
        put(3);
        put(sector_number(floor->sector)); put(floors[floor->type]); put(floor->crush != 0); put(floor->direction);
        put(floor->floordestheight); put(floor->speed);
        // Set only where they are used.
        put(changes ? floor->newspecial : 0); put(changes ? flat_number[floor->texture] : 0);
    }
    else if (run == T_MoveCeiling)
    {
        ceiling_t *ceiling = (ceiling_t *)thinker;
        dboolean changes = ceiling->type == genCeilingChg || ceiling->type == genCeilingChg0 || ceiling->type == genCeilingChgT;
        put(4);
        put(sector_number(ceiling->sector)); put(ceilings[ceiling->type]); put(ceiling->crush != 0);
        put(ceiling->direction); put(ceiling->bottomheight); put(ceiling->topheight);
        put(ceiling->speed); put(ceiling->oldspeed); put(ceiling->tag);
        put(changes ? ceiling->newspecial : 0); put(changes ? flat_number[ceiling->texture] : 0);
    }
    else if (run == T_PlatRaise)
    {
        plat_t *plat = (plat_t *)thinker;
        put(5);
        put(sector_number(plat->sector)); put(plat->type); put(plat->crush != 0); put(plat->status);
        put(plat->low); put(plat->high); put(plat->speed); put(plat->wait); put(plat->count); put(plat->tag);
        put(plat->status == in_stasis ? plat->oldstatus : 0);
    }
    else if (run == T_FireFlicker)
    {
        fireflicker_t *light = (fireflicker_t *)thinker;
        put(6); put(sector_number(light->sector)); put(light->count); put(light->maxlight); put(light->minlight);
    }
    else if (run == T_LightFlash)
    {
        lightflash_t *light = (lightflash_t *)thinker;
        put(7); put(sector_number(light->sector)); put(light->count); put(light->maxlight); put(light->minlight);
        put(light->maxtime); put(light->mintime);
    }
    else if (run == T_StrobeFlash)
    {
        strobe_t *light = (strobe_t *)thinker;
        put(8); put(sector_number(light->sector)); put(light->count); put(light->maxlight); put(light->minlight);
        put(light->darktime); put(light->brighttime);
    }
    else if (run == T_Glow)
    {
        glow_t *light = (glow_t *)thinker;
        put(9); put(sector_number(light->sector)); put(light->maxlight); put(light->minlight); put(light->direction);
    }
    else if (run == T_MoveElevator)
    {
        elevator_t *elevator = (elevator_t *)thinker;
        put(10); put(sector_number(elevator->sector)); put(elevator->type); put(elevator->direction);
        put(elevator->floordestheight); put(elevator->ceilingdestheight); put(elevator->speed);
    }
    else if (run == T_Scroll)
    {
        scroll_t *scroll = (scroll_t *)thinker;
        put(11); put(scroll->type); put(scroll->dx); put(scroll->dy); put(scroll->control == -1 ? 0 : scroll->last_height);
        put(scroll->vdx); put(scroll->vdy); put(scroll->accel);
    }
    else if (run == T_Friction)
    {
        friction_t *friction = (friction_t *)thinker;
        put(12); put(friction->friction); put(friction->movefactor); put(friction->affectee);
    }
    else if (run == T_Pusher)
    {
        pusher_t *pusher = (pusher_t *)thinker;
        put(13); put(pushers[pusher->type]); put(pusher->x_mag); put(pusher->y_mag); put(pusher->affectee); put(place(pusher->source));
    }
    else if (run == NULL)
    {
        // In stasis: a platform or a ceiling that waits to be started again.
        for (platlist_t *each = activeplats; each; each = each->next) if ((void *)each->plat == (void *)thinker)
        {
            put(-5); put(sector_number(each->plat->sector)); put(each->plat->type); put(each->plat->oldstatus);
        }
        for (ceilinglist_t *each = activeceilings; each; each = each->next) if ((void *)each->ceiling == (void *)thinker)
        {
            put(-4); put(sector_number(each->ceiling->sector)); put(ceilings[each->ceiling->type]); put(each->ceiling->olddirection);
        }
    }
    list[start] = length - start - 1;
}

static const char *message;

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
        put(flat_number[sector->floorpic]); put(sector->special); put(place(sector->floordata));
        put(place(sector->soundtarget));
        put(flat_number[sector->ceilingpic]); put(place(sector->ceilingdata)); put(sector->stairlock);
        put(sector->floor_xoffs); put(sector->floor_yoffs); put(sector->ceiling_xoffs); put(sector->ceiling_yoffs);
    }
    put(numlines);
    for (int i = 0; i < numlines; i++)
    {
        side_t *side = &sides[lines[i].sidenum[0]];
        put((unsigned short)lines[i].special);
        put((side->toptexture != first_upper[i]) + 2 * (side->midtexture != first_middle[i])
            + 4 * (side->bottomtexture != first_lower[i]));
        put(side->textureoffset); put(side->rowoffset);
    }
    int busy = 0;
    for (int i = 0; i < MAXBUTTONS; i++) busy += buttonlist[i].btimer != 0;
    put(busy);
    for (int i = 0; i < MAXBUTTONS; i++) if (buttonlist[i].btimer)
    {
        put(i); put(buttonlist[i].line - lines); put(1 << buttonlist[i].where); put(buttonlist[i].btimer);
    }
}

static void describe(void)
{
    dboolean level = gamestate == GS_LEVEL;
    uint32_t seeds = 2166136261u;
    int number = 0;
    length = 0;
    put(gamestate); put(gameaction);
    put(!level ? 0 : gamemode == commercial ? texture_number[skytexture] : gameepisode); put(level ? gamemap : 0); put(level ? gameskill : 0);
    put(level ? leveltime : 0);
    // Those for what does not matter to the game are different here.
    for (int i = 0; i < NUMPRCLASS; i++) seeds = seeds * 257u + (i == pr_misc ? 0 : rng.seed[i]) + 1u;
    put(rng.seed[pr_all_in_one]); put(seeds);
    for (int i = 1; message && i <= messages_known; i++) if (!strcmp(messages[i], message)) number = i;
    put(message && !number ? -1 : number);
    put(sound_count);
    for (int i = 0; i < sound_count; i++)
    {
        put(sounds[i].id); put(sounds[i].x); put(sounds[i].y);
    }
    if (level) describe_level();
}

static uint32_t digest(void)
{
    uint32_t value = 2166136261u;
    for (int i = 0; i < length; i++) value = value * 257u + (uint32_t)list[i] + 1u;
    return value;
}

// --- The program.  It starts as always, but for its loop.
extern default_t defaults[];
static int present = 1, seat;
static void set_up_net_game(int now)
{
    int against = 0, options = 0;
    if (getenv("NET")) sscanf(getenv("NET"), "%d %d %d %d", &present, &seat, &against, &options);
    for (int i = 0; i < present; i++) playeringame[i] = true;
    consoleplayer = displayplayer = seat;
    netgame = netdemo = getenv("NET") != NULL;
    deathmatch = against;
    clrespawnparm = respawnparm = options & 1;
    clfastparm = fastparm = options >> 1 & 1;
    clnomonsters = nomonsters = options >> 2 & 1;
}

// The view from places in a level at its beginning: from a list of x, y, how far above the usual height,
// all 16.16, and angle.
static void draw_from(const char *name, FILE *out)
{
    FILE *list = fopen(name, "r");
    player_t *player = &players[displayplayer];
    int x, y, up, angle;
    if (setsizeneeded) R_ExecuteSetViewSize();
    P_UpdateSpecials(); // for what is animated
    while (list && fscanf(list, "%d %d %d %d", &x, &y, &up, &angle) == 4)
    {
        mobj_t *body = player->mo;
        body->x = body->PrevX = x;
        body->y = body->PrevY = y;
        body->angle = angle;
        body->subsector = R_PointInSubsector(x, y);
        player->viewz = player->prev_viewz = body->subsector->sector->floorheight + VIEWHEIGHT + up;
        memset(screens[0].data, 0, SCREENWIDTH * SCREENHEIGHT);
        gametic++; // it remembers for a tic which lines are closed
        R_InterpolateView(player, FRACUNIT);
        R_RenderPlayerView(player);
        fwrite(screens[0].data, SCREENWIDTH, SCREENHEIGHT, out);
    }
    fclose(out);
    _exit(0);
}

void TryRunTics(void)
{
    static FILE *out, *screens_file, *script;
    int tic = 0, read;
    FILE *result = fdopen(3, "w");
    setvbuf(result, NULL, _IOLBF, 1 << 16); // so that it is there even if this ends early
    out = result;
    several = getenv("SEVERAL") && atoi(getenv("SEVERAL")) > 1;
    screens_file = getenv("SCREENS") ? fopen(getenv("SCREENS"), "wb") : NULL;
    read_numbering(arguments[2]);
    hudadd_secretarea = 0; // there was no message about that
    R_SetViewSize(getenv("DRAW") ? 10 : 9);
    script = fopen(arguments[6], "r");
    if (!script) I_Error("cannot read %s", arguments[6]);
    if (getenv("DEMO"))
    {
        G_DeferedPlayDemo(getenv("DEMO"));
        singledemo = true;
        G_DoPlayDemo();
        gameaction = ga_nothing;
    }
    else
    {
        G_ReloadDefaults();
        set_up_net_game(1);
        G_InitNew(atoi(arguments[5]) - 1, atoi(arguments[3]), atoi(arguments[4]));
    }
    if (getenv("EYES")) draw_from(getenv("EYES"), screens_file);
    int forward, side, turn, buttons;
    while (fscanf(script, " special %d %d", &forward, &side) == 2) lines[forward].special = side;
    for (;;)
    {
        describe();
        fprintf(out, "%d %u %u", tic, digest(), 0);
        if (screens_file && tic && first <= tic && tic <= last) fwrite(screens[0].data, SCREENWIDTH, SCREENHEIGHT, screens_file);
        if (first <= tic && tic <= last) for (int i = 0; i < length && i < most; i++) fprintf(out, " %d", list[i]);
        fprintf(out, "\n");
        for (read = 0; read < present; read++)
        {
            if (fscanf(script, "%d %d %d %d", &forward, &side, &turn, &buttons) != 4) break;
            ticcmd_t *command = &netcmds[read][gametic % BACKUPTICS];
            memset(command, 0, sizeof(*command));
            command->forwardmove = forward;
            command->sidemove = side;
            command->angleturn = turn;
            command->buttons = buttons;
        }
        if (read < present) break;
        sound_count = 0;
        message = NULL;
        G_Ticker();
        if (players[displayplayer].mo) S_UpdateSounds(players[displayplayer].mo);
        gametic++;
        maketic++;
        tic++;
        // PrBoom+ draws from where it is more exactly than Boom, so what is on the map, too, is not compared.
        if (getenv("DRAW") && gamestate == GS_LEVEL)
        {
            if (setsizeneeded) R_ExecuteSetViewSize();
            R_InterpolateView(&players[displayplayer], FRACUNIT);
            R_RenderPlayerView(&players[displayplayer]);
        }
    }
    fclose(out);
    if (screens_file) fclose(screens_file);
    _exit(0);
}

// It wants to show some sprites on the screen, which not every WAD has.
int __real_R_SetSpriteByIndex(patchnum_t *patch, spritenum_t item);
int __wrap_R_SetSpriteByIndex(patchnum_t *patch, spritenum_t item)
{
    return item < NUMSPRITES && sprites[item].spriteframes ? __real_R_SetSpriteByIndex(patch, item) : false;
}

// What has been removed keeps its memory, since a player who has been hurt by it still looks there.
void __real_Z_Free(void *block);
void __wrap_Z_Free(void *block)
{
    if (block && ((thinker_t *)block)->function != P_RemoveThinkerDelayed) __real_Z_Free(block);
}

void __real_HU_Ticker(void);
void __wrap_HU_Ticker(void)
{
    message = players[consoleplayer].message;
    __real_HU_Ticker();
}

int main(int argc, char **argv)
{
    static char *given[64] = {"boom", "-iwad", NULL, "-complevel", "9", "-nosound", "-nodraw", "-noload", "-config", "/dev/null", "-noautoload"};
    if (argc < 7) { fprintf(stderr, "usage: boom WAD NUMBERING EPISODE MAP SKILL COMMANDS [FIRST LAST [MOST]]\n"); return 2; }
    argument_count = argc;
    arguments = argv;
    if (argc > 8) { first = atoi(argv[7]); last = atoi(argv[8]); }
    if (argc > 9) most = atoi(argv[9]);
    given[2] = argv[1];
    myargc = 11;
    char *added = getenv("ADDED");
    if (added && *added)
    {
        given[myargc++] = "-file";
        for (char *each = strtok(strdup(added), "\n"); each; each = strtok(NULL, "\n")) given[myargc++] = each;
    }
    // How many minutes a level lasts is the last one of the rules.
    char *minutes = getenv("NET") ? strrchr(getenv("NET"), ' ') : NULL;
    if (minutes && atoi(minutes))
    {
        given[myargc++] = "-timer";
        given[myargc++] = minutes + 1;
    }
    if (getenv("PATCH"))
    {
        given[myargc++] = "-deh";
        given[myargc++] = getenv("PATCH");
    }
    myargv = (const char **)given;
    // The program talks while it starts; the results go to the real output.
    dup2(1, 3);
    if (!getenv("TALK")) freopen("/dev/null", "w", stdout);
    // As many levels of light as Boom has, not twice as many.
    default_t *option = defaults;
    while (strcmp(option->name, "render_doom_lightmaps")) option++;
    option->defaultvalue.i = 1;
    M_LoadDefaults();
    Z_Init();
    D_DoomMain();
    return 1;
}
