# Doom in Silq

A port of Doom to [Silq](https://github.com/silq-lang/silq), written as one pure function from the previous game state and an input word to the next state, a frame and the sound of a tic. It exists to benchmark a Silq-to-OpenQASM compiler, so everything stays within what that has to handle: fixed-width integers, product types, lifted functions, bounded loops and arrays.

It plays all of Doom or of Doom II, from the title and its demos through the menus, the levels and what is between them to the texts at the end, alone, or with or against up to three others over a network. The rules are those of the original, down to the last random number: in the tests, the state after every tic is the same as the original's. So is the screen, in every pixel, and so are the sounds: which of them play, how loud, and from which side. The three demos of the shareware WAD play through. Levels for Boom, a later program that can do more, are played by [its rules](#levels-for-boom). The music is synthesized as on an AdLib card; given the same timing, every sample is the same as with Chocolate Doom's driver and its emulator of the chip.

No Doom data is included: the game comes from a WAD file, which can be that of the shareware version or of a free game; see [Getting a WAD](#getting-a-wad). Porting follows the Doom source as distributed with [doomgeneric](https://github.com/ozkl/doomgeneric), for the music [Chocolate Doom](https://github.com/chocolate-doom/chocolate-doom), and for the rules of Boom [PrBoom+](https://github.com/coelckers/prboom-plus); each file says which parts. [Quandoom](https://github.com/lumorti/quandoom) was a reference for scope.

To play it in a window, see [Playing](#playing), and with others, [Playing together](#playing-together). It can also be played with every step run from its OpenQASM, see [The game as a circuit](#the-game-as-a-circuit).

## Layout

- `src/doom.slq` — `gameStep`, `soundStep`, `musicStep` and `netStep`, the pure transition: one tic and one frame, and what is heard.
- `src/display.slq` — what is on the screen after a tic: the view or what is there instead, and what goes over it.
- `src/game.slq` — the game around the levels: keys, title sequence and demos, starting and leaving levels, saved games.
- `src/menu.slq` — the menus.
- `src/automap.slq` — the automap.
- `src/cheats.slq` — the cheats.
- `src/chat.slq` — what the players of a network game write to each other.
- `src/between.slq` — between two levels: what the players have achieved, and the way to the next one.
- `src/ending.slq` — the end of an episode; in Doom II, the texts between its parts, and everyone who has appeared in it.
- `src/melt.slq` — the melting screen.
- `src/bounds.slq` — [how much a step has room for](#the-size-of-a-step).
- `src/tic.slq` — one tic of a level: the players, then everything that runs, in order, and the loop that does all jobs.
- `src/jobs.slq` — which jobs there are, and their records on the stack.
- `src/player.slq` — input, walking, the height of the view, using, floors that hurt, power-ups.
- `src/weapons.slq` — the weapon in hand: raising, firing, running out of ammunition.
- `src/movers.slq` — doors, floors, ceilings, platforms and lights on the move, and what they do to things.
- `src/currents.slq` — in levels for Boom, what moves textures or things all the time: scrolling, ice and mud, wind.
- `src/objects.slq` — what every object does each tic: momentum, gravity, states.
- `src/actions.slq` — the states of things, and which job does what begins with one.
- `src/steps.slq` — going somewhere: steps, what they lead over, teleports.
- `src/search.slq` — searches, a line, a thing or a sector at a time: what is in the way, what a line of sight or a shot passes, how far noise carries.
- `src/monsters.slq` — what monsters notice and decide.
- `src/attacks.slq` — their attacks, and what else only monsters of Doom II do.
- `src/shots.slq` — shots, missiles and explosions.
- `src/things.slq` — moving a thing with its momentum: sliding along walls, friction.
- `src/specials.slq` — lines that do something when crossed, used or shot; switches.
- `src/general.slq` — in levels for Boom, lines whose numbers say bit by bit what they do.
- `src/sectors.slq` — starting doors, floors, ceilings, platforms, stairs and lights.
- `src/harm.slq` — damage, death and pickups.
- `src/level.slq` — entering a level, and coming back to one in which others have gone on.
- `src/sounds.slq` — which sounds play, how loud and from which side, and mixing them.
- `src/music.slq` — the music: the driver of the sound card, and the synthesizer on it.
- `src/map.slq` — questions about places: sides of lines, openings, where a path crosses something.
- `src/world.slq` — the state of a level, and putting things into it.
- `src/tables.slq` — reading the generated tables of the maps.
- `src/state.slq` — the whole state: a level, and what there is around it.
- `src/render.slq` — the view: its parts in their order, and its place in the frame.
- `src/sight.slq` — how a level looks from somewhere: the eye, columns, light, and what is to be seen of a sector.
- `src/walk.slq` — the walk through the BSP tree, which finds the parts of walls that can be seen.
- `src/planes.slq`, `src/walls.slq` — which floors and ceilings can be seen; where the edges of walls are, and their textures.
- `src/columns.slq` — what is in each column of the view: strips of walls, and what those leave open for floors, ceilings and the sky.
- `src/floors.slq` — the pixels of floors, ceilings and the sky.
- `src/figures.slq` — things, textures with holes and the weapon in hand, column by column.
- `src/strips.slq` — the picture of a view, and drawing strips of walls and things into it.
- `src/lists.slq` — lists that a loop fills or goes through, a block at a time.
- `src/frames.slq` — frames, with eight pixels in a number, and what gets to the screen of them.
- `src/status.slq` — the status bar with the player's face, messages, tints.
- `src/pictures.slq` — painting pictures and texts over a frame of any size.
- `src/images.slq` — texels of textures, flats, sprites and pictures; animated pictures; palettes.
- `src/fixed.slq` — integer and 16.16 fixed-point arithmetic with C's results; angles.
- `src/saved.slq` — what the original makes of a saved game: the level as it was, but for what is not in its files.
- `src/replay.slq` — callers of the step: run a script of inputs and measure the results; keep saved games.
- `src/play.slq` — the same functions with their compile-time parameters given, for a program around the game.
- `src/circuit.slq` — a step as one function on qubits, for [a circuit](#the-size-of-a-step).
- `circuit/` — a simulator for such circuits, in D, which [plays the game](#the-game-as-a-circuit), and `tools/circuits.py`, which makes and compiles them.
- `src/trace.slq` — the state as a list of integers in the original's terms, for comparing both.
- `tools/embed_wad.py` — compiles a WAD into the Silq module `generated/doom1_assets.slq`. With `tools/wad.py` (container), `tools/level.py` (maps), `tools/doom_info.py` (Doom's own tables of states, object types, weapons, sounds and random numbers), `tools/doom_screens.py` (which pictures the screens need, the texts, the menus, the cheats, the intermission maps), `tools/screens.py` (tables from those, and demos), `tools/dehacked.py` (patches for DeHackEd), `tools/boom.py` (what Boom adds to a map), `tools/sounds.py` (samples), `tools/music.py` (songs and instruments) and `tools/tables.py` (how a table is written). Python standard library only.
- `tools/preview.py` — writes the frames of a replay as PNG files, or its sound as a WAV file.
- `tools/count.py` — counts [what a step comes to](#the-size-of-a-step) if nothing is left out, and about how many gates that takes, with `tools/silq_syntax.py`, which reads Silq.
- `play/` — a program in D with a window, sound, saved games and a network around the game, and `tools/play.py`, which builds it.
- `tests/` — tests on synthetic WADs that they build themselves, and `tests/reference/`, harnesses around the original game, its music, and PrBoom+.

## The transition

```silq
def gameStep[width:!ℕ,height:!ℕ,audioEnabled:!𝔹,shading:!𝔹,colorEnabled:!𝔹](
    const state:DoomState,const input:uint[64]
)lifted:DoomState×uint[8][]×uint[8][]   // next state, frame, numbers of the sounds that start

def soundStep[width:!ℕ,height:!ℕ,samples:!ℕ,shading:!𝔹,colorEnabled:!𝔹](
    const state:DoomState,const input:uint[64]
)lifted:DoomState×uint[8][]×int[16][]   // next state, frame, samples

def musicStep[width:!ℕ,height:!ℕ,samples:!ℕ,shading:!𝔹,colorEnabled:!𝔹](
    const state:DoomState,const music:Music,const input:uint[64]
)lifted:DoomState×Music×uint[8][]×int[16][]   // the same with music

def netStep[width:!ℕ,height:!ℕ,samples:!ℕ,shading:!𝔹,colorEnabled:!𝔹](
    const state:DoomState,const music:Music,const screens:Screens(width,height),const inputs:uint[64]^assetPlayers,const seat:!ℕ
)lifted:DoomState×Music×Screens(width,height)×uint[8][]×int[16][]   // the same for one of several players, with holes
```

The first three differ only in what they say about sound. `gameStep` gives the numbers (`SFX_`) of the sounds that the tic starts, up to 16, then zeros, for a caller that plays them itself. `soundStep` gives what is heard while the frame shows, in 16 bits, left and right by turns. `musicStep` adds the music, for which the sound card has a state of its own that starts as `newMusic()`. `DoomState` is the same for all of them, so a caller can change from one to another at any time. `netStep` is for [several players](#several-players), but also for whoever plays alone and wants to see in the [holes of a level](#rendering) what the original shows there: that is still on its screen from the frame before, so this step is given the last screen and returns the next one. The first time that is `noScreens[width,height]()`.

One call is one 35-Hz tic and one frame, unless the tic is [too much for one step](#the-size-of-a-step). No host pointer, file, clock or handle crosses this boundary: timing, collecting input, showing frames and playing sounds are the caller's business, and all randomness is Doom's own table, whose position is part of the state. The step is not reversible, so it leaves the old state alone and returns a new one; what becomes of the old one is up to the caller.

`DoomState` has two parts. The `World` of `src/world.slq` is a level: five flat `int[32]` tables for the players, the things, the sectors, the lines and what is being done, and eleven lists, among them the blocks of the blockmap and the running order of the things. The `Game` of `src/state.slq` is one table of 448 numbers for everything that a level does not depend on, such as menus, options, the automap, the intermission and the face in the status bar; where several can play, each of them has one, with 160 more for what they write to each other. Doors, lifts and lights that are active are records among the things, because the original runs all of them in one order. The tables have fixed sizes, which come from the embedded maps. Names such as `MO_X` and `SE_FLOOR` say what is where.

`titleDoomState()` is the program as it starts, with the title. `initialDoomState()` starts the first embedded map on the middle skill level, and `startGame(map,skill)` any of them on any.

| Input bit | | Input bit | |
|---:|---|---:|---|
| 1 | forward; up in a menu | 128 | use; back or no in a menu |
| 2 | back; down in a menu | 256 | run |
| 4 | strafe left | 512 × n | weapon key n, 1 to 7 |
| 8 | strafe right | 4096 | menu (Escape) |
| 16 | turn left; less in a menu | 8192 | automap (Tab) |
| 32 | turn right; more in a menu | 16384 | pause |
| 64 | fire; choose or yes in a menu | 32768 | weapon keys work on the automap |

The bits after these are for a mouse: 16 to 31 (counted from 0) say how far it has moved to the right since the last word, and 32 to 47 how far ahead, both as signed numbers. That turns the player and makes him walk, more or less so according to the options, and in a menu more than 30 one way count as a key. Bit 48 is a key again; while it is held, what turns the player lets him step to the side instead. Bits 49, 50 and 51 say which buttons of the mouse are down: left, right and middle. As in the original, the left one fires, the right one does what bit 48 does, the middle one walks, and a double click of one of the last two uses. In a menu the left one chooses and the right one goes back, and in the title sequence any of them brings up the menu. Bits 52 and 53 are for [several players](#several-players).

Bits 54 to 61 are for a key that is typed, by the number that it has in the original's `doomkeys.h`: that is the character on it, 13 for Enter, 27 for Escape, 127 for Backspace, and 187 to 196 for the function keys from F1 to F10. Such a key is not held, but has gone down since the last word, and there can be one in a word. In the menus it does what it does in the original: letters go to the items, Y and N answer questions, the name of a saved game is typed, the function keys lead to menus or do something at once, − and = change the size of the view, F11 (215) goes through five kinds of gamma correction, Enter shows the last message again, and whoever plays alone can type the [cheats](#starting-the-game). If the key is something else as well, the other bits say so in the same word, and mean nothing if the menu has used it.

A word with bit 62 is about none of this, but sets the options of the player to what its other bits say, for a caller that keeps them from one run to the next: from bit 0 on whether there are messages (1 bit) and low detail (1), the size of the view (4), the sensitivity of the mouse (4), the volumes of sounds and music (4 each) and the gamma correction (3). `optionsAt(state,0)` gives the word that sets them as they are. For callers with fewer keys, `nextWeaponKey(state,0,next)` says which weapon key leads to the next weapon that the player has, or to the one before, `typedLength(state,0)` how long the name is that he is typing, and `countingKeys(state,0)` which keys the game takes as held after a tic.

Keys are otherwise the bits that change from one word to the next. One that a menu or the automap has used does not reach the player, however long it is held, until it goes down again. The same is true of all that are held when a level starts, since the original forgets them then; what goes on there is the key that has been pressed last, because the keyboard repeats it. The program in `play/` lets such a key go up and down in its words. With the last bit held, the weapon keys do on the automap: 1 follow the player or not, 2 grid, 3 mark a place, 4 clear the marks, 5 and 6 closer and farther, 7 all of the level. If the map does not follow the player, the movement keys move it. `commandOf` turns keys and mouse into Doom's own command, with the keyboard's speeds, including the slow start of a turn. `playGame(state,command)` takes such a command, which is what demos consist of, and does the tic without a frame.

When the screen melts from one picture to another, time stands still for 34 to 43 frames. No picture is part of a state, so until the melting is over a step returns the old state with a count, and does the same tic again for every frame. The numbers of the sounds come with the first one; the samples go on.

Some choices in the menus are the caller's business; after each step `requestOf(state,0)` says what is wanted, by the only player or [the first of several](#several-players):

- `REQUEST_QUIT` (1) — end the program.
- `REQUEST_SAVE+n` (16 to 21) — keep `savedGame(before,single(input))` as saved game n, where `before` is the state that the step has begun with, and `input` its word. That is a state, too.
- `REQUEST_LOAD+n` (32 to 37) — do the step once more, but with saved game n: `gameStepFrom(state,copy,input)` instead of `gameStep(state,input)`, or `netStepFrom(state,copy,music,screens,inputs,seat)` instead of `netStep(state,music,screens,inputs,seat)`. `copy` stays the same for `ticOn` if [the tic goes on](#the-size-of-a-step) after that. The screen melts then, and until that is over, every step asks for the same.

A saved game could go on as if nothing had happened, since all of the state is there. But that is not what happens in the original, which leaves out some of it in its files: whom the monsters are after, for example, and the lights that flicker like fire. `src/saved.slq` has the list, and leaves out the same.

`offering(state,copy,n)` is a state whose menus know of a copy from an earlier run, under the name that it has been given. `keysFor(state,0)` says what keys are for at the moment, such as the player, the automap, a menu, a question or a name that is typed, for a caller with a keyboard: that has keys which mean something only then. `usesMouse(state,0)` says whether it matters how the mouse moves, for a caller whose window has a pointer. `session` in `src/replay.slq` is a caller that keeps saved games, and `play/main.d` one that does all of this.

The compile-time parameters:

- `width`, `height` — size of the frame, of which the view takes 84 % of the rows and the status bar the rest, unless the player chooses another size in the options.
- `audioEnabled` — without it, `gameStep` gives zeros for the sounds.
- `samples` — how many samples a tic has for each side: 315 for the 11025 a second of the sounds in the WAD, 1260 for 44100.
- `shading` — apply Doom's light diminishing through COLORMAP.
- `colorEnabled` — the frame is three bytes per pixel (red, green and blue) or one (Rec. 601 luminance). The palette lookup happens in Silq, with the palettes for pain, items and the radiation suit and with the gamma correction. As with Chocolate Doom, a colour has six bits for each of its three parts, which is what a VGA card has.

### Several players

How many can play together is settled when the module is generated: `--players 4` leaves room for up to four, and without that there is one. As in the original, every player has a computer of his own, all of them compute the whole game from the input words of everybody, and nothing but those words has to get from one to the other. So `netStep` takes a word of each player, and `seat` says whose screen and whose sounds it is to compute; the players have the numbers from 0 on. `netDoomState(map,skill,players,TOGETHER)` starts such a game, and other rules in the place of `TOGETHER` make it another one. The other three steps are for whoever plays alone, in any module.

What the menus, the options and the automap of one player do is in the state as well, although only he sees it, so the states of all computers stay the same. They differ in one thing only, which nothing else depends on: what each of them has seen of the level, for the automap. `shared(state)` is a state without that, to compare it with others.

With `TOGETHER` the rules are those of cooperative play. Whoever dies starts again while the others go on, with what he has had at first. Weapons that belong to the map, and keys, stay for the others, and maps have more in them. No menu stops the game, but a pause does, for everybody, and so everybody has a copy of a game that one of them saves: `requestOf(state,seat)` says so at every seat, a tic later. Monsters look for another player when the one that they are after is out of sight. Bit 52 of an input word is a key again, with which one looks through the eyes of the next player and in the end through one's own. Bit 53 says that a player has left the game, for good; his body stays where it is.

Players can write to each other with the keys that are typed: T begins a text for all, and G, I, B and R, if there are more than two, one for the green, the indigo, the brown or the red one; Enter sends it. The numbers 1 to 10 for a typed key are the digits from 0 to 9 together with Alt, which send texts that are always the same.

Other rules are three numbers. The first one is the kind of deathmatch, or 0. In both kinds the players are after each other. They start at any of the places that a map has for that, with all keys, and where the status bar otherwise shows which weapons they have, it shows how often they have killed somebody. In the first kind weapons stay where they are, as in cooperative play, and everything else is gone when somebody has taken it. In the second one weapons go, too, but after half a minute everything comes back except invulnerability and partial invisibility. The second number is the sum of some options, which also go with a cooperative game: with 1, dead monsters come back; with 2, demons and some shots are faster, and monsters shoot more often, as on the highest skill level; with 4, there are no monsters. The third number says after how many minutes a level of a deathmatch ends, or is 0.

### The size of a step

The state of the game is quantum data, so in a circuit nothing can be left out because of what is in it. Both branches of a condition are there, a loop runs to its bound although a `return` has been reached, and a function that calls itself does so until something classical ends that. slq2d has only one state to work on, and of the branches that this does not take it runs what is classical and nothing else, so there a program that is far too large for a circuit can be fast. This one is written so that a step has the same size whatever happens in it:

- **A tic is done by jobs on a stack** (`src/jobs.slq`). In the original, the functions that run a level call each other to any depth: a step can lead over a line that teleports, what stands on the other side dies of that, and when it dies it can do something, too. Here, whatever needs another one of these puts it on top of itself and goes on when it is over. One loop works on the job on top, with one place in the code for each kind. If a search is on top then, it looks at up to eight lines, things or sectors in the rest of the round. Each of these two parts begins one other job at most, so the stack changes only at two places, and the record of the job on top is always in the same one: nothing has to look for it. Nor does a job look for the thing that it is about. The round puts a copy of that record in a place of its own, the job works on the copy, and the round puts it back.
- **A step has 512 of these rounds.** If that is not enough for a tic, the next step goes on with it, so the game is slower then, but the same in every tic. In the demos of the shareware version, a tic takes 161 rounds on average and 548 at most, and in the fullest of Freedoom's levels, on the highest skill level, 920 and 1,616.
- **A view is drawn by loops one after the other**, over lists of fixed length (see [Rendering](#rendering)). They have room for all that is seen from 60 places at random in each of Freedoom's 68 levels. Should a view need more, as when several large monsters are right in front, something is missing in that picture, and `isCut(state,seat)` says so.
- **A round has to do with a small part of everything.** What is at a place that depends on the state can be anywhere, so to look into a long list costs as much as it is long, and to write there, too. So a loop that goes through a list has two blocks of 64 entries at hand, and gets the next block once in 64 rounds; one that goes from column to column has what it needs of 64 columns, and waits for the next ones; and one that makes a list fills a block and then puts it at the end (`src/lists.slq`). What several kinds of searches want to know of a thing or a line is looked for once for all of them. In the same way, only four columns of the view are drawn on at a time, 24 rows of a screen with pictures, or a tile of 16×16 pixels of the automap, and frames have eight pixels in a number. So have the tables of texels and those that make colours darker, and where two of these numbers are needed, which follow each other as a rule, one of them is at an even place and the other one at an odd place, so each is looked for in half of the table. The picture from the step before, which is seen where a level has holes, is first moved as a whole until the view begins at its left edge. That takes one choice for each bit of the distance, and then each of its pixels is where a loop expects it.
- **What is known before is asked on its own.** A condition such as `assetBoom=1&&paint>3` is one on qubits, although its first part is classical, so its branch is in the circuit even if that never holds. So such a part is a condition of its own, around the other one. It has to be around a look into a table that can be empty, such as those that only Boom has: that there are no entries is classical as well, so the look fails wherever it is, whatever the state is.

`src/bounds.slq` has all of these numbers. `VIEW_ROOM=N`, or `--view-room N` for `tools/embed_wad.py` and `tools/play.py`, makes the lists N times as long and gives a view N times as much time. The program for playing has 2 there, which is enough for the fullest scenes of all [tests](#tests), and makes its steps a little longer; if something has been missing nevertheless, it says at its end in how many frames.

`isUnfinished(state)` says that a step has ended in the middle of a tic. Its frame is black then, and there is nothing to hear. The next step goes on with that tic, whatever its input says, so a caller can just take one after the other. One who does not want to miss an input word or a melting screen goes on with `ticOn(state,copy)`, where `copy` is the saved game that is being loaded, or any state, until the tic is over. Then `gameStepAfter(state,played,input)`, given the state before the tic and the one after it, does the rest of the step, and so do `soundStepAfter`, `musicStepAfter` and `netStepAfter`. That is what the program in `play/` does.

`tools/count.py`, or `make count` with a `WAD`, goes through the source as a circuit would, and counts operators, places in arrays, assignments, calls, rounds and returns, or says where a circuit would look into an empty table. An array that is indexed with a number from the state is a case of its own, since every entry matters that this can lead to. That is all of them, or if the array has records whose size is a power of two, one from each. So it also counts how often that happens, and how many entries matter in all. From the widths of the numbers it estimates how many gates with two controls (Toffoli gates) simple circuits for all of this would have, before anything has been uncomputed: as many as there are bits for a sum, a comparison or a choice, half the square of that for a product, one for each entry that matters of a constant table, and one for each bit of these entries if the array depends on the state. `--gates` shows which functions they are in. For the nine levels of the shareware version, one player, and frames of 320×200:

| | operations | places that depend on the state | entries that matter | gates with two controls |
|---|---|---|---|---|
| `gameStep` without sound, which draws the view twice, as the screen can melt from one picture to another | 545 million | 19 million | 2.1 · 10^10 | 1.0 · 10^11 |
| `netStep` with sounds and music, the step of the program in `play/`, which asks for the frames of a melting screen separately | 315 million | 10 million | 1.2 · 10^10 | 6.2 · 10^10 |
| `renderView`, one view | 179 million | 4.5 million | 9.2 · 10^9 | 3.1 · 10^10 |
| `ticOf`, the rules of the game | 40 million | 1.5 million | 1.7 · 10^9 | 2.1 · 10^10 |

More than a quarter of what a view takes is for looking into constant tables, most of them of texels. More than half of what the rules take is for the records of things. These also take 1.1 of the 1.8 million qubits of a state: there is room for 1,058 of them, with 32 numbers each.

This counts a function each time it is called. In a circuit that can call subroutines, each has to be there only once for every combination of classical arguments: for `netStep` these are 13,400 subroutines, with 14 million operations and 2.6 · 10^9 gates.

For another compiler, slq2d writes a step in Silq's intermediate representation (HQIR), and `hqir`, which optimizes that, makes OpenQASM of it. `src/circuit.slq` has a step as one function without parameters that have to be known before. It is given a state and an input word, and gives these back with the next state, the frame, and the numbers of the sounds that start.

```sh
make circuit WAD=/path/to/doom1.wad EPISODE=all SIZE=320x200 HQIR=/path/to/hqir
```

This writes `build/step.hqir` and `build/step.qasm`. For the shareware version, the former is 63 MB of text, and on the virtual machine of [the table below](#starting-the-game) it takes slq2d 18 seconds and 3.4 GB of memory. For this, Silq's frontend makes a function of every loop, and goes through what is in one again for each loop around it. So loops with a lot in them are in functions of their own here. slq2d can run HQIR, too. Once, and not as part of the tests, that was done with a whole step at full size, 600 steps into a game: it took four and a half minutes and 5 GB of memory, and the state and the frame are the ones that the step gives directly.

As a rule, `hqir` puts all functions into one to make OpenQASM, and has all gates in memory. That is out of reach for a step, but it works for single functions: `tests/test_circuits.py` does it with eight of them, slq2d runs the circuits, and what comes out is what the functions give directly. For a whole step, `make circuit` takes the option `--experimental-loops`, with which `hqir` writes functions as subroutines and loops as loops. With the patches for `hqir` that came out of this port, that gives:

| frames | text | subroutines | qubits | gates with two controls | to make it |
|---|---|---|---|---|---|
| 320×200 | 302 MB | 44,000 | 3.3 · 10^9 | 3.1 · 10^11 | 11 minutes, 4.0 GB |
| 160×100 | 257 MB | 34,000 | 1.7 · 10^9 | 1.7 · 10^11 | 7 minutes, 3.2 GB |

The gates are the ones that there would be with every call and every round of a loop written out. They are about three times as many as in the estimate: what is only needed on the way has to be uncomputed, and a sum takes two or three of them for each bit. slq2d does not run a program of this size yet, but there is a simulator that does, and fast enough to play with it.

### The game as a circuit

`make play-circuit` plays the game with every step run from its OpenQASM:

```sh
make play-circuit WAD=/path/to/doom1.wad HQIR=/path/to/hqir
```

The step is `playStep` in `src/play.slq`, the one of [the program in `play/`](#starting-the-game), with the view, the sounds and the music. slq2d writes it as HQIR, and `hqir --qasm --experimental-loops` makes OpenQASM of that, 268 MB of text. That program is given the state of the game, that of the music, what there has been where a level has holes, and the input words. Of what it makes of them, the player's program takes the next states, the frame and the samples. Everything else about playing is as usual, the options, recordings and saved games, too. Frames have 160×100 pixels if `SIZE` does not say something else.

`circuit/` is a simulator for circuits of this kind, and knows nothing about the game. A step only computes: all gates are X and swaps, mostly under conditions, and the state is a basis state, so a qubit is one bit. To do all gates of the table above one after the other would still take minutes. These things make that less:

- **What has no effect is not run.** A subroutine whose parts are all under one condition has that as its first parameter, and is not called where it does not hold.
- **What is uncomputed is cleared.** A circuit has to undo whatever it has computed on the way. Here it is enough to set these qubits to |0⟩, if that is what they were before. If a call has changed something else, and is undone when that has been looked at, what was there before is kept and put back, if this is less to do. And nothing is done to qubits that are cleared before something looks at them.
- **To look for an item in an array is to look it up.** A circuit goes down a tree of conditions to get to each item that a number can mean. The simulator tries every number to find out which subroutines do nothing else, and with which item, and then takes that.
- **A loop over single qubits is done for all rounds at once**, 64 of them at most, such as the one over the carries of a sum.
- **What a step needs is compiled.** Each subroutine becomes a function in D, which has the qubits in registers of the processor that it works on again and again. This is done for what comes up in a rehearsal, which goes through the menus, the automap, all weapons, several levels and what comes after them, and takes 7,312 steps with the shareware version. Of these, 61 are interpreted, and then every third one runs with what has been compiled for them. What comes up only later is interpreted, which takes about forty times as long, and is compiled when the program starts again.

Which parameter is the condition is in the names that `hqir` gives them, and so is which one is for results, which are |0⟩ before, and which for what is |0⟩ before and after. When something is interpreted, the simulator looks whether these are |0⟩, unless it is clear from the code. Every step of the rehearsal that runs as a circuit is compared with what the function gives, state, frame and samples, and if anything is different, there is no program. `circuit read --plain` takes none of this for granted and leaves nothing out, except that of the calls whose condition does not hold only some are done for each subroutine, to see that they change nothing. What looks into a constant table is still known by its form. Once, and not as part of the tests, a step 600 steps into a game has been run like that, with up to 30 such calls. This takes 5 seconds. The state, the frame and the samples are right, and all other qubits are |0⟩ in the end.

On the virtual machine of [the table below](#starting-the-game), which has two processors, with the shareware version, 44,100 samples a second, and one to four runs each:

| recording | 160×100: average | 99 of 100 below | 320×200: average | 99 of 100 below |
|---|---|---|---|---|
| the title sequence with its three demos, 11,700 steps | 47 ms | 85 ms | 81 ms | 139 ms |
| the automap of E1M1 for 400 steps, and the way there | 22 to 28 ms | 44 to 74 ms | 37 to 41 ms | 84 to 115 ms |
| a short visit to E1M1 with menus and a saved game, 547 steps | 35 to 43 ms | 65 to 73 ms | 62 to 65 ms | 127 to 164 ms |

In every step of these recordings the digests of the state, the frame and the samples are the same as those of the function, and in all 7,312 steps of the rehearsal with frames of 160×100, too. The function takes 1 to 3 ms. A tic of the original is 28.6 ms, so on this machine the game is slower than it should be. A step takes one of the processors, and no other things are done at the same time.

This is for Linux, and for one player. What is left of a tic that needs more than one step is done by functions, and so is putting a saved game in place. The first time, it takes this machine 17 minutes to build it for 160×100 pixels, ten of which are for `hqir`, and up to 3.6 GB of memory. 480 MB of that are kept. For 320×200 it is 318 MB of OpenQASM, 25 minutes and 5.7 GB.

## Rendering

The view is what the original draws, pixel by pixel. That walks through the BSP tree of the level from front to back and leaves out what is behind the viewer or behind something solid. It draws each line on the way column by column, and keeps for each column how much of it is still open above and below. Then come the floors and ceilings, row by row, and then things, textures with holes and the weapon from back to front, each cut off by the walls before it. What the original computes in 16.16 bits is computed in 16.16 bits here, with the same tables, so textures swim and slip by a texel in the same places.

Here all of this is a number of loops, one after the other, none of which is inside another one that has to wait for something:

- **The walk** has a stack of its own and draws nothing, but makes a list of the parts of walls that can be seen, and one of the sectors that it comes by. In a round it looks at one line, or at the box around one side of a node.
- **Columns** come next. A loop goes through those of the view from left to right, and in each through the parts of walls that are there, from front to back, a wall in a column in each round. It keeps which rows are still open there, and gives two lists: strips of walls, which are rows below one another with one texture, and the rows that are left for floors, ceilings and the sky.
- **The picture** has the columns of the view one after the other, with four pixels in a number. Strips are drawn into it in the order of their columns, eight rows in a round, and where a wall leaves something open, it says which floor or ceiling is there.
- **Floors and ceilings** consist of rows. Where a pixel has another floor or ceiling than the one on its left, a row starts, and what it looks like from there on is computed for all of these in turn. Then one pass over the picture, again column by column, gives them their colours, while each row knows where on its flat it is. The same pass colours the sky.
- **Things, textures with holes and the weapon** come after that. Another loop goes through the columns, and in each through what is there from back to front, and lists its posts, which are strips without a hole, as far as the walls before it leave them. From the last one to the first, what others hide is taken off again, and the rest is drawn like the walls.
- **Lists have fixed lengths.** There is room for 256 parts of walls and 128 things, and as in the original, what is beyond that is not drawn. Different floors and ceilings can be 254, twice as many as in the original, which ends when it has not enough room. How long the other lists are says [`src/bounds.slq`](#the-size-of-a-step). With `LIMITS=none` all of them are longer: up to 4,096 parts of walls, as many things, 2,046 floors and ceilings, eight times as many sectors and posts, and twice as much of the rest.
- **Where nothing is drawn**, because a level has a hole there or a wall no texture, the original shows what is still on its screen. `netStep` shows the same, since it is given that screen, which is part of no state; with the other steps, the view is black there. As in doomgeneric and in Chocolate Doom it is the last frame that shows, while the versions for DOS drew on several pages by turns. Where the original reads beyond the end of a patch, which is something else each time, there are zeros.
- **Animated pictures** change with the tic in the state, by the position of their names in the WAD as in `P_UpdateSpecials`. The step renders before it counts the tic, which is the order in Doom.
- **Drawing changes the state** in two ways, as in the original: the lines that have been drawn are marked, which is what the automap shows, and the blur of what is partly invisible goes on from pixel to pixel and from tic to tic.
- **In front of the view and instead of it.** All pictures are first collected in a list with their places on Doom's screen of 320×200, texts included, and then painted over the frame. At that size every pixel is Doom's, down to a glitch: when the player picks up a weapon, the box around its number in the status bar changes.
- **Smaller views and low detail** are numbers at run time, since the player can change them in the options. The arrays keep the size of the frame.
- **Frames of another size** than 320×200 are what the original draws when other numbers for the size of its screen are compiled into it, with two exceptions: how bright something is at a distance, and how much of the screen the weapon takes, do not depend on the number of columns. Pictures show what lies under the middle of a pixel, and the automap draws the same lines at any size, one pixel wide.

`renderView[width,height,shading,keeping](world,eye,window,player,blur,before)` returns the frame, the lines with their marks, where the blur goes on, and whether there has been room for all of the view. A frame has one palette index per pixel, row by row, and eight of them in a number; `pixelsOf[width,height]` in `src/frames.slq` gives each a number of its own. With `keeping`, what has been there before shows where nothing is drawn, and without that it is black there. The eye is given as x, y, z (16.16), angle (32-bit binary angle), tic, extra light and a fixed colour map, and the window says which part of the frame the view takes. `presentFrame[width,height,colorEnabled]` turns palette indices into bytes, given the number of a palette and that of a gamma correction. `screenOf[width,height,shading](state,seat)` is the whole screen, with the state after drawing it, and `screenOver`, which has one argument more, the same over another one.

## Sound

As in `s_sound.c`, eight sounds can play at once. One that starts takes a free channel, or that of a sound which does not matter more, and ends whatever its maker has been sounding before. How loud it is depends on how far away its maker is, and which side it comes from on where that is from the player's view; both change while it plays. All of this happens at the place in the tic where the original does it, and is part of the state.

The samples are those of the WAD, which are played at 11025 a second and come in 8 bits; a sound at another rate is converted when the module is generated. They are multiplied by the volumes of the two sides, which `i_sdlsound.c` computes from 0 to 255, added up and cut off at 16 bits. Other versions of Doom leave that to a sound card or to SDL, which rounds a little differently.

The music is that of an AdLib card. Its driver takes the events of a song, 140 times a second, and distributes the notes over nine voices, some instruments taking two; when there are not enough, notes of the later channels go first. The chip is a Yamaha YM3812 (OPL2). Each voice has two sines, of which one shifts the phase of the other or is heard next to it, and each of those has an envelope, one of four waveforms, and possibly tremolo and vibrato. The chip makes 49,716 samples a second; a sample that comes out is the mean of what it does in that time. All of this is integer arithmetic on 400 numbers, plus a table of sines and one of powers of two with 256 entries each, as on the chip.

The driver follows `i_oplmusic.c` of Chocolate Doom, which behaves like the DMX library in the original, and the chip follows Nuked OPL3 in the version that Chocolate Doom has, Tony Gies's Nuked-OPL3-fast. Differences: the events of a song are aligned to the tics of the game, four times in each; the driver writes all registers of the chip at once, where the original waits a few microseconds after each; and a voice that is taken away from one note for another always starts anew.

A song can be in MUS format, like those of the original, or in MIDI format, like those of Freedoom. The tracks of the latter become one list of events when the module is generated, with the times that its tempos give, and each event happens at the first of the four times in a tic that is not before it.

## Assets

`tools/embed_wad.py` takes one map (`--map E1M1`), an episode (`--episode 2`) or the whole game (`--episode all`) and writes typed global tables, with a JSON manifest next to them. In Doom II the maps are called `MAP01` and so on, and all of them are one episode. The result depends only on the WAD, and on others if they follow it: then all lumps are in one directory, in which the last one of a name counts, as in `w_wad.c`.

- **Maps**: lines, sides, sectors, nodes, blockmap and REJECT, segs, plus what Doom derives from them when it loads a level, the things, and where players start. What only games with several players have is left out unless there is room for them. Several maps share one numbering of everything, so a number means the same line or sector wherever it is mentioned; the low bits of a line's or a sector's number are its place in the state. Numbers that belong together share an entry of 64 bits: where a line starts and how far it goes are one, and its flags, special and tag another. So there are fewer entries to select from, and slq2d needs less memory, which is about 450 bytes for each entry, and two and a half times as much for HQIR.
- **Artwork**: the textures, flats and sprites that the maps can show, including all frames of animated pictures, both faces of switches, and every state that anything in the maps can get into. Walls and things are drawn from the patches as they are in the WAD, in tables of bytes, eight in an entry: one for walls and the sky, and one for things and for textures with holes. A texture has a table that says where each of its columns is. Those that several patches cover are composed first, as in `r_data.c`, down to its peculiarities: where only one patch covers a column, it does not matter how high the patch is placed, which shows in the sky of the shareware episode, and a side with the first texture of a WAD, which is number 0, counts as one without a texture. What has holes also has a list of the posts in each column, as in a patch, and with that how many of them end above a certain row, since those can be left out if a wall hides them.
- **Pictures**: the artwork of the title, the menus, the status bar, the font, the intermission and the ending, and the text screen that comes last. Eight pixels are packed into one `uint[64]`, and so are 64 bits that say where a picture is transparent, if it is anywhere; colour 0 is a colour like any other. What a WAD does not have is not drawn.
- **Texts and menus** are not in a WAD; they come from the Doom source, as do the places on the intermission maps, the order of the levels in Doom II and the cast at its end.
- **Demos** of version 1.9 on maps that are embedded, with all rules, for no more players than there is room for; others are passed over. By [the rules of Boom](#levels-for-boom), those of Boom 2.02 instead.
- **Sounds** that can be heard in the embedded maps and the menus.
- **Songs** of the embedded maps, the title, the intermission and the ending, as lists of events, and the instruments.
- **Doom's tables**: states, object types, weapons and random numbers under their original names (`S_`, `MT_`, `SFX_`, `A_`, `MF_`). `finesine` and `tantoangle` are computed; the tests compare digests with the original tables.

The nine maps of the shareware episode together take 12 MB of Silq source, E1M1 alone 6 MB, and Freedoom's two games 59 MB with 36 maps and 63 MB with 32.

With a single map or episode the program works, too: whatever would lead to a map that is not embedded leads to the first one that is, and an episode that is not embedded shows a notice when it is chosen for a new game.

`--raw-output` additionally embeds every byte of the WAD as chunked Silq arrays (`rawWadByte(index)`); nothing in the port reads that.

## Build and run

The tools are written in Python, which has to be version 3.10 or later, and need no packages. The Silq code is type-checked and run by [slq2d](https://github.com/silq-lang/slq2d), a submodule that links Silq's own frontend, emits D from the type-checked, lowered tree, and runs that. It pins a Silq commit as a submodule of its own; the first build checks that out and fetches its D compiler:

```sh
git submodule update --init --recursive
make slq2d
make test
```

When the submodule has moved, `make slq2d` builds it again; until then, `make` says that the program is older than its source.

The tests need no WAD. With one:

```sh
make verify-real WAD=/path/to/doom1.wad     # also check and run the real maps
make preview-real WAD=/path/to/doom1.wad    # walk around E1M1, frames in test-output/
```

By hand:

```sh
python3 tools/embed_wad.py /path/to/doom1.wad --map E1M1
slq2d/build/slq2d --run='runReplay[320,200,true,true,true]([1,1,17,64]:!uint[64][])' src/replay.slq
python3 tools/preview.py --keys '1*35,17*8,1*35' --every 13
```

`runReplay` calls `gameStep` once per input word, measures each frame and all sound events, and returns the final position, angle, health, tic and a digest of the whole state, then digests of the frames and sounds. The digests are for comparing runs, not cryptographic. `runProgram` does the same from the title on, and `tools/preview.py --title` shows it: `--title --keys '0*5,4096,0,64,0,64,0,64,0*80' --every 10` opens the menu, starts a new game and lets the screen melt. With `--sound FILE.wav` it writes what is heard instead, music included unless there is `--no-music`.

| Target | |
|---|---|
| `make generate` | write `generated/doom1_assets.slq` and its manifest |
| `make generate-raw` | also embed the whole WAD byte by byte |
| `make check`, `make check-raw` | generate, then type-check and translate without running |
| `make smoke` | also run the small default replay |
| `make test`, `make verify` | the test suite |
| `make count` | count what a step comes to for a circuit, see [The size of a step](#the-size-of-a-step) |
| `make circuit` | write a step with frames of `SIZE` as HQIR and as OpenQASM, `build/step.hqir` and `build/step.qasm`; needs `HQIR`, see there |
| `make golden` | record what the original does in the test scenarios; needs `DOOMGENERIC`, for the music and the patches for DeHackEd `CHOCOLATE_DOOM`, and for the rules of Boom `PRBOOM_PLUS` |
| `make verify-real` | the test suite, `check` and `smoke`, with the user's WAD |
| `make preview-real` | play `KEYS` on the user's WAD and write PNG files of `SIZE` |
| `make play` | build the game as a program with a window, and start it with `ARGS` |
| `make play-circuit` | the same with [every step run as a circuit](#the-game-as-a-circuit), for one player; needs `HQIR` |
| `make windows` | build it as [a program for Windows](#for-windows) |
| `make clean` | remove everything generated here |
| `make clean-cache` | remove the builds that are kept elsewhere, see [Starting the game](#starting-the-game) |

Variables: `WAD`, `PWAD` ([what is added to it](#adding-to-a-game)), `MAP` (one map, by default the first one), `EPISODE` (all maps of an episode instead, or `all` of the game), `PLAYERS` (how many can play together: 1, or 4 for `make play`), `PACK` (which game with the levels of Doom II this is), `THINGS` (how many more monsters, shots and the like there is room for than usual), `VIEW_ROOM` (how many times as long [the lists for a view](#the-size-of-a-step) are), `DEAD_BRANCHES` (`skip` for [a faster program](#starting-the-game)), `LIMITS` (`none` for levels that are [too much for the original](#adding-to-a-game)), `RULES` (`boom` for [levels for Boom](#levels-for-boom)), `KEYS`, `SIZE`, `ARGS`, `PYTHON`, `SLQ2D`, `HQIR` (the program `hqir`), `SILQ_SRC` (another Silq checkout to build slq2d with), `WINDOWS_LDC`, `RAW_CHUNK_SIZE`.

## Playing

### Getting a WAD

What is needed is an IWAD, the WAD file of a whole game. One for Doom has maps that are called `E1M1` and so on, one for Doom II has `MAP01` to `MAP32`:

- `doom1.wad` of the shareware version of Doom, which has the first episode. Debian and Ubuntu have it as the package `doom-wad-shareware`, in `non-free` and in `multiverse`.
- `doom.wad` of the registered version, with three episodes, or of The Ultimate Doom, with four.
- `doom2.wad` of Doom II. It has not been tried here, for lack of one; what has been is the next one.
- `tnt.wad` or `plutonia.wad` of Final Doom, which are Doom II with other levels, other names for them and other texts. They are known by textures that Doom II has not (Freedoom has them as well, but says that it is Freedoom). Their rules are those of the program that came with them first, in which lost souls bounce off the floor, and who goes through a teleport stays as high as he was and falls. They have not been tried here either, only a made-up WAD that is taken for the first of them.
- `freedoom1.wad` and `freedoom2.wad` of [Freedoom](https://freedoom.github.io/download.html), two free games: Phase 1 is for Doom and has four episodes, and Phase 2 is for Doom II. They are in the download "Freedoom: Phase 1+2" and in the package `freedoom` of Debian and Ubuntu.
- `freedm.wad` of FreeDM, the third game of that project, which is for several players: it has 32 levels for Doom II that are made for deathmatches, without any monsters. It is the download "FreeDM" on the same page and the package `freedm`.
- `lt1.wad` and `lt2.wad` of [Lotan's Tomb](https://lotanstomb.nfshost.com/), two free games made from Freedoom, one for Doom with four episodes and one for Doom II, from its "Main build"; the "Demo build" is smaller and has a single episode.

The packages put these files into `/usr/share/games/doom`. A WAD can have any name:

```sh
make play WAD=/usr/share/games/doom/freedoom1.wad
make play WAD=/usr/share/games/doom/freedoom1.wad EPISODE=2    # less to build
make play WAD=/usr/share/games/doom/freedoom2.wad
make play WAD=/usr/share/games/doom/freedoom2.wad MAP=MAP07
```

Freedoom, FreeDM and Lotan's Tomb are under the BSD licence with three clauses, so their copyright notice and licence have to go along with copies, and also with a program from `make play`, which contains data from its WAD.

### Adding to a game

Most levels that others have made for Doom come in a PWAD, a WAD file that adds to a game or replaces something in it. `PWAD` names such files, separated by spaces, and does the same as the original's option `-file`; if two of them have the same level, the later one counts:

```sh
make play WAD=/path/to/doom2.wad PWAD=levels.wad
make play WAD=/usr/share/games/doom/freedoom2.wad PWAD="levels.wad music.wad"
```

In the original, the sprites of such a file count instead of all those in the game, not together with them, and so do its flats. `MERGE` names files whose sprites and flats belong among those of the game, as the option `-merge` of DeuTex and of Chocolate Doom does. Everything else in them counts as with `PWAD`:

```sh
make play WAD=/path/to/doom2.wad MERGE=monsters.wad PWAD=levels.wad
```

Levels that have been made for one part of Final Doom can be added to another game, too; `PACK=tnt` or `PACK=plutonia` gives it the names, the texts and the rules of that part, as Chocolate Doom's option `-pack` does.

What works with version 1.9 of Doom or Doom II should work here, too. For this, Freedoom is made to take the place of these games: Phase 1 that of Doom, and Phase 2 that of Doom II. The following have been made for several players, and all of them for Doom II:

- [Memento Mori](https://www.doomworld.com/idgames/themes/mm/mm_allup), 32 levels, most of them for cooperative play;
- [Cooperative](https://www.doomworld.com/idgames/levels/doom2/a-c/co), six levels for nothing else;
- [DWANGO 20th Anniversary Edition](https://www.doomworld.com/idgames/levels/doom2/deathmatch/megawads/dwango20), 32 levels for deathmatches, nearly all of them from the years 1994 to 1998.

On all of their levels, the port does the same as the original when it is given random commands (see [Tests](#tests)); nobody has played them through here.

Some of them come with a patch for [DeHackEd](https://doomwiki.org/wiki/DeHackEd), a program that changed what the original has in itself: what things and weapons are, which states they go through and what they do in them, numbers, texts and cheats. `DEH` names such files, as the option `-deh` of Chocolate Doom does:

```sh
make play WAD=/path/to/doom2.wad PWAD=levels.wad DEH=levels.deh
```

Everything counts that counts in Chocolate Doom. From the format BEX, which came with Boom, there are also texts and actions by their names, par times, and names for the bits of things, and a patch can begin with one of its sections, without the line that says what it is. Where several patches change the same, the last one counts. The build lists what it does not understand. A patch can also be in a WAD, as the lump `DEHACKED`; that of Freedoom and those in WADs that are added count without `DEH`, unless `tools/play.py` gets the option `--nodeh`. The tables in the generated module are what a patch leaves of them, so a build is for one set of patches, and whatever they do not touch is as fast as without them. Actions that begin in the middle of others, such as those of barrels that explode at once when another one does, do so to a depth of 128 or more, for which there is room for 1,064 [jobs](#the-size-of-a-step) at a time, and 1,024 states can follow each other without any time in between; the original goes on until it crashes.

Some levels only need an engine without the limits of the original. That ends when more than 128 different floors and ceilings are in sight, leaves out what is more than 256 parts of walls or 128 things, and goes astray when a step touches more than 8 lines with a special, or a shot crosses more than 128 lines and things. `LIMITS=none` takes these limits away:

```sh
make play WAD=/path/to/doom2.wad PWAD=vast.wad LIMITS=none
```

Then a level can also have names of textures and floors that are not in the WAD, with which the original ends. As in Crispy Doom, there is nothing on such a wall and sky in the place of such a floor or ceiling, and the build says which names these are. Lines without sides, which are only in the way, can be in any level, and so can a `BLOCKMAP` of up to 65,536 numbers, twice as many as the original can count.

As in the original, nothing can be added to the shareware version.

### Levels for Boom

[Boom](https://doomwiki.org/wiki/Boom) gave those who make levels more to build with in 1998, and many levels need it, or one of the later programs that can do the same. `RULES=boom` makes the rules those of Boom 2.02:

```sh
make play WAD=/path/to/doom2.wad PWAD=levels.wad RULES=boom
make play WAD=/path/to/doom2.wad PWAD=levels.wad DEH=levels.bex RULES=boom
```

[10 Sectors](https://www.doomworld.com/idgames/levels/doom2/Ports/megawads/10sector) and [The Return](https://www.doomworld.com/idgames/themes/TeamTNT/return/) are for Boom, for example, and [The Community Chest](https://www.doomworld.com/idgames/levels/doom2/Ports/megawads/cchest), with a patch, for Boom or ZDoom. Each has been tried with Freedoom's Phase 2, too. With these rules, there is what such levels can have:

- 130 more types of lines, and the 20,608 whose numbers say bit by bit what they do: floors, ceilings and lifts of all kinds, some of which go up and down together, stairs, crushers, doors for any key or all of them, teleporters that nobody hears, and switches for nearly everything that otherwise takes a step across a line. Sectors can hurt, be secret and blink at the same time.
- Ice and mud; walls, floors and ceilings that move, some of which carry things along, all the time or while a sector goes up or down; wind, currents, and places that push or pull.
- Surfaces, like that of water, with other heights and other colours for whoever is under them; light that comes from other sectors; walls and things that one can see through.
- What a WAD brings along for all this: which pictures are switches or change (`SWITCHES` and `ANIMATED`), colour maps (between `C_START` and `C_END`), mixed colours (`TRANMAP`), and another text for the end (`ENDBOOM`). A map can come without a `BLOCKMAP`, or with any names of textures and floors, as with `LIMITS=none`, and there are no limits either.
- Sprites and flats of all WADs belong together, so `MERGE` is the same as `PWAD`.
- Patches for DeHackEd are read as PrBoom+ reads them. There, numbers can have the base 16, sprites, sounds and songs can have other names, `DEH` counts more than what is in a WAD, and spaces and comments matter more.

Everything else follows Boom, too, and even in a level for the original that is not the same game: random numbers come from somewhere else, whatever is pushed can fall from a ledge, monsters go back to whom they were after before, pain elementals spit as many lost souls as they like, but not through walls, what an arch-vile wakes is no ghost, and so on. So `RULES` is for levels that need it. Demos of the original would soon show something else and are passed over; those that Boom 2.02 has recorded with its usual options are played.

The model is PrBoom+ 2.6.66 at its compatibility level 9, which stands for Boom 2.02. After every tic the state is the same (see [Against PrBoom+](#against-prboom)), but not everything is there:

- What is around the levels is that of the original: the menus, the status bar without another one over the view, the automap without colours for locked doors, the cheats, the title sequence, and the tally, which has no total time. The options are those that Boom has at first: monsters remember, there is ice, mud and wind, and guns do not kick.
- Of what came after Boom, only skies from other sectors are there, which MBF brought (types 271 and 272). Levels for MBF or ZDoom, or with `UMAPINFO`, can need more, and nodes have to be in the format of the original.
- The colours under water that Boom has for levels without some of their own (`WATERMAP`) follow from the palette by a formula. With that of Doom, these are the same.
- Where a program with a clock would take the time for that, the random numbers of a game follow from the tic at which it begins.

### Starting the game

```sh
make play WAD=/path/to/doom1.wad
```

builds a program and starts it. It has the whole game, unless `EPISODE` or `MAP` choose a part of it. `SIZE` is the size of a frame, and `ARGS` has options for the program. `build/play/doom` starts the program without make. SDL 2 has to be there when a window opens, but not for building. The program has been tried on Linux and, with Wine, on Windows (see [below](#for-windows)).

On the virtual machine of the table below, which has two processors, a build takes about a minute, and 3 GB of memory for the shareware version, 4 GB for FreeDM, and 4.5 GB for all of Freedoom's Phase 1 or Phase 2. But it is kept, so going back to another WAD, episode or size, or to code as it was before, takes no time. `build/play` is a link to the build that has been asked for last. They are in `~/.cache/doom.slq` (or `$XDG_CACHE_HOME/doom.slq`, or `$DOOM_SLQ_CACHE`), each named by a hash of what it has been made from: the WAD, the code, slq2d, the D compiler with its options, and the processor. One takes 30 to 150 MB. The ten that have been used last stay, for up to 30 days, and `make clean-cache` removes all of them. For the tests and `tools/preview.py`, slq2d keeps the programs that it runs in the same place, unless `SLQ2D_CACHE` is set, so repeating them saves the time for compiling D.

| Key | |
|---|---|
| arrows | walk and turn; move in a menu |
| W, S | walk |
| A, D or comma, period | step to the side |
| Ctrl | fire |
| Space, E | use |
| Shift | run |
| Alt | step to the side instead of turning, with the arrows and the mouse |
| 1 to 7 | weapons, where 3 goes back and forth between the two shotguns of Doom II |
| Tab | automap, and on it: F follow the player or not, G grid, M mark a place, C clear the marks, + and − (or the two keys before Backspace) closer and farther, 0 all of the level |
| Escape | menu; there Enter chooses, Backspace goes back, letters go to its items, and Y and N answer questions |
| Pause | pause |
| Enter | show the last message again |
| + and − | make the view larger or smaller; the largest has no status bar |
| F1 | help |
| F2, F3 | save the game, load one |
| F4 | volumes |
| F5 | high or low detail |
| F6, F9 | save the game quickly, always in the place that has been chosen the first time, and load it quickly |
| F7, F10 | end the game, quit |
| F8 | messages or not |
| F11 | gamma correction, for a darker screen or a brighter one |
| F12 | in a game with others, look through the eyes of the next one |
| T | in a game with others, write to all of them: the text, then Enter; or instead of a text Alt with a digit for one that is always the same, such as "Help!" |
| G, I, B, R | with more than two, write to one of them, by the colour: green, indigo, brown or red |
| Alt+Enter | fill the screen, or go back to a window |

The mouse does what it does in the original, with the default settings of Chocolate Doom. It turns the player and walks forward and back; its left button fires, the middle one walks, and while the right one is held, moving the mouse is stepping to the side. A double click of the middle or the right button uses what is ahead, and the wheel changes the weapon. Of the steps that the mouse makes in a tic, those beyond the tenth count twice, as with the drivers of the time; `--mouse-threshold` and `--mouse-acceleration` change these two numbers, and the options of the game make all of it faster or slower. With `--novert` the mouse does not walk, and with `--no-mouse` it does nothing.

All this can be done with a gamepad, too, if it is one that SDL knows: the left stick walks and steps to the side, the right one turns the player, the faster the farther it is moved, and the four buttons for directions walk and turn. The right trigger fires, A uses, X or the left trigger runs, and the buttons over the triggers change the weapon. Y is the automap, Back the pause, and Start the menu, in which A chooses or says yes and B goes back or says no. When a saved game wants a name, A gives it one with the date and the time. `--no-joystick` leaves gamepads alone. They have been tried only with one that SDL pretends.

The cheats are those of the original, which are typed in a level: `iddqd` (nothing hurts), `idkfa` and `idfa` (all weapons, with and without the keys), `idspispopd`, or in Doom II `idclip` (walk through walls), `idclev` and two digits (to another level: an episode and a number, or the number of a map), `idmus` and two digits (its music), `idbehold` and V, S, I, R, A or L (power-ups), `idchoppers` (a chain saw), `idmypos` (where one is), and on the automap `iddt` (everything, and the second time also what is there). Only that last one works in a game with others, and only `idclev` and `iddt` on the highest skill level.

A saved game has a name, which is typed when a place for it has been chosen; without one, it is not saved. The names of games that are there can be changed or kept.

In a menu, moving the mouse moves the marker and the sliders, the left button chooses, and the right one goes back. As in the original there is no pointer, which would have nothing to do with that. It is there in the title sequence and while the game is paused, and can leave the window then.

When the program ends, the text that the original leaves behind on the screen of DOS stays in the terminal that it has been started from, if there is one with room for 80 columns; `--no-text-screen` turns that off.

Saved games are states, written to a directory in `saves/` (`--saves DIR`) that is named by a hash of what gives them their meaning: the generated assets, `src/world.slq` and `src/state.slq`, without comments. So builds that differ in something else, such as the size of a frame, go on from each other's saved games, and all others, such as those with another WAD, have their own and leave these alone.

`--record FILE` writes the input words of a run, and `--replay FILE` takes them from there instead of keyboard and mouse. Together with `--digests` it opens no window and does not wait, but prints digests of the level, the state, the frame and the samples of every step. So one can play for a while and then have another build repeat it, for example one whose code has gone through another compiler, and compare:

```sh
build/play/doom --record keys.txt
build/play/doom --replay keys.txt --digests > here.txt
python3 tools/preview.py --project build/play --title --keys @keys.txt --every 35    # frames of the same run
```

The options of the game, and those of the program that are not only for one run, are kept in the file `default.cfg` in the directory for the saved games of all builds, or in another file with `--config FILE`. It is written when the program ends, and has a name and a value in each line, as that of the original does; names that the original or Chocolate Doom has mean the same here. It says how many steps of the mouse count more, whether the player always runs (`always_run`), what Alt with a digit writes to others (`chatmacro0` to `chatmacro9`), and what every key and button does, which can be changed there. There can be several, by the names that SDL gives to keys, which are those on a keyboard from the USA, and to the buttons of gamepads:

```
always_run                1
key_up                    "Up" "W" "Keypad 8"
key_use                   "Space" "Return"
mouseb_use                "right"
mouseb_strafe             ""
joyb_use                  "a" "rightstick"
```

One step is one frame, so none can be left out, and if steps take longer than a tic, which is 28.6 ms, the game becomes slower. At its end the program says how long they have taken. On a virtual machine with a 2.1 GHz Xeon, with the whole game, room for four players, frames of 320×200, music, and 44,100 samples a second, in four runs each:

| recording | average | 99 of 100 below | slowest |
|---|---|---|---|
| the title sequence with its three demos, 11,700 steps | 3 ms | 4 to 5 ms | 16 to 17 ms |
| the automap of E1M1 for 400 steps, and the way there | 1.5 to 2 ms | 5 ms | 14 to 17 ms |
| a short visit to E1M1 with menus and a saved game, 547 steps | 2.5 ms | 5 ms | 16 to 19 ms |
| a game of three players on E1M3, as one of them sees it, 500 steps | 2 ms | 4 to 6 ms | 13 to 14 ms |
| the title of Freedoom for Doom and its first demo, on E1M6, 2,500 steps | 3.5 to 4.5 ms | 7 to 9 ms | 13 to 23 ms |
| the title of Freedoom for Doom II and its first demo, on MAP03, 3,050 steps | 3 to 3.5 ms | 5 to 6 ms | 18 to 20 ms |
| the title of FreeDM and its first demo, of four players on MAP21, 3,050 steps | 2.5 to 3.5 ms | 4 to 6 ms | 15 to 18 ms |
| the first map of The Community Chest by the rules of Boom, 3,177 steps | 6 ms | 11 to 12 ms | 31 to 39 ms |

The slowest step has nearly always been the first one of the program, in which the branches that are not taken cost most; the longest of the others mostly took 4 to 20 ms. Of the instructions in the first 900 steps of the title sequence, drawing takes about two thirds, the music nearly a quarter, and the rules of the game 7 %. Frames of 640×400 take more than twice as long, 7 ms on average, so `SIZE=640x400` can be played, too. When a level starts, every step of the melting screen computes its beginning again; on Freedoom's E4M7, the map with the most things, such a step takes 7 ms.

These times include everything classical in the branches that the state does not take, and after a `return` that it has taken, since a quantum computer would have to do that as well. `make play DEAD_BRANCHES=skip`, or `--skip-dead-branches` for `tools/play.py`, lets slq2d leave it out. The game is the same then, and a little faster, and the slowest step of the title sequence takes 4 to 9 ms.

slq2d makes an object file of `src/play.slq`, with `--object` and a `--root` for each function in it, and a file that declares these functions, for the program in `play/`, which is in D. For Windows it only translates them, with `--emit-d`, and the D compiler does the rest. `play/game.d` is the only file that knows what the code from slq2d looks like, so if the functions come from elsewhere, that is what has to change. The others are `main.d` with the loop, the clock, saved games and recordings, `net.d` with the network, `window.d` with the picture, the keys, the mouse and the sound, `pads.d` with gamepads, `keys.d` with what the keys mean, `bindings.d` with those that can be changed, `settings.d` with what is kept, `terminal.d` with the text at the end, and `sdl.d`, which declares and loads the part of SDL that is used.

### For Windows

Linux can build a program for 64-bit Windows, too. The D compiler for that is the same, but it takes the libraries of the LDC for Windows, which a script of Silq fetches; that needs `wget` and `7z`:

```sh
(cd slq2d/silq && ./dependencies-xwindows-release.sh)
make windows WAD=/path/to/doom1.wad
```

`build/windows/doom.exe` is the whole game with everything that it needs of the WAD, and can be copied to another computer. Next to it has to be `SDL2.dll`, from the file for `win32-x64` of a [release of SDL 2](https://github.com/libsdl-org/SDL/releases). The options for the build and those of the program are the same as above. It is made for processors with SSE 4.2 (x86-64-v2), unless `tools/play.py` gets other options with `--dflags`. `WINDOWS_LDC` names the directory of the LDC for Windows if it is somewhere else.

So far this has been tried with Wine 9 only, not with Windows itself. There the program does the same as that for Linux in every step of the recordings above, about as fast; the window, keys, mouse, saved games, settings, network games and the text at the end work as well. Sound has been tried only with the dummy driver of SDL, since there was no sound card.

### Playing together

Up to four can play over a network, each with a computer of his own. One of them is the host, who chooses the map and the skill level and says how many there will be, and the others join him:

```sh
build/play/doom --host 3 --map E1M3 --skill 4    # waits for two others
build/play/doom --join HOST                      # each of the others, with the name or address of that computer
```

Or `make play` with these options in `ARGS`. All of them need the same version of this code, built for the same WADs, the same maps and as many players; the program checks that. The size of the frames and the number of samples can differ. The others reach the host through UDP port 5029 with IPv4, or another port that he chooses with `--port N` and they add to his address as `HOST:N`; a router or a firewall in between has to let that through. They need not reach each other. There is no password: whoever can reach the port while the host waits can join. With `--host 1` one can see alone what is different in such a game.

The players are friends unless the host says `--deathmatch 1` or `--deathmatch 2`, which are the two kinds of [deathmatch](#several-players); with `--timer N` a level of one ends after N minutes. `--respawn`, `--fast` and `--no-monsters` are the options.

All levels of the shareware version and of Freedoom have places to start for four players and at least four more for deathmatches, and most of them have more in them when there are several players. Those of FreeDM are for deathmatches only: without `--deathmatch` there is nothing to do in them (see [Getting a WAD](#getting-a-wad)). There are also levels that others have made for one or the other (see [Adding to a game](#adding-to-a-game)).

```sh
make play WAD=/usr/share/games/doom/freedm.wad ARGS="--host 2 --deathmatch 2 --timer 10"
make play WAD=/usr/share/games/doom/freedm.wad ARGS="--join HOST"
```

Only input words go over the network. The host sends those of all players to everybody, and nobody takes a step before he has them, so the game is as fast as the slowest computer and stops while a connection does. A word is for a step that comes some tics after it, so that it has the time to get around; the program finds out how many that takes, one in a local network, and `--delay N` sets it. Messages can get lost or overtake each other. Once a second every computer tells the host a digest of its state, so if one of them ever computes something else than the others, that shows at once. Whoever quits, or has not been heard for ten seconds, has left, and the others go on; the program of the host does its part until they have left, too.

When somebody saves the game, all have a copy, in the directory `together` next to their other saved games, and with `--load N` for all of them the game goes on from that in place N. `--record` writes the words of all players, and `--replay` with `--player N` shows such a game again as player N has seen it. `--host` and `--join` also take the words of the player here from a recording, so with `--digests` some programs can play a network game among themselves; the tests do that.

## Tests

Everything runs through slq2d. Expected values are computed in Python, independently of slq2d, so the tests check both the port and slq2d; where the two disagree, `silq --run` on a small expression tells which is wrong. The WADs are built by the tests from generated patterns; no Doom data is involved.

- `test_render.py` compares views of 640×400 and of 427×241 with those that the original draws when these numbers are compiled into it, and those from 120 places in levels made at random, and checks the palettes with the gamma correction.
- `test_embed_wad.py` compares the generated tables with the scenes and with what they are made of, and covers composition, packing, animation order, sprite rotations, texts, menus, demos, sounds, WADs that add to others or are merged with them, for which Chocolate Doom's own code is the model if `CHOCOLATE_DOOM` is set, and malformed input.
- `test_dehacked.py` checks how patches for DeHackEd are read, what is left of the tables, and where the tools take them from, and compares the names of texts with the source of the original.
- `test_fixed.py` compares the arithmetic with models of the C functions at the edges and at random.
- `test_game_step.py` checks input, purity, replays, samples, that time stands still while the screen melts but sounds go on, saving, loading and quitting, and that the computers of several players agree.
- `test_bounds.py` checks that a tic can take several steps, that a view says when something is missing, that a step stays as small as it is, and that `tools/count.py` counts right.
- `test_circuits.py` writes eight functions as HQIR, has `hqir` make OpenQASM of them and slq2d run that, and compares this with what they give directly, if `HQIR` names `hqir`. It does the same with OpenQASM that has loops and subroutines and the simulator in `circuit/`, and checks that a whole step can be written as HQIR.
- `test_simulator.py` tries that simulator on random programs like those of `hqir` (`random_circuits.py`), whose gates are also done one after the other, and on some that do not keep what the names of their parameters promise.
- `test_screens.py` compares pictures, the melting screen and the automap, at sizes that the original does not have, with models.
- `test_original.py` compares the port with the original game, tic by tic, and `test_music.py` its music, sample by sample; see below.
- `test_boom.py` compares the port with PrBoom+ by the rules of Boom, tic by tic, and what can be seen; see [below](#against-prboom), too. `test_boom_assets.py` covers what the generator makes of levels for Boom.
- `test_builds.py` checks which builds are kept, and what happens when one fails.
- `test_play.py` builds the program of `play/`, compares what it makes of recordings with `session`, saves games in one run and loads them in the next, lets three programs play together on one computer and leave one after the other, and once more as if each had a computer of its own, with a network stack for each and lines between them that lose, delay and double packets (`network.py`; this takes Linux and the rights of root), and reads the text at the end from a pretended terminal. If there is SDL 2, its window opens on the dummy drivers of SDL, for a recording, for the settings that one run leaves to the next, and for keys, a wheel and a gamepad that are pretended (`window_test.d`). What it plays is compared with the samples that the functions give, as SDL can write it to a file instead of playing it. The parts have tests of their own, among them the network with one that loses, delays and doubles messages.
- `test_windows.py` runs most of these with a program for Windows, in Wine, if `WINDOWS_LDC` names the directory of LDC for that system and `WINDOWS_SDL` that of `SDL2.dll`.
- `test_optional_real_wad` runs when `DOOM1_WAD` names a shareware WAD.

### Against the original

`tests/reference/reference.c` links the original game, as distributed with doomgeneric, without a window, a sound card or a clock. It runs a list of commands and describes the state after every tic as a list of integers: the player with weapon, ammunition and counters, every field of every thing, door, lift and light in running order, sectors, lines, buttons, the position in the table of random numbers, the sounds and the message of the tic, the eight sound channels, and the state of the menus, the options, the automap and the music. `src/trace.slq` makes the same list from the state of the port. The screens are compared as well, after every tic: the palette and all pixels have to be the same. The harness lets zeros follow every block of memory, and leaves the memory of things that have been removed alone until the level ends, so that what the original does not define is always the same. And the samples are compared: the harness plays what the original's `s_sound.c` tells the sound card to play, with a mixer in C that reads the WAD directly. A game of several players takes as many processes, which exchange their commands, and each of them is one of the computers. Patches for DeHackEd are read by the code of Chocolate Doom there. The WADs for this have made-up artwork, sounds, demos and levels, so no Doom data is needed.

`tests/scenarios.py` has two kinds of scenarios:

- Commands in a level, 130,401 tics in all: walks over obstacles, a level with one of everything that a line special can work on, played once with each of the 138 specials, something that is opened by hand and is no door, three levels with more lines in one place, more items and more neighbours of a floor than the original or the port has room for, and three with more of everything, or with names that are not there and lines without sides, where neither of them has limits, fights on all skill levels with every monster, weapon and item of Doom and of Doom II, fights of two to four players, who also shoot each other and come back up to 40 times, and deathmatches with all rules, walks through nine levels for everything that can be seen, and fights with two patches for DeHackEd that change everything at random that such patches can change (`tests/patches.py`), and with one that turns single bits of things. The textures of these have a grain, so that a pixel from the wrong place shows; some consist of several patches, have holes, are too low, or have a width that the original cannot repeat, and some levels have mistakes, such as ceilings below the floor, missing textures, and sides that are missing or belong to several lines. Between them they go through 852 of the 866 states that these things and weapons can be in. Eight of the others last no time, so no tic ends in them, and in the last six a pain elemental gets up again.
- Keys for the program from its title on, 99,537 tics, with the frames of the melting screen: the title sequences with their demos, keys pressed at random in the menus and on the automap, a mouse that moves, turns and clicks at random there and in a level, keys that stay down after a menu has used them or while a level starts, messages that have to wait for others, pages of help that are there for a moment, function keys, letters, names and cheats that are typed at random and to see what they do, games after a demo with fast monsters and after one on the highest skill level, games that are saved in the middle of a fight and go on later, also for several players, and journeys through all levels of the four episodes and of Doom II, with the secret ones, the texts and the endings, and from one episode into another; what is different in Final Doom; cheats that a patch has changed; all sizes of the view, with high and low detail; and with several players a game with all of this at once, players who write to each other, a game that some of them leave, a journey through four levels, a deathmatch with a time limit, and demos.

`tests/reference/music.c` does the same for the music with the driver and the chip of Chocolate Doom, except that time runs in ticks of 1/140 s there. `tests/tunes.py` has it play songs on instruments that are random in everything that an instrument can have, beyond their ends, in MUS and in MIDI format, with changes of song and volume and with pauses, 6,141 tics in all, some at 22,050 and 44,100 samples a second. Every sample has to be the same. So it is, though that is not part of the tests, in all 76 songs of Freedoom 0.13.0, each played until it has begun again.

`tests/golden/` has digests of what the original does, one for every 25 tics that takes in all tics before, so `make test` needs neither the original nor a C compiler.

With checkouts of doomgeneric and Chocolate Doom, the tests also run those again and name the fields that differ, and the digests can be recorded anew; with the shareware WAD, they play its demos, 10,996 tics in all, and its songs:

```sh
git clone https://github.com/ozkl/doomgeneric                      # e257a095 was used
git clone https://github.com/chocolate-doom/chocolate-doom         # 10cf6aa was used
DOOMGENERIC=doomgeneric CHOCOLATE_DOOM=chocolate-doom make test
DOOMGENERIC=doomgeneric CHOCOLATE_DOOM=chocolate-doom make golden
DOOM1_WAD=/path/to/doom1.wad make test
```

Once, and not as part of the tests, the same was done with Freedoom 0.13.0, whose levels and artwork are not made up for a test: after every tic, the states and all pixels of the screens were compared. On each of its 36 maps for Doom and 32 for Doom II, 1,500 tics of random commands lead to the same ones as in the original, with its patch for DeHackEd and without it, and so do its eight demos: three of a single player, which are 12,524 tics, and five of two or three players, 26,373 tics, each seen by two of them. So do network games of two to four players, by rules of all kinds, on each of these maps, of the nine of the shareware WAD and of the 32 of FreeDM 0.13.0, with 1,500 random commands or more for every player, and the three demos of FreeDM, deathmatches of three or four players with 11,722 tics, each seen by two of them. With the levels and textures of FreeDM in a PWAD, which both programs add to Freedoom's Phase 2, such games are the same on all of its maps, too. With other commands, the original crashed on one map (MAP03) while it was drawing. And the views from 1,000 places, on ten of Freedoom's maps, are the same in every pixel.

So it was with what others have made: the three PWADs for several players that are named [above](#adding-to-a-game), each together with Freedoom's Phase 2, and the three WADs of Lotan's Tomb. On each of their 147 maps, 1,500 tics of a single player are the same, and so are network games of 1,000 tics or more. So are the first 16,000 tics of the title sequences of Freedoom, FreeDM, Memento Mori and Lotan's Tomb, in which their demos play. The original does not get through everything: on one map (MAP12 of the DWANGO edition) it ends after 524 tics, because it sees too many floors, and on seven others it does not start with several players, because they have no places for a deathmatch, or none for some of those who play together.

And so it was with five sets of levels for a single player, each together with Freedoom: 1,500 tics are the same on all of their 168 maps. [STRAIN](https://www.doomworld.com/idgames/levels/doom2/megawads/strain) and [Batman Doom](https://www.doomworld.com/idgames/themes/batman/batman) make other games of Doom II, with patches for DeHackEd and sprites of their own. [32of64 LR](https://www.doomworld.com/idgames/levels/doom2/Ports/megawads/32of64-lr), [Deathless](https://www.doomworld.com/idgames/levels/doom/Ports/megawads/deathless) and [No End In Sight](https://www.doomworld.com/idgames/levels/doom/Ports/megawads/neis) are made for programs without the limits of the original, as is one map of Batman Doom, so here neither side had them (`LIMITS=none`).

Known differences:

- Some levels lead the original to places outside its arrays: a step that touches more than 8 lines with a special, a shot that crosses more than 128 lines and things, a floor that looks for the next higher one among more than 21, a "donut" that goes up to a wall, or a `REJECT` that is too short to say what can see what. What `doom2.exe` does then is known, and the source of the original that was used imitates it. The same happens here: the box of whoever takes the step changes, the other shots of a shotgun go straight ahead, the floor overlooks some others, the ring rises to height 0 and looks like flat number 22, and some monsters see nobody. After 143 crossings the original goes on to lose the places where players start, and then its map; here it does not. Stairs end at a wall that should have a back, but has none, where the original takes what is at the beginning of the memory for the next sector. With `LIMITS=none` there is room for all of these lines, things and floors. The harness sees a few fields that the original leaves uninitialized as 0, and rising stairs hurt what is stuck, as Chocolate Doom has found out.
- Whatever refers to a thing that has been removed, such as a monster to a lost soul that it was after, finds it as it was until its place in the state is needed again, which is after all others that are free, and then nothing. In the original it finds what is at the same place of the memory by then, and that depends on everything else that is there.
- A line with two sides should not have a texture of several patches between them. The original takes its pixels for the heads of posts then, which gives a strange pattern, and it goes on with whatever comes after the texture in the memory, until something looks like an end. Here there is an end 128 bytes after the texture, and the harness puts one there as well.
- There is a limit on things (`assetThingLimit`): what a map starts with, one more for each monster that leaves something behind when it dies, two for each that can shoot, two for each sector that can move or blink, and room for 128 more, or 160 with pain elementals and 384 with the brain at the end of Doom II, for another 96 if several can play, and for another 256 with a patch that changes what things do. Beyond it, new things do not appear. `THINGS=N` gives room for N more, for a long game in which monsters come back again and again. There is also a limit on the sounds that start in one tic: 64, or 512 with such a patch, and one more for every four monsters.
- Where a map has no place for one of several players to start, he starts where the first one does, and if there is none for that one either, at the first place for deathmatches; the original does not survive that.
- A deathmatch needs four places to start. Where a map has fewer, the original ends; here those from which the players start otherwise count, too.
- Demons and some shots stay fast after a demo with fast monsters. After two of them in a row the steps of a demon take no time in the original, which then never gets to the end of them; here a step takes a tic then.
- In versions before The Ultimate Doom, `idmus` asks for the songs of Doom II, which ends the game if that is Doom, but for `idmus00`, the song of the title, which is numbered before them. Here all other numbers do what they do in The Ultimate Doom, and the selection is impossible where a song is not there.
- The rules are those of version 1.9, of The Ultimate Doom if the WAD has a fourth episode, and of the first version of Final Doom for that. The latter ends when it looks for a fourth demo, which its WADs do not have; here the title sequence goes on. As in version 1.9, the sky of Doom II stays that of the level with which a game has started, or gone on after loading it.

### Against PrBoom+

`tests/reference/boom.c` links [PrBoom+](https://github.com/coelckers/prboom-plus) 2.6.66 at its compatibility level 9 in the same way. Its lists have in addition what only Boom has: friction, whom a monster has been after before, everything that scrolls or pushes, how far textures have moved, sectors that go up and down at once, and the seeds of the random numbers. `tests/boom_levels.py` makes levels at random, in which any type of line can be between any two rooms, with anything that can be placed in them. Of 90,100 tics in all, 22,000 are in 22 of these levels, six of them with two to four players; 57,300 in a level with one of everything that a line can work on, which is played once with each of 382 types of lines; 2,400 are four demos in the format of Boom, in which random numbers depend on what they are for; and 8,400 are fights with a patch for DeHackEd that changes everything at random.

PrBoom+ draws more exactly than Boom did, so there are no pixels to be the same. What can be seen from 192 places in these levels only has to look like it: less than a tenth of a view can have colours that the other one does not have within two pixels. Digests of the port's own views are recorded as well.

```sh
git clone --branch v2.6.66 https://github.com/coelckers/prboom-plus
PRBOOM_PLUS=prboom-plus/prboom2 make test
PRBOOM_PLUS=prboom-plus/prboom2 make golden
```

Once, and not as part of the tests, the same was done with levels that others have made, by the rules of Boom, each set of them together with Freedoom: 1,000 tics of random commands lead to the same states as in PrBoom+ on all 68 maps of Freedoom itself, on the 32 of 10 Sectors, the 32 of The Community Chest, with its patch, and four that belong to The Return (`ambush`, `artifact`, `inductn` and `rivrdead`), all of them for Boom, and on the 72 of Deathless and No End In Sight. So do network games of two to four players on eleven of these maps. The views from 60 places on each of nine maps, of The Community Chest and of Freedoom, have colours that PrBoom+ does not have within two pixels in 0.2 to 1.3 % of their pixels on average. The worst are those from right before a wall: 41 % of one, and 15 % of another.

Known differences:

- With a patch in which something disappears in the middle of its own action, Boom goes on with states of what is gone. Here it does not.
- PrBoom+ ends when a patch makes actions begin in the middle of others without end, and when a level leads to one that has nothing in it. Here there is an end to that, and a level that is not there is passed over.

## Licence

GPL version 2 or later; see `LICENSE`. Files that follow the source of Doom or of Chocolate Doom name the parts and their copyright holders. The emulator of the sound chip that `src/music.slq` follows is under the LGPL, version 2.1 or later, whose section 3 allows this.
