// SPDX-License-Identifier: GPL-2.0-or-later
//
// The original game logic, without screen, sound or clock, as a reference.
//
// This links the Doom source as distributed with doomgeneric (Copyright (C)
// 1993-1996 id Software, Inc.; Copyright (C) 2005-2014 Simon Howard) and runs
// it on a list of commands, one per tic.  After every tic it describes the
// state of the game as a list of integers, the same list that src/trace.slq
// makes from the state of the port, and prints a digest of it, or the list.
//
// Usage: reference WAD NUMBERING EPISODE MAP SKILL COMMANDS [FIRST LAST [MOST]]
//
// COMMANDS can start with lines "special LINE NUMBER", which change the special
// of a line before the first tic.
//
// NUMBERING names the flats and textures in the order in which the generated
// module numbers them, and the messages for the player.  COMMANDS has "forward side turn buttons" per line.
// With FIRST and LAST, the states of those tics are listed, at most MOST
// numbers of each.
//
// After the digest of a state comes one of what is on the screen, without the
// view itself: that is a pattern here, with the weapon in front of it.  If the
// environment variable SCREENS names a file, the screens of the tics from FIRST
// to LAST are written there, one byte per pixel.

#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "d_loop.h"
#include "d_player.h"
#include "deh_main.h"
#include "doomdef.h"
#include "doomstat.h"
#include "g_game.h"
#include "hu_stuff.h"
#include "i_system.h"
#include "i_video.h"
#include "m_argv.h"
#include "m_menu.h"
#include "m_random.h"
#include "p_local.h"
#include "p_setup.h"
#include "p_spec.h"
#include "r_local.h"
#include "s_sound.h"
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
extern void R_SetupFrame(player_t *player);
extern void R_DrawPlayerSprites(void);
extern gamestate_t wipegamestate;

// --- What doomgeneric asks of a platform.
void DG_Init(void) {}
void DG_DrawFrame(void) {}
void DG_SleepMs(uint32_t ms) { (void)ms; }
uint32_t DG_GetTicksMs(void) { return 0; }
int DG_GetKey(int *pressed, unsigned char *key) { (void)pressed; (void)key; return 0; }
void DG_SetWindowTitle(const char *title) { (void)title; }

// --- Numbering of flats and textures.
static int *flat_number, *texture_number; // by the original's number
static int flats_known, textures_known;
static char messages[100][60]; // what the player can read, from number 1 on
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
    mobj_t *from = origin; // sector origins start with a thinker, x and y as well
    if (sound_count == 256) return;
    // A button that pops back passes the address of a pointer in the list of
    // buttons as its origin.  What that means depends on the machine; on the
    // original's the position is next to (0, 0).
    if ((void *)buttonlist <= origin && origin < (void *)(buttonlist + MAXBUTTONS)) from = NULL;
    sounds[sound_count++] = (sound_t){id, from ? from->x : 0, from ? from->y : 0};
}

