# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic artwork for everything that is drawn in front of the view or instead of it, and demos.

As in tests/map_fixtures.py the patterns say which picture is where.  The sizes
are such that the original draws nothing outside its screen, which would stop
it, and vary where it does not assume that they are the same.
"""

from __future__ import annotations

from tests.map_fixtures import Pattern, SpriteArt
from tools import doom_info, doom_screens
from tools.level import place_of

# What the original loads, but never shows.
UNUSED = [f"WIBP{player}" for player in range(1, 5)]
FULL = {
    "TITLEPIC", "CREDIT", "HELP1", "HELP2", "HELP", "WIMAP0", "WIMAP1", "WIMAP2", "INTERPIC", "VICTORY2", "PFUB1", "PFUB2", "ENDPIC",
    "BOSSBACK",
}
# Width, height and origin by the beginning of the name; the first that fits counts.
_SIZES = (
    ("STBAR", 320, 32), ("STARMS", 40, 32), ("STTNUM1", 11, 16, -2, 0), ("STTNUM", 14, 16), ("STTPRCNT", 14, 16),
    ("STTMINUS", 8, 6, 0, -5), ("STYSNUM", 4, 6), ("STGNUM", 4, 6), ("STFB", 35, 31), ("STKEYS", 7, 5), ("AMMNUM", 5, 6), ("BRDR", 8, 8),
    ("M_DOOM", 123, 50), ("M_PAUSE", 68, 15), ("M_SKULL", 20, 19), ("M_LS", 8, 12, 0, 7), ("M_THERMO", 5, 13), ("M_THERM", 8, 13),
    ("M_GD", 58, 12, -1, -1), ("M_MSGO", 44, 11, 0, -1),
    ("WINUM", 11, 13), ("WICOLON", 5, 12), ("WIPCNT", 14, 12), ("WISUCKS", 90, 13), ("STPB", 33, 30),
    ("WIOSTS", 50, 12), ("WIFRGS", 44, 11), ("WIKILRS", 10, 90, 1, 2), ("WIVCTMS", 100, 10), ("WIMSTT", 38, 12),
    # The first arrow does not fit at the southernmost places, so the second is needed.
    ("WIURH0", 50, 40, 4, -5), ("WIURH1", 40, 32, 20, 31), ("WISPLAT", 24, 20, 12, 10), ("END", 100, 60),
)


def _size(lump: str, number: int) -> tuple[int, int, int, int]:
    """Width, height and origin of a picture."""
    if lump in FULL:
        return 320, 200, 0, 0
    for start, width, height, *origin in _SIZES:
        if lump.startswith(start):
            return width, height, *(origin or (0, 0))
    if lump == "STCFN033":  # the original takes the height of a line from this one
        return 4, 9, 0, 0
    if lump.startswith("STCFN"):
        return 4 + number % 6, 7 + number % 2, 0, -(number % 3)
    if lump.startswith("STF"):  # a face
        return 24 + number % 3, 29 + number % 2, -(3 + number % 3), -(number % 3)
    if lump.startswith("WIA"):  # something that moves
        return 16 + number % 9, 12 + number % 7, 0, -(number % 2)
    if lump.startswith(("WILV", "CWILV")):
        return 90 + 7 * number % 60, 12 + number % 6, 0, 0
    return 40 + 11 * number % 60, 11 + number % 4, -(number % 2), -(number % 3 // 2)  # words


def screen_art(*episodes: int) -> dict[str, SpriteArt]:
    """The pictures by name, for the first episode or the given ones."""
    found = {}
    for number, lump in enumerate(doom_screens.pictures(episodes or (1,)) + UNUSED):
        width, height, left, top = _size(lump, number)
        pattern = Pattern(37 * number % 240, width, height, 8 if width > 60 else 3, holes=height < 32 and width < 320)
        found[lump] = SpriteArt(pattern, left, top)
    return found


def weapon_art(both: bool = False) -> dict[str, SpriteArt]:
    """The weapons in the player's hands, and their flashes, with the second shotgun if there is one."""
    frames = sorted({
        (state.sprite, state.frame) for number, weapon in enumerate(doom_info.WEAPONS) if number != 8 or both
        for name in doom_info.weapon_states(weapon) for state in [doom_info.STATES[doom_info.STATE_NUMBER[name]]]
    })
    return {
        f"{sprite}{frame}0": SpriteArt(
            Pattern((60 + 31 * number) % 240, 40 + 11 * number % 60, 50 + 7 * number % 40, 9, True),
            -(100 + 13 * number % 40), -(80 + 5 * number % 40),
        )
        for number, (sprite, frame) in enumerate(frames)
    }


def screen_flats(*episodes: int) -> dict[str, Pattern]:
    """What is behind the texts at the end, and around a small view."""
    episodes = episodes or (1,)
    return {
        **{ending.flat: Pattern(33 + 19 * number, block=16) for number, ending in enumerate(doom_screens.endings(episodes))},
        doom_screens.BORDER_FLATS[episodes[0]]: Pattern(97, block=8),
    }


def demo(
    skill: int, marker: str, commands: list, console: int = 0, rules: tuple[int, ...] = (0, 0), seed: int | None = None, insured: bool = True,
) -> bytes:
    """A demo of version 1.9 on a map, or with a ``seed`` one of Boom 2.02; turns are rounded to what fits into it.

    With several players there is a list of their commands for each tic, and ``console`` is the one
    whose computer has recorded it.  The rules are the kind of deathmatch, and options as src/game.slq
    has them.
    """
    episode, number = place_of(marker)
    tics = [each if isinstance(each, list) else [each] for each in commands]
    here = [int(player < len(tics[0])) for player in range(4)]
    against, options = rules[:2]
    bits, place = [options >> bit & 1 for bit in range(3)], (1 if episode == doom_screens.DOOM_2 else episode, number)
    header = bytes((109, skill - 1, *place, against, *bits, console, *here))
    if seed is not None:
        # It remembers whom it was after, on ice and mud one moves in another way, guns do not kick, and there is wind.
        header = b"\xca\x1dBoom\xe6\0" + bytes((skill - 1, *place, against, console, 1, 1, 0, 1, 0, 1, *bits, insured)) + seed.to_bytes(4, "big")
        header = header.ljust(77, b"\0") + bytes(here).ljust(32, b"\0")
    return header + b"".join(
        bytes((forward & 255, side & 255, turn >> 8 & 255, buttons & 127)) for tic in tics for forward, side, turn, buttons in tic
    ) + b"\x80"
