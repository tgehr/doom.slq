# SPDX-License-Identifier: GPL-2.0-or-later
"""Things to do in synthetic levels, for comparing the port with the original.

A scenario is a level, a skill, and one command per tic.  What the original
makes of it is recorded in tests/golden as one digest per tic: of the whole
state, or of the parts that a scenario is about.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random
import re
from typing import Callable
import zlib

from tests import reference
from tests.map_fixtures import Scene, courtyard, obstacle_course

GOLDEN = Path(__file__).resolve().parent / "golden"
Commands = list[tuple[int, int, int, int]]  # forward, side, turn, buttons
ATTACK, USE = 1, 2


def wander(seed: int, tics: int) -> Commands:
    """Run around at random: straight on, sideways, and turning."""
    chance = random.Random(seed)
    found: Commands = []
    while len(found) < tics:
        step = (
            chance.choice([50, 50, 50, 25, -50, 0, 50]), chance.choice([0, 0, 0, 40, -40, 24]),
            chance.choice([0, 0, 0, 640, -640, 1280, -1280, 320]), 0,
        )
        found += [step] * chance.randint(3, 40)
    return found[:tics]


@dataclass(frozen=True)
class Scenario:
    scene: Callable[[], Scene]
    commands: Commands
    skill: int = 3
    # Compare only the fields whose names match; None compares everything.
    part: str | None = None

    def digest(self, state: list[int]) -> int:
        """Of the chosen part of a state."""
        fields = reference.explain(state)
        return zlib.crc32(repr([(name, value) for name, value in fields.items() if re.search(self.part, name)]).encode())


# The player's body, except for its neighbours in the block, and the view.
WALK = r"^(leveltime|view|deltaview|bob|thing 1 \(PLAYER\)\.(?!next))"
# How much of a state has these fields.
HEAD = 100

SCENARIOS = {
    "walk-courtyard": Scenario(courtyard, wander(3, 900), part=WALK),
    # From next to the steps, between the low passages, the pit, and a corner.
    "walk-steps": Scenario(lambda: obstacle_course(start=(6.5, 9.5, 0)), wander(2, 1000), part=WALK),
    "walk-passages": Scenario(lambda: obstacle_course(start=(12.5, 6, 0)), wander(5, 1000), part=WALK),
    "walk-pit": Scenario(lambda: obstacle_course(start=(1.5, 0.5, 90)), wander(4, 500), part=WALK),
    "walk-turned-steps": Scenario(lambda: obstacle_course(True, (6.5, 9.5, 0)), wander(12, 1000), part=WALK),
    "walk-turned-passages": Scenario(lambda: obstacle_course(True, (12.5, 6, 180)), wander(8, 1000), part=WALK),
}


def read_golden(name: str) -> list[int]:
    return [int(value, 16) for value in (GOLDEN / f"{name}.txt").read_text().split()]


def write_golden(name: str, digests: list[int]) -> None:
    GOLDEN.mkdir(exist_ok=True)
    rows = [digests[start:start + 12] for start in range(0, len(digests), 12)]
    (GOLDEN / f"{name}.txt").write_text("".join(" ".join(f"{value:08x}" for value in row) + "\n" for row in rows))


def original(program: Path, scenario: Scenario, wad: bytes, metadata: dict) -> list[int]:
    """What the original does, digested."""
    tics = len(scenario.commands)
    whole = scenario.part is None
    trace = reference.run(
        program, wad, metadata, "E1M1", scenario.skill, scenario.commands, *((1, 0) if whole else (0, tics, HEAD))
    )
    return trace.digests if whole else [scenario.digest(trace.states[tic]) for tic in range(tics + 1)]
