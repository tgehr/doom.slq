# SPDX-License-Identifier: GPL-2.0-or-later
"""The port against the original game, tic by tic (see tests/scenarios.py).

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


def runs(commands: scenarios.Commands) -> str:
    """The commands as (times, forward, side, turn, buttons), for unrolled of src/trace.slq."""
    found: list[list[int]] = []
    for command in commands:
        if found and tuple(found[-1][1:]) == command:
            found[-1][0] += 1
        else:
            found.append([1, *command])
    return ",".join(str(value) for each in found for value in each)


def trace_call(place: int, scenario: scenarios.Scenario, first: int = 1, last: int = 0) -> str:
    changes = ",".join(str(value) for change in scenario.specials.items() for value in change)
    commands = scenario.commands[:last] if last >= first else scenario.commands
    return (
        f"traceLevel({place}:!int[32],{scenario.skill}:!int[32],[{changes}]:!int[32][],"
        f"[{runs(commands)}]:!int[32][],{first},{last},1000000)"
    )


def read_demo(wad: Wad, name: str) -> tuple[int, scenarios.Commands]:
    """The skill (1 to 5) and the commands of a demo of version 1.9."""
    data = wad.bytes(wad.first(name))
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

    def play(self, wad_name: str) -> None:
        wad, markers = scenarios.scenario_wad(wad_name)
        chosen = {name: each for name, each in scenarios.SCENARIOS.items() if each.wad == wad_name}
        source, metadata = emit_assets(Wad(wad, f"{wad_name}.wad"), markers)
        project = Project(source)
        try:
            results = project.evaluate(
                [trace_call(scenarios.map_of(each), each) for each in chosen.values()], "src/trace.slq", timeout=900
            )
            for (name, scenario), (digests, screens, _, _) in zip(chosen.items(), results):
                with self.subTest(name):
                    self.compare(name, digests, screens, project, scenario, wad, metadata)
        finally:
            project.close()

    def compare(self, name, digests, screens, project, scenario, wad, metadata) -> None:
        count, wanted = self.golden[name]
        there = None
        if self.program is not None:
            there = scenarios.original(self.program, scenario, wad, metadata)
            self.assertEqual(
                (len(there.digests), scenarios.sampled(there.digests, there.screens)), (count, wanted),
                f"{name}: the recorded digests are out of date",
            )
        got = scenarios.sampled(digests[:count], screens[:count])
        if got == wanted:
            return
        if there is None:
            place = next((place for place, (a, b) in enumerate(zip(wanted, got)) if a != b), len(got))
            self.fail(f"{name}: a difference in the {scenarios.SAMPLE} tics up to {place * scenarios.SAMPLE}; "
                      "set DOOMGENERIC to a checkout of doomgeneric to see what it is")
        bad = next(
            tic for tic in range(count)
            if there.digests[tic] != digests[tic] or tic % scenarios.SCREEN == 0 and tic and there.screens[tic] != screens[tic]
        )
        _, _, lists, pictures = project.evaluate(
            [trace_call(scenarios.map_of(scenario), scenario, bad, bad)], "src/trace.slq"
        )[0]
        original = scenarios.original(self.program, scenario, wad, metadata, bad, bad)
        found = reference.differences(original.states[bad], lists[0])[:40]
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
            results = project.evaluate([trace_call(place, each) for place, _, each in chosen.values()], "src/trace.slq", timeout=900)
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
