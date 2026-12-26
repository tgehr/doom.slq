# SPDX-License-Identifier: GPL-2.0-or-later
"""Things to do in synthetic levels and around them, for comparing the port with the original.

A scenario is a level, a skill, and one command per tic, or for the program as a
whole one word of keys per tic.  Network games have one of them for each player.  What
the original makes of it is recorded in tests/golden, as digests of the whole state and
of the screen that take in all those before.  The levels are the maps of a few WADs, so
the tests have only as many modules to build.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from collections.abc import Iterable
from pathlib import Path
import random

from tests import patches, reference
from tests.map_fixtures import (
    arena, battlefield, cell, chorus, courtyard, gallery, game_wad, grating, hatch, haunted, junction, leftovers, mosaic, moving_pictures, multitude, niches,
    obstacle_course, oddities, patchwork, pit, springboard, switchboard, together,
)
from tests.screen_fixtures import demo, screen_art, screen_flats, weapon_art
from tests.sound_fixtures import songs, sounds
from tools import dehacked, doom_info, doom_screens
from tools.doom_screens import DOOM_2
from tools.level import marker_of, place_of

GOLDEN = Path(__file__).resolve().parent / "golden"
SAMPLE = 25  # tics between two recorded digests
Commands = list[tuple[int, int, int, int]]  # forward, side, turn, buttons
ATTACK, USE, CHANGE = 1, 2, 4
# Bits of an input word (src/player.slq).
UP, DOWN, LEFT, RIGHT, FIRE, OPEN, RUN, WEAPON, ESCAPE, MAP, PAUSE, MAP_KEYS, STRAFE, SPY, GONE = (
    1 << bit for bit in (0, 1, 2, 3, 6, 7, 8, 9, 12, 13, 14, 15, 48, 52, 53)
)
TURN_LEFT, TURN_RIGHT = 16, 32
CLICK, CLICK_RIGHT, CLICK_MIDDLE = (1 << bit for bit in (49, 50, 51))
# Keys that are typed, by the numbers of doomkeys.h; characters have their own.
ENTER, ESCAPE_KEY, BACKSPACE = 13, 27, 127
F1, F2, F3, F4, F5, F6, F7, F8, F9, F10, F11 = *range(187, 197), 215


def wander(seed: int, tics: int) -> Commands:
    """Run around at random: straight on, sideways, and turning."""
    chance = random.Random(seed)
    found: Commands = []
    while len(found) < tics:
        step = (
            chance.choice([50, 50, 50, 25, -50, 0, 50]), chance.choice([0, 0, 0, 40, -40, 24]),
            chance.choice([0, 0, 0, 640, -640, 1280, -1280, 320]), 0,
        )
        found += [step] * chance.randint(3, 40)
    return found[:tics]


def stroll(seed: int, tics: int) -> Commands:
    """Walk around slowly at times, and turn by all kinds of angles."""
    chance = random.Random(seed)
    found: Commands = []
    while len(found) < tics:
        step = chance.choice([50, 25, 12, 6, 0, -25]), chance.choice([0, 0, 24, -24, 7]), chance.choice([0, 0, 512, -512, 1024, -1024, 256, 2304]), 0
        found += [step] * chance.randint(3, 25)
    return found[:tics]


def fight(seed: int, tics: int, weapons: tuple[int, ...] = tuple(range(8)), change: float = 0.35) -> Commands:
    """Run around, shoot most of the time, change weapons, and use what is there."""
    chance = random.Random(seed)
    found: Commands = [(50, 0, 0, 0)] * 2
    while len(found) < tics:
        buttons = chance.choice([0, ATTACK, ATTACK, ATTACK, USE, ATTACK])
        if chance.random() < change:
            buttons |= CHANGE | chance.choice(weapons) << 3
        step = (
            chance.choice([50, 50, 25, -50, 0, 0]), chance.choice([0, 0, 0, 40, -40]),
            chance.choice([0, 0, 0, 640, -640, 1280, -1280, 320]), buttons,
        )
        found += [step] * chance.randint(4, 40)
        found.append((*step[:3], 0))
    return found[:tics]


def try_everything(seed: int, tics: int) -> Commands:
    """Cross the line ahead, press and shoot the wall behind, then do anything."""
    chance = random.Random(seed)
    found: Commands = [(50, 0, 0, 0)] * 14 + [(0, 0, 0, USE)] * 3 + [(-50, 0, 0, 0)] * 14 + [(0, 0, 0, ATTACK)] * 8
    while len(found) < tics:
        step = (chance.choice([50, 50, 50, 25, -50, 0]), chance.choice([0, 0, 0, 40, -40]), chance.choice([0, 0, 0, 640, -640, 1280, -1280]))
        buttons = chance.choice([0, 0, USE, USE, ATTACK, ATTACK, USE | ATTACK, CHANGE | 2 << 3, CHANGE | 1 << 3])
        for turn in range(chance.randint(3, 24)):
            found.append((*step, buttons if turn % 2 == 0 else buttons & ~USE))
    return found[:tics]


def moved(right: int, ahead: int) -> int:
    """What an input word has for a mouse that has moved so far."""
    return (right & 0xFFFF) << 16 | (ahead & 0xFFFF) << 32


def press(*keys: int) -> list[int]:
    """Words that press one key after the other."""
    return [word for key in keys for word in (key, 0)]


def typing(*keys: int | str) -> list[int]:
    """Words that type one key after the other: all characters of a text, or keys by number."""
    return [code << 54 for each in keys for code in ([each] if isinstance(each, int) else map(ord, each))]


def clatter(seed: int, tics: int) -> list[int]:
    """Type at random: function keys, letters for the menus, and names, with other keys between and among them."""
    chance = random.Random(seed)
    found = [0] * chance.randint(1, 30)
    while len(found) < tics:
        kind = chance.random()
        if kind < 0.3:
            found += typing(chance.choice([F1, F2, F2, F3, F4, F5, F6, F6, F7, F8, F9, F9, F10, F11, "-", "="]))
        elif kind < 0.4:
            found += typing(*chance.choices("nolsrqktihuegm123456", k=chance.randint(1, 3)))
        elif kind < 0.65:
            found += typing(chance.choice([ENTER, ENTER, ENTER, BACKSPACE, ESCAPE_KEY, "y", "y", "n", " "]))
        elif kind < 0.75:
            found += typing("".join(chance.choices("abcdeXYZ ,.!?'{[1}i", k=chance.randint(1, 30))), chance.choice([ENTER, ENTER, BACKSPACE, ESCAPE_KEY]))
        elif kind < 0.9:
            word = chance.choice([UP, UP | TURN_LEFT, DOWN, FIRE, OPEN, LEFT, ESCAPE, MAP, PAUSE, MAP_KEYS | 2 * WEAPON])
            found += [word] * chance.choice([1, 2, 12]) + [0] * chance.choice([0, 1, 2])
        else:
            # A key can be typed and held.  If it does something for the menu, that is all.
            word = chance.choice([UP, UP | RUN, FIRE, LEFT, 3 * WEAPON])
            found += [word | typing(chance.choice(["w", "d", "3", F2, F5, ENTER, "-"]))[0]] + [word] * chance.choice([0, 3, 9]) + [0]
        found += [0] * chance.choice([0, 0, 1, 5])
    return found[:tics]


CHEATS = ["iddqd", "idkfa", "idfa", "idchoppers", "idmypos", "idbehold", *(f"idbehold{letter}" for letter in "vsiral")]


def new_game(skill: int) -> list[int]:
    """From the title to the first level, on a skill level from 0 to 3."""
    return [0] * 5 + typing(ESCAPE_KEY, ENTER, ENTER) + press(*[UP] * (2 - skill), *[DOWN] * (skill - 2)) + typing(ENTER) + [0] * 5


def cheat(seed: int, tics: int, words: list[str], levels: list[str], skill: int = 2) -> list[int]:
    """Go around in some levels, with the map or without it, fight, and type cheats, not always as they should be."""
    chance = random.Random(seed)
    found = new_game(skill)
    while len(found) < tics:
        kind = chance.random()
        if kind < 0.3:
            word = chance.choice(words)
            if chance.random() < 0.25:  # with a slip
                place = chance.randrange(1, len(word))
                word = word[:place] + chance.choice(["", "i", "id", word[place - 1]]) + word[place:]
            held = chance.choice([0, 0, UP, TURN_LEFT, FIRE])
            found += [held | each for each in typing(word)]
            found += [held] * chance.randint(0, 20)
        elif kind < 0.45:
            # Behind a level that is over, a key is needed to go on.
            found += press(FIRE, FIRE, FIRE) + [0] * 20 + typing(f"idclev{chance.choice(levels)}") + [0] * chance.randint(1, 5)
        elif kind < 0.5:
            # A key that is no character breaks it off, and a weapon key is one.
            found += typing("idd") + press(RUN) + typing("qd", "idclev", "x") + press(4 * WEAPON) + typing(ENTER)
        elif kind < 0.6:
            found += press(MAP) + typing(*chance.choices(["iddt", "iddt", "d", "-", "g"], k=chance.randint(1, 3)))
            found += press(MAP_KEYS | chance.choice([1, 2, 7]) * WEAPON) + [chance.choice([0, UP, TURN_LEFT])] * chance.randint(3, 30) + press(MAP)
        else:
            step = chance.choice([UP | RUN, UP | RUN, UP | TURN_LEFT, UP | TURN_RIGHT, FIRE, FIRE | TURN_LEFT, LEFT | RUN, OPEN])
            found += [chance.randint(1, 7) * WEAPON] * 2 * (chance.random() < 0.3) + [step] * chance.randint(5, 40) + [0]
    return found[:tics]


def cheat_by_cheat(words: list[str], level: str, there: str = "idclev") -> list[int]:
    """Type each of them twice, with a few steps and shots after it, in a level where there is something to shoot at.

    Another gamma correction in between takes a tint away.
    """
    found = new_game(2) + typing(f"{there}{level}") + [0] * 5
    for word in words:
        found += typing(word) + [UP | FIRE] * 9 + typing(F11) + [TURN_LEFT] * 5 + typing(word) + [FIRE] * 9 + [DOWN] * 7
    return found


def walk_through_walls() -> list[int]:
    """Out of the level and far away, past everything that is in the way."""
    found = new_game(2) + typing("idspispopd", "iddqd") + [0] * 3
    for turn in (TURN_LEFT, TURN_LEFT, TURN_RIGHT):
        found += [UP | RUN] * 250 + [turn | UP] * 25
    found += typing("idmypos") + [UP | RUN] * 200 + press(MAP) + typing("iddt", "iddt") + [0] * 10 + press(MAP)
    return found + typing("idspispopd") + [UP | RUN] * 40


def every_size() -> list[int]:
    """The view in all of its sizes, with low detail and high, of levels with things and gratings, and with power-ups."""
    found = new_game(2)
    for blocks, level in zip((3, 4, 5, 6, 7, 8, 9, 10, 11) * 2, "125791125791125791"):
        found += typing(f"idclev1{level}") + [0] * 3 + options(detail=1 - blocks % 2, blocks=blocks)
        found += [UP | TURN_LEFT] * 12 + typing(f"idbehold{'iviriv'[blocks % 6]}") + [UP | FIRE] * 9 + options(detail=blocks % 2, blocks=blocks) + [UP | TURN_RIGHT] * 15
    return found


def chatter(seed: int, tics: int) -> list[int]:
    """Write to the others, to all or to one, long texts and short ones, with other keys between and among them."""
    chance = random.Random(seed)
    found = [0] * chance.randint(1, 9)
    while len(found) < tics:
        kind, held = chance.random(), chance.choice([0, 0, UP, TURN_LEFT | UP, FIRE])
        if kind < 0.5:
            text = "".join(chance.choices("abcXYZ ,.!?'[]gt-=019{", k=chance.choice([0, 3, 9, 20, 100])))
            keys = [ord(each) if chance.random() < 0.9 else BACKSPACE for each in text]
            found += [held | word for word in typing(chance.choice("tttgibr"), *keys, *[ENTER] * (chance.random() < 0.8))]
        elif kind < 0.65:
            # A text that is always the same, and all of them faster than they can be sent.
            for _ in range(chance.choice([1, 1, 2, 9])):
                found += typing(chance.choice("tttgib"), *[ord("x")] * chance.randint(0, 2), chance.randint(1, 10))
        elif kind < 0.75:
            found += typing(chance.choice("gibr") * chance.choice([1, 2, 13]))
        elif kind < 0.85:
            found += typing(*chance.choice([("-",), ("---",), ("======",), (F8,), (F5,), (ENTER,), (ESCAPE_KEY, ESCAPE_KEY)]))
        elif kind < 0.9:
            found += press(MAP) + [held] * 5 + press(MAP)
        else:
            found += [chance.choice([UP | RUN, LEFT, FIRE | TURN_LEFT])] * chance.randint(1, 30)
        found += [0] * chance.choice([0, 0, 1, 9, 60])
    return found[:tics]


def notes() -> list[int]:
    """Marks on the automap that move to where messages are written, and messages meanwhile."""
    follow, grid, mark = (press(MAP_KEYS | number * WEAPON) for number in (1, 2, 3))
    found = new_game(2) + [0] * 45 + press(MAP) + follow
    for way, back in ((TURN_RIGHT | DOWN, TURN_LEFT | UP), (TURN_RIGHT | UP, TURN_LEFT | DOWN)):
        found += mark + [way] * 20 + [way & (TURN_LEFT | TURN_RIGHT)] * 11
        for _ in range(9):
            found += grid + [way & (TURN_LEFT | TURN_RIGHT)] + [0] * 2
        found += [back] * 20 + [back & (TURN_LEFT | TURN_RIGHT)] * 20
    return found


def names() -> list[int]:
    """Saved games: their names, and all that the function keys have to do with them."""
    # Before there is a game, most of that is refused.
    found = [0] * 5 + typing(F2, " ", F6, F7, F9, "x", F3, ENTER, "3", ENTER, BACKSPACE, ESCAPE_KEY)
    found += typing(ESCAPE_KEY, "n", ENTER, "k", ENTER, "hh", ENTER) + [0] * 5
    # Two games, of which the second one is for the quick ones from then on.
    found += typing(F2, "3", ENTER, "My first game! {5}", ENTER) + [0] * 5
    found += typing(F6) + press(DOWN) + typing(ENTER, "iiiiiii,.,.iiiiiii.,.,iiiiii", BACKSPACE, "!", ENTER) + [0] * 5
    found += typing(F6, "x", "n", F6, "y") + [0] * 5 + typing(F9, ENTER, " ", F9, ESCAPE_KEY, F9, "y") + [0] * 5
    # A name can be changed, but not to nothing, and what is typed can be forgotten.
    found += typing(F2, ENTER, *[BACKSPACE] * 5, "?", ESCAPE_KEY, "5", ENTER, ENTER, ENTER, "ab", ESCAPE_KEY, "3", ENTER, *[BACKSPACE] * 20, ENTER)
    found += typing(ENTER, "wwwwwwwwwwwwwwwwwwwwwwwwwwwwwwww", ENTER) + [0] * 5
    # Buttons and the mouse do it, too.  What moves in a menu does nothing here.
    found += typing(F2, "6", ENTER, "abc") + press(UP, TURN_LEFT, 7 * WEAPON, OPEN, PAUSE, MAP) + [moved(0, 50), 0, CLICK_RIGHT] + [0] * 17 + [CLICK, 0] + [0] * 20
    found += typing(F3, "6", ENTER) + [0] * 5
    # Enter shows the last message again, but not that of another level.
    found += typing(ENTER) + [0] * 150 + typing(ENTER) + [0] * 5 + typing(F8, ENTER, F8) + [0] * 5
    found += typing(F7, "y", ESCAPE_KEY, "n", ENTER, ENTER, ENTER) + [0] * 5 + typing(ENTER) + [0] * 5
    # Every other function key, with the letters of its menu, and the size of the view.
    for key, letters in ((F1, "r"), (F4, "ssm"), (F5, ""), (F5, ""), (F10, "xn")):
        found += typing(key, letters) + [0] * 3 + typing(ENTER) + [0] * 2 + typing(ESCAPE_KEY) + [0] * 2
        found += typing(ESCAPE_KEY)[:key == F4] + [0]
    found += typing("----------") + press(MAP) + typing("-=") + [0] * 3 + press(MAP) + typing("=======") + [0] * 5
    return found + typing(ESCAPE_KEY, "osssmgmme", *"smsm" * 2) + [0] * 3 + typing(BACKSPACE, "q", ENTER, "y") + [0] * 5


def options(messages: int = 1, detail: int = 0, blocks: int = 10, mouse: int = 5, sounds: int = 8, music: int = 8, gamma: int = 0) -> list[int]:
    """A word that sets the options (optionsOf in src/state.slq)."""
    return [messages | detail << 1 | blocks << 2 | mouse << 6 | sounds << 10 | music << 14 | gamma << 18 | 1 << 62]


def hammer(seed: int, tics: int) -> list[int]:
    """Press keys at random from the title on, most of them for the menus."""
    chance = random.Random(seed)
    found = [0] * chance.randint(1, 40)
    while len(found) < tics:
        kind = chance.random()
        if kind < 0.55:
            word = chance.choice([UP, DOWN, DOWN, DOWN, TURN_LEFT, TURN_RIGHT, FIRE, FIRE, FIRE, FIRE, OPEN, ESCAPE, ESCAPE])
        elif kind < 0.75:
            word = chance.choice([UP, UP, UP, UP | RUN, UP | TURN_LEFT, UP | TURN_RIGHT, FIRE, FIRE | UP, OPEN, DOWN])
        elif kind < 0.85:
            word = chance.randint(1, 7) * WEAPON
        elif kind < 0.93:
            word = chance.choice([MAP, PAUSE])
        else:
            word = chance.getrandbits(15)
        found += [word] * chance.choice([1, 1, 1, 2, 3, 12]) + [0] * chance.choice([0, 1, 1, 2, 6])
    return found[:tics]


def sweep(seed: int, tics: int) -> list[int]:
    """Move the mouse: over the menus and their sliders, and in a level, with all that a hand does meanwhile."""
    chance = random.Random(seed)
    # First it gets less sensitive, or more.
    found = [0] * 5 + press(ESCAPE, DOWN, FIRE, *[DOWN] * 4, *[TURN_LEFT if seed % 2 else TURN_RIGHT] * (seed + 1), ESCAPE)
    # The menu waits a little after a move, but not any more when the screen has melted.
    found += press(ESCAPE, UP, FIRE, FIRE) + [moved(0, 40), FIRE, 0, ESCAPE, moved(0, -40), *press(0, ESCAPE), *[0] * 20]
    while len(found) < tics:
        kind, far = chance.random(), chance.choice((3, 12, 12, 40, 200, 32767))
        if kind < 0.45:
            # In one direction, not quite evenly.
            right, ahead = (chance.randint(-far, far) if chance.random() < 0.7 else 0 for _ in range(2))
            shake = min(far // 4, 100)
            keys = chance.choice((0, 0, 0, UP, UP | RUN, FIRE, STRAFE, STRAFE | TURN_LEFT, STRAFE | RUN | TURN_RIGHT, TURN_LEFT, LEFT | RUN))
            found += [
                keys | moved(*(max(-32768, min(32767, way + chance.randint(-shake, shake))) for way in (right, ahead)))
                for _ in range(chance.choice((1, 2, 6, 15)))
            ]
        elif kind < 0.75:
            found += press(chance.choice((FIRE, FIRE, FIRE, DOWN, DOWN, UP, OPEN, ESCAPE, ESCAPE)))
        elif kind < 0.9:
            found += [chance.choice((UP, UP | RUN, STRAFE | TURN_RIGHT, STRAFE | TURN_LEFT | RIGHT, FIRE, STRAFE))] * chance.randint(1, 9)
        else:
            found += [0] * chance.randint(1, 12)
    return found[:tics]


def click(seed: int, tics: int) -> list[int]:
    """Use the buttons of the mouse: in the title, in the menus, and in a level, once, twice or for a while."""
    chance = random.Random(seed)
    # Any of them brings up the menu.  There the left one chooses, but not again at once.
    found = [0] * 5 + [chance.choice((CLICK, CLICK_RIGHT, CLICK_MIDDLE))] * 3 + ([0] * 17 + [CLICK] * 2) * 2 + [0] * 17 + [CLICK]
    # One that is down when the level starts counts from when the mouse moves.
    found += [CLICK_MIDDLE] * 25 + [CLICK_MIDDLE | moved(1, 0)] * 9 + [0] * 25
    # Two clicks with the use key between them are not a double click.
    found += [CLICK_MIDDLE] * 3 + [0] * 3 + [OPEN] * 2 + [CLICK_MIDDLE] * 3 + [0] * 25
    while len(found) < tics:
        kind = chance.random()
        button = chance.choice((CLICK, CLICK, CLICK_RIGHT, CLICK_RIGHT, CLICK_MIDDLE, CLICK_MIDDLE, CLICK | CLICK_RIGHT, CLICK_RIGHT | CLICK_MIDDLE))
        keys = chance.choice((0, 0, 0, 0, UP, UP | RUN, RUN, STRAFE, TURN_LEFT, OPEN))
        if kind < 0.45:
            for _ in range(chance.choice((1, 2, 2, 3, 4))):
                found += [keys | button] * chance.randint(1, 4) + [keys] * chance.choice((1, 2, 3, 5, 9, 18, 24))
        elif kind < 0.75:
            far = chance.choice((3, 12, 40))
            found += [keys | button | moved(chance.randint(-far, far), chance.randint(-far, far)) for _ in range(chance.randint(2, 20))]
        elif kind < 0.9:
            found += press(ESCAPE) + [moved(0, chance.choice((-45, -45, 45)))] * chance.randint(0, 9)
        else:
            found += [keys] * chance.randint(1, 20)
    return found[:tics]


def reckless(seed: int, tics: int) -> Commands:
    """Fight with big weapons, and come back at once after every death."""
    return [
        (forward, side, turn, buttons if tic % 8 else USE)
        for tic, (forward, side, turn, buttons) in enumerate(fight(seed, tics, BIG, 0.5))
    ]


def look_around(seed: int, tics: int) -> list[int]:
    """A new game, and there mostly keys for the automap."""
    chance = random.Random(seed)
    found = [0] * 5 + press(ESCAPE, FIRE, FIRE, FIRE) + [UP] * chance.randint(5, 60) + press(MAP)
    while len(found) < tics:
        kind = chance.random()
        if kind < 0.35:
            word = MAP_KEYS | chance.randint(1, 7) * WEAPON
        elif kind < 0.7:
            word = chance.choice([UP, DOWN, TURN_LEFT, TURN_RIGHT]) | (MAP_KEYS if chance.random() < 0.2 else 0)
        elif kind < 0.78:
            word = chance.choice([MAP, MAP, ESCAPE])
        elif kind < 0.9:
            word = chance.choice([UP, UP | TURN_LEFT, UP | TURN_RIGHT, UP | RUN, FIRE, OPEN])
        else:
            word = MAP_KEYS | chance.randint(5, 6) * WEAPON | chance.choice([0, UP, DOWN, TURN_LEFT, TURN_RIGHT])
        found += [word] * chance.choice([1, 1, 2, 8, 20]) + [0] * chance.choice([0, 1, 3])
    return found[:tics]


def hold_on() -> list[int]:
    """Keys that a menu or the automap uses and that stay down after it; the player must not notice them."""
    # One brings up the menu, another starts a game.
    found = [0] * 5 + [UP] * 2 + [UP | FIRE, UP] * 2 + [UP | FIRE] * 90 + [0] * 3
    # One that goes down before the menu comes counts again after it, a step to the side in the menu, too.
    found += [UP] * 10 + [UP | ESCAPE] * 2 + [UP] * 5 + [UP | LEFT] * 2 + [UP | LEFT | ESCAPE] * 2 + [UP | LEFT] * 8 + [0] * 3
    # Saving a game does not take a shot, and saying no to a question does not press a switch.
    found += press(ESCAPE, DOWN, DOWN, DOWN, FIRE) + [FIRE] * 30 + [0] * 3 + [FIRE] * 3 + [0] * 20
    found += press(ESCAPE, UP, UP, FIRE, FIRE) + [OPEN] * 12 + [0] * 3 + [OPEN] * 3 + [0] * 3
    # What moves the map or does something on it goes on when the map has gone.
    found += press(MAP, MAP_KEYS | WEAPON) + [TURN_LEFT] * 5 + [TURN_LEFT | MAP] * 2 + [TURN_LEFT] * 8 + [0] * 3
    knife = MAP_KEYS | WEAPON
    return found + press(MAP) + [knife] * 2 + [knife | MAP] * 2 + [WEAPON] * 30 + [0] * 3 + [WEAPON] * 3 + [0] * 40


def hold_through() -> list[int]:
    """Keys that are down when a level starts, which forgets them until they go down again."""
    def to(level: int, held: int) -> list[int]:
        return [held] * 10 + [held | word for word in typing(f"idclev1{level}")] + [held] * 15
    found = new_game(2) + to(2, UP | RUN) + [UP | RUN | FIRE] * 10 + [RUN] * 2 + [UP | RUN] * 10 + [UP] * 3 + [UP | RUN] * 10
    found += to(3, LEFT | TURN_LEFT | FIRE | OPEN | WEAPON) + [LEFT] * 5 + [LEFT | STRAFE | TURN_RIGHT] * 5 + to(1, STRAFE | TURN_RIGHT) + [TURN_RIGHT] * 5
    # The buttons of the mouse, too, but there the next that it says is about all of them.
    found += to(2, CLICK) + [CLICK | moved(20, 0)] * 10 + to(3, CLICK_MIDDLE | UP) + [UP] * 5 + [CLICK_MIDDLE | UP] * 10
    return found + [0] * 10


def read_on() -> list[int]:
    """Messages that come while others are switched off, or while one is there that has to be read."""
    follow, options = MAP_KEYS | WEAPON, press(ESCAPE, FIRE, FIRE, ESCAPE)
    found = [0] * 5 + press(ESCAPE, FIRE, FIRE, FIRE) + [0] * 5 + press(ESCAPE, DOWN, FIRE, DOWN, FIRE, ESCAPE)
    # Off, with two that nobody sees, then on, with one that waits until the other is over.
    found += press(MAP, follow) + [0] * 160 + press(follow) + [0] * 10
    return found + options + press(follow) + [0] * 160 + press(follow, MAP) + [0] * 10


def look_up(seed: int, tics: int) -> list[int]:
    """Somebody who runs around and shoots, and looks at the pages of help now and then, often for a moment only."""
    chance = random.Random(seed)
    found = []
    while len(found) < tics:
        held = chance.choice([UP, UP, UP | RUN, UP | TURN_LEFT, UP | TURN_RIGHT, 0]) | chance.choice([0, FIRE, FIRE])
        found += [held] * chance.choice([1, 3, 10, 20]) + press(chance.randint(1, 7) * WEAPON)
        for _ in range(chance.choice([1, 1, 2])):
            keys = [F1] + [ENTER] * chance.choice([0, 0, 1, 2]) + [chance.choice([ESCAPE_KEY, BACKSPACE, ENTER])]
            found += [held] * 2
            for key in keys:
                found += [held | word for word in typing(key)] + [held] * chance.choice([0, 0, 1, 5])
        if chance.random() < 0.3:
            found += press(MAP)
        if chance.random() < 0.2:
            found += typing(chance.choice(["-", "="]))
    return found[:tics]


def back_and_forth(seed: int, tics: int, levels: list[str], skills: str, episodes: bool = True) -> list[int]:
    """Fight on several levels, save in the middle of it, and go on with one of the saved games again and again.

    The skill levels are the letters that they have in the menu.
    """
    chance = random.Random(seed)
    kept: set[int] = set()

    def new_game() -> list[int]:
        skill = chance.choice(skills)
        return typing(ESCAPE_KEY, "n", ENTER, *[ENTER] * episodes, skill, ENTER, *["y"] * (skill == "n")) + [0] * chance.randint(5, 40)

    found = [0] * 5 + new_game()
    while len(found) < tics:
        if chance.random() < 0.35 or not kept:
            found += typing("idclev" + chance.choice(levels), chance.choice(["iddqd", "idkfa", "idfa"]))
        for _ in range(chance.randint(2, 5)):
            held = chance.choice([UP, UP | RUN, UP | RUN, DOWN, LEFT, 0]) | chance.choice([0, 0, TURN_LEFT, TURN_RIGHT]) | chance.choice([0, FIRE, FIRE, OPEN])
            found += [held] * chance.randint(4, 30) + press(chance.randint(1, 7) * WEAPON)
        if chance.random() < 0.5 or not kept:
            slot = chance.randint(1, 3)
            found += typing(F2, str(slot), ENTER, chance.choice("abc"), ENTER)
            kept.add(slot)
        else:
            if chance.random() < 0.2:
                found += press(MAP)
            if chance.random() < 0.3:  # it can be that of another game
                found += new_game()
            found += [0] * chance.choice([0, 3]) + typing(F3, str(chance.choice(sorted(kept))), ENTER) + [0] * chance.choice([0, 1, 5])
    return found[:tics]


def saved_nightmares() -> list[int]:
    """Go to and from the highest skill level by new games, which make monsters faster and slower, and by saved ones, which do not."""
    def new_game(skill: str) -> list[int]:
        return typing(ESCAPE_KEY, "n", ENTER, ENTER, skill, ENTER, *["y"] * (skill == "n")) + [0] * 5 + typing("idclev17", "iddqd") + play

    def load(slot: int) -> list[int]:
        return typing(F3, str(slot), ENTER) + play

    def save(slot: int) -> list[int]:
        return typing(F2, str(slot), ENTER, "a", ENTER) + [0] * 3

    play = [UP | RUN] * 25 + [TURN_LEFT] * 6 + [UP | FIRE] * 25 + [TURN_RIGHT | UP] * 25 + [FIRE] * 10
    return [0] * 5 + new_game("u") + save(1) + new_game("n") + save(2) + load(1) + load(2) + new_game("u") + load(2) + new_game("u")


def travel(episode: int, route: str, seed: int, after: int, before: int = 1) -> list[int]:
    """A new game of an episode of junctions, through the exits (n) and secret exits (s) of a route.

    Last, there can be a boss to kill (k), if that ends the episode.  The menu goes from
    the episode that has been chosen ``before`` to this one.
    """
    chance = random.Random(seed)
    there = [DOWN if episode > before else UP] * abs(episode - before)
    found = [0] * 5 + press(ESCAPE, FIRE, *there, FIRE, *[DOWN] * chance.randint(0, 1), FIRE)
    for number, way in enumerate(route):
        if way == "k":
            found += [UP] * 14 + press(7 * WEAPON) + [0] * 30 + [FIRE] * 300
            break
        found += [RUN | (LEFT if way == "n" else RIGHT)] * 22
        # Fire goes on: to the end of the counting, to the way to the next
        # level, and there.  Wait for the end of the counting once.
        for wait in (400 if number == 2 else chance.randint(1, 60), chance.randint(1, 40), chance.randint(1, 150)):
            found += [0] * wait + [FIRE]
        found += [0] * 14
    return found + [0] * after


def journey(route: Iterable[str], seed: int) -> list[int]:
    """A new game of Doom II, through the exits of a route and the texts after some levels (t).

    A cheat leads to a level that is on the route by its number.
    On the last level there is a brain to kill (k), and after that everyone who is shown.
    """
    chance = random.Random(seed)
    found = [0] * 5 + press(ESCAPE, FIRE, FIRE)
    texts = 0
    for way in route:
        if way == "t":
            # A button that comes too early does nothing, and one that is held starts the cast again and again.
            texts += 1
            found += [0] * 20 + [FIRE] * 2 + [0] * (500 if texts == 3 else chance.randint(32, 60)) + [FIRE] * 3 + [0] * 14
            continue
        if way.isdigit():
            found += typing(f"idclev{way}") + [0] * 50
            continue
        if way == "k":
            found += [UP] * 14 + press(5 * WEAPON) + [0] * 30 + [FIRE] * 60 + [0] * 160
        else:
            found += [RUN | (LEFT if way == "n" else RIGHT)] * 22
        for wait in (chance.randint(1, 60), chance.randint(1, 40)):
            found += [0] * wait + [FIRE]
        found += [0] * 14
    # They walk and attack, by turns from near and from afar, until a key kills them.  One
    # that they have used does nothing else, however long it is held.
    for _ in range(18):
        key = chance.choice((UP, FIRE, OPEN, 3 * WEAPON, MAP, PAUSE))
        found += [0] * chance.choice((chance.randint(20, 100), chance.randint(20, 100), 250)) + [key] * chance.randint(1, 9) + [0] * 60
    return found


def by_turns(*steps: tuple[int, list[int]], players: int = 4) -> list[list[int]]:
    """Words for several players of whom only one does something at a time: who, and what."""
    return [[word if each == player else 0 for each in range(players)] for player, words in steps for word in words]


def go_on_together(who: int, rounds: int = 3) -> list[list[int]]:
    """Three players of whom one saves the game, with which they go on twice."""
    walks = [[UP | RUN] * 30 + [TURN_LEFT] * 10 + [UP] * 40 + [FIRE] * 30, [FIRE] * 20 + [UP | RUN | TURN_RIGHT] * 90, [UP | FIRE] * 70 + [LEFT] * 40]
    save, load = by_turns((who, typing(F2, "1", ENTER, "a", ENTER) + [0] * 5), players=3), by_turns((0, typing(128) + [0] * 5), players=3)
    here, there = side_by_side(*walks), side_by_side(*walks[::-1])
    return by_turns((0, [0] * 5), players=3) + here + save + there + load + here + load + there * rounds


def journey_together() -> list[list[int]]:
    """Through four levels, with somebody who is shot by his friend, comes back, and is shot again.

    By turns somebody goes to the exit, or presses a button when all have waited for that.
    """
    shoot, go, secret, wait = [FIRE] * 260 + [0] * 5, [RUN | LEFT] * 22, [RUN | RIGHT] * 22, lambda tics: [0] * tics
    return by_turns(
        # The first one is dead for a while, and back when they leave.  All numbers are counted.
        (3, shoot), (0, wait(40) + press(OPEN) + wait(10)), (1, go), (2, wait(700) + [FIRE] + wait(3)), (1, wait(50) + [FIRE]),
        # Now he is dead when they leave, and the numbers are cut short.
        (3, wait(20) + shoot), (2, secret), (0, wait(60) + [OPEN] + wait(20) + [FIRE] + wait(20)), (3, [FIRE] + wait(30)),
        (2, wait(20)), (1, go), (1, wait(25) + [FIRE] + wait(2) + [FIRE] + wait(2) + [FIRE] + wait(60)),
    )


@dataclass(frozen=True)
class Program:
    """Input words for the program, from its title on, or for a network game, which starts in a level.

    With a ``seat`` it is a network game.  Then the words of a tic are a list with one for each
    player, and the screen and the sounds are those of that player's computer.  The ``rules``
    are the kind of deathmatch or 0, options and a number of minutes, as src/game.slq has them.
    """

    wad: str
    words: list
    scene: str = ""
    seat: int | None = None
    skill: int = 3
    rules: tuple[int, int, int] = (0, 0, 0)


@dataclass(frozen=True)
class Scenario:
    """Commands in a level; with a ``seat`` in a network game, as above."""

    wad: str
    scene: str
    commands: list
    skill: int = 3
    specials: dict[int, int] = field(default_factory=dict)  # changes to make at the start: line -> special
    seat: int | None = None
    rules: tuple[int, int, int] = (0, 0, 0)


def net_of(scenario: Scenario | Program) -> tuple[int, ...] | None:
    """The number of players of a network game, the one whose computer is looked at, and the rules."""
    each = scenario.words if isinstance(scenario, Program) else scenario.commands
    return None if scenario.seat is None else (len(each[0]), scenario.seat, *scenario.rules)


def side_by_side(*players: list) -> list[list]:
    """What several players do, as one list for each tic."""
    return [list(tic) for tic in zip(*players, strict=True)]


ZOMBIE, SERGEANT, IMP, DEMON, SPECTRE, BARON = 3004, 9, 3001, 3002, 58, 3003
CACODEMON, SOUL, CYBERDEMON, SPIDER, BARREL, PILLAR = 3005, 3006, 16, 7, 2035, 30
# Of Doom II.
GUNNER, REVENANT, KNIGHT, MANCUBUS, ARACHNOTRON, PAIN, VILE, SOLDIER, KEEN, BRAIN, SPITTER = 65, 66, 69, 67, 68, 71, 64, 84, 72, 88, 89
# Rocket launcher, plasma gun, BFG, ammunition, and spheres to live longer.
HEAVY = (2003, 2004, 2006, 8, 8, 17, 17, 17, 2046, 2046, 2046, 2022, 2019, 2013, 2023)
# With the second shotgun and the megasphere of Doom II.
HEAVIER = (82, 2003, 2004, 2006, 8, 8, 17, 17, 2046, 2046, 2049, 2049, 2022, 83)

# Who waits in the levels of Doom II, what lies there, and whether the brain can send others.
HALLS = {
    2: ([GUNNER, REVENANT, VILE, REVENANT, GUNNER, KNIGHT, IMP, SERGEANT, ZOMBIE, SERGEANT], HEAVIER),
    3: ([VILE, PAIN, PAIN, SOUL, PAIN, KNIGHT, CACODEMON, BARON], HEAVIER),
    4: ([VILE, DEMON, SPECTRE, VILE, ZOMBIE, ZOMBIE, IMP, SERGEANT, ZOMBIE, DEMON, IMP, ZOMBIE], HEAVIER),
    7: ([MANCUBUS, ARACHNOTRON, ARACHNOTRON, MANCUBUS, VILE], HEAVIER),
    8: ([IMP, DEMON], (82, 2001)),  # two shotguns that share a few shells
    16: ([PAIN] * 5 + [SOUL] * 14, HEAVIER),
    30: ([BRAIN, SPITTER], HEAVY, True),
    31: ([SOLDIER, SOLDIER, SOLDIER, SOLDIER, VILE, SOLDIER], HEAVIER),
    32: ([KEEN] * 4, HEAVIER),
}


def _markers(*episodes: int) -> list[str]:
    return [marker_of(*place) for place in doom_screens.every_level(DOOM_2 in episodes) if place[0] in episodes]


# By WAD and name: the scenes, in the order of their maps.
SCENES = {
    "shareware": {
        "courtyard": courtyard(peopled=True),
        "steps": obstacle_course(start=(6.5, 9.5, 0)),
        "passages": obstacle_course(start=(12.5, 6, 0)),
        "turned": obstacle_course(True, (6.5, 9.5, 0)),
        "switchboard": switchboard(),
        "donut": switchboard(tagged="o"),
        "infantry": arena([ZOMBIE] * 5 + [SERGEANT] * 4 + [IMP] * 5 + [DEMON] * 4 + [SPECTRE] * 3 + [BARREL] * 6, at_hand=(2002, 2048, 2048)),
        "menagerie": arena(
            [ZOMBIE, SERGEANT, IMP, DEMON, SPECTRE, BARON, CACODEMON, SOUL, CYBERDEMON, SPIDER, BARREL, BARREL], turned=True
        ),
        "souls": arena([SOUL] * 8 + [CACODEMON] * 4 + [BARON] * 3 + [BARREL] * 4),
    },
    "registered": {
        "cyberdemon": arena([CYBERDEMON], at_hand=HEAVY),
        "spider": arena([SPIDER], at_hand=HEAVY),
        "crowd": arena([IMP] * 12 + [ZOMBIE] * 8 + [BARON] * 4, at_hand=HEAVY),
        "swarm": arena([SOUL] * 10 + [CACODEMON] * 6 + [SPECTRE] * 6, True, HEAVY),
        "panels": switchboard(shares_sides=True),
        "barons": arena([BARON] * 2, at_hand=HEAVY),
        "grating": grating(),
        "pit": pit(),
        "niches": niches(),
        "hatch": hatch(),
    },
    # For what can be seen: everything has a grain, so that a pixel from the wrong place is noticed.
    "views": {
        "grounds": courtyard(blocks=True, peopled=True), "gallery": gallery(furnished=True), "pictures": moving_pictures(), "haunted": haunted(),
        "multitude": multitude(), "cell": cell(), "patchwork": patchwork(), "oddities": oddities(),
        "zoo": arena([IMP, DEMON, SPECTRE, SPECTRE, BARON, CACODEMON, SOUL, ZOMBIE, SERGEANT, SPIDER, BARREL, SPECTRE], turned=True, at_hand=HEAVY),
    },
    # All episodes: three as in the registered version of Doom, and four as in The Ultimate Doom.
    **{
        name: {marker: junction(*guests.get(marker, ())) for marker in _markers(*range(1, episodes + 1))}
        for name, episodes, guests in (
            ("episodes", 3, {"E2M8": ([CYBERDEMON], HEAVY), "E3M8": ([SPIDER], HEAVY)}),
            ("ultimate", 4, {
                "E1M8": ([BARON] * 2, HEAVY), "E2M8": ([CYBERDEMON], HEAVY), "E3M8": ([SPIDER], HEAVY),
                "E4M6": ([CYBERDEMON], HEAVY), "E4M7": ([SOUL] * 4, HEAVY, 80), "E4M8": ([SPIDER], HEAVY),
            }),
        )
    },
    "doom2": {
        marker: battlefield(*HALLS[number]) if number in HALLS else junction() for number, marker in enumerate(_markers(DOOM_2), 1)
    },
    # The first part of Final Doom, as far as it is not the same as Doom II.
    "tnt": {
        marker: {2: springboard, 3: lambda: battlefield([SOUL] * 14, HEAVIER), 4: chorus, 30: lambda: battlefield(*HALLS[30])}.get(number, junction)()
        for number, marker in enumerate(_markers(DOOM_2), 1) if number in (1, 2, 3, 4, 6, 7, 11, 12, 15, 16, 20, 21, 30, 31, 32)
    },
}


def _shared(scene, spots: list[tuple[float, float, int, int]], more: list[tuple[float, float, int, int]] = ()):
    """A scene of squares for several players: starts and further things by column, row, angle and what it is."""
    return together(scene, *([(*scene.place(*place), angle, kind) for *place, angle, kind in each] for each in (spots, more)))


# For several players.  The second one has two bodies in the first of them, and starts
# in a pillar in the last, so that he has to come back somewhere else.
SCENES["together"] = {
    "yard": together(
        courtyard(peopled=True), [(-250, -100, 45, 2), (-60, 200, 270, 3), (230, 120, 180, 4), (240, -150, 90, 2)],
        [(0, 0, 0, 2001), (-220, -150, 0, 2048), (-300, 60, 0, 2002)],
    ),
    "infantry": _shared(
        arena([ZOMBIE] * 5 + [SERGEANT] * 4 + [IMP] * 5 + [DEMON] * 4 + [SPECTRE] * 3 + [BARREL] * 6, at_hand=(2002, 2048, 2048)),
        [(10, 4.5, 90, 2), (6, 4.5, 90, 3), (12, 8.5, 180, 4)], [(9, 3.5, 0, 2003), (7, 3.5, 0, 2046)],
    ),
    "menagerie": _shared(
        arena([ZOMBIE, SERGEANT, IMP, DEMON, SPECTRE, BARON, CACODEMON, SOUL, CYBERDEMON, SPIDER, BARREL, BARREL], turned=True, at_hand=HEAVY),
        [(10, 4.5, 90, 2), (6, 4.5, 90, 3), (12, 8.5, 180, 4)],
    ),
    "switchboard": _shared(switchboard(), [(7.5, 6.5, 270, 2), (9.5, 6.5, 270, 3), (6.5, 6.5, 270, 4)]),
    **{
        name: _shared(junction(guests, HEAVY if guests else ()), [(2.5, 0.5, 90, 2), (4.5, 0.5, 90, 3), (3.5, 1.6, 270, 4)])
        for name, guests in (("junction", None), ("crossing", None))
    },
    "pillar": _shared(
        arena([IMP] * 3), [(9.5, 4.5, 90, 2), (6, 8.5, 90, 3), (12, 8.5, 180, 4)], [(9.5, 4.5, 0, PILLAR)],
    ),
    "end": _shared(junction([BARON], HEAVY), [(2.5, 0.5, 90, 2), (4.5, 0.5, 90, 3), (3.5, 1.6, 270, 4)]),
    "secret": _shared(junction(), [(2.5, 0.5, 90, 2), (4.5, 0.5, 90, 3), (3.5, 1.6, 270, 4)]),
}
# And in Doom II: a fight, a level with a text after it, and the next one.
SCENES["together2"] = {
    "MAP01": _shared(
        battlefield([VILE, REVENANT, PAIN, GUNNER, KNIGHT, CYBERDEMON, SERGEANT, ZOMBIE], HEAVIER), [(7.5, 0.5, 90, 2), (9.5, 0.5, 90, 3)], [(8.5, 4, 0, 2006)],
    ),
    "MAP06": _shared(junction(), [(2.5, 0.5, 90, 2), (4.5, 0.5, 90, 3)]),
    "MAP07": _shared(battlefield([MANCUBUS, ARACHNOTRON, MANCUBUS], HEAVIER), [(7.5, 0.5, 90, 2), (9.5, 0.5, 90, 3)]),
}
# Where players are after each other.  They start at places of their own, of which only the first ten count.
ARENA = 11
SCENES["duels"] = {
    # More to take than the original remembers, and two things that do not come back.
    "field": _shared(
        arena([]), [(1, 4.5, 0, ARENA), (15, 4.5, 180, ARENA), (1, 7.5, 0, ARENA), (15, 7.5, 180, ARENA)],
        [
            (1.5 + 0.1 * number, row, 45 * (number % 8), {30: 2022, 60: 2024}.get(number, 2014 + number % 2))
            for row in (4.5, 7.5) for number in range(130)
        ],
    ),
    # There is something in the way wherever somebody starts.  Nobody gets away from there alive.
    "pillars": _shared(
        arena([]), [
            (*place, kind) for start, *place in (
                (1, 8, 4.5, 0), (2, 10, 4.5, 180), (3, 6, 4.5, 0), (4, 12, 8.5, 180),
                (ARENA, 3, 7.5, 0), (ARENA, 6, 7.5, 0), (ARENA, 10, 7.5, 180), (ARENA, 14, 7.5, 180),
            ) for kind in ((start, PILLAR) if start > 1 else (PILLAR,))
        ],
    ),
    # The fog in front of a start depends on where it faces, all the more so in the west.
    "hall": _shared(
        arena([ZOMBIE, IMP, BARREL, DEMON, BARREL, SOUL, BARREL], at_hand=HEAVY), [(10, 4.5, 90, 2), (6, 4.5, 90, 3), (12, 8.5, 180, 4)] + [
            (*place, 45 * (number % 8), ARENA) for number, place in enumerate((
                (1.5, 4.5), (5, 1), (8, 8), (13, 9.5), (14, 6.5), (6.5, 6.8), (9.5, 4.5), (11.5, 1), (7.5, 10.5), (3, 6), (2, 1), (15, 3),
            ))
        ], [(9, 6, 0, 2003), (8, 3.5, 0, 2006)],
    ),
    # A rocket launcher in front of a wall wherever somebody starts.
    "corners": _shared(
        arena([]), [(*place, angle, kind) for *place, angle in ((0.2, 4.5, 180), (0.2, 6.5, 180), (17.8, 4.5, 0), (17.8, 6.5, 0)) for kind in (ARENA, 2003)],
    ),
    "infantry": _shared(
        arena([ZOMBIE] * 5 + [SERGEANT] * 4 + [IMP] * 5 + [DEMON] * 6 + [SPECTRE] * 3 + [CACODEMON] * 2 + [BARON] + [SOUL] * 3, at_hand=(2002, 2048, 2048)),
        [(10, 4.5, 90, 2), (6, 4.5, 90, 3), (12, 8.5, 180, 4)] + [(8 + number, 6, 90 * number, ARENA) for number in range(4)],
        [(9, 3.5, 0, 2003), (7, 3.5, 0, 2046)],
    ),
}
# With patches for DeHackEd.
SCENES["patched"] = {
    "infantry": arena([ZOMBIE] * 5 + [SERGEANT] * 4 + [IMP] * 5 + [DEMON] * 4 + [SPECTRE] * 3 + [BARREL] * 6, at_hand=(2002, 2048, 2048)),
    "menagerie": arena([ZOMBIE, SERGEANT, IMP, DEMON, SPECTRE, BARON, CACODEMON, SOUL, CYBERDEMON, SPIDER, BARREL, BARREL], turned=True, at_hand=HEAVY),
    "swarm": arena([SOUL] * 8 + [CACODEMON] * 4 + [BARON] * 3 + [BARREL] * 4, at_hand=HEAVY),
    "switchboard": switchboard(),
}
SCENES["patched2"] = {marker: battlefield(*HALLS[number]) for number, marker in zip((2, 3, 4, 7, 16, 30), _markers(DOOM_2))}
# Lost souls that are missiles as well, shots and monsters with other bits, and weapons and boxes that count as dropped.
SCENES["turned"] = {
    "MAP01": battlefield([PAIN] * 5 + [SOUL] * 9, HEAVIER), "MAP02": battlefield([IMP, MANCUBUS, IMP, CACODEMON, IMP, ZOMBIE, IMP, MANCUBUS, IMP], HEAVIER),
}
# Where more can be seen and crossed at once than the original has room for.
SCENES["limitless"] = {"mosaic": mosaic(), "bars": grating(40, 240), "leftovers": leftovers()}
# The maps that these are.  Something happens when the barons die on the eighth.
MAPS = {name: list(scenes) for name, scenes in SCENES.items()} | {
    "shareware": _markers(1), "registered": ["E1M1", "E1M2", "E1M3", "E1M4", "E1M5", "E1M8", "E1M6", "E1M7", "E1M9", "E2M1"], "views": _markers(1),
    "together": _markers(1), "duels": _markers(1)[:5], "patched": _markers(1)[:4], "limitless": _markers(1)[:3],
}
PLAYERS = {"together": 4, "together2": 3, "duels": 4}  # how many can play together, if that is more than one
# For DeHackEd, with seeds for which the original does not crash.
PATCHES = {"patched": patches.shuffled(22, 0.12), "patched2": patches.shuffled(32, 0.12), "turned": patches.turned({
    "SKULL": "MISSILE", "TROOP": "FLOAT", "TROOPSHOT": "NOGRAVITY", "HEADSHOT": "TELEPORT", "FATSHOT": "SPAWNCEILING", "ROCKET": "NOGRAVITY", "HEAD": "AMBUSH",
    **dict.fromkeys(("MISC17", "MISC19", "MISC21", "MISC23", "MISC25", "MISC27", "MISC28", "SUPERSHOTGUN"), "DROPPED"),
})}
OTHERS = {"tnt": {"REDTNT2": b""}}  # what else is in a WAD: by this name everybody knows this one
BIG = (4, 5, 6, 6, 5, 4, 7, 0)  # the weapons to choose from with those
# With these seeds the bosses die: the cyberdemon after 888 tics, the spider
# after 331, and the second baron after 1318.
KILL = (6, 6, 5, 4, 6)
# Fights in Doom II: level, skill, seed, tics, and the weapons to choose from.  Seeds with
# which between them all kinds of monsters fight, die and are brought back.
BATTLES = (
    (2, 1, 746, 1392, (2, 2, 2, 5, 5, 4, 3)), (2, 2, 305, 460, (0,)), (2, 4, 784, 1386, (4, 5, 6, 6)),
    (3, 2, 400, 980, KILL), (3, 4, 418, 1070, (4, 5, 6, 6)), (4, 5, 575, 1259, KILL),
    (7, 2, 941, 400, KILL), (7, 3, 472, 1466, (2, 4, 5)), (7, 4, 119, 900, (4, 5, 6, 6)),
    (8, 3, 401, 800, (2,)), (16, 4, 220, 1200, (4, 4, 2)),
    (30, 1, 410, 1400, (2, 2, 2, 5, 5, 4, 3)), (30, 3, 296, 331, (0, 1, 2, 7)), (30, 5, 530, 1100, (4, 5, 6, 6)),
    (31, 2, 640, 1499, (2, 2, 2, 5, 5, 4, 3)), (31, 3, 266, 500, (0,)), (32, 4, 297, 700, KILL),
)


# What the title sequences play: skill, map and commands, and of several players the one who has recorded it, and the rules.
DEMOS = {
    "shareware": {"DEMO1": (3, "E1M1", wander(21, 150)), "DEMO2": (4, "E1M7", fight(22, 200)), "DEMO3": (2, "E1M2", wander(23, 120))},
    "ultimate": {f"DEMO{number}": (number, f"E{5 - number}M{number}", wander(number, 30)) for number in range(1, 5)},
    # The rockets of revenants in the second go by the time since the start of the program.
    "doom2": {"DEMO1": (3, "MAP12", wander(31, 102)), "DEMO2": (4, "MAP02", fight(6, 150)), "DEMO3": (2, "MAP31", fight(33, 120))},
    "tnt": {f"DEMO{number}": (number, f"MAP{place:02d}", fight(33 + number, 40)) for number, place in ((1, 3), (2, 2), (3, 30), (4, 20))},
    "together": {
        "DEMO1": (4, "E1M2", side_by_side(*(fight(41 + player, 150) for player in range(3))), 2),
        "DEMO2": (3, "E1M9", side_by_side(*(wander(51 + player, 60) for player in range(4))), 1),
        "DEMO3": (2, "E1M1", fight(61, 80)),
    },
    # Demons stay fast after a demo in which they are.  A second one would leave their steps no time at all, and the original stuck.
    "duels": {
        "DEMO1": (3, "E1M5", side_by_side(*(fight(71 + player, 200) for player in range(3))), 2, (1, 4)),
        # When it ends, the numbers of the weapons appear in the status bar.  By then its player has found six of them.
        "DEMO2": (2, "E1M3", side_by_side(*(fight(85 + player, 150) for player in range(4))), 1, (2, 1)),
        "DEMO3": (3, "E1M5", fight(91, 200), 0, (0, 2)),
    },
}


def closed(wad: str, scene: str) -> dict[int, int]:
    """Changes that take the exits away."""
    return {line: 0 for line, each in enumerate(SCENES[wad][scene].lines) if each.special in (52, 124)}


def scenarios() -> dict[str, Scenario | Program]:
    found = {
        "walk-courtyard": Scenario("shareware", "courtyard", wander(3, 900)),
        "walk-steps": Scenario("shareware", "steps", wander(2, 1000)),
        "walk-passages": Scenario("shareware", "passages", wander(5, 1000)),
        "walk-turned": Scenario("shareware", "turned", wander(12, 1000)),
    }
    # Every special that a line can have, one run each.
    for number, special in enumerate(doom_info.LINE_SPECIALS):
        if special.trigger:
            scene = "donut" if doom_info.EFFECTS[special.effect] == "donut" else "switchboard"
            triggers = [line for line, each in enumerate(SCENES["shareware"][scene].lines) if each.tag == 1]
            found[f"special-{number}"] = Scenario(
                "shareware", scene, try_everything(number, 250), specials={line: number for line in triggers}
            )
    # A step along a wall that leads through a teleporter.
    found["teleport-on-the-way"] = replace(found["special-97"], commands=try_everything(51, 300))
    # Seeds with which chainguns fire, and sergeants, cacodemons and the player
    # are torn to pieces.
    for scene, skill, seed in (
        ("infantry", 1, 11), ("infantry", 3, 10), ("infantry", 4, 7), ("menagerie", 2, 12), ("menagerie", 3, 13),
        ("menagerie", 5, 14), ("souls", 2, 57), ("souls", 4, 6),
    ):
        found[f"{scene}-skill-{skill}"] = Scenario("shareware", scene, fight(seed, 800), skill)
    for scene, seed, tics in (("cyberdemon", 2, 950), ("spider", 7, 450), ("barons", 4, 1400)):
        found[f"{scene}-dies"] = Scenario("registered", scene, fight(seed, tics, KILL, 0.3), 1)
    for scene, skill, seed, tics in (("crowd", 5, 1, 2000), ("crowd", 3, 2, 1000), ("swarm", 2, 6, 1000)):
        found[f"{scene}-skill-{skill}"] = Scenario("registered", scene, fight(seed, tics, BIG, 0.5), skill)
    # Several lines have the same side here, so with these seeds a switch shows its other face on all of them.
    # More than the original has room for: lines that somebody touches, lines that a shot crosses, and a donut without a floor outside.
    for seed in range(3):
        found[f"grating-{seed}"] = Scenario("registered", "grating", [(25, 0, 0, 0)] * (43 + 4 * seed) + try_everything(200 + seed, 500), 4)
    shots = [(25, 0, 0, 0)] * 3 + [(0, 0, 0, CHANGE | 2 << 3)] + [(0, 0, 0, 0)] * 40
    for turn in (0, 0, 64, -64, 0, 64, 0, -64):
        shots += [(0, 0, turn, ATTACK)] * 3 + [(0, 0, 0, 0)] * 40
    found["grating-shots"] = Scenario("registered", "grating", shots)
    # The same with twice as many of them, but without limits; and a view with more in it than there is room for otherwise.
    for seed in range(2):
        found[f"limitless-bars-{seed}"] = Scenario("limitless", "bars", [(25, 0, 0, 0)] * (43 + 4 * seed) + try_everything(200 + seed, 500), 4)
        found[f"limitless-mosaic-{seed}"] = Scenario("limitless", "mosaic", fight(230 + seed, 300), 2 + 2 * seed)
    found["limitless-shots"] = Scenario("limitless", "bars", shots)
    for seed in range(2):
        found[f"limitless-leftovers-{seed}"] = Scenario("limitless", "leftovers", fight(240 + seed, 400), 4)
    found["pit"] = Scenario(
        "registered", "pit", [(0, 0, 0, USE)] * 2 + [(0, 0, 0, 0)] * 80 + [(0, 0, 1024, 0)] * 28 + [(50, 0, 0, 0)] * 40 + try_everything(7, 500),
    )
    for seed in range(2):
        found[f"niches-{seed}"] = Scenario("registered", "niches", [(50, 0, 0, 0)] * 20 + [(0, 0, 0, 0)] * 80 + [(-50, 0, 0, 0)] * 30 + try_everything(240 + seed, 300), 4)
    # Somebody opens a door by hand that is a platform, a floor or a ceiling on its way, or one that has been stopped.
    ways = [line for line, each in enumerate(SCENES["registered"]["hatch"].lines) if each.tag == 1]
    there = ([(-50, 0, 0, 0)] * 14 + [(50, 0, 0, 0)] * 18 + [(0, 0, 0, USE), (0, 0, 0, 0)] * 6 + [(0, 0, 0, 0)] * 12) * 5
    for both in ((88, 87), (87, 89), (84, 91), (91, 84), (73, 74), (77, 72), (90, 83)):
        found[f"hatch-{both[0]}-{both[1]}"] = Scenario("registered", "hatch", there, 3, specials=dict(zip(ways, both)))
    triggers = [line for line, each in enumerate(SCENES["registered"]["panels"].lines) if each.tag == 1]
    for special, seed in ((63, 258), (62, 237), (138, 219), (29, 258)):
        found[f"panels-{special}"] = Scenario("registered", "panels", try_everything(seed, 300), specials={line: special for line in triggers})
    # Look at everything from everywhere, on the skill levels that have a demon or a spectre in the fourth level.
    for scene, skill, seed, tics in (
        ("grounds", 3, 61, 900), ("gallery", 3, 62, 900), ("pictures", 3, 63, 500), ("haunted", 1, 64, 300), ("haunted", 4, 65, 500),
        ("multitude", 3, 66, 500), ("cell", 3, 67, 300), ("patchwork", 3, 68, 1200), ("oddities", 3, 69, 1200),
    ):
        found[f"view-{scene}-{skill}"] = Scenario("views", scene, stroll(seed, tics), skill)
    found["view-zoo"] = Scenario("views", "zoo", fight(70, 900, BIG, 0.5), 2)
    found["view-sizes"] = Program("views", every_size())
    found["title"] = Program("shareware", [0] * 1150)
    # With these seeds games are started, saved, left and quit, and most options changed.
    for seed in (4, 19):
        found[f"hammer-{seed}"] = Program("shareware", hammer(seed, 900))
    for seed in (1, 2, 3):
        found[f"sweep-{seed}"] = Program("shareware", sweep(seed, 900))
        found[f"click-{seed}"] = Program("shareware", click(seed, 900))
    found["names"] = Program("shareware", names())
    found["notes"] = Program("shareware", notes())
    found["saved-nightmares"] = Program("shareware", saved_nightmares())
    for seed in (1, 2, 3):
        found[f"back-and-forth-{seed}"] = Program("shareware", back_and_forth(seed, 1200, ["11", "12", "15", "16", "17", "18", "19"], "ihu"))
    for seed in (1, 2, 3):
        found[f"clatter-{seed}"] = Program("shareware", clatter(seed, 900))
    found["cheat-by-cheat"] = Program("shareware", cheat_by_cheat([*CHEATS, "idspispopd", "idmus00"], "17"))
    found["cheat-anywhere"] = Program("shareware", cheat(1, 1500, [*CHEATS, "idspispopd"], [str(level) for level in range(9, 20)] + ["21", "x1"]))
    found["cheat-in-a-fight"] = Program("shareware", cheat(2, 1500, ["iddqd", "idspispopd", "idkfa", "idbeholda", "idbeholdi"], ["19", "18", "17"], 3))
    # On the highest skill level, only one works.
    found["cheat-in-vain"] = Program("shareware", [0] * 5 + typing(ESCAPE_KEY, ENTER, ENTER, "n", ENTER, "y") + [0] * 5 + typing("iddqd", "idkfa", "idclev12") + [0] * 9 + typing("iddqd"))
    # While the menu asks about a nightmare, one can go to another level.  The nightmare is still where it would have been.
    found["nightmare-elsewhere"] = Program(
        "shareware", new_game(2) + typing(ESCAPE_KEY, ENTER, ENTER) + press(DOWN, DOWN) + typing(ENTER, "idclev12") + [0] * 5 + typing("y") + [0] * 5,
    )
    found["walk-through-walls"] = Program("shareware", walk_through_walls())
    # Whoever has other options has them from the start, or they change on the way.
    found["options"] = Program(
        "shareware", options(0, 1, 7, 9, 15, 0, 3) + sweep(3, 250) + [UP] * 5 + options(blocks=11, sounds=0) + [UP] * 5 + options(blocks=3, mouse=0) + sweep(2, 150),
    )
    found["look-around"] = Program("shareware", look_around(1, 900))
    found["hold-on"] = Program("shareware", hold_on())
    found["hold-through"] = Program("shareware", hold_through())
    found["read-on"] = Program("shareware", read_on())
    found["look-up"] = Program("shareware", new_game(3) + look_up(1, 900))
    # Whoever dies in front of the automap sees it, but can look at the map again.
    found["die-on-the-map"] = Program("shareware", [0] * 5 + press(ESCAPE, FIRE, FIRE, DOWN, FIRE) + [0] * 5 + press(MAP) + [0] * 800 + press(MAP, MAP))
    # Through all levels; then the text, and in the third episode what follows it.
    found["first-episode"] = Program("episodes", travel(1, "nnsnnnnnn", 4, 3 * len(doom_screens.ENDINGS[1][0].text) + 300))
    found["second-episode"] = Program("episodes", travel(2, "nnnnsnnnk", 1, 300))
    found["third-episode"] = Program("episodes", travel(3, "nnnnnsnnk", 2, 3 * len(doom_screens.ENDINGS[3][0].text) + 250 + 1300))
    # The Ultimate Doom has other pages of help and another title sequence.
    found["fourth-episode"] = Program("ultimate", travel(4, "nsnnnnnnn", 3, 3 * len(doom_screens.ENDINGS[4][0].text) + 300))
    # From one episode to the next in the middle of a game, and the end of the first.
    found["every-episode"] = Program("ultimate", [
        word for before, episode, route in ((1, 3, "ns"), (3, 2, "sn"), (2, 4, "n"), (4, 1, "nnnnnnnn"))
        for word in travel(episode, route, episode, 0, before)
    ] + [0] * (3 * len(doom_screens.ENDINGS[1][0].text) + 300))
    # And lost souls bounce off the floor in it, which one of these does six times.
    # Other bosses open the way out, or end the level: they die after 121 to 316 tics.
    straight = [(0, 0, 0, CHANGE | 6 << 3)] + [(0, 0, 0, 0)] * 30 + [(0, 0, 0, ATTACK)] * 200 + [(0, 0, 0, 0)] * 100
    for marker in ("E1M8", "E2M8", "E3M8", "E4M6", "E4M7", "E4M8"):
        commands = fight(27, 330, KILL, 0.3) if marker in ("E2M8", "E4M6") else straight
        found[f"ultimate-guests-{marker}"] = Scenario("ultimate", marker, [(25, 0, 0, 0)] * 14 + commands, 2, closed("ultimate", marker))
    found["ultimate-clatter"] = Program("ultimate", clatter(4, 600))
    # Any song, by episode and level, and some levels that there are not.
    found["ultimate-cheat"] = Program("ultimate", cheat_by_cheat(
        [f"idmus{number}" for number in (11, 39, 45, 44, 27, 46, 14, 99)] + [f"idclev{place}" for place in ("51", "20", "28", "46")], "47",
    ))
    found["ultimate-title"] = Program("ultimate", [0] * 180 + press(ESCAPE, UP, UP, FIRE, FIRE, FIRE, ESCAPE) + [0] * 700)
    for level, skill, seed, tics, weapons in BATTLES:
        found[f"doom2-{level}-skill-{skill}"] = Scenario(
            "doom2", marker_of(DOOM_2, level), [(25, 0, 0, 0)] * 14 + fight(seed, tics - 14, weapons, 0.3 if level in (3, 8, 32) else 0.5),
            skill, closed("doom2", marker_of(DOOM_2, level)),
        )
    # The levels of Doom II from the first one on, with the secret ones, and all of what
    # comes between them and at the end.  The secret exit of the fifth leads back to it.
    found["doom2-journey"] = Program("doom2", journey("nnnnsnntnnnnntnnnststnnnnnt" + "n" * 9 + "kt", 1))
    found["doom2-title"] = Program("doom2", [0] * 1500)
    for scene, skill, seed in (("infantry", 3, 10), ("infantry", 4, 7), ("menagerie", 3, 13), ("menagerie", 5, 14), ("swarm", 2, 57), ("swarm", 4, 6)):
        found[f"patched-{scene}-{skill}"] = Scenario("patched", scene, fight(seed, 800, BIG, 0.5), skill)
    found["patched-cheat"] = Program("patched", cheat_by_cheat(
        [*(word for word in patches.CHEATS.values() if word != "idmuz"), "iddqd", "idkfa"], "12", "idclew",
    ))
    for number, scene in enumerate(SCENES["patched2"]):
        found[f"patched2-{number}"] = Scenario(
            "patched2", scene, [(25, 0, 0, 0)] * 14 + fight(171 + number, 800, (2, 4, 5, 6, 6), 0.5), 2 + number % 3, closed("patched2", scene),
        )
    for seed in range(4):
        scene = ("MAP01", "MAP02")[seed % 2]
        found[f"turned-{seed}"] = Scenario("turned", scene, [(25, 0, 0, 0)] * 14 + fight(260 + seed, 700, BIG, 0.5), 2 + seed, closed("turned", scene))
    # In Final Doom the texts are others, one demo more is shown, teleports do not change how high somebody is, and lost souls bounce.
    found["tnt-journey"] = Program("tnt", journey(["06", "n", "t", "11", "n", "t", "15", "s", "t", "s", "t", "n", "20", "n", "t", "30", "k", "t"], 2))
    found["tnt-title"] = Program("tnt", [0] * 1700)
    for seed, tics in ((151, 700), (152, 900)):
        found[f"tnt-springboard-{seed}"] = Scenario("tnt", "MAP02", fight(seed, tics, (2, 2, 0), 0.3), 4)
    found["tnt-souls"] = Scenario("tnt", "MAP03", [(25, 0, 0, 0)] * 14 + fight(153, 900, BIG, 0.5), 4, closed("tnt", "MAP03"))
    steps = (
        ((25, 0, 0, 0), 2), ((0, 0, 0, CHANGE | 6 << 3), 1), ((0, 0, 0, 0), 29), ((0, 0, 0, ATTACK), 4), ((0, 0, 0, 0), 37), ((25, -24, -640, 0), 18),
        ((0, 0, 640, ATTACK), 14), ((-25, -24, 640, 0), 8), ((-25, 0, 0, 0), 11), ((0, 24, -640, 0), 11), ((-25, 0, 640, ATTACK), 9),
        ((25, 0, 0, ATTACK), 11), ((0, 0, 0, ATTACK), 8), ((25, -24, 640, ATTACK), 60),
    )
    found["tnt-chorus"] = Scenario("tnt", "MAP04", [step for step, tics in steps for _ in range(tics)], 2)
    found["doom2-hammer"] = Program("doom2", hammer(4, 900))
    for seed in (4, 5, 6):
        found[f"doom2-back-and-forth-{seed}"] = Program(
            "doom2", back_and_forth(seed, 1200, ["02", "03", "04", "07", "08", "16", "30", "31", "32"], "ihu", False),
        )
    found["doom2-look-up"] = Program("doom2", [0] * 5 + typing(ESCAPE_KEY, ENTER, ENTER, ENTER) + [0] * 5 + look_up(2, 600))
    songs = [f"idmus{number}" for number in ("01", 32, 33, 34, 35, 36, 77)]
    found["doom2-cheat-by-cheat"] = Program("doom2", cheat_by_cheat([*CHEATS, "idclip", *songs], "02"))
    found["doom2-cheat"] = Program("doom2", cheat(6, 1500, [*CHEATS, "idclip", *songs], ["02", "03", "04", "07", "16", "30", "31", "32", "41", "00"], 3))
    found["doom2-clatter"] = Program("doom2", [0] * 5 + typing(F1) + [0] * 5 + typing(ENTER) + [0] * 3 + clatter(5, 600))
    return found | network_games()


def network_games() -> dict[str, Scenario | Program]:
    """Several players, and what the computers of some of them show."""
    found = {}
    for scene, skill, seed, tics, players, seat in (
        ("yard", 3, 21, 700, 4, 1), ("yard", 2, 31, 700, 2, 0), ("infantry", 4, 31, 900, 4, 3), ("infantry", 1, 1, 900, 3, 2),
        ("menagerie", 3, 21, 1500, 4, 0), ("pillar", 4, 31, 1200, 4, 1), ("pillar", 5, 21, 1200, 3, 0),
    ):
        weapons = (BIG, 0.5) if scene == "menagerie" else ()
        found[f"together-{scene}-{seat}"] = Scenario(
            "together", scene, side_by_side(*(fight(seed + player, tics, *weapons) for player in range(players))), skill, seat=seat,
        )
    # The baron dies while the first player is dead, which counts as long as somebody lives.
    found["together-baron"] = Scenario(
        "together", "end", side_by_side(*(fight(15 + 100 * player, 300, BIG, 0.5) for player in range(4))), 3, closed("together", "end"), 1,
    )
    # They come back 40 times, and only the last 32 bodies stay.
    found["together-reckless"] = Scenario(
        "together", "menagerie", side_by_side(*(reckless(33 + player, 2600) for player in range(4))), 5, seat=2,
    )
    for number in (26, 32, 61, 97, 117):
        found[f"together-special-{number}"] = Scenario(
            "together", "switchboard", side_by_side(*(try_everything(100 * player + number, 400) for player in range(4))),
            # Doors that open by hand look behind their line.
            specials={line: number for line, each in enumerate(SCENES["together"]["switchboard"].lines) if each.tag == 1 and each.left}, seat=number % 4,
        )
    # Menus do not stop such a game, and some things in them are refused.  A pause is for all.
    for scene, seed, players, seat in (("yard", 7, 3, 1), ("infantry", 13, 4, 0)):
        found[f"together-hammer-{seat}"] = Program(
            "together", side_by_side(*(hammer(seed + player, 700) for player in range(players))), scene, seat,
        )
    for scene, seed, players, seat in (("yard", 21, 3, 2), ("infantry", 31, 4, 1)):
        found[f"together-clatter-{seat}"] = Program(
            "together", side_by_side(*(clatter(seed + player, 700) for player in range(players))), scene, seat,
        )
    # They write to each other: four, of whom one leaves in the middle of it, two, and three in Doom II.
    for seat in (0, 1, 3):
        found[f"together-chatter-{seat}"] = Program(
            "together", side_by_side(*(chatter(41 + player, 900) for player in range(3)), chatter(44, 600) + [GONE] * 300), "yard", seat,
        )
    found["together-chatter-of-two"] = Program("together", side_by_side(chatter(51, 400), chatter(52, 400)), "yard", 1)
    found["together2-chatter"] = Program("together2", side_by_side(*(chatter(61 + player, 500) for player in range(3))), "MAP01", 2)
    found["together-look-up"] = Program("together", side_by_side(*(look_up(3 + player, 900) for player in range(4))), "infantry", 2, 4)
    found["together-options"] = Program("together", side_by_side(
        options(mouse=9, sounds=3) + sweep(7, 200), [0] * 9 + options(0, 1, 5, 0, 12, 3, 4) + sweep(8, 191),
    ), "yard", 1)
    # Only the automap's cheat is for games with others, unless they are after each other.
    found["together-cheat"] = Program("together", side_by_side(
        press(MAP) + typing("iddt", "iddt", "iddqd", "idkfa") + [UP] * 40, [0] * 9 + typing("idclev12") + [TURN_LEFT | UP] * 43,
    ), "infantry", 0)
    # They save their game and go on with it later, which the original can do when it starts.
    for seat, scene in ((1, "infantry"), (2, "switchboard")):
        found[f"together-again-{seat}"] = Program("together", go_on_together(seat), scene, seat)
    # Who has typed the name of a saved game keeps it.  The others call it something else.
    name = typing(F2, "2", ENTER, "ours", ENTER) + [0] * 5
    for seat in (0, 1):
        found[f"together-names-{seat}"] = Program(
            "together", by_turns((0, name), (1, typing(F2) + [0] * 5 + typing(F9, F3)), (0, typing(F2, F6, F6, "y") + [0] * 5), players=2), "yard", seat,
        )
    found["together-map"] = Program(
        "together", side_by_side(look_around(5, 600), sweep(5, 600), hammer(6, 600), click(6, 600)), "infantry", 0, 4,
    )
    for seat in (0, 2):
        found[f"together-journey-{seat}"] = Program("together", journey_together(), "junction", seat)
    # Nobody has shot anybody, so the numbers for that are left out.
    found["together-peace"] = Program("together", by_turns((1, [RUN | LEFT] * 22), (0, [0] * 420 + [FIRE] + [0] * 20), players=2), "junction", 1)
    # The first one looks through the eyes of the others, of whom one leaves after the other.
    walk = [UP | RUN] * 30 + [TURN_LEFT] * 10 + [UP] * 40 + [FIRE] * 30
    found["together-leaving"] = Program("together", side_by_side(
        (press(SPY) + [0] * 20) * 20, walk * 4, walk + [0] * 60 + walk + [GONE] * 160, [TURN_RIGHT] * 20 + walk + [GONE] * 310,
    ), "infantry", 0)
    found["together2-battle"] = Scenario(
        "together2", "MAP01", side_by_side(*([(25, 0, 0, 0)] * 14 + fight(31 + player, 1100, BIG, 0.5) for player in range(3))), 3,
        closed("together2", "MAP01"), 1,
    )
    # Anybody can end the text, if it has been there for a while.
    found["together2-text"] = Program("together2", by_turns(
        (1, [RUN | LEFT] * 22 + [0] * 60 + press(FIRE)), (0, [0] * 20 + press(FIRE) + [0] * 50), (2, press(FIRE) + [0] * 70 + press(FIRE) + [0] * 40), players=3,
    ) + side_by_side(*(hammer(41 + player, 300) for player in range(3))), "MAP06", 0)
    found["together-end"] = Program("together", by_turns((1, [RUN | LEFT] * 22), (0, [0] * 400), players=2), "end", 1)
    # Whoever quits hears nothing.
    found["together-quit"] = Program("together", by_turns((1, press(ESCAPE) + press(UP) + press(FIRE) * 2 + [0] * 20), players=2), "yard", 1)
    # Demos of three players, seen by the third one, and of four, seen by the second.
    found["together-title"] = Program("together", [0] * 1100)
    # During the first of them a new game can begin, for one player.
    found["together-alone"] = Program("together", [0] * 220 + press(ESCAPE) + press(FIRE) * 3 + [0] * 60 + hammer(8, 300))
    return found | duels()


def duels() -> dict[str, Scenario | Program]:
    """Deathmatches of both kinds, and options that have nothing to do with them."""
    found = {}
    for name, scene, skill, seed, tics, players, seat, rules in (
        ("one", "hall", 3, 71, 1500, 4, 0, (1, 0, 0)), ("two", "hall", 4, 81, 2600, 3, 2, (2, 0, 0)), ("empty", "infantry", 3, 91, 400, 4, 3, (2, 4, 0)),
        ("fast", "infantry", 3, 92, 700, 2, 0, (0, 2, 0)), ("undead", "infantry", 2, 93, 1600, 2, 1, (0, 1, 0)),
        ("loot", "infantry", 3, 103, 1600, 4, 1, (2, 0, 0)),  # somebody takes what a monster has had
    ):
        weapons = (BIG, 0.5) if scene == "hall" else ()
        found[f"duels-{name}"] = Scenario(
            "duels", scene, side_by_side(*(fight(seed + player, tics, *weapons) for player in range(players))), skill, seat=seat, rules=rules,
        )
    # Everybody runs from one end of his row to the other, and then around, until all is there again.
    found["duels-field"] = Scenario(
        "duels", "field", side_by_side(*([(50, 0, 0, 0)] * 130 + fight(101 + player, 1300) for player in range(4))), 3, seat=1, rules=(2, 0, 0),
    )
    # They shoot at whoever is in front of them, and then around.
    for name, seat, against in (("pillars", 2, 1), ("nowhere", 1, 0)):
        found[f"duels-{name}"] = Scenario(
            "duels", "pillars", side_by_side(*(
                [(0, 0, 0, ATTACK if tic % 60 else USE) for tic in range(700)] + fight(111 + player, 300) for player in range(4)
            )), 3, seat=seat, rules=(against, 0, 0),
        )
    # All but one of them shoot only themselves, for a minute.  Then it is counted how often, and they go on.
    count = [(0, 0, 0, 0)] * 200 + ([(0, 0, 0, USE)] + [(0, 0, 0, 0)] * 20) * 2 + [(0, 0, 0, 0)] * 150
    found["duels-corners"] = Scenario(
        "duels", "corners", side_by_side(*(
            (fight(141, 2100) if player == 3 else [(25, 0, 0, ATTACK if tic % 60 else USE) for tic in range(2100)]) + count + fight(145 + player, 100)
            for player in range(4)
        )), 3, seat=1, rules=(1, 0, 1),
    )
    # Nobody can look through other eyes.  If there is no pause, this level is over after a minute.  Somebody
    # does not wait until all is counted, and the next one begins.
    keys = (press(SPY, SPY) + [word & ~PAUSE for word in hammer(121 + player, 2096)] for player in range(3))
    found["duels-minute"] = Program(
        "duels", side_by_side(*(each + [0] * 60 + [FIRE] * 3 + hammer(125 + player, 300) for player, each in enumerate(keys))), "hall", 1, 3, (2, 0, 1),
    )
    found["duels-chatter"] = Program("duels", side_by_side(*(chatter(71 + player, 400) for player in range(3))), "hall", 0, 3, (1, 0, 0))
    # What is there when a saved game goes on comes back once more, and so there are two of it.
    for scene in ("field", "infantry"):
        found[f"duels-again-{scene}"] = Program("duels", go_on_together(1, 11), scene, 1, 4, (2, 0, 0))
    found["duels-look-up"] = Program("duels", side_by_side(*(look_up(81 + player, 700) for player in range(3))), "hall", 1, 3, (1, 0, 0))
    found["duels-cheat"] = Program("duels", side_by_side(press(MAP) + typing("iddt") + [UP] * 40, [UP] * 46), "hall", 0, 3, (1, 0, 0))
    found["duels-title"] = Program("duels", [0] * 1250)
    # The last demo of the title sequence leaves fast monsters behind for a new game.  One on the highest level does that, too, but
    # the next one is as usual again.
    again = typing(ESCAPE_KEY, ENTER, ENTER, ENTER) + [0] * 5
    fast = typing(ESCAPE_KEY, ENTER, ENTER) + press(DOWN, DOWN) + typing(ENTER, "y") + [0] * 5
    walk = [UP | RUN] * 30 + [TURN_LEFT] * 10 + [UP] * 40 + [FIRE] * 30
    there = typing("idclev15", "iddqd") + walk * 2
    found["duels-in-haste"] = Program("duels", [0] * 1240 + again + there)
    found["duels-out-of-haste"] = Program("duels", [0] * 5 + fast + walk + again + there)
    return found


SCENARIOS = scenarios()
# The first tics of some that show what can be seen, on screens of other sizes: one twice as large, and one with odd numbers.
VIEWS = {
    f"{name}-{width}x{height}": ((width, height), replace(scenario, commands=scenario.commands[:150]))
    for name, scenario in SCENARIOS.items() if name.startswith("view-") and isinstance(scenario, Scenario)
    for width, height in ((640, 400), (427, 241))
}


def patch_of(name: str) -> dehacked.Patch:
    """What there is to be changed by the patch that comes with a WAD, if one does."""
    found = dehacked.Patch()
    if name in PATCHES:
        dehacked.read(PATCHES[name], found, name)
    return found


def scenario_wad(name: str) -> tuple[bytes, list[str]]:
    """One of the WADs, and the markers of its maps in the order of SCENES."""
    maps = MAPS[name]
    episodes = sorted({place_of(marker)[0] for marker in maps})
    demos = {lump: demo(*each) for lump, each in DEMOS.get(name, {}).items()}
    with doom_info.changed(patch_of(name)):
        wad = game_wad(
            list(SCENES[name].values()), maps, name in ("registered", "views", "patched", "limitless", *PLAYERS), screen_art(*episodes), weapon_art(DOOM_2 in episodes),
            screen_flats(*episodes), {**demos, **sounds(), **songs(*episodes), **OTHERS.get(name, {})}, name == "views",
        )
    return wad, maps


def options_of(name: str) -> dict:
    """Those for the module that is made of one of the WADs."""
    return {"players": PLAYERS.get(name, 1), "patch": patch_of(name), "limits": name != "limitless", "view_room": 1 if name == "limitless" else 2}


def map_of(scenario: Scenario | Program) -> int:
    """The number of the map that it starts in; a program that starts with its title has none."""
    return list(SCENES[scenario.wad]).index(scenario.scene) if scenario.scene else 0


def sampled(digests: list[int], screens: list[int]) -> list[int]:
    """Of the digests of all states and screens, digests of everything up to every so many tics and to the end."""
    found, total = [], 0
    for tic, (digest, screen) in enumerate(zip(digests, screens, strict=True)):
        total = (total * 16777619 + digest + 1) % (1 << 32)
        if tic:
            total = (total * 16777619 + screen + 1) % (1 << 32)
        if tic % SAMPLE == 0 or tic == len(digests) - 1:
            found.append(total)
    return found


def sampled_states(digests: list[int]) -> list[int]:
    """The same without screens."""
    return sampled(digests, [0] * len(digests))


def read_golden() -> dict[str, tuple[int, list[int]]]:
    """By scenario: how many states the original went through, and the digests of them."""
    found = {}
    for path in sorted(GOLDEN.glob("*.txt")):
        for line in path.read_text().splitlines():
            name, count, *values = line.split()
            found[name] = int(count), [int(value, 16) for value in values]
    return found


def write_golden(file: str, entries: dict[str, reference.Trace]) -> None:
    """Record digests of all states and screens of some scenarios."""
    write_digests(file, {name: (len(trace.digests), sampled(trace.digests, trace.screens)) for name, trace in entries.items()})


def write_digests(file: str, entries: dict[str, tuple[int, list[int]]]) -> None:
    GOLDEN.mkdir(exist_ok=True)
    (GOLDEN / f"{file}.txt").write_text("".join(
        " ".join([name, str(count), *(f"{value:08x}" for value in digests)]) + "\n" for name, (count, digests) in entries.items()
    ))


def program(name: str) -> Path | None:
    """The original for one of the WADs, if it can be built here."""
    return reference.program(patching=name in PATCHES, limits=name != "limitless")


def original(
    program: Path, scenario: Scenario | Program, wad: bytes, metadata: dict, first: int = 1, last: int = 0, size: tuple[int, int] = (320, 200),
    patch: bytes = b"",
) -> reference.Trace:
    """What the original does, with the states of some tics."""
    marker = MAPS[scenario.wad][map_of(scenario)] if scenario.scene else ""
    keys = isinstance(scenario, Program)
    each = scenario.words if keys else scenario.commands
    return reference.run(
        program, wad, metadata, marker, scenario.skill, each[:last] if last >= first else each, first, last,
        specials=None if keys else scenario.specials, net=net_of(scenario), keys=keys, size=size, patch=patch or PATCHES.get(scenario.wad, b""),
    )


def anywhere() -> tuple[bytes, list[str], list[list[tuple[int, int, int, int]]]]:
    """Levels made at random, and by their numbers many places in them to look from."""
    from tests import boom_levels  # which needs this module, too

    there = boom_levels.without_boom(boom_levels.levels(11, 6))
    return there.game, there.markers, [boom_levels.places(number, scene, 20) for number, scene in enumerate(there.scenes)]


def original_view(view: tuple[tuple[int, int], Scenario], wad: bytes, metadata: dict, first: int = 1, last: int = 0) -> reference.Trace:
    """The view alone, from the original as it is when it is compiled for a screen of this size."""
    size, scenario = view
    trace = original(reference.program(size), scenario, wad, metadata, first, last, size)
    trace.digests[:] = [0] * len(trace.digests)
    return trace
