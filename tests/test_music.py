# SPDX-License-Identifier: GPL-2.0-or-later
"""The music of the port against the original's on an AdLib card, sample by sample (see tests/tunes.py).

The original is the driver of Chocolate Doom and the emulator of the chip there.
With CHOCOLATE_DOOM naming a checkout, this also runs them again and checks the
recorded digests.  With DOOM1_WAD naming the shareware WAD, it plays the songs in
there.
"""

from __future__ import annotations

import os
from pathlib import Path
import struct
import unittest

from tests import reference, tunes
from tests.silq_runner import Project
from tests.wad_fixtures import build_wad
from tools import music
from tools.embed_wad import Wad


class MusicTests(unittest.TestCase):
    def play(self, wad: Wad, file: str) -> None:
        chosen = tunes.tunes(sorted(tunes.playable(wad)))
        golden, program = tunes.read_golden(file), reference.music_program()
        project = Project(tunes.assets(wad))
        try:
            results = project.evaluate([
                f"traceMusic[{tune.samples}]([{','.join(str(value) for change in tune.changes for value in change)}]:!int[32][],1,0)"
                for tune in chosen.values()
            ], "src/trace.slq", timeout=900)
        finally:
            project.close()
        for (name, tune), (digests, _) in zip(chosen.items(), results):
            with self.subTest(name):
                if program is not None:
                    there = tunes.original(program, wad, tune)
                    self.assertEqual(tunes.sampled(there), golden[name], f"{name}: the recorded digests are out of date")
                    self.assertEqual(digests, there)
                self.assertEqual(tunes.sampled(digests), golden[name])
                self.assertGreater(len(set(digests)), len(digests) // 3)  # there is something to hear

    def test_made_up_songs(self):
        self.play(tunes.own_wad(), "music")

    def test_songs_of_the_real_wad(self):
        path = os.environ.get("DOOM1_WAD")
        if not path:
            self.skipTest("set DOOM1_WAD to play the songs of the shareware WAD")
        self.play(Wad(Path(path).read_bytes(), path), "demos-music")


class SongTests(unittest.TestCase):
    """What the generator makes of a song."""

    def read(self, *data: int, start: int = 16) -> list[tuple]:
        lump = b"MUS\x1a" + struct.pack("<HHHHHH", len(data), start, 0, 0, 0, 0) + bytes(data)
        return [(music.KINDS[event.kind], event.channel, event.first, event.second) for event in music.read_song(lump)]

    def test_events(self):
        self.assertEqual(self.read(
            0x15, 60 | 128, 100, 0x15, 62, 0x85, 60, 3,  # two notes with one volume; release the first one, wait
            0x1F, 40 | 128, 90, 0x1F, 90, 0x9F, 35, 0x81, 0x05,  # percussion, one of which does not exist; wait longer
            0x22, 200, 0x45, 0, 7, 0x45, 3, 255, 0x45, 4, 64, 0x35, 11, 0x35, 10,
            0x12, 50 | 128, 0,  # a volume of 0 releases a note
            0x60,  # the end belongs to a channel, too, which appears only here
        ), [
            ("SILENCE", 0, 0, 0), ("ON", 0, 60, 100), ("ON", 0, 62, 100), ("OFF", 0, 60, 0), ("WAIT", 0, 3, 0),
            ("ON", 15, 40, 90), ("ON", 15, 35, 90), ("WAIT", 0, 133, 0),
            ("SILENCE", 1, 0, 0), ("BEND", 1, 100, 0), ("PROGRAM", 0, 7, 0), ("VOLUME", 0, 127, 0), ("SILENCE", 0, 0, 0),
            ("OFF", 1, 50, 0), ("SILENCE", 2, 0, 0), ("END", 0, 0, 0),
        ])

    def test_channels_are_numbered_as_they_come(self):
        order = [14, 3, 0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]
        events = self.read(*(byte for channel in order for byte in (channel, 1)), 0x6F)
        self.assertEqual([event[1] for event in events if event[0] == "OFF"], [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 9])

    def test_damaged_songs_are_silent(self):
        self.assertEqual(self.read(0x15, 60), [])
        self.assertEqual(self.read(0x75), [])
        self.assertEqual(self.read(0x35, 9, 0x60), [])
        self.assertEqual(self.read(0x45, 10, 1, 0x60), [])
        self.assertEqual(self.read(0x60, start=200), [])
        self.assertEqual(music.read_song(b"MThd" + bytes(40)), [])

    def test_tables_without_music(self):
        wad = Wad(build_wad([("D_E1M1", b"?")]), "silent.wad")
        tables = {name: values for name, _, values in music.music_tables(wad, music.compile_songs(wad, {"D_E1M1"}))}
        self.assertEqual((set(tables["assetSongFirst"]), tables["assetSongEvents"]), ({-1}, [0]))
        self.assertEqual(set(tables["assetInstruments"]), {0})


if __name__ == "__main__":
    unittest.main()
