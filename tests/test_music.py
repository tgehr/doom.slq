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
from tests.sound_fixtures import midi_file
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
        return self.events(b"MUS\x1a" + struct.pack("<HHHHHH", len(data), start, 0, 0, 0, 0) + bytes(data))

    def events(self, lump: bytes) -> list[tuple]:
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
            ("OFF", 1, 50, 0), ("SILENCE", 2, 0, 0), ("END", 0, 16, 0),  # which is how many events there are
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
        whole, end = bytes((0, 0x90, 60, 100, 0, 0xFF, 0x2F, 0)), [("ON", 0, 60, 100), ("END", 0, 2, 0)]
        self.assertEqual(self.events(midi_file(96, [whole])), end)
        for track in (whole[:-4], bytes((0, 60, 100)) + whole, bytes((0, 0xF1)) + whole, b"\x81\x81\x81\x81\x00" + whole):
            self.assertEqual(self.events(midi_file(96, [track])), [])
        for division, tracks, kind in ((0, [whole], 1), (96, [whole], 2), (96, [], 1)):
            self.assertEqual(self.events(midi_file(division, tracks, kind)), [])
        self.assertEqual(self.events(midi_file(96, [whole, whole]).replace(b"MTrk", b"XTrk")), [])

    def test_midi_tracks_play_together(self):
        # 100 to a beat, which takes half a second, so 5 last 3.5/140 s; from the
        # change of the tempo on it is a whole second.
        first = bytes((
            0, 0xFF, 0x03, 2, 65, 66,  # a name
            0, 0xC9, 5, 0, 0x99, 34, 90, 0, 35, 90,  # an instrument for the percussion, and two of its keys, of which one is none
            5, 0x90, 60, 100, 5, 60, 0, 0, 0xB0, 7, 80, 0, 7, 81, 0, 10, 3,  # a note that ends with volume 0, volumes, a side
            90, 0xFF, 0x51, 3, 0x0F, 0x42, 0x40, 1, 0xE0, 1, 100, 0, 0xFF, 0x2F, 0,  # a tempo, a bend, the end
        ))
        second = bytes((5, 0x8F, 61, 1, 0, 0xBF, 123, 0, 0, 0xF0, 2, 9, 0xF7, 0, 0xD0, 9, 0, 0xA0, 9, 9, 97, 0xFF, 0x2F, 0))
        self.assertEqual(self.events(midi_file(100, [first, second])), [
            ("PROGRAM", 15, 5, 0), ("ON", 15, 35, 90),
            ("WAIT", 0, 4, 0), ("ON", 0, 60, 100), ("OFF", 9, 61, 0), ("SILENCE", 9, 0, 0),
            ("WAIT", 0, 3, 0), ("OFF", 0, 60, 0), ("VOLUME", 0, 80, 0), ("VOLUME", 0, 81, 0),
            ("WAIT", 0, 65, 0), ("BEND", 0, 100, 0),  # after 1.01 beats: 71.4
            ("WAIT", 0, 1, 0), ("END", 0, 0, 0),  # the second track ends after 1.02: 72.8
            # From the second round on a beat takes a second from the beginning.
            ("PROGRAM", 15, 5, 0), ("ON", 15, 35, 90),
            ("WAIT", 0, 7, 0), ("ON", 0, 60, 100), ("OFF", 9, 61, 0), ("SILENCE", 9, 0, 0),
            ("WAIT", 0, 7, 0), ("OFF", 0, 60, 0), ("VOLUME", 0, 80, 0), ("VOLUME", 0, 81, 0),
            ("WAIT", 0, 128, 0), ("BEND", 0, 100, 0), ("WAIT", 0, 1, 0), ("END", 0, 14, 0),
        ])

    def test_tables_without_music(self):
        wad = Wad(build_wad([("D_E1M1", b"?")]), "silent.wad")
        tables = {name: values for name, _, values in music.music_tables(wad, music.compile_songs(wad, {"D_E1M1"}))}
        self.assertEqual((set(tables["assetSongFirst"]), tables["assetSongEvents"]), ({-1}, [0]))
        self.assertEqual(set(tables["assetInstruments"]), {0})


if __name__ == "__main__":
    unittest.main()
