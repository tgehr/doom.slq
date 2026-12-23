# SPDX-License-Identifier: GPL-2.0-or-later
"""Made-up sounds and music in the formats of the WADs.

The sounds are noise of all lengths.  Some are not as they should be, since what
the original does about those is part of its logic: a sound that it cannot play
takes a channel all the same.  The songs are notes at random, on instruments that
have everything at random that an instrument can have.
"""

from __future__ import annotations

import random
import struct

from tools import doom_info, doom_screens, music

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


def instruments() -> bytes:
    """A GENMIDI lump."""
    chance = random.Random("instruments")
    data = b"#OPL_II#"

    def operator() -> bytes:
        """Tremolo, attack, sustain, waveform, scale and level, which are registers of the chip."""
        return bytes((
            chance.choice((0, 0, 128, 64, 192)) | chance.choice((0, 32)) | chance.choice((0, 16)) | chance.randrange(16),
            chance.choice((15, 15, 12, 8, 4, 0)) << 4 | chance.randrange(16), chance.randrange(16) << 4 | chance.randrange(16),
            chance.randrange(4), chance.choice((0, 0, 64, 128, 192)), chance.choice((0, chance.randrange(64), 63)),
        ))

    for number in range(music.INSTRUMENTS):
        flags = chance.choice((0, 0, 4)) | (1 if number >= 128 or number % 16 == 7 else 0)
        data += struct.pack("<HBB", flags, chance.randrange(256), chance.randrange(12, 108))
        for _ in range(2):
            data += operator() + bytes((chance.randrange(16),)) + operator() + b"\0"
            data += struct.pack("<h", chance.choice((0, 0, -12, 12, -24, -60)))
    return data + bytes(32 * music.INSTRUMENTS)


def song(seed: str, steps: int) -> bytes:
    """A MUS lump: so many times some events, and then a wait."""
    chance = random.Random(seed)
    channels = [*chance.sample(range(15), chance.randint(2, 12)), 15]
    playing: list[tuple[int, int]] = []
    loud: set[int] = set()  # channels that have had a note with a volume, which later ones can do without
    data = bytearray()
    for step in range(steps):
        events = []
        if step == 0:  # instruments and volumes
            events += [bytes((0x40 | channel, 0, chance.randrange(128))) for channel in channels[:-1]]
            events += [bytes((0x40 | channel, 3, chance.randint(60, 127))) for channel in channels[:-2]]
        for _ in range(chance.choice((1, 1, 2, 3, 6))):
            kind, channel = chance.random(), chance.choice(channels)
            if kind < 0.45:
                key = chance.randint(30, 85) if channel == 15 else chance.choice((chance.randint(30, 90), chance.randrange(128)))
                playing.append((channel, key))
                if channel in loud and chance.random() < 0.3:
                    events.append(bytes((0x10 | channel, key)))
                else:
                    loud.add(channel)
                    events.append(bytes((0x10 | channel, key | 128, chance.choice((chance.randint(60, 127), chance.randrange(256))))))
            elif kind < 0.8 and playing:
                channel, key = playing.pop(chance.randrange(len(playing)))
                events.append(bytes((channel, key)))
            elif kind < 0.88:
                events.append(bytes((0x20 | channel, chance.choice((128, chance.randrange(256))))))
            elif kind < 0.98:
                control = chance.choice((0, 3, 3, 3, 4, 1, 9))
                events.append(bytes((0x40 | channel, control, chance.randrange(256))))
            else:
                events.append(bytes((0x30 | channel, chance.randint(10, 14))))
        wait = chance.choice((1, 2, 5, 9, 18, 35, 200))
        for event in events[:-1]:
            data += event
        data += bytes((events[-1][0] | 128,)) + events[-1][1:]
        data += bytes((wait,)) if wait < 128 else bytes((wait >> 7 | 128, wait & 127))
    data += bytes((0x60,))
    return b"MUS\x1a" + struct.pack("<HHHHHH", len(data), 16, len(channels), 0, 0, 0) + bytes(data)