// Fields that the original leaves as it finds them in memory are 0 here.
void *__real_Z_Malloc(int size, int tag, void *user);
void *__wrap_Z_Malloc(int size, int tag, void *user)
{
    return memset(__real_Z_Malloc(size, tag, user), 0, size);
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

// Starting a level stops all sounds and starts its music, which a synthetic
// WAD does not have.
void __wrap_S_Start(void) {}

// --- The message of a tic: HU_Ticker takes it away.
static const char *message;
void __real_HU_Ticker(void);
void __wrap_HU_Ticker(void)
{
    message = players[0].message;
    __real_HU_Ticker();
    players[0].message = NULL;
}

// --- The screen.
static uint32_t screen;
static int palette;

void __wrap_R_RenderPlayerView(player_t *player)
{
    R_SetupFrame(player);
    for (int y = 0; y < viewheight; y++) for (int x = 0; x < scaledviewwidth; x++)
    {
        I_VideoBuffer[(viewwindowy + y) * SCREENWIDTH + viewwindowx + x] = 3 * x + 5 * y;
    }
    // The blur of the port has another pattern.
    if (!player->powers[pw_invisibility]) R_DrawPlayerSprites();
}

void __wrap_I_SetPalette(byte *colors)
{
    byte *all = W_CacheLumpName("PLAYPAL", PU_CACHE);
    for (palette = 0; palette < 13 && memcmp(all + 768 * palette, colors, 768); palette++);
}

void __wrap_I_FinishUpdate(void)
{
    screen = 2166136261u + palette;
    for (int i = 0; i < SCREENWIDTH * SCREENHEIGHT; i++) screen = screen * 257u + I_VideoBuffer[i] + 1u;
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
    put(player->didsecret != 0);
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

static void describe(void)
{
    length = 0;
    put(gamestate); put(gameaction); put(gameepisode); put(gamemap); put(gameskill);
    put(leveltime); put(prndindex); put(rndindex);
    if (gamestate != GS_LEVEL) return;
    order_count = 0;
    for (thinker_t *each = thinkercap.next; each != &thinkercap; each = each->next)
    {
        if (!removed(each)) order[order_count++] = each;
    }
    describe_player(&players[0]);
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
        put(lines[i].special);
        put((side->toptexture != first_upper[i]) + 2 * (side->midtexture != first_middle[i])
            + 4 * (side->bottomtexture != first_lower[i]));
    }
    int busy = 0;
    for (int i = 0; i < MAXBUTTONS; i++) busy += buttonlist[i].btimer != 0;
    put(busy);
    for (int i = 0; i < MAXBUTTONS; i++) if (buttonlist[i].btimer)
    {
        put(i); put(buttonlist[i].line - lines); put(1 << buttonlist[i].where); put(buttonlist[i].btimer);
    }
    int number = 0;
    for (int i = 1; message && i <= messages_known; i++) if (!strcmp(messages[i], message)) number = i;
    put(message && !number ? -1 : number);
    put(sound_count);
    for (int i = 0; i < sound_count; i++)
    {
        put(sounds[i].id); put(sounds[i].x); put(sounds[i].y);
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
    int episode = gamemode == shareware ? 1 : 2, kept = 0, i;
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

int main(int argc, char **argv)
{
    static ticcmd_t commands[4];
    int first = 0, last = -1, most = 1 << 20, tic = 0;
    if (argc < 7) { fprintf(stderr, "usage: reference WAD NUMBERING EPISODE MAP SKILL COMMANDS [FIRST LAST [MOST]]\n"); return 2; }
    if (argc > 8) { first = atoi(argv[7]); last = atoi(argv[8]); }
    if (argc > 9) most = atoi(argv[9]);
    myargc = 1; myargv = argv;
    // The original talks while it starts; the results go to the real output.
    FILE *out = fdopen(dup(1), "w");
    freopen("/dev/null", "w", stdout);
    FILE *screens = getenv("SCREENS") ? fopen(getenv("SCREENS"), "wb") : NULL;

    Z_Init();
    V_Init();
    if (!W_AddFile(argv[1])) I_Error("cannot read %s", argv[1]);
    W_GenerateHashTable();
    gamemission = doom;
    gamemode = W_CheckNumForName("E4M1") >= 0 ? retail : W_CheckNumForName("E3M1") >= 0 ? registered : shareware;
    gameversion = gamemode == retail ? exe_ultimate : exe_doom_1_9;
    I_VideoBuffer = Z_Malloc(SCREENWIDTH * SCREENHEIGHT, PU_STATIC, NULL);
    V_RestoreBuffer();
    R_Init();
    keep_known_switches();
    P_Init();
    S_Init(8, 8);
    HU_Init();
    ST_Init();
    read_numbering(argv[2]);

    netcmds = commands;
    ticdup = 1;
    playeringame[0] = true;
    consoleplayer = displayplayer = 0;
    precache = false;
    G_InitNew(atoi(argv[5]) - 1, atoi(argv[3]), atoi(argv[4]));
    remember_textures();

    FILE *script = fopen(argv[6], "r");
    int forward, side, turn, buttons;
    if (!script) I_Error("cannot read %s", argv[6]);
    while (fscanf(script, " special %d %d", &forward, &side) == 2) lines[forward].special = side;
    for (;;)
    {
        describe();
        if (tic) { wipegamestate = gamestate; D_Display(); }
        fprintf(out, "%d %u %u", tic, digest(), screen);
        if (screens && tic && first <= tic && tic <= last) fwrite(I_VideoBuffer, SCREENWIDTH, SCREENHEIGHT, screens);
        if (first <= tic && tic <= last) for (int i = 0; i < length && i < most; i++) fprintf(out, " %d", list[i]);
        fprintf(out, "\n");
        if (fscanf(script, "%d %d %d %d", &forward, &side, &turn, &buttons) != 4) break;
        if (gameaction == ga_completed) break;
        commands[0].forwardmove = forward;
        commands[0].sidemove = side;
        commands[0].angleturn = turn;
        commands[0].buttons = buttons;
        sound_count = 0;
        message = NULL;
        int before = gamemap;
        boolean playing = gamestate == GS_LEVEL && gameaction == ga_nothing;
        G_Ticker();
        gametic++;
        if (gamestate == GS_LEVEL && (!playing || before != gamemap)) remember_textures();
        tic++;
    }
    fclose(out);
    if (screens) fclose(screens);
    return 0;
}
