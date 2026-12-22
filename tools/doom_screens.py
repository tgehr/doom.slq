# SPDX-License-Identifier: GPL-2.0-or-later
"""Artwork that is drawn in front of the view, by the names of its lumps.

The names and their order follow st_stuff.c and hu_stuff.c of the Doom source as
distributed with doomgeneric (Copyright (C) 1993-1996 id Software, Inc.;
Copyright (C) 2005-2014 Simon Howard).
"""

from __future__ import annotations


def _faces() -> list[str]:
    """The player's face: for five degrees of health what it can look like, then two more."""
    found = []
    for pain in range(5):
        found += [f"STFST{pain}{look}" for look in range(3)]
        found += [f"STFTR{pain}0", f"STFTL{pain}0", f"STFOUCH{pain}", f"STFEVL{pain}", f"STFKILL{pain}"]
    return found + ["STFGOD0", "STFDEAD0"]


# The font has the characters from "!" to "_".
FONT_FIRST, FONT_LAST = ord("!"), ord("_")
STATUS_BAR = [
    "STBAR", "STARMS", "STTMINUS", "STTPRCNT", *(f"STTNUM{digit}" for digit in range(10)),
    *(f"STYSNUM{digit}" for digit in range(10)), *(f"STGNUM{digit}" for digit in range(2, 8)),
    *(f"STKEYS{key}" for key in range(6)), *_faces(),
]
FONT = [f"STCFN{code:03d}" for code in range(FONT_FIRST, FONT_LAST + 1)]
PICTURES = [*STATUS_BAR, *FONT]

SPACE, NEWLINE = 255, 254


def encoded(text: str) -> list[int]:
    """A text as places in the font; everything that the font lacks is a space."""
    return [
        NEWLINE if character == "\n" else ord(character) - FONT_FIRST if FONT_FIRST <= ord(character) <= FONT_LAST else SPACE
        for character in text.upper()
    ]
