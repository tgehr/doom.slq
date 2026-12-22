# SPDX-License-Identifier: GPL-2.0-or-later
"""gameStep as a function: input, output, purity, and replays."""

from __future__ import annotations

import unittest

from tests.map_fixtures import courtyard
from tests.silq_runner import Project
from tests.wad_fixtures import make_palette
from tools.embed_wad import Wad, emit_assets, grayscale_palette

FIXED = 65536


class GameStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wad = Wad(courtyard(peopled=True).wad(), "courtyard.wad")
        cls.project = Project(emit_assets(wad, "E1M1")[0])

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    def evaluate(self, expressions: list[str]) -> list:
        return self.project.evaluate(expressions, ["src/world.slq", "src/player.slq", "src/doom.slq", "src/render.slq", "src/replay.slq"])

    def test_a_step_is_a_pure_function(self):
        step = "gameStep[24,15,true,true,{color}]({state},{key}:uint[16])"
        start = "initialDoomState()"
        once = step.format(color="true", state=start, key=1)
        first, again, gray, silent, still = self.evaluate([
            f"measure({once})", f"measure({once})", f"measure({step.format(color='false', state=start, key=1)})",
            f"measure({once.replace('true,true,true', 'false,true,true')})", f"measure({start})",
        ])
        self.assertEqual(first, again)
        state, frame, sounds = first
        self.assertEqual((state[0][0][0], sounds, silent[2]), (1, [0] * 16, [0] * 16))
        self.assertEqual((still[0][0][0], len(frame)), (0, 24 * 15 * 3))
        # Neither colour nor sound changes the game or the picture.
        self.assertEqual((gray[0], silent[0], silent[1]), (state, state, frame))
        palette = make_palette()
        shade = dict(zip((palette[3 * index:3 * index + 3] for index in range(256)), grayscale_palette(palette)))
        self.assertEqual(gray[1], [shade[bytes(frame[3 * index:3 * index + 3])] for index in range(24 * 15)])

    def test_input_words_become_commands(self):
        def command(key: int, held: int) -> tuple:
            """G_BuildTiccmd for the arrow, strafe, fire, use, speed and weapon keys."""
            forward, back, left, right, turn_left, turn_right, fire, use, run = (key >> bit & 1 for bit in range(9))
            turning = turn_left or turn_right
            held = held + 1 if turning else 0
            turn = 320 if held < 6 else (640, 1280)[run]
            buttons = fire | use << 1 | (4 | (key >> 9 & 7) - 1 << 3 if key >> 9 & 7 else 0)
            return ((25, 50)[run] * (forward - back), (24, 40)[run] * (right - left), turn * (turn_left - turn_right), buttons), held

        cases = [(key, held) for key in (*(1 << bit for bit in range(9)), *(n << 9 for n in range(1, 8)), 0, 257, 3, 12, 48, 294, 4095) for held in (0, 4, 5, 30)]
        got = self.evaluate([f"measure(commandOf({key}:uint[16],{held}:int[32]))" for key, held in cases])
        for (key, held), value in zip(cases, got):
            self.assertEqual((tuple(value[0]), value[1]), command(key, held), (key, held))

    def test_walking_and_looking(self):
        def after(keys: list[int]) -> str:
            return f"runReplay[2,2,true,false,false]([{','.join(map(str, keys))}]:!uint[16][])"

        ahead, turned, wall = self.evaluate([after([1] * 5), after([16] * 7 + [32]), after([2 | 256] * 60)])
        (x, y, z, angle, health, tic, _), frames, sounds = ahead
        self.assertEqual((angle, health, tic, len(frames), len(sounds)), (0, 100, 5, 5, 5))
        self.assertGreater(x, -100 * FIXED)
        # Left is towards larger angles; the first five tics of a turn are slow, until all turn keys are released.
        self.assertEqual(turned[0][3], (5 * 320 + 2 * 640 - 640) * FIXED)
        self.assertGreater(wall[0][0], (-353 + 15) * FIXED)

    def test_replays_repeat(self):
        run = "runReplay[16,10,true,true,true]([1,17,33,5,65,129,0,257]:!uint[16][])"
        one, two = self.evaluate([run, run])
        self.assertEqual(one, two)
        self.assertGreater(len(set(one[1])), 4)
        frame = self.evaluate(["digestBytes(measure(gameStep[16,10,true,true,true](initialDoomState(),1:uint[16])[1]))"])[0]
        self.assertEqual(one[1][0], frame)


if __name__ == "__main__":
    unittest.main()
