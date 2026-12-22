# SPDX-License-Identifier: GPL-2.0-or-later
"""Fixed-point arithmetic against what C does, at the edges and at random."""

from __future__ import annotations

import random
import unittest

from tests.map_fixtures import cell
from tests.silq_runner import Project
from tools.embed_wad import Wad, emit_assets, tangent_angle_table
from tools.level import fine_sine

EDGES = [0, 1, -1, 2, 255, 511, 512, -512, 4095, 65535, 65536, -65536, 65537, 1 << 24, -(1 << 24), 0x7FFFFFFF, -0x7FFFFFFF]


def signed(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - (1 << 32) * (value >> 31)


def truncated(a: int, b: int) -> int:
    size = abs(a) // abs(b)
    return -size if (a < 0) != (b < 0) else size


def fixed_mul(a: int, b: int) -> int:
    return signed(a * b >> 16)


def fixed_div(a: int, b: int) -> int:
    if abs(a) >> 14 >= abs(b):
        return -(1 << 31) if (a < 0) != (b < 0) else (1 << 31) - 1
    return signed(truncated(a << 16, b))


def distance(dx: int, dy: int) -> int:
    dx, dy = abs(dx), abs(dy)
    return signed(dx + dy - (min(dx, dy) >> 1))


def angle_of(x: int, y: int) -> int:
    """R_PointToAngle, with the octants told apart as in r_main.c."""
    table = tangent_angle_table()

    def slope(num: int, den: int) -> int:
        if den < 512:
            return table[2048]
        return table[min(2048, (num << 3 & 0xFFFFFFFF) // (den >> 8))]

    if x == y == 0:
        return 0
    a, b = abs(x), abs(y)
    quarter = 1 << 30
    if x >= 0 and y >= 0:
        value = slope(b, a) if a > b else quarter - 1 - slope(a, b)
    elif x >= 0:
        value = -slope(b, a) if a > b else 3 * quarter + slope(a, b)
    elif y >= 0:
        value = 2 * quarter - 1 - slope(b, a) if a > b else quarter + slope(a, b)
    else:
        value = 2 * quarter + slope(b, a) if a > b else 3 * quarter - 1 - slope(a, b)
    return signed(value)


class FixedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project(emit_assets(Wad(cell().wad(), "cell.wad"), "E1M1")[0])

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    def test_results_are_those_of_c(self):
        chance = random.Random(1993)
        pairs = [(a, b) for a in EDGES for b in EDGES]
        pairs += [(chance.randint(-(1 << s), 1 << s), chance.randint(-(1 << t), 1 << t)) for s in (8, 16, 24, 30) for t in (8, 16, 24, 30) for _ in range(12)]
        # Distances on a map leave room for their sum.
        near = [(a, b) for a, b in pairs if abs(a) + abs(b) < 1 << 31]
        angles = [signed(chance.getrandbits(32)) for _ in range(200)] + EDGES
        cases = [
            ("quotient", [pair for pair in pairs if pair[1]], truncated),
            ("fixedMul", pairs, fixed_mul),
            ("fixedDiv", pairs, fixed_div),
            ("distanceEstimate", near, distance),
            ("angleOf", near, angle_of),
            ("sine", [(angle,) for angle in angles], lambda angle: fine_sine()[(angle & 0xFFFFFFFF) >> 19]),
            ("cosine", [(angle,) for angle in angles], lambda angle: fine_sine()[((angle & 0xFFFFFFFF) >> 19) + 2048]),
        ]
        results = self.project.evaluate([
            "measure([" + ",".join(f"{function}({','.join(f'({each}):int[32]' for each in inputs)})" for inputs in examples) + "])"
            for function, examples, _ in cases
        ], "src/fixed.slq")
        for (function, examples, model), got in zip(cases, results):
            for inputs, value in zip(examples, got):
                self.assertEqual(value, model(*inputs), (function, inputs))


if __name__ == "__main__":
    unittest.main()
