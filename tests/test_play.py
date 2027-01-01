# SPDX-License-Identifier: GPL-2.0-or-later
"""The program to play (play/, tools/play.py): keys, recordings, saved games, network games, and the window as far as it goes without one."""

from __future__ import annotations

from array import array
import ctypes.util
import fcntl
import os
from pathlib import Path
import shutil
import pty
import re
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

from tests import network
from tests.map_fixtures import courtyard, game_wad, together
from tests.scenarios import DOWN, ENTER, ESCAPE, FIRE, GONE, LEFT, RIGHT, RUN, STRAFE, TURN_LEFT, UP, moved, options, press, typing
from tests.screen_fixtures import screen_art, weapon_art
from tests.silq_runner import ROOT, Project
from tests.sound_fixtures import songs, sounds
from tests.wad_fixtures import build_wad
from tools import play
from tools.embed_wad import Wad, emit_assets

WIDTH, HEIGHT, SAMPLES = 32, 20, 315
WALK = [UP | RUN] * 9 + [TURN_LEFT] * 4 + [moved(-99, 40)] + [FIRE] * 3 + [LEFT] * 9 + [STRAFE | moved(-12, 0)] * 3 + [0] * 4
# The menu remembers what has been chosen last: saving is the fourth item, loading the third.
BEFORE = [0] * 5 + press(ESCAPE, FIRE, FIRE, FIRE) + [0] * 50 + [UP] * 6 + press(ESCAPE, DOWN, DOWN, DOWN, FIRE, DOWN, FIRE) + typing("yard", ENTER) + WALK
FIRST = BEFORE + press(ESCAPE, UP, FIRE, DOWN) + [FIRE] + [0] * 50 + WALK
SECOND = [0] * 3 + press(ESCAPE, DOWN, DOWN, FIRE) + [DOWN, 0, FIRE] + [0] * 50 + WALK + press(ESCAPE, UP, UP, UP, FIRE, FIRE) + [0] * 9
# A network game of three, in which the first one saves the game, and then all go on.
DELAY = 2
WALKS = [WALK, [0] * 5 + [RIGHT] * 12 + [FIRE] * 6 + [UP] * 10, [TURN_LEFT | UP] * 8 + [UP | RUN] * 14 + [FIRE] * 11]
SAVING = [[UP] * 5 + press(ESCAPE, DOWN, DOWN, DOWN, FIRE, DOWN, FIRE) + typing("ours", ENTER), [LEFT] * 9, [0] * 7 + [UP] * 9]
# Every character of the PC in all colours.
TEXT_SCREEN = bytes(part for place in range(2000) for part in (place % 256, place * 7 % 256))
THREE = [each + [0] * (30 - len(each)) + walk for each, walk in zip(SAVING, WALKS)]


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
        scene = together(courtyard(peopled=True), [(-60, -80, 45, 2), (0, 60, 180, 3)])
        extra = {**sounds(), **songs(), "ENDOOM": TEXT_SCREEN}
        whole = Wad(game_wad([scene], registered=True, pictures=screen_art(), weapons=weapon_art(), extra=extra), "whole.wad")
        # The level is in a WAD that adds to the game, which has another one in its place.
        lumps = [(lump.name, whole.bytes(lump)) for lump in whole.lumps]
        game, level = build_wad([*courtyard().map_lumps("E1M1"), *lumps[11:]]), build_wad(lumps[:11])
        cls.project = Project(emit_assets(Wad(game, "doom.wad", [(level, "courtyard.wad")]), "E1M1", players=4)[0])
        cls.compiler = play.compiler_of(cls.project.slq2d)
        if shutil.which(cls.compiler) is None:
            raise unittest.SkipTest(f"there is no D compiler at {cls.compiler}")
        cls.path = cls.project.path
        cls.program = cls.path / "play" / "doom"
        (cls.path / "doom.wad").write_bytes(game)
        (cls.path / "courtyard.wad").write_bytes(level)
        cls.started = cls.start("--", "--help")
        start, words = "measure(titleDoomState())", f"[{','.join(map(str, FIRST))}]:!uint[64][]"
        # Whatever a player does waits for a few steps.
        sent = ([0] * DELAY + words for words in [*THREE, [0] * len(WALK) * 2])
        sent = f"[{','.join(str(word) for each in zip(*sent) for word in each)}]:!uint[64][]"
        rest = f"[{','.join(str(word) for each in zip(*([0] * DELAY + words for words in [*WALKS, [0] * len(WALK)])) for word in each)}]:!uint[64][]"
        together_now, duel = (f"measure(netDoomState(0:int[32],3:int[32],{players}:int[32],{rules})),{sent}" for players, rules in ((3, "TOGETHER"), (2, "(2,6,1):int[32]^3")))
        cls.steps, cls.track, *cls.seats, cls.duel, cls.later = cls.project.evaluate([
            f"session[{WIDTH},{HEIGHT}]({start},{words})", f"soundsFrom[{SAMPLES},true]({start},{words})",
            *(f"netSession[{WIDTH},{HEIGHT},{SAMPLES}]({together_now},{seat})" for seat in range(3)),
            f"netSession[{WIDTH},{HEIGHT},{SAMPLES}]({duel},1)", f"netSession[{WIDTH},{HEIGHT},{SAMPLES}](netSaved({together_now}),{rest},0)",
        ], ["src/doom.slq", "src/replay.slq"])

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    @classmethod
    def start(cls, *options: str) -> subprocess.CompletedProcess:
        """What `make play` does, but for the size, and with nothing in the cache at first."""
        return subprocess.run(
            [sys.executable, ROOT / "tools" / "play.py", cls.path / "doom.wad", cls.path / "courtyard.wad", "--map", "E1M1", "--size", f"{WIDTH}x{HEIGHT}",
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
        self.digests(FIRST, "--saves", "common")
        before, _ = self.digests(SECOND, "--saves", "common")
        try:
            other = self.start("--size", "16x10", "--build-only")
            self.assertEqual((other.returncode, other.stderr), (0, ""), other.stdout)
            self.assertNotEqual(self.program.resolve(), first)
            # The size of a frame does not matter to a saved game, only to the lines that
            # are seen from there on.
            level = before[SECOND.index(UP | RUN) - 1][0]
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

    def test_what_a_circuit_needs(self):
        for options, message in ((["--circuit", "nowhere"], "hqir not found at nowhere"), (["--circuit", sys.executable, "--players", "2"], "a circuit is for one player")):
            refused = self.start(*options)
            self.assertEqual((refused.returncode, refused.stdout), (1, ""), options)
            self.assertIn(message, refused.stderr)

    def part(self, name: str, source: Path, *options: str) -> Path:
        """A program of a part of play/, for the tests of that."""
        program = self.path / name
        built = subprocess.run(
            [self.compiler, *options, "-i", f"-I{ROOT / 'play'}", f"-od={program}.objects", f"-of={program}", str(source)], cwd=self.path, text=True, capture_output=True,
        )
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        return program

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

    def test_skipping_dead_branches(self):
        """What slq2d runs only for branches that the state does not take makes no difference."""
        place = self.path / "skipping"
        built = self.start("--skip-dead-branches", "--output", str(place), "--build-only")
        self.assertEqual((built.returncode, built.stdout.splitlines()[-1:], built.stderr), (0, [str(place / "doom")], ""))
        self.assertNotEqual(place.resolve(), self.program.resolve().parent)
        usual = self.run_program(FIRST, "--digests")
        skipping = subprocess.run([place / "doom", "--replay", "keys.txt", "--digests"], cwd=self.path, text=True, capture_output=True, timeout=120)
        self.assertEqual((skipping.returncode, skipping.stdout), (0, usual.stdout), skipping.stderr)
        self.assertGreater(len(usual.stdout.splitlines()), 100)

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

    def play_together(
        self, place: str, words: list[list[int]], *options: str, line: network.Network | None = None, **environment: str,
    ) -> list[tuple[int, str, str]]:
        """What becomes of a program for each player: status, output and complaints.  Without a ``line`` between them, all are on this computer."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
            free.bind(("", 0))
            port = free.getsockname()[1]
        running, ended = [], []
        try:
            for seat, own in enumerate(words):
                directory = self.path / place / f"player{seat + 1}"
                directory.mkdir(parents=True, exist_ok=True)
                (directory / "keys.txt").write_text(list_of(own))
                there = network.address(0) if line else "localhost"
                role = ["--join", f"{there}:{port}", "--player", str(seat + 1)] if seat else ["--host", str(len(words)), "--port", str(port), "--delay", str(DELAY)]
                command = [self.program, *role, "--replay", "keys.txt", *options]
                with (directory / "output.txt").open("w") as output, (directory / "errors.txt").open("w") as errors:
                    ways = {"cwd": directory, "stdout": output, "stderr": errors, "env": {**os.environ, **environment}}
                    running.append(line.start(seat, command, **ways) if line else subprocess.Popen(command, **ways))
            for seat, each in enumerate(running):
                each.wait(timeout=120)
                ended.append((each.returncode, *((self.path / place / f"player{seat + 1}" / name).read_text() for name in ("output.txt", "errors.txt"))))
        finally:
            for each in running:
                each.kill()
                each.wait()
        return ended

    def test_playing_together(self):
        ended = self.play_together("three", THREE, "--digests", "--record", "all.txt", "--saves", "saves")
        self.assertEqual([status for status, *_ in ended], [0] * 3, ended)
        for seat, (_, output, errors) in enumerate(ended):
            got = [[int(value, 16) for value in line.split()[1:]] for line in output.splitlines()]
            self.assertEqual(got, [[common, common, frame, samples] for _, _, common, _, frame, samples in self.seats[seat][:len(THREE[0])]])
            self.assertIn("are there" if seat else "and so are all", errors)
        # Each recording has the words of all, and shows what each has seen.
        records = {(self.path / "three" / f"player{seat + 1}" / "all.txt").read_text() for seat in range(3)}
        self.assertEqual(len(records), 1)
        for seat, (_, output, _) in enumerate(ended):
            again = subprocess.run(
                [self.program, "--replay", "three/player1/all.txt", "--player", str(seat + 1), "--digests"], cwd=self.path, text=True, capture_output=True, timeout=60,
            )
            self.assertEqual((again.returncode, again.stdout), (0, output), again.stderr)

        # All have the saved game, and can go on with it.
        for status, output, errors in self.play_together("three", WALKS, "--digests", "--load", "2", "--saves", "saves"):
            self.assertEqual(status, 0, errors)
            self.assertEqual([int(line.split()[1], 16) for line in output.splitlines()], [step[2] for step in self.later[:len(WALK)]])
        # Who has another one cannot join, nor can the number of players change.
        (self.path / "three" / "player2" / "saves").rename(self.path / "three" / "player2" / "others")
        for seat, players, message in ((2, 3, "no such saved game"), (1, 2, "a game of 3 players")):
            ran = subprocess.run(
                [self.program, "--host", str(players), "--load", "2", "--saves", "saves"],
                cwd=self.path / "three" / f"player{seat}", text=True, capture_output=True, timeout=60,
            )
            self.assertEqual(ran.returncode, 1)
            self.assertIn(message, ran.stderr)

    def test_playing_between_computers(self):
        """The same game when everybody has a network stack of his own, and the lines between them are bad."""
        if not network.available():
            self.skipTest("this takes Linux and the rights of root")
        with network.Network(5, delay=(0.005, 0.05), lost=0.05, doubled=0.05) as line:
            ended = self.play_together("far", THREE, "--digests", line=line)
        self.assertEqual([status for status, *_ in ended], [0] * 3, ended)
        for seat, (_, output, _) in enumerate(ended):
            got = [[int(value, 16) for value in each.split()[1:]] for each in output.splitlines()]
            self.assertEqual(got, [[common, common, frame, samples] for _, _, common, _, frame, samples in self.seats[seat][:len(THREE[0])]])
        for count in (line.passed, line.lost, line.doubled, line.overtaking):
            self.assertGreater(count, 0)

    def test_a_deathmatch(self):
        rules = ["--deathmatch", "2", "--timer", "1", "--fast", "--no-monsters"]
        ended = self.play_together("duel", THREE[:2], "--digests", "--record", "all.txt", *rules)
        self.assertEqual([status for status, *_ in ended], [0] * 2, ended)
        got = [[int(value, 16) for value in line.split()[1:]] for line in ended[1][1].splitlines()]
        self.assertEqual(got, [[common, common, frame, samples] for _, _, common, _, frame, samples in self.duel[:len(THREE[1])]])
        self.assertTrue((self.path / "duel" / "player1" / "all.txt").read_text().startswith("together E1M1 3 2 6 1\n"))
        again = subprocess.run(
            [self.program, "--replay", "duel/player1/all.txt", "--player", "2", "--digests"], cwd=self.path, text=True, capture_output=True, timeout=60,
        )
        self.assertEqual((again.returncode, again.stdout), (0, ended[1][1]), again.stderr)

    def test_the_others_go_on(self):
        words = [THREE[0], THREE[1][:40], THREE[2][:40] + press(ESCAPE, UP, FIRE, FIRE) + THREE[2]]
        host, second, third = self.play_together("two", words, "--digests", "--record", "all.txt")
        self.assertEqual([status for status, *_ in (host, second, third)], [0] * 3, (host, second, third))
        # One player's words end, the other one chooses to quit; none of them changes what has been.
        lines = [output.splitlines() for _, output, _ in (host, second, third)]
        self.assertEqual([len(each) for each in lines], [len(THREE[0]), 40, 40 + DELAY + 7])
        for each in lines[1:]:
            self.assertEqual([line.split()[1] for line in each], [line.split()[1] for line in lines[0][:len(each)]])
        steps = (self.path / "two" / "player1" / "all.txt").read_text().split("\n")[1].split(",")
        self.assertTrue(steps[-1].partition("*")[0].endswith(f"/{GONE}/{GONE}"), steps[-1])
        again = subprocess.run([self.program, "--replay", "two/player1/all.txt", "--digests"], cwd=self.path, text=True, capture_output=True, timeout=60)
        self.assertEqual(again.stdout, host[1])

    def window(self) -> dict[str, str]:
        if not ctypes.util.find_library("SDL2-2.0") and not ctypes.util.find_library("SDL2"):
            self.skipTest("there is no SDL 2")
        return {"SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"}

    def test_the_window(self):
        ran = self.run_program(FIRST[:40], "--record", "again.txt", **self.window())
        self.assertEqual((ran.returncode, ran.stdout), (0, ""), ran.stderr)
        self.assertNotIn("no sound", ran.stderr)
        self.assertIn("40 steps of ", ran.stderr)
        self.assertEqual((self.path / "again.txt").read_text(), "0*5,4096,0,64,0,64,0,64,0*28\n")

    def test_the_sound(self):
        """SDL writes what it gets to play to a file here.  There is silence in it wherever a step comes late."""
        played = self.path / "played.raw"
        environment = self.window() | {"SDL_AUDIODRIVER": "disk", "SDL_DISKAUDIOFILE": str(played)}
        ran = self.run_program(FIRST[:70], **environment)
        self.assertEqual((ran.returncode, "no sound" in ran.stderr), (0, False), ran.stderr)
        samples = array("h", played.read_bytes())
        self.assertFalse(any(samples[:2 * len(self.track[0])]))
        got, want = [sample for sample in samples if sample], [sample for step in self.track[:70] for sample in step if sample]
        self.assertGreater(len(got), len(want) // 2)
        self.assertEqual(got, want[:len(got)])

    def test_what_the_window_makes_of_events(self):
        environment = self.window() | {"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "1"}
        program = self.part("window-test", ROOT / "tests" / "window_test.d", "-g")
        ran = subprocess.run([program], text=True, capture_output=True, timeout=60, env={**os.environ, **environment})
        self.assertEqual((ran.returncode, ran.stderr), (0, ""))
        self.assertIn("SDL has no" if "no pretended" in ran.stdout else "all as expected", ran.stdout)

    def test_settings_stay(self):
        environment = self.window()
        directory = self.path / "chosen"

        def play_a_little(*options: str) -> tuple[str, str]:
            """What is in the file of settings after that, and what the program has said."""
            with (self.path / "errors.txt").open("w") as errors:
                running = subprocess.Popen(
                    [self.program, "--saves", directory, "--record", "words.txt", *options], cwd=self.path, stdout=subprocess.DEVNULL, stderr=errors,
                    env={**os.environ, **environment},
                )
            time.sleep(2)
            running.terminate()  # which SDL takes for the end of the window
            self.assertEqual(running.wait(timeout=60), 0, (self.path / "errors.txt").read_text())
            return (directory / "default.cfg").read_text(), (self.path / "errors.txt").read_text()

        first, _ = play_a_little()
        self.assertIn("\nscreenblocks              10\n", first)
        self.assertTrue((self.path / "words.txt").read_text().startswith("0"))
        changed = first.replace("screenblocks              10", "screenblocks 7").replace("usegamma                  0", "usegamma 3") + "key_fire \"F\" \"Nothing\"\n"
        (directory / "default.cfg").write_text(changed)
        second, complaint = play_a_little("--novert")
        self.assertIn("key_fire: there is no Nothing", complaint)
        # The first word sets the options.  Those of the command line are only for this time.
        self.assertTrue((self.path / "words.txt").read_text().startswith(f"{options(blocks=7, gamma=3)[0]},0"))
        self.assertEqual(second, first.replace("screenblocks              10", "screenblocks              7").replace(
            "usegamma                  0", "usegamma                  3").replace('"Left Ctrl" "Right Ctrl"', '"F"'))
        # What is recorded with them needs no settings.
        words = (self.path / "words.txt").read_text()
        (self.path / "words.txt").write_text(words.split(",")[0] + ",0*20\n")
        ran = subprocess.run([self.program, "--replay", "words.txt", "--digests"], cwd=self.path, text=True, capture_output=True, timeout=60)
        self.assertEqual((ran.returncode, len(ran.stdout.splitlines())), (0, 21), ran.stderr)
        self.assertNotEqual([line.split()[2] for line in ran.stdout.splitlines()[:21]], [f"{state:08x}" for state, _ in self.quiet()])

    def quiet(self) -> list[tuple[int, int]]:
        """Digests of the state and the frame of the first steps, if nobody does anything."""
        return [(state, frame) for _, state, frame, _ in self.digests([0] * 21)[0]]

    def test_the_text_at_the_end(self):
        environment = self.window()
        (self.path / "keys.txt").write_text(list_of([0] * 5))
        for columns, options, lines in ((80, [], 25), (132, [], 25), (79, [], 0), (80, ["--no-text-screen"], 0)):
            terminal, own = pty.openpty()
            fcntl.ioctl(own, termios.TIOCSWINSZ, struct.pack("HHHH", 50, columns, 0, 0))
            with self.subTest(columns=columns, options=options):
                with (self.path / "errors.txt").open("w") as errors:
                    running = subprocess.Popen(
                        [self.program, "--replay", "keys.txt", *options], cwd=self.path, stdout=own, stderr=errors, env={**os.environ, **environment},
                    )
                os.close(own)
                data = b""
                while part := self.rest_of(terminal):
                    data += part
                self.assertEqual(running.wait(timeout=60), 0, (self.path / "errors.txt").read_text())
                rows = self.rows_of(data.decode())
                self.assertEqual([len(row) for row in rows], [80] * lines)
                text = "".join(rows)
                for place, character in enumerate(text):
                    if place % 256 >= 128 and place % 256 != 255 or 32 <= place % 256 < 127:
                        self.assertEqual(character, bytes((place % 256,)).decode("cp437"), place)
            os.close(terminal)

    @staticmethod
    def rows_of(data: str) -> list[str]:
        """What a terminal shows after that, where all sequences are for colours."""
        return re.sub(r"\x1b\[[0-9;]*m", "", data).split("\r\n")[:-1]

    @staticmethod
    def rest_of(terminal: int) -> bytes:
        try:
            return os.read(terminal, 65536)
        except OSError:  # nobody writes any more
            return b""

    def test_the_windows_of_a_network_game(self):
        ended = self.play_together("windows", [each[:30] for each in THREE[:2]], "--record", "all.txt", **self.window())
        records = {(self.path / "windows" / f"player{seat + 1}" / "all.txt").read_text() for seat in range(2)}
        self.assertEqual((len(records), [each[:2] for each in ended]), (1, [(0, "")] * 2), ended)
        self.assertIn("30 steps of ", ended[1][2])
        self.assertTrue(records.pop().startswith(f"together E1M1 3\n0/0*{DELAY},{UP}/{LEFT}*5,"))

    def test_options(self):
        for name, text in (("uneven", "1/2,3"), ("nowhere", "together E3M3 3\n1/2"), ("alone", "1/2"), ("two", "together E1M1 3\n1/2")):
            (self.path / f"{name}.txt").write_text(text)
        for options, message in (
            (["--nonsense"], "nonsense"), (["more"], "more"), (["--digests"], "--replay"), (["--replay", "missing.txt", "--digests"], "missing.txt"),
            (["--host", "5"], "up to 4 players"), (["--host", "2", "--map", "E1M7"], "but E1M1"), (["--host", "2", "--skill", "0"], "skill"),
            (["--host", "2", "--deathmatch", "3"], "two kinds"), (["--host", "2", "--timer", "5"], "of a deathmatch"),
            (["--host", "2", "--join", "localhost"], "nobody"), (["--load", "1"], "network games"), (["--host", "1", "--load", "1"], "no such saved game"),
            (["--host", "1", "--load", "1", "--record", "all.txt"], "recorded"), (["--host", "1", "--replay", "two.txt"], "all players"),
            (["--replay", "uneven.txt"], "no recording"), (["--replay", "alone.txt"], "no recording"), (["--replay", "nowhere.txt"], "another build"),
            (["--replay", "two.txt", "--player", "3"], "only 2 players"),
        ):
            with self.subTest(options=options):
                ran = subprocess.run([self.program, *options], cwd=self.path, text=True, capture_output=True, timeout=60)
                self.assertEqual((ran.returncode, ran.stdout), (1, ""))
                self.assertTrue(ran.stderr.startswith("doom: "), ran.stderr)
                self.assertIn(message, ran.stderr)

    def test_the_parts_that_have_tests_of_their_own(self):
        for name in ("bindings", "keys", "net", "settings", "terminal"):
            with self.subTest(name):
                tests = self.part(f"{name}-tests", ROOT / "play" / f"{name}.d", "-unittest", "-main")
                ran = subprocess.run([tests], text=True, capture_output=True, timeout=120)
                self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
                self.assertIn("passed unittests", ran.stdout + ran.stderr)


class StateTests(unittest.TestCase):
    """For which builds the same saved games are used."""

    def state(self, wad: str, peopled: bool = True, more: str = "") -> str:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "generated").mkdir()
            (project / "src").mkdir()
            source, _ = emit_assets(Wad(game_wad([courtyard(peopled=peopled)]), wad), "E1M1")
            (project / "generated" / play.ASSETS).write_text(source, encoding="utf-8")
            for name in ("world.slq", "state.slq", "jobs.slq"):
                (project / "src" / name).write_text((ROOT / "src" / name).read_text(encoding="utf-8") + more, encoding="utf-8")
            return play.state_of(project)

    def test_who_can_play_together(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            for place, names in (("generated", [play.ASSETS]), ("src", ["game.slq", "play.slq"])):
                (project / place).mkdir()
                for name in names:
                    (project / place / name).write_text(f"// {name}\nNUMBER:=1;\n")
            rules = play.rules_of(project)
            for name, change, same in (
                ("src/play.slq", "NUMBER:=2;\n", True), ("src/game.slq", "// Something else.\nNUMBER:=1; // so\n", True),
                ("src/game.slq", "NUMBER:=2;\n", False), (f"generated/{play.ASSETS}", "NUMBER:=2;\n", False),
            ):
                before = (project / name).read_text()
                (project / name).write_text(change)
                self.assertEqual(play.rules_of(project) == rules, same, name)
                (project / name).write_text(before)

    def test_only_what_gives_a_state_its_meaning_counts(self):
        state = self.state("here/doom.wad")
        self.assertEqual(self.state("there/doom.wad", more="\n\n// Something to read.\n"), state)
        self.assertNotEqual(self.state("here/doom.wad", peopled=False), state)
        self.assertNotEqual(self.state("here/doom.wad", more="PL_NEW:=1;\n"), state)


if __name__ == "__main__":
    unittest.main()
