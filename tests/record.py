# SPDX-License-Identifier: GPL-2.0-or-later
"""Record what the original game does in the scenarios: python3 -m tests.record [NAME...]"""

from __future__ import annotations

import sys

from tests import reference, scenarios
from tools.embed_wad import Wad, emit_assets


def main(names: list[str]) -> int:
    program = reference.program()
    if program is None:
        print("set DOOMGENERIC to a checkout of doomgeneric", file=sys.stderr)
        return 2
    for name in names or scenarios.SCENARIOS:
        scenario = scenarios.SCENARIOS[name]
        wad = scenario.scene().wad()
        metadata = emit_assets(Wad(wad, name), "E1M1")[1]
        digests = scenarios.original(program, scenario, wad, metadata)
        scenarios.write_golden(name, digests)
        print(name, len(digests) - 1, "tics")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
