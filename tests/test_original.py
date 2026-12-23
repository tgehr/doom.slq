# SPDX-License-Identifier: GPL-2.0-or-later
"""The port against the original game, tic by tic (see tests/scenarios.py).

With DOOMGENERIC naming a checkout of doomgeneric, this also runs the original
again, checks the recorded digests, and explains differences by name.  With
DOOM1_WAD naming the shareware WAD, it plays the three demos in there, and with both
it also compares the view, which has a renderer of its own, with the original's.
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
VIEWS = 50  # tics between two views of a demo that are compared


def runs(commands: scenarios.Commands) -> str:
    """The commands as (times, forward, side, turn, buttons), for unrolled of src/trace.slq."""
    found: list[list[int]] = []
    for command in commands:
        if found and tuple(found[-1][1:]) == command:
            found[-1][0] += 1
        else:
            found.append([1, *command])
    return ",".join(str(value) for each in found for value in each)


def program_call(scenario: scenarios.Program, first: int = 1, last: int = 0) -> str:
    """The words as (times, word)."""
    found: list[list[int]] = []
    for word in scenario.words[:last] if last >= first else scenario.words:
        if found and found[-1][1] == word:
            found[-1][0] += 1
        else:
            found.append([1, word])
    return f"traceProgram([{','.join(str(value) for each in found for value in each)}]:!uint[64][],{first},{last},1000000)"


def trace_call(place: int, scenario: scenarios.Scenario | scenarios.Program, first: int = 1, last: int = 0) -> str:
    if isinstance(scenario, scenarios.Program):
        return program_call(scenario, first, last)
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

    def test_second_episode(self):
        self.play("second")

    def test_third_episode(self):
        self.play("third")

    def test_fourth_episode(self):
        self.play("fourth")

    def test_doom_2(self):
        self.play("doom2")

    def play(self, wad_name: str) -> None:
        wad, markers = scenarios.scenario_wad(wad_name)
        chosen = {name: each for name, each in scenarios.SCENARIOS.items() if each.wad == wad_name}
        source, metadata = emit_assets(Wad(wad, f"{wad_name}.wad"), markers)
        project = Project(source)
        try:
            results = project.evaluate(
                [self.call(each) for each in chosen.values()], "src/trace.slq"
            )
            for (name, scenario), (digests, screens, _, _) in zip(chosen.items(), results):
                with self.subTest(name):
                    self.compare(name, digests, screens, project, scenario, wad, metadata)
        finally:
            project.close()

    def call(self, scenario, first: int = 1, last: int = 0) -> str:
        return trace_call(0 if isinstance(scenario, scenarios.Program) else scenarios.map_of(scenario), scenario, first, last)

    def compare(self, name, digests, screens, project, scenario, wad, metadata) -> None:
        count, wanted = self.golden[name]
        every = scenarios.screens_of(scenario)
        there = None
        if self.program is not None:
            there = scenarios.original(self.program, scenario, wad, metadata)
            self.assertEqual(
                (len(there.digests), scenarios.sampled(there.digests, there.screens, every)), (count, wanted),
                f"{name}: the recorded digests are out of date",
            )
        self.assertEqual(len(digests), count)
        got = scenarios.sampled(digests, screens, every)
        if got == wanted:
            return
        if there is None:
            place = next((place for place, (a, b) in enumerate(zip(wanted, got)) if a != b), len(got))
            self.fail(f"{name}: a difference in the {scenarios.SAMPLE} tics up to {place * scenarios.SAMPLE}; "
                      "set DOOMGENERIC to a checkout of doomgeneric to see what it is")
        bad = next(
            tic for tic in range(count)
            if there.digests[tic] != digests[tic] or tic % every == 0 and tic and there.screens[tic] != screens[tic]
        )
        _, _, lists, pictures = project.evaluate([self.call(scenario, bad, bad)], "src/trace.slq")[0]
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
            calls = [trace_call(place, each) for place, _, each in chosen.values()]
            if self.program is not None:
                calls += [
                    f"traceViews({place}:!int[32],{each.skill}:!int[32],[{runs(each.commands)}]:!int[32][],{VIEWS})"
                    for place, _, each in chosen.values()
                ]
            results = project.evaluate(calls, "src/trace.slq")
            for (name, (_, marker, each)), views in zip(chosen.items(), results[len(chosen):]):
                with self.subTest(name, compared="views"):
                    self.compare_views(name, views, wad, marker, each, metadata)
            for (name, (_, marker, each)), (digests, screens, _, _) in zip(chosen.items(), results):
                with self.subTest(name):
                    if self.program is not None:
                        there = reference.run(self.program, wad.data, metadata, marker, each.skill, each.commands)
                        self.assertEqual((len(there.digests), scenarios.sampled(there.digests, there.screens)), self.golden[name])
                    self.assertEqual((len(digests), scenarios.sampled(digests, screens)), self.golden[name])
        finally:
            project.close()

    def compare_views(self, name, views, wad, marker, scenario, metadata) -> None:
        there = reference.run(self.program, wad.data, metadata, marker, scenario.skill, scenario.commands, view=VIEWS)
        self.assertEqual(len(views), len(there.pictures))
        self.assertGreater(len(views), 40)
        palette = wad.bytes(wad.first("PLAYPAL"))[:768]
        shares = {tic: reference.unlike(there.pictures[tic], bytes(view), palette) for tic, view in zip(there.pictures, views)}
        # Something is left: textures of large pixels that are one off, where the
        # nodes of a map split a line and round how far it is from its beginning.
        worst = max(shares, key=shares.get)
        self.assertLess(shares[worst], 0.05, f"{name}: the view after tic {worst}")
        self.assertLess(sum(shares.values()) / len(shares), 0.003, name)


if __name__ == "__main__":
    unittest.main()
