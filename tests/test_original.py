# SPDX-License-Identifier: GPL-2.0-or-later
"""The port against the original game, tic by tic (see tests/scenarios.py).

With DOOMGENERIC naming a checkout of doomgeneric, this also runs the original
again, checks the recorded digests, and explains differences by name.
"""

from __future__ import annotations

import unittest

from tests import reference, scenarios
from tests.silq_runner import Project
from tools.embed_wad import Wad, emit_assets


def trace_call(scenario: scenarios.Scenario, first: int, last: int, most: int) -> str:
    numbers = ",".join(str(value) for command in scenario.commands for value in command)
    return f"traceLevel(0:!int[32],{scenario.skill}:!int[32],[{numbers}]:!int[32][],{first},{last},{most})"


class OriginalTests(unittest.TestCase):
    def test_scenarios(self):
        for name, scenario in scenarios.SCENARIOS.items():
            with self.subTest(name):
                self.compare(name, scenario)

    def compare(self, name: str, scenario: scenarios.Scenario) -> None:
        wad = scenario.scene().wad()
        source, metadata = emit_assets(Wad(wad, f"{name}.wad"), "E1M1")
        wanted = scenarios.read_golden(name)
        tics = len(scenario.commands)
        project = Project(source)
        try:
            window = (1, 0, 0) if scenario.part is None else (0, tics, scenarios.HEAD)
            digests, states = project.evaluate([trace_call(scenario, *window)], "src/trace.slq")[0]
            got = digests if scenario.part is None else [scenario.digest(state) for state in states]
            program = reference.program()
            if program is not None:
                self.assertEqual(scenarios.original(program, scenario, wad, metadata), wanted, "the recorded digests are out of date")
            self.assertEqual(len(got), len(wanted))
            bad = next((tic for tic, (a, b) in enumerate(zip(wanted, got)) if a != b), None)
            if bad is not None:
                self.fail(f"{name}: first difference after tic {bad}\n" + self.explanation(program, project, scenario, wad, metadata, bad))
        finally:
            project.close()

    def explanation(self, program, project, scenario, wad, metadata, tic) -> str:
        if program is None:
            return "(set DOOMGENERIC to a checkout of doomgeneric to see what differs)"
        there = reference.run(program, wad, metadata, "E1M1", scenario.skill, scenario.commands[:tic], tic, tic).states[tic]
        here = project.evaluate([trace_call(scenario, tic, tic, 1 << 20)], "src/trace.slq")[0][1][0]
        return "\n".join(reference.differences(there, here)[:40])


if __name__ == "__main__":
    unittest.main()
