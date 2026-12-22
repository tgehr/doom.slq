# SPDX-License-Identifier: GPL-2.0-or-later
"""How a level starts, and what gameStep and the replay do with it."""

from __future__ import annotations

import unittest

from tests.map_fixtures import courtyard
from tests.silq_runner import Project
from tests.wad_fixtures import make_palette
from tools import doom_info
from tools.embed_wad import Wad, emit_assets, grayscale_palette
from tools.level import Level

THING = 32
FIXED = 65536
PLAYER = """TIC RANDOM THING HEALTH MAP SKILL""".split()
FIELDS = """KIND STAMP X Y Z ANGLE MOMX MOMY MOMZ FLOORZ CEILINGZ RADIUS HEIGHT TYPE STATE TICS FLAGS HEALTH MOVEDIR
MOVECOUNT TARGET REACTION THRESHOLD LASTLOOK SECTOR BNEXT BPREV""".split()


class GameStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = courtyard(peopled=True)
        wad = Wad(cls.scene.wad(), "courtyard.wad")
        cls.level = Level(wad, "E1M1")
        cls.project = Project(emit_assets(wad, "E1M1")[0])

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    def evaluate(self, expressions: list[str]) -> list:
        return self.project.evaluate(expressions, ["src/world.slq", "src/doom.slq", "src/render.slq", "src/replay.slq"])

    def expected_things(self, skill: int) -> tuple[list[dict], int]:
        """P_SpawnMapThing for every thing of a skill level: records and prndindex."""
        position = 0

        def draw() -> int:
            nonlocal position
            position = (position + 1) % 256
            return doom_info.RANDOM[position]

        present = {1: 1, 2: 1, 3: 2, 4: 4, 5: 4}[skill]
        found = []
        for spawn in self.level.spawns:
            if not spawn.options & present:
                continue
            kind = doom_info.TYPES[spawn.kind]
            sector = self.scene.sector_at(spawn.x, spawn.y)
            floor, ceiling = (value * FIXED for value in (self.scene.sectors[sector].floor, self.scene.sectors[sector].ceiling))
            state = doom_info.STATE_NUMBER[kind.spawn]
            look = draw() % 4
            tics = doom_info.STATES[state].tics
            if tics > 0 and kind.name != "PLAYER":
                tics = 1 + draw() % tics
            angle = spawn.angle
            found.append({
                "KIND": 1, "STAMP": 1, "X": spawn.x * FIXED, "Y": spawn.y * FIXED,
                "Z": ceiling - kind.height if kind.flags & doom_info.FLAGS["SPAWNCEILING"] else floor,
                "ANGLE": angle - (1 << 32) * (angle >> 31), "FLOORZ": floor, "CEILINGZ": ceiling,
                "RADIUS": kind.radius, "HEIGHT": kind.height, "TYPE": spawn.kind, "STATE": state, "TICS": tics,
                "FLAGS": kind.flags | (doom_info.FLAGS["AMBUSH"] if spawn.options & 8 else 0), "HEALTH": kind.health,
                "REACTION": 0 if skill == 5 else kind.reaction, "LASTLOOK": look, "SECTOR": sector,
            })
        return found, position

    def test_a_level_starts_like_the_original(self):
        skills = (1, 3, 5)
        worlds = self.evaluate([f"measure(startLevel(0:int[32],{skill}:int[32]))" for skill in skills])
        for skill, (player, things, sectors, lines, order, blocks) in zip(skills, worlds):
            expected, position = self.expected_things(skill)
            state = dict(zip(PLAYER, player))
            self.assertEqual(state, {"TIC": 0, "RANDOM": position, "THING": 0, "HEALTH": 100, "MAP": 0, "SKILL": skill})
            self.assertEqual(order[0], len(expected))
            self.assertEqual(order[8:8 + len(expected)], list(range(len(expected))))
            chained = {}
            for slot, want in enumerate(expected):
                record = dict(zip(FIELDS, things[THING * slot:THING * (slot + 1)]))
                chain = record.pop("BNEXT"), record.pop("BPREV")
                self.assertEqual({key: value for key, value in record.items() if value}, {k: v for k, v in want.items() if v})
                if not want["FLAGS"] & doom_info.FLAGS["NOBLOCKMAP"]:
                    block = (
                        (want["Y"] // FIXED - self.level.block_y) // 128 * self.level.block_width
                        + (want["X"] // FIXED - self.level.block_x) // 128
                    )
                    chained.setdefault(block, []).insert(0, slot)
                else:
                    self.assertEqual(chain, (0, 0))
            # The latest thing of a block comes first.
            for block, first in enumerate(blocks):
                found, before = [], 0
                while first:
                    self.assertEqual(things[THING * (first - 1) + FIELDS.index("BPREV")], before)
                    found.append(first - 1)
                    first, before = things[THING * (first - 1) + FIELDS.index("BNEXT")], first
                self.assertEqual(found, chained.get(block, []))
            for number, sector in enumerate(self.scene.sectors):
                self.assertEqual(sectors[8 * number:8 * number + 3], [sector.floor * FIXED, sector.ceiling * FIXED, sector.light])
            self.assertEqual(set(lines), {0})

    def test_a_step_is_a_pure_function(self):
        step = "gameStep[24,15,true,true,{color}]({state},{key}:uint[16])"
        start = "initialDoomState()"
        once = step.format(color="true", state=start, key=1)
        first, again, gray, still = self.evaluate([
            f"measure({once})", f"measure({once})", f"measure({step.format(color='false', state=start, key=1)})",
            f"measure({start})",
        ])
        self.assertEqual(first, again)
        state, frame, events, blocked = first
        self.assertEqual((state[0][0], blocked, events), (1, False, [0, 0, 0, 0]))
        self.assertEqual((still[0][0], len(frame)), (0, 24 * 15 * 3))
        self.assertEqual(gray[0], state)
        # The same picture once in colour and once in shades of grey.
        palette = make_palette()
        shade = dict(zip((palette[3 * index:3 * index + 3] for index in range(256)), grayscale_palette(palette)))
        self.assertEqual(gray[1], [shade[bytes(frame[3 * index:3 * index + 3])] for index in range(24 * 15)])

    def test_moving_turning_and_walls(self):
        def after(keys: list[int]) -> str:
            return f"runReplay[2,2,true,false,false]([{','.join(map(str, keys))}]:!uint[16][])"

        ahead, turned, wall, used = self.evaluate([after([1] * 5), after([16] * 3 + [32]), after([2 | 256] * 40), after([64, 128, 0])])
        (x, y, z, angle, health, tic, _), frames, sounds, blocked = ahead
        self.assertEqual((angle, health, tic, blocked), (0, 100, 5, [False] * 5))
        self.assertGreater(x, -100 * FIXED)
        self.assertEqual(turned[0][3], 2 * 640 * FIXED)  # left is towards larger angles
        self.assertTrue(wall[3][-1])
        self.assertGreater(wall[0][0], -353 * FIXED)
        self.assertEqual(len(set(used[2])), 3)  # firing, using and silence sound different

    def test_replays_repeat(self):
        run = "runReplay[16,10,true,true,true]([1,17,33,5,65,129,0,257]:!uint[16][])"
        one, two = self.evaluate([run, run])
        self.assertEqual(one, two)
        self.assertGreater(len(set(one[1])), 4)
        frame = self.evaluate(["digestBytes(measure(gameStep[16,10,true,true,true](initialDoomState(),1:uint[16])[1]))"])[0]
        self.assertEqual(one[1][0], frame)


if __name__ == "__main__":
    unittest.main()
