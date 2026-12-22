# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic artwork for everything that is drawn in front of the view.

As in tests/map_fixtures.py the patterns say which picture is where.  The sizes
are such that the original draws nothing outside its screen, which would stop
it, and vary where it does not assume that they are the same.
"""

from __future__ import annotations

from tests.map_fixtures import Pattern, SpriteArt
from tools import doom_info, doom_screens


# What the original loads, but shows only in network games.
UNUSED = ["STFB0"]


def _size(lump: str, number: int) -> tuple[int, int, int, int]:
    """Width, height and origin of a picture of the status bar or the font."""
    if lump == "STBAR":
        return 320, 32, 0, 0
    if lump == "STARMS":
        return 40, 32, 0, 0
    if lump == "STTNUM1":  # not every digit fills its place
        return 11, 16, -2, 0
    if lump.startswith("STTNUM") or lump == "STTPRCNT":
        return 14, 16, 0, 0
    if lump == "STTMINUS":
        return 8, 6, 0, -5
    if lump.startswith(("STYSNUM", "STGNUM")):
        return 4, 6, 0, 0
    if lump.startswith("STKEYS"):
        return 7, 5, 0, 0
    if lump.startswith("STCFN"):
        return 4 + number % 6, 7 + number % 2, 0, -(number % 3)
    return 24 + number % 3, 29 + number % 2, -(3 + number % 3), -(number % 3)  # a face


def screen_art() -> dict[str, SpriteArt]:
    """The pictures by name."""
    found = {}
    for number, lump in enumerate(doom_screens.PICTURES + UNUSED):
        width, height, left, top = _size(lump, number)
        pattern = Pattern(37 * number % 240, width, height, 8 if width > 60 else 3, holes=height < 32)
        found[lump] = SpriteArt(pattern, left, top)
    return found


def weapon_art() -> dict[str, SpriteArt]:
    """The weapons in the player's hands, and their flashes."""
    frames = sorted({
        (state.sprite, state.frame) for number, weapon in enumerate(doom_info.WEAPONS) if number != 8
        for name in doom_info.weapon_states(weapon) for state in [doom_info.STATES[doom_info.STATE_NUMBER[name]]]
    })
    return {
        f"{sprite}{frame}0": SpriteArt(
            Pattern((60 + 31 * number) % 240, 40 + 11 * number % 60, 50 + 7 * number % 40, 9, True),
            -(100 + 13 * number % 40), -(80 + 5 * number % 40),
        )
        for number, (sprite, frame) in enumerate(frames)
    }
