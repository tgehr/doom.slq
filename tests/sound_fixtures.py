# SPDX-License-Identifier: GPL-2.0-or-later
"""Made-up sounds: noise of all lengths, in the format of the WADs.

Some are not as they should be, since what the original does about those is
part of its logic: a sound that it cannot play takes a channel all the same.
"""

from __future__ import annotations

import random
import struct

from tools import doom_info

MISSING = "noway"
RATES = {"itmbk": 22050, "getpow": 8000}  # samples a second; 11025 is usual
LONG = {
    "firxpl": 9000, "barexp": 13000,  # longer than what makes them, which takes its sound along when it goes
    "swtchn": 11000,  # until another switch is heard
    "swtchx": 7000,  # while the screen melts
}


def sound_lump(samples: bytes, rate: int = 11025, length: int | None = None) -> bytes:
    """With the 16 samples at each end that are not played, and any length in the header."""
    data = bytes([128] * 16) + samples + bytes([128] * 16)
    return struct.pack("<HHI", 3, rate, len(data) if length is None else length) + data


def sounds() -> dict[str, bytes]:
    """Lump by name.  A tic has 315 samples: some of these last less, some longer than most monsters."""
    found = {}
    for number, name in enumerate(doom_info.SOUNDS):
        if number == 0 or name == MISSING:
            continue
        chance = random.Random(name)
        samples = chance.randbytes(LONG.get(name) or chance.choice((60, 315, 400, 945, 1500, 2500, 4001, 7000)))
        length = None
        if name == "tink":
            length = 48  # too short to be played
        elif name == "oof":
            length = 1 << 20  # more than there is
        found[f"DS{name.upper()}"] = sound_lump(samples, RATES.get(name, 11025), length)
    return found
