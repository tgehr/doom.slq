# SPDX-License-Identifier: GPL-2.0-or-later
"""Record what the original game does in the scenarios: python3 -m tests.record

DOOMGENERIC has to name a checkout of doomgeneric; with DOOM1_WAD, the demos of
the shareware WAD are recorded too.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys

from tests import reference, scenarios
from tests.test_original import DEMOS, read_demo
from tools.embed_wad import Wad, emit_assets


def main() -> int:
    program = reference.program()
    if program is None:
        print("set DOOMGENERIC to a checkout of doomgeneric", file=sys.stderr)
        return 2
    for wad_name in scenarios.SCENES:
        wad, markers = scenarios.scenario_wad(wad_name)
        metadata = emit_assets(Wad(wad, wad_name), markers)[1]
        scenarios.write_golden(wad_name, {
            name: (scenarios.original(program, scenario, wad, metadata), scenarios.screens_of(scenario))
            for name, scenario in scenarios.SCENARIOS.items() if scenario.wad == wad_name
        })
        print(f"recorded the scenarios of the {wad_name} WAD")
    if os.environ.get("DOOM1_WAD"):
        wad = Wad(Path(os.environ["DOOM1_WAD"]).read_bytes(), "doom1.wad")
        metadata = emit_assets(wad, list(DEMOS.values()))[1]
        entries = {}
        for name, marker in DEMOS.items():
            skill, commands = read_demo(wad, name)
            entries[name] = reference.run(program, wad.data, metadata, marker, skill, commands), scenarios.SCREEN
        scenarios.write_golden("demos", entries)
        print("recorded the demos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
