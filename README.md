# Doom in Silq

A port of Doom to [Silq](https://github.com/silq-lang/silq), written as one pure function from the previous game state and an input word to the next state and a frame. It exists to benchmark a Silq-to-OpenQASM compiler, so everything stays within what that has to handle: fixed-width integers, product types, lifted functions, bounded loops and arrays.

It is **not a full port yet**. What happens in a level is complete and follows the original exactly: movement, doors and lifts, monsters, weapons, damage, down to the last random number, so the three demos of the shareware WAD play through with the same state after every tic. The picture has the view, the weapon, the status bar, messages and the tints of the screen. What is around the levels is missing: see [What is missing](#what-is-missing).

No Doom data is included. Supply your own `doom1.wad`; the shareware WAD is enough for the first episode. Porting follows the Doom source as distributed with [doomgeneric](https://github.com/ozkl/doomgeneric); each file says which parts. [Quandoom](https://github.com/lumorti/quandoom) was a reference for scope.

## Layout

- `src/doom.slq` — `gameStep`, the pure transition: one tic and one frame.
- `src/display.slq` — what is on the screen after a tic: the view, and what goes over it.
- `src/game.slq` — the game around the levels; so far only starting a level again.
- `src/tic.slq` — one tic of a level: the player, then everything that runs, in order.
- `src/player.slq` — input, walking, the height of the view, using, floors that hurt, power-ups.
- `src/weapons.slq` — the weapon in hand: raising, firing, running out of ammunition.
- `src/movers.slq` — doors, floors, ceilings, platforms and lights on the move, and what they do to things.
- `src/objects.slq` — what every object does each tic: momentum, gravity, states.
- `src/shots.slq` — shots, bites, missiles, explosions.
- `src/monsters.slq` — what monsters decide: looking, chasing, turning.
- `src/sight.slq` — lines of sight, and how far noise carries.
- `src/things.slq` — moving a thing: attempts, sliding along walls, friction.
- `src/specials.slq` — lines that do something when crossed, used or shot; switches; teleports.
- `src/sectors.slq` — starting doors, floors, ceilings, platforms, stairs and lights.
- `src/harm.slq` — damage, death, and picking things up.
- `src/level.slq` — entering a level.
- `src/map.slq` — questions about places: sides of lines, openings, what is in the way, what a path crosses.
- `src/world.slq` — the state of a level, and putting things into it.
- `src/state.slq` — the whole state: a level, and what there is around it.
- `src/render.slq` — the view: walls, floors, things, the weapon in hand.
- `src/status.slq` — the status bar with the player's face, messages, tints.
- `src/pictures.slq` — painting pictures and texts over a frame of any size.
- `src/images.slq` — texels of textures, flats, sprites and pictures; animated pictures; palettes.
- `src/fixed.slq` — integer and 16.16 fixed-point arithmetic with C's results; angles.
- `src/replay.slq` — runs a script of inputs and measures the results.
- `src/trace.slq` — the state as a list of integers in the original's terms, for comparing both.
- `tools/embed_wad.py` — compiles a WAD into the Silq module `generated/doom1_assets.slq`. With `tools/wad.py` (container), `tools/level.py` (maps), `tools/map_mesh.py` (triangle mesh for the renderer), `tools/doom_info.py` (Doom's own tables of states, object types, weapons, sounds and random numbers) and `tools/doom_screens.py` (which pictures the screens need). Python standard library only.
- `tools/preview.py` — writes the frames of a replay as PNG files.
- `tests/` — tests on synthetic WADs that they build themselves, and `tests/reference/`, a harness around the original game.

## The transition

```silq
def gameStep[width:!ℕ,height:!ℕ,audioEnabled:!𝔹,shading:!𝔹,colorEnabled:!𝔹](
    const state:DoomState,const input:uint[16]
)lifted:DoomState×uint[8][]×uint[8][]   // next state, frame, sounds
```

One call is one 35-Hz tic and one frame. No host pointer, file, clock or handle crosses this boundary: timing, collecting input, showing frames and playing sounds are the caller's business, and all randomness is Doom's own table, whose position is part of the state. The step is not reversible, so it leaves the old state alone and returns a new one; what becomes of the old one is up to the caller.

`DoomState` has two parts. The `World` of `src/world.slq` is a level: six flat `int[32]` tables for the player, the things, the sectors, the lines, the running order of the things, and the blocks of the blockmap. The `Game` of `src/state.slq` is one table for everything that a level does not depend on, such as the face in the status bar and the message on the screen. Doors, lifts and lights that are active are records among the things, because the original runs all of them in one order. The tables have fixed sizes, which come from the embedded maps. Names such as `MO_X` and `SE_FLOOR` say what is where. `initialDoomState()` starts the first embedded map on the middle skill level, and `startGame(map,skill)` any of them on any.

| Input bit | | Input bit | |
|---:|---|---:|---|
| 1 | forward | 32 | turn right |
| 2 | back | 64 | fire |
| 4 | strafe left | 128 | use |
| 8 | strafe right | 256 | run |
| 16 | turn left | 512 × n | weapon key n, 1 to 7 |

`commandOf` turns an input word into Doom's own command, with the keyboard's speeds, including the slow start of a turn. `playGame(state,command)` takes such a command, which is what demos consist of, and does the tic without a frame.

The compile-time parameters:

- `width`, `height` — size of the frame, of which the view takes 84 % of the rows and the status bar the rest.
- `audioEnabled` — return the numbers (`SFX_`) of the sounds that the tic starts, up to 16, then zeros.
- `shading` — apply Doom's light diminishing through COLORMAP.
- `colorEnabled` — the frame is three bytes per pixel (RGB from PLAYPAL) or one (Rec. 601 luminance). The palette lookup happens in Silq, with the palettes for pain, items and the radiation suit.

## Rendering

Doom finds what is visible by walking a BSP tree and keeping clip ranges per column. A lifted Silq function cannot recurse, and following lists of unknown length costs it as much as the longest one, so this renderer walks a triangle mesh instead. `tools/map_mesh.py` builds a constrained Delaunay triangulation of the line end points in which every line appears as a chain of edges, labels each triangle with its sector, and drops the triangles outside every sector. Inside a triangle a ray leaves through exactly one edge, and one cross product with the corner opposite the entry edge says which. All corners are map vertices, so these tests are exact in 64-bit integers.

- **Walls, floors, ceilings, sky.** One ray per column. Every mesh edge that lies on a line gives a record with the projection scale, the texture column, and the rows where the floors and ceilings on both sides project. The first record that covers a row decides it, which is what clips far surfaces behind near ones. Projection, pegging, wall contrast, light diminishing and the sky follow Doom.
- **Things and masked textures.** Things are projected as in `R_ProjectSprite` and sorted by depth. A column draws them from far to near, with the see-through middle textures of lines in between, and each is cut off by the walls, floors and ceilings that Doom's rules put in front of it. Partly invisible things blur what is behind them.
- **Animated pictures** change with the tic in the state, by the position of their names in the WAD as in `P_UpdateSpecials`. The step renders before it counts the tic, which is the order in Doom.
- **Ties.** An eye on a line, or a ray through a vertex, is treated as if the eye were moved by an infinitesimal (e, e²). Finding the first triangle and walking on use the same rule, so every ray crosses a well-defined sequence of edges and no pixel is left undrawn.
- **Loop bounds.** The generator casts sample rays from every triangle and emits twice the largest numbers of triangles and lines that any of them crossed (`assetRaySteps`, `assetRaySides`; 140 and 48 for E1M1). A ray that needs more stops early and leaves its far rows undrawn. These bounds are estimates, not proofs. A frame shows at most 128 things, as in Doom.

- **In front of the view.** The weapon and its flash are drawn as in `R_DrawPSprite`. The status bar and the messages are first collected in a list of pictures at places on Doom's screen of 320×200 and then painted over the frame. At that size every pixel is Doom's, down to a glitch: when the player picks up a weapon, the box around its number in the status bar changes. At other sizes a pixel shows what lies under its middle.

`renderView[width,height,shading](world,eye)` returns one palette index per pixel for an eye given as x, y, z (16.16), angle (32-bit binary angle), tic, extra light and a fixed colour map; `renderStill` is the same for the first map as it starts; `presentFrame[colorEnabled]` turns palette indices into bytes. `screenOf[width,height,shading](state)` is the whole screen.

Differences from Doom's own renderer: every pixel is sampled through its middle in 64-bit arithmetic, so textures do not swim or slip by a texel the way Doom's do; wall texture columns use line lengths rounded to whole units, as Doom's segs do; the pattern of the blur depends on row, column and tic instead of running on from pixel to pixel; and nothing overflows for lack of visplanes, drawsegs or openings.

## Assets

`tools/embed_wad.py` takes one map (`--map E1M1`) or an episode (`--episode 1`) and writes typed global tables, with a JSON manifest next to them. The result depends only on the WAD.

- **Maps**: lines, sides, sectors, nodes, blockmap and REJECT, plus what Doom derives from them when it loads a level, the triangle mesh, and the things that single-player games have. Several maps share one numbering of everything, so a number means the same line or sector wherever it is mentioned; the low bits of a line's or a sector's number are its place in the state.
- **Artwork**: the textures, flats and sprites that the maps can show, including all frames of animated pictures, both faces of switches, and every state that anything in the maps can get into. Textures are composed from their patches. Eight pixels, or 64 opacity bits, are packed into one `uint[64]`; colour 0 is a colour like any other, since opacity is separate.
- **Pictures**: the artwork of the status bar and the font. What a WAD does not have is not drawn.
- **Doom's tables**: states, object types, weapons and random numbers under their original names (`S_`, `MT_`, `SFX_`, `A_`, `MF_`). `finesine` and `tantoangle` are computed; the tests compare digests with the original tables.

The nine maps of the shareware episode together take 8.8 MB of Silq source, E1M1 alone 2.9 MB.

`--raw-output` additionally embeds every byte of the WAD as chunked Silq arrays (`rawWadByte(index)`); nothing in the port reads that.

## Build and run

The Silq code is type-checked and run by [slq2d](https://github.com/tgehr/slq2d), a submodule that links Silq's own frontend, emits D from the type-checked, lowered tree, and runs that. It pins a Silq commit as a submodule of its own; the first build checks that out and fetches its D compiler:

```sh
git submodule update --init --recursive
make slq2d
make test
```

The tests need no WAD. With one:

```sh
make verify-real WAD=/path/to/doom1.wad     # also check and run the real maps
make preview-real WAD=/path/to/doom1.wad    # walk around E1M1, frames in test-output/
```

By hand:

```sh
python3 tools/embed_wad.py /path/to/doom1.wad --map E1M1
slq2d/build/slq2d --run='runReplay[320,200,true,true,true]([1,1,17,64]:!uint[16][])' src/replay.slq
python3 tools/preview.py --keys '1*35,17*8,1*35' --every 13
```

`runReplay` calls `gameStep` once per input word, measures each frame and all sound events, and returns the final position, angle, health, tic and a digest of the whole state, then digests of the frames and sounds. The digests are for comparing runs, not cryptographic.

| Target | |
|---|---|
| `make generate` | write `generated/doom1_assets.slq` and its manifest |
| `make generate-raw` | also embed the whole WAD byte by byte |
| `make check`, `make check-raw` | generate, then type-check and translate without running |
| `make smoke` | also run the small default replay |
| `make test`, `make verify` | the test suite |
| `make golden` | record what the original does in the test scenarios; needs `DOOMGENERIC` |
| `make verify-real` | the test suite, `check` and `smoke`, with the user's WAD |
| `make preview-real` | play `KEYS` on the user's WAD and write PNG files of `SIZE` |
| `make clean` | remove everything generated |

Variables: `WAD`, `MAP`, `EPISODE` (all maps of an episode instead of `MAP`), `KEYS`, `SIZE`, `PYTHON`, `SLQ2D`, `SILQ_SRC` (another Silq checkout to build slq2d with), `RAW_CHUNK_SIZE`.

A step with a 320×200 frame of E1M1 takes about 11 ms, digests included (slq2d, one core of a 2.1 GHz Xeon virtual machine, average over 350 steps of walking and turning). The tic itself takes 1.0 to 1.6 ms on average in the three demos.

## Tests

Everything runs through slq2d. Expected values are computed in Python, independently of slq2d, so the tests check both the port and slq2d; where the two disagree, `silq --run` on a small expression tells which is wrong. The WADs are built by the tests from generated patterns; no Doom data is involved.

- `test_render.py` compares frames with an exact reference tracer (`reference_view.py`) that works from the scene description with rational numbers. Every pixel that the reference is sure of must match; pixels within a rounding error of an edge are left out, and each frame must keep at least 45 % (30 % for the animated scene). Scenes cover steps, windows, pillars, sky, pegging, offsets, all kinds of light, things in front of and behind everything, gratings from both sides, animated pictures, partly invisible things, eyes on lines and rays through corners.
- `test_embed_wad.py` compares the generated tables with the scenes, and covers composition, packing, animation order, sprite rotations and malformed input.
- `test_map_mesh.py` checks the triangulation.
- `test_fixed.py` compares the arithmetic with models of the C functions at the edges and at random.
- `test_game_step.py` checks input, purity and replays.
- `test_screens.py` compares what is painted over the view, at sizes that the original does not have, with a model.
- `test_original.py` compares the port with the original game, tic by tic; see below.
- `test_optional_real_wad` runs when `DOOM1_WAD` names a shareware WAD.

### Against the original

`tests/reference/reference.c` links the original game, as distributed with doomgeneric, without a window, sound or a clock. It runs a list of commands and describes the state after every tic as a list of integers: the player with weapon, ammunition and counters, every field of every thing, door, lift and light in running order, sectors, lines, buttons, the position in the table of random numbers, and the sounds and the message of the tic. `src/trace.slq` makes the same list from the state of the port. The screens are compared as well, every fifth one, with a fixed pattern in place of the view: weapon, status bar, messages and palette have to be the same in every pixel. The WADs for this have made-up artwork for everything, so no Doom data is needed.

`tests/scenarios.py` has levels and commands: walks over obstacles, a level with one of everything that a line special can work on, played once with each of the 138 specials, and fights on all skill levels with every monster, weapon and item of Doom 1. Between them they go through 451 of the 455 states that these things and weapons can be in; the other four last no time, so no tic ends in them. `tests/golden/` has digests of what the original does, one for every 25 tics that takes in all tics before, so `make test` needs neither the original nor a C compiler.

With a checkout of doomgeneric, the tests also run the original again and name the fields that differ, and the digests can be recorded anew; with the shareware WAD, they play its demos, 10,996 tics in all:

```sh
git clone https://github.com/ozkl/doomgeneric     # e257a095 was used
DOOMGENERIC=doomgeneric make test
DOOMGENERIC=doomgeneric make golden
DOOM1_WAD=/path/to/doom1.wad make test
```

Known differences:

- The original reads and writes outside its arrays in some situations: more than 8 special lines touched at once, more than 128 crossings on one path, stairs and "donuts" next to walls without a back. Here the lists are longer and what is over is dropped, and walls without a back are passed over. The harness sees a few fields that the original leaves uninitialized as 0, and rising stairs hurt what is stuck, as Chocolate Doom has found out.
- There is a limit on things (`assetThingLimit`: what a map starts with, and room for 128 more plus two for each sector that can move or blink). Beyond it, new things do not appear.
- Doom II is not covered: its monsters, its shotgun and its specials are left out.

## What is missing

- The automap.
- What comes after an exit: the end of a level does not lead to the next one yet. The intermission, the ending, title and menus are missing too.
- Sound beyond the numbers of the sounds.

## Licence

GPL version 2 or later; see `LICENSE`. Files that follow the Doom source name the parts and their copyright holders.
