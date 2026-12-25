# SPDX-License-Identifier: GPL-2.0-or-later
"""The rules of Boom, tic by tic, and what can be seen by them (see tests/boom_levels.py).

With PRBOOM_PLUS naming the directory prboom2 of the source of PrBoom+, this also runs that
again, checks the recorded digests, and explains differences by name.  It draws more exactly
than Boom, so views only have to look like its own.  Without it, they have to be the same as when
that has been checked last.
"""

from __future__ import annotations

import unittest
import zlib

from tests import boom_levels, reference, scenarios
from tests.reference import boom
from tests.silq_runner import Project
from tests.test_original import trace_call

VIEWS = 12  # for each level
WIDTH, ROWS = 320, 168


def far_from(one: bytes, other: bytes) -> float:
    """How much of a view has colours that are not in the other one, there or up to two pixels away."""
    rows = [other[first:first + WIDTH] for first in range(0, WIDTH * ROWS, WIDTH)]
    around = [[set(row[max(x - 2, 0):x + 3]) for x in range(WIDTH)] for row in rows]
    count = 0
    for y in range(ROWS):
        near = around[max(y - 2, 0):y + 3]
        for x, color in enumerate(one[WIDTH * y:WIDTH * (y + 1)]):
            count += rows[y][x] != color and not any(row[x] >= {color} for row in near)
    return count / (WIDTH * ROWS)


def call(level: int, game: scenarios.Scenario, first: int = 1, last: int = 0) -> str:
    """The port playing one of the games, or a demo."""
    if game.scene:
        return f"traceDemo({level}:!int[32],{len(game.commands)}:!int[32],{first},{last},1000000)"
    return trace_call(level, game, first, last)


def views_of(group: str) -> dict[str, tuple]:
    """From many places in the levels of a group, with these places and what a reference has to know."""
    there = boom_levels.group(group)[0]
    source, metadata = there.assets()
    eyes = [boom_levels.places(number, scene, VIEWS) for number, scene in enumerate(there.scenes)]
    project = Project(source)
    try:
        lists = (",".join(f"({value})" for eye in each for value in eye) for each in eyes)
        results = project.evaluate([f"viewsFrom({level}:!int[32],3:!int[32],[{each}]:!int[32][])" for level, each in enumerate(lists)], "src/trace.slq")
    finally:
        project.close()
    return {
        f"{group}-views-{marker}": (there, metadata, level, eyes[level], [bytes(view) for view in results[level]])
        for level, marker in enumerate(there.markers)
    }


class BoomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.golden = scenarios.read_golden()
        cls.program = boom.program()

    def test_levels_of_doom(self):
        self.play("boom")

    def test_levels_of_doom_2(self):
        self.play("boom2")

    def test_several_players(self):
        self.play("boom-together")

    def test_every_special(self):
        self.play("boom-specials")

    def test_demos(self):
        self.play("boom-demos")

    def test_a_patch(self):
        self.play("boom-patched")

    def play(self, group: str) -> None:
        there, games = boom_levels.group(group)
        source, metadata = there.assets()
        project = Project(source)
        try:
            results = project.evaluate([call(level, game) for level, game in games.values()], "src/trace.slq")
            for (name, (level, game)), (digests, _, _, _) in zip(games.items(), results):
                with self.subTest(name):
                    self.compare(name, digests, project, there, level, game, metadata)
        finally:
            project.close()

    def compare(self, name, digests, project, there, level, game, metadata) -> None:
        count, wanted = self.golden[name]
        if self.program is not None:
            other = there.played(self.program, metadata, level, game)
            self.assertEqual((len(other.digests), scenarios.sampled_states(other.digests)), (count, wanted), f"{name}: the recorded digests are out of date")
        self.assertEqual(len(digests), count)
        if scenarios.sampled_states(digests) == wanted:
            return
        if self.program is None:
            self.fail(f"{name}: a difference; set PRBOOM_PLUS to the source of PrBoom+ to see what it is")
        bad = next(tic for tic in range(count) if other.digests[tic] != digests[tic])
        lists = project.evaluate([call(level, game, bad, bad)], "src/trace.slq")[0][2]
        states = there.played(self.program, metadata, level, game, bad, bad).states
        found = reference.differences(states[bad], lists[0], players=metadata["players"], boom=True)[:40]
        self.fail(f"{name}: first difference after tic {bad}\n" + "\n".join(found))

    def test_views(self):
        for group in ("boom", "boom2"):
            for name, (there, metadata, level, eyes, views) in views_of(group).items():
                with self.subTest(name):
                    if self.program is not None and eyes:
                        pictures = there.seen(self.program, metadata, level, eyes)
                        for number, eye in enumerate(eyes):
                            self.assertLess(far_from(views[number], pictures[number]), 0.1, f"{name}, from {eye}")
                    self.assertEqual((len(views), list(map(zlib.crc32, views))), self.golden[name])


if __name__ == "__main__":
    unittest.main()
