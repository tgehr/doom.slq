# SPDX-License-Identifier: GPL-2.0-or-later
"""What the music of the port and that of the original are to play: songs, pauses, and changes of the volume."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random

from tests import reference
from tests.map_fixtures import courtyard, episode_wad
from tests.scenarios import GOLDEN
from tests.sound_fixtures import midi_songs, song, songs
from tools import music
from tools.embed_wad import Wad, emit_assets

INTER, INTRO, BUNNY, VICTOR = range(28, 32)
ONCE = {INTRO, BUNNY, music.SONGS.index(("D_DM2TTL",))}  # what is not repeated
SAMPLE = 25  # tics between two recorded digests
Changes = list[tuple[int, int, int, int]]  # tics, song, volume from 0 to 15, whether there is a pause


@dataclass(frozen=True)
class Tune:
    samples: int  # per tic
    changes: Changes


def at_random(seed: int, count: int, numbers: list[int]) -> Changes:
    chance = random.Random(seed)
    song, volume, pause = chance.choice(numbers), 8, 0
    found: Changes = []
    for _ in range(count):
        kind = chance.random()
        if kind < 0.35:
            song, pause = chance.choice(numbers), 0
        elif kind < 0.65:
            volume = chance.randrange(16)
        else:
            pause = 1 - pause
        found.append((chance.choice((1, 2, 5, 20, 60)), song, volume, pause))
    return found


def tunes(numbers: list[int]) -> dict[str, Tune]:
    """Every song, one after the other and long enough to begin again, and others."""
    return {
        "songs": Tune(315, [(230, number, 8 + number % 8, 0) for number in numbers]),
        "changes": Tune(315, at_random(1, 80, numbers)),
        "in-22050": Tune(630, [(150, INTRO, 15, 0), (150, numbers[0], 15, 0)]),
        "in-44100": Tune(1260, [(150, numbers[1], 8, 0), (150, INTER, 15, 0)]),
    }


def own_wad() -> Wad:
    return Wad(episode_wad([courtyard()], numbers=[1], extra={**songs(), "D_DM2TTL": song("D_DM2TTL", 90), **midi_songs()}), "music.wad")


def playable(wad: Wad) -> dict[int, bytes]:
    """The songs of a WAD by number: those of the levels, the intermission, the title and the end."""
    lumps = {lump.name: lump for lump in wad.lumps}
    return {
        number: wad.bytes(lumps[name]) for number, names in enumerate(music.SONGS)
        for name in [next((name for name in names if name in lumps), None)] if name
    }


def assets(wad: Wad) -> str:
    """A module with one map, but all songs of the WAD."""
    source, _ = emit_assets(wad, "E1M1", every_song=True)
    return source


def original(program: Path, wad: Wad, tune: Tune) -> list[int]:
    instruments = wad.bytes(wad.first("GENMIDI"))
    return reference.play(program, instruments, playable(wad), ONCE, tune.samples, tune.changes)


def sampled(digests: list[int]) -> list[int]:
    """Digests of everything up to every so many tics and to the end."""
    found, total = [], 0
    for tic, digest in enumerate(digests, 1):
        total = (total * 16777619 + digest + 1) % (1 << 32)
        if tic % SAMPLE == 0 or tic == len(digests):
            found.append(total)
    return found


def read_golden(file: str) -> dict[str, list[int]]:
    """By tune: the digests, which the file has behind the number of tics."""
    lines = (GOLDEN / f"{file}.txt").read_text().splitlines()
    return {name: [int(value, 16) for value in values] for name, _, *values in map(str.split, lines)}


def write_golden(file: str, entries: dict[str, list[int]]) -> None:
    GOLDEN.mkdir(exist_ok=True)
    (GOLDEN / f"{file}.txt").write_text("".join(
        " ".join([name, str(len(digests)), *(f"{value:08x}" for value in sampled(digests))]) + "\n"
        for name, digests in entries.items()
    ))
