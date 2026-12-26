# SPDX-License-Identifier: GPL-2.0-or-later
"""The port against the original game, tic by tic (see tests/scenarios.py).

What the levels look like is compared in the same way as what happens in them: the
state and all pixels of the screen, after every tic.

With DOOMGENERIC naming a checkout of doomgeneric, this also runs the original
again, checks the recorded digests, and explains differences by name.  With
DOOM1_WAD naming the shareware WAD, it plays the three demos in there.
"""

from __future__ import annotations

import os
from pathlib import Path
import struct
import unittest

from tests import reference, scenarios
from tests.silq_runner import Project
from tools.embed_wad import Wad, emit_assets

DEMOS = {"DEMO1": "E1M5", "DEMO2": "E1M3", "DEMO3": "E1M7"}


def runs(tics: list) -> str:
    """Commands as (times, forward, side, turn, buttons), or words as (times, word), for src/trace.slq.

    In a network game all numbers for a tic follow each other, one player after the other.
    """
    found: list[list[int]] = []
    for tic in tics:
        numbers = reference.numbers(tic)
        if found and found[-1][1:] == numbers:
            found[-1][0] += 1
        else:
            found.append([1, *numbers])
    return ",".join(str(value) for each in found for value in each)


def trace_call(place: int, scenario: scenarios.Scenario | scenarios.Program, first: int = 1, last: int = 0) -> str:
    keys = isinstance(scenario, scenarios.Program)
    each = scenario.words if keys else scenario.commands
    script = f"[{runs(each[:last] if last >= first else each)}]:!{'uint[64]' if keys else 'int[32]'}[]"
    asked = f"{script},{first},{last},1000000)"
    where = f"{place}:!int[32],{scenario.skill}:!int[32]"
    net = scenarios.net_of(scenario)
    if net:
        where += ",{},{},({},{},{}):!int[32]^3".format(*net)
    if keys:
        return f"traceNetProgram({where},{asked}" if net else f"traceProgram({asked}"
    changes = f"[{','.join(str(value) for change in scenario.specials.items() for value in change)}]:!int[32][]"
    return f"trace{'Net' if net else 'Level'}({where},{changes},{asked}"


def read_demo(wad: Wad, name: str) -> tuple[int, scenarios.Commands]:
    """The skill (1 to 5) and the commands of a demo of version 1.9."""
    data = wad.bytes(wad.lump(name))
    if data[0] != 109:
        raise ValueError(f"{name} is of another version")
    found = []
    position = 13
    while data[position] != 0x80:
        forward, side, turn, buttons = struct.unpack_from("<bbbB", data, position)
        found.append((forward, side, turn * 256, buttons))
        position += 4
    return data[1] + 1, found


class OriginalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.golden = scenarios.read_golden()
        cls.program = reference.program()

    def test_shareware_scenarios(self):
        self.play("shareware")

    def test_registered_scenarios(self):
        self.play("registered")

    def test_views(self):
        self.play("views")

    def test_views_in_the_usual_room(self):
        self.play("views", view_room=1)

    def test_small_steps(self):
        """With room for so little in a step that most tics take several."""
        self.play("patched", ROUNDS=16, SEARCHES=2)

    def test_three_episodes(self):
        self.play("episodes")

    def test_four_episodes(self):
        self.play("ultimate")

    def test_doom_2(self):
        self.play("doom2")

    def test_final_doom(self):
        self.play("tnt")

    def test_patches(self):
        self.play("patched")

    def test_patches_in_doom_2(self):
        self.play("patched2")

    def test_other_bits(self):
        self.play("turned")

    def test_no_limits(self):
        self.play("limitless")

    def test_several_players(self):
        self.play("together")

    def test_several_players_in_doom_2(self):
        self.play("together2")

    def test_deathmatches(self):
        self.play("duels")

    def play(self, wad_name: str, view_room: int | None = None, **bounds: int) -> None:
        wad, markers = scenarios.scenario_wad(wad_name)
        chosen = {name: each for name, each in scenarios.SCENARIOS.items() if each.wad == wad_name}
        options = scenarios.options_of(wad_name)
        options["view_room"] = view_room or options["view_room"]
        source, metadata = emit_assets(Wad(wad, f"{wad_name}.wad"), markers, **options)
        program, project = scenarios.program(wad_name), Project(source)
        project.bound(**bounds)
        try:
            results = project.evaluate(
                [self.call(each) for each in chosen.values()], "src/trace.slq"
            )
            for (name, scenario), (digests, screens, _, _) in zip(chosen.items(), results):
                with self.subTest(name):
                    self.compare(name, digests, screens, project, program, scenario, wad, metadata)
        finally:
            project.close()

    def call(self, scenario, first: int = 1, last: int = 0) -> str:
        return trace_call(scenarios.map_of(scenario), scenario, first, last)

    def compare(self, name, digests, screens, project, program, scenario, wad, metadata) -> None:
        count, wanted = self.golden[name]
        there = None
        if program is not None:
            there = scenarios.original(program, scenario, wad, metadata)
            self.assertEqual(
                (len(there.digests), scenarios.sampled(there.digests, there.screens)), (count, wanted),
                f"{name}: the recorded digests are out of date",
            )
        self.assertEqual(len(digests), count)
        got = scenarios.sampled(digests, screens)
        if got == wanted:
            return
        if there is None:
            place = next((place for place, (a, b) in enumerate(zip(wanted, got)) if a != b), len(got))
            self.fail(f"{name}: a difference in the {scenarios.SAMPLE} tics up to {place * scenarios.SAMPLE}; "
                      "set DOOMGENERIC to a checkout of doomgeneric to see what it is")
        bad = next(
            tic for tic in range(count)
            if there.digests[tic] != digests[tic] or tic and there.screens[tic] != screens[tic]
        )
        _, _, lists, pictures = project.evaluate([self.call(scenario, bad, bad)], "src/trace.slq")[0]
        original = scenarios.original(program, scenario, wad, metadata, bad, bad)
        found = reference.differences(original.states[bad], lists[0], players=metadata["players"])[:40]
        if bad and not found:
            found = reference.picture_differences(original.pictures[bad], bytes(pictures[0]))
        self.fail(f"{name}: first difference after tic {bad}\n" + "\n".join(found))

    def test_demos_of_the_real_wad(self):
        path = os.environ.get("DOOM1_WAD")
        if not path:
            self.skipTest("set DOOM1_WAD to play the demos of the shareware WAD")
        wad = Wad(Path(path).read_bytes(), path)
        source, metadata = emit_assets(wad, list(DEMOS.values()))
        project = Project(source)
        try:
            chosen = {}
            for place, (name, marker) in enumerate(DEMOS.items()):
                skill, commands = read_demo(wad, name)
                chosen[name] = place, marker, scenarios.Scenario("", "", commands, skill)
            results = project.evaluate([trace_call(place, each) for place, _, each in chosen.values()], "src/trace.slq")
            for (name, (_, marker, each)), (digests, screens, _, _) in zip(chosen.items(), results):
                with self.subTest(name):
                    if self.program is not None:
                        there = reference.run(self.program, wad.data, metadata, marker, each.skill, each.commands)
                        self.assertEqual((len(there.digests), scenarios.sampled(there.digests, there.screens)), self.golden[name])
                    self.assertEqual((len(digests), scenarios.sampled(digests, screens)), self.golden[name])
        finally:
            project.close()


if __name__ == "__main__":
    unittest.main()