def midi_number(value: int) -> bytes:
    data = bytes((value & 127,))
    while value := value >> 7:
        data = bytes((value & 127 | 128,)) + data
    return data


def midi_file(division: int, tracks: list[bytes], kind: int = 1) -> bytes:
    """A song in MIDI format, of tracks that are complete but for their headers."""
    chunks = b"".join(b"MTrk" + struct.pack(">I", len(track)) + track for track in tracks)
    return b"MThd" + struct.pack(">IHHh", 6, kind, len(tracks), division) + chunks


def midi_song(seed: str, division: int, tracks: int) -> bytes:
    """A song that lasts a few seconds, in which many things happen at once in several tracks."""
    chance = random.Random(seed)
    beat = division if division > 0 else -(division // 256 + 1) * (division & 255)  # as the driver counts frames
    found = []
    for number in range(tracks):
        channels = [chance.randrange(16)] if number % 3 else [9, chance.randrange(16), 15]
        events = [(0, bytes((0xC0 | channel, chance.randrange(128)))) for channel in channels]
        events.append((0, b"\xff\x03" + midi_number(9) + b"any title"))
        for _ in range(chance.randint(20, 60)):
            channel, kind = chance.choice(channels), chance.random()
            time = chance.choice((beat // 4 * chance.randrange(24), chance.randrange(6 * beat)))  # often at the same time as others
            if kind < 0.6:
                key = chance.randint(30, 85) if channel == 9 else chance.choice((chance.randint(30, 90), chance.randrange(128)))
                end = time + chance.choice((beat // 8, beat // 3, beat, 3 * beat))
                events.append((time, bytes((0x90 | channel, key, chance.randint(40, 127)))))
                events.append((end, chance.choice((bytes((0x80 | channel, key, 64)), bytes((0x90 | channel, key, 0))))))
            elif kind < 0.7:
                events.append((time, bytes((0xE0 | channel, chance.randrange(128), chance.randrange(128)))))
            elif kind < 0.85:
                control = chance.choice((7, 7, 7, 10, 64, 91, 121, 123))
                events.append((time, bytes((0xB0 | channel, control, chance.randrange(128)))))
            elif kind < 0.9:
                events.append((time, b"\xff\x51\x03" + chance.randint(200_000, 900_000).to_bytes(3, "big")))
            else:
                events.append((time, chance.choice((
                    bytes((0xC0 | channel, chance.randrange(128))), bytes((0xD0 | channel, 9)), bytes((0xA0 | channel, 60, 9)),
                    b"\xf0\x03ab\xf7", b"\xff\x7f\x00", b"\xff\x51\x02ab",
                ))))
        data, before, status = bytearray(), 0, 0
        for time, event in sorted(events, key=lambda each: each[0]):
            data += midi_number(time - before)
            # A status that is the same as the last one can be left out.
            data += event[1:] if event[0] == status and status < 0xF0 and chance.random() < 0.7 else event
            before, status = time, event[0]
        found.append(bytes(data) + midi_number(chance.randrange(beat)) + b"\xff\x2f\x00")
    return midi_file(division, found, kind=1 if tracks > 1 else 0)


def midi_songs() -> dict[str, bytes]:
    """Songs for places that the first episode leaves free."""
    return {
        "D_E2M1": midi_song("one track", 96, 1), "D_E2M2": midi_song("many tracks", 480, 14),
        "D_E2M3": midi_song("an odd division", 89, 5), "D_E2M4": midi_song("frames", -25 * 256 + 40, 4),
    }


def songs(*episodes: int) -> dict[str, bytes]:
    """Instruments and all songs that the first episode plays, or the given ones, by lump."""
    episodes = episodes or (1,)
    places = [place for place in doom_screens.every_level(doom_screens.DOOM_2 in episodes) if place[0] in episodes]
    return {"GENMIDI": instruments(), **{
        name: song(name, 70 + 10 * (number % 13)) for number, name in enumerate(sorted(music.song_lumps(places)))
    }}
