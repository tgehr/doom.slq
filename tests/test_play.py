# SPDX-License-Identifier: GPL-2.0-or-later
"""The program to play (play/, tools/play.py): keys, recordings, saved games, and the window as far as it goes without one."""

from __future__ import annotations

import ctypes.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.map_fixtures import courtyard, episode_wad
from tests.scenarios import DOWN, ESCAPE, FIRE, LEFT, RUN, STRAFE, TURN_LEFT, UP, moved, press
from tests.screen_fixtures import screen_art, weapon_art
from tests.silq_runner import ROOT, Project
from tests.sound_fixtures import songs, sounds
from tools import play
from tools.embed_wad import Wad, emit_assets

WIDTH, HEIGHT, SAMPLES = 32, 20, 315
WALK = [UP | RUN] * 9 + [TURN_LEFT] * 4 + [moved(-99, 40)] + [FIRE] * 3 + [LEFT] * 9 + [STRAFE | moved(-12, 0)] * 3 + [0] * 4
# The menu remembers what has been chosen last: saving is the fourth item, loading the third.
BEFORE = [0] * 5 + press(ESCAPE, FIRE, FIRE, FIRE) + [0] * 50 + [UP] * 6 + press(ESCAPE, DOWN, DOWN, DOWN, FIRE, DOWN, FIRE) + WALK
FIRST = BEFORE + press(ESCAPE, UP, FIRE, DOWN) + [FIRE] + WALK
SECOND = [0] * 3 + press(ESCAPE, DOWN, DOWN, FIRE) + [DOWN, 0, FIRE] + WALK + press(ESCAPE, UP, UP, UP, FIRE, FIRE) + [0] * 9


def list_of(words: list[int]) -> str:
    return ",".join(f"{word}*1" if index % 2 else str(word) for index, word in enumerate(words)) + "\n"


def digest(values: list[int]) -> int:
    total = 2166136261
    for value in values:
        total = (total * 257 + value + 1) % (1 << 32)
    return total


class PlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wad = episode_wad([courtyard(peopled=True)], pictures=screen_art(), weapons=weapon_art(), extra={**sounds(), **songs()})
        cls.project = Project(emit_assets(Wad(wad, "courtyard.wad"), "E1M1")[0])
        cls.compiler = play.compiler_of(cls.project.slq2d)
        if shutil.which(cls.compiler) is None:
            raise unittest.SkipTest(f"there is no D compiler at {cls.compiler}")
        cls.path = cls.project.path
        cls.program = cls.path / "play" / "doom"
        (cls.path / "courtyard.wad").write_bytes(wad)
        cls.started = cls.start("--", "--help")
        start, words = "measure(titleDoomState())", f"[{','.join(map(str, FIRST))}]:!uint[64][]"
        cls.steps, cls.track = cls.project.evaluate(
            [f"session[{WIDTH},{HEIGHT}]({start},{words})", f"soundsFrom[{SAMPLES},true]({start},{words})"],
            ["src/doom.slq", "src/replay.slq"],
        )

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    @classmethod
    def start(cls, *options: str) -> subprocess.CompletedProcess:
        """What `make play` does, but for the size, and with nothing in the cache at first."""
        return subprocess.run(
            [sys.executable, ROOT / "tools" / "play.py", cls.path / "courtyard.wad", "--map", "E1M1", "--size", f"{WIDTH}x{HEIGHT}",
             "--rate", str(35 * SAMPLES), "--output", cls.path / "play", "--slq2d", cls.project.slq2d, "--dflags=-O", *options],
            cwd=ROOT, text=True, capture_output=True, timeout=900, env={**os.environ, "DOOM_SLQ_CACHE": str(cls.path / "cache")},
        )

    def test_the_command_that_builds_and_starts_it(self):
        self.assertEqual((self.started.returncode, self.started.stderr), (0, ""), self.started.stdout)
        self.assertIn("--digests", self.started.stdout)
        # Without options for the program, a -- comes last.
        for options in (["--build-only", "--"], ["--build-only"]):
            again = self.start(*options)
            self.assertEqual((again.returncode, again.stdout, again.stderr), (0, f"{self.program}\n", ""), options)
        played = self.start("--", "--replay", str(self.path / "missing.txt"), "--digests")
        self.assertEqual((played.returncode, played.stdout), (1, ""))
        self.assertIn("missing.txt", played.stderr)

    def test_builds_are_kept(self):
        first = self.program.resolve()
        self.assertEqual(first.parents[1], self.path / "cache")
        built = first.stat().st_mtime_ns
        saved, _ = self.digests(FIRST, "--saves", "common")
        try:
            other = self.start("--size", "16x10", "--build-only")
            self.assertEqual((other.returncode, other.stderr), (0, ""), other.stdout)
            self.assertNotEqual(self.program.resolve(), first)
            # The size of a frame does not matter to a saved game, only to the lines that
            # are seen from there on.
            level = saved[-len(WALK) - 1][0]
            self.assertIn(level, [step[0] for step in self.digests(SECOND, "--saves", "common")[0]])
            self.assertNotIn(level, [step[0] for step in self.digests(SECOND)[0]])
        finally:
            back = self.start("--build-only")
        self.assertEqual((back.stdout, self.program.resolve(), first.stat().st_mtime_ns), (f"{self.program}\n", first, built))
        # Both have been made from the same assets.
        kept = sorted(place.name.partition("-")[0] for place in (self.path / "cache").iterdir() if "-" in place.name)
        self.assertEqual(kept, ["assets"])
        # What is not a link stays as it is.
        refused = self.start("--output", str(self.path / "src"), "--build-only")
        self.assertEqual((refused.returncode, refused.stdout), (1, ""))
        self.assertIn("in the way", refused.stderr)
        self.assertTrue((self.path / "src" / "play.slq").exists())

    def run_program(self, words: list[int], *options: str, **environment: str) -> subprocess.CompletedProcess:
        (self.path / "keys.txt").write_text(list_of(words))
        return subprocess.run(
            [self.program, "--replay", "keys.txt", *options], cwd=self.path, text=True, capture_output=True, timeout=120,
            env={**os.environ, **environment},
        )

    def digests(self, words: list[int], *options: str) -> tuple[list[list[int]], str]:
        """For each step digests of the level, the state, the frame and the samples; and what the program complains about."""
        ran = self.run_program(words, "--digests", *options)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        lines = [line.split() for line in ran.stdout.splitlines()]
        self.assertEqual([int(line[0]) for line in lines], list(range(1, len(lines) + 1)))
        return [[int(value, 16) for value in line[1:]] for line in lines], ran.stderr

    def test_a_recording_gives_what_the_functions_give(self):
        got, _ = self.digests(FIRST)
        self.assertEqual([(state, frame) for _, state, frame, _ in got], [(step[7], step[8]) for step in self.steps])
        # The track does not know of the game that is loaded in the end.
        same = len(BEFORE)
        self.assertEqual([sound for *_, sound in got[:same]], [digest(samples) for samples in self.track[:same]])
        self.assertGreater(len({sound for *_, sound in got}), 100)

    def test_saved_games_outlast_the_program(self):
        first, _ = self.digests(FIRST, "--saves", "saves")
        own = self.path / "saves" / (self.path / "play" / "identity").read_text()
        self.assertEqual([*(self.path / "saves").rglob("*.save")], [own / "doom1.save"])
        second, complaint = self.digests(SECOND, "--saves", "saves")
        self.assertNotIn("another build", complaint)
        # From where the game is loaded, the level goes the same way.
        walks = [levels[-len(WALK) - after - 1:len(levels) - after] for levels, after in (
            ([step[0] for step in first], 0), ([step[0] for step in second], len(second) - SECOND.index(UP | RUN) - len(WALK)),
        )]
        self.assertEqual(*walks)
        self.assertGreater(len(set(walks[0])), 25)
        # The last keys quit, and what comes after that is not played any more.
        self.assertEqual(len(second), len(SECOND) - 10)

        # Without them there is nothing to load.  Neither is there if they belong to a
        # build that does not fit, and saving a game leaves them as they are.
        nothing, _ = self.digests(SECOND)
        self.assertNotEqual([step[0] for step in nothing], [step[0] for step in second])
        other = own.with_name("0" * 40)
        own.rename(other)
        saved = (other / "doom1.save").read_bytes()
        self.assertEqual(self.digests(SECOND, "--saves", "saves")[0], nothing)
        self.digests(FIRST, "--saves", "saves")
        self.assertEqual((own / "doom1.save").read_bytes(), saved)
        self.assertEqual((other / "doom1.save").read_bytes(), saved)

        # One that has got into the wrong directory is no use.
        (own / "doom1.save").write_bytes(saved.replace(own.name.encode(), other.name.encode()))
        third, complaint = self.digests(SECOND, "--saves", "saves")
        self.assertIn("another build", complaint)
        self.assertEqual(third, nothing)

    def test_the_window(self):
        if not ctypes.util.find_library("SDL2-2.0") and not ctypes.util.find_library("SDL2"):
            self.skipTest("there is no SDL 2")
        ran = self.run_program(FIRST[:40], "--record", "again.txt", SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
        self.assertEqual((ran.returncode, ran.stdout), (0, ""), ran.stderr)
        self.assertIn("40 steps of ", ran.stderr)
        self.assertEqual((self.path / "again.txt").read_text(), "0*5,4096,0,64,0,64,0,64,0*28\n")

    def test_options(self):
        for options in (["--nonsense"], ["more"], ["--digests"], ["--replay", "missing.txt", "--digests"]):
            ran = subprocess.run([self.program, *options], cwd=self.path, text=True, capture_output=True, timeout=60)
            self.assertEqual((ran.returncode, ran.stdout), (1, ""), options)
            self.assertTrue(ran.stderr.startswith("doom: "), ran.stderr)

    def test_the_keyboard(self):
        tests = self.path / "keys"
        built = subprocess.run(
            [self.compiler, "-unittest", "-main", "-i", f"-I{ROOT / 'play'}", f"-od={self.path / 'key-objects'}", f"-of={tests}", str(ROOT / "play" / "keys.d")],
            cwd=self.path, text=True, capture_output=True,
        )
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        ran = subprocess.run([tests], text=True, capture_output=True)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn("passed unittests", ran.stdout + ran.stderr)


class StateTests(unittest.TestCase):
    """For which builds the same saved games are used."""

    def state(self, wad: str, peopled: bool = True, more: str = "") -> str:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "generated").mkdir()
            (project / "src").mkdir()
            source, _ = emit_assets(Wad(episode_wad([courtyard(peopled=peopled)]), wad), "E1M1")
            (project / "generated" / play.ASSETS).write_text(source, encoding="utf-8")
            for name in ("world.slq", "state.slq"):
                (project / "src" / name).write_text((ROOT / "src" / name).read_text(encoding="utf-8") + more, encoding="utf-8")
            return play.state_of(project)

    def test_only_what_gives_a_state_its_meaning_counts(self):
        state = self.state("here/doom.wad")
        self.assertEqual(self.state("there/doom.wad", more="\n\n// Something to read.\n"), state)
        self.assertNotEqual(self.state("here/doom.wad", peopled=False), state)
        self.assertNotEqual(self.state("here/doom.wad", more="PL_NEW:=1;\n"), state)


if __name__ == "__main__":
    unittest.main()
