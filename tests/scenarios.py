# SPDX-License-Identifier: GPL-2.0-or-later
"""Things to do in synthetic levels, for comparing the port with the original.

A scenario is a level, a skill, and one command per tic.  What the original
makes of it is recorded in tests/golden, as digests of the whole state that
take in all states before.  The levels are the maps of two WADs, so the tests
have only two modules to build.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import random

from tests import reference
from tests.map_fixtures import arena, courtyard, episode_wad, obstacle_course, switchboard
from tests.screen_fixtures import screen_art, weapon_art
from tools import doom_info

GOLDEN = Path(__file__).resolve().parent / "golden"
SAMPLE = 25  # tics between two recorded digests
SCREEN = 5  # tics between two screens that are looked at (traceLevel in src/trace.slq)
Commands = list[tuple[int, int, int, int]]  # forward, side, turn, buttons
ATTACK, USE, CHANGE = 1, 2, 4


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


def fight(seed: int, tics: int, weapons: tuple[int, ...] = tuple(range(8)), change: float = 0.35) -> Commands:
    """Run around, shoot most of the time, change weapons, and use what is there."""
    chance = random.Random(seed)
    found: Commands = [(50, 0, 0, 0)] * 2
    while len(found) < tics:
        buttons = chance.choice([0, ATTACK, ATTACK, ATTACK, USE, ATTACK])
        if chance.random() < change:
            buttons |= CHANGE | chance.choice(weapons) << 3
        step = (
            chance.choice([50, 50, 25, -50, 0, 0]), chance.choice([0, 0, 0, 40, -40]),
            chance.choice([0, 0, 0, 640, -640, 1280, -1280, 320]), buttons,
        )
        found += [step] * chance.randint(4, 40)
        found.append((*step[:3], 0))
    return found[:tics]


def try_everything(seed: int, tics: int) -> Commands:
    """Cross the line ahead, press and shoot the wall behind, then do anything."""
    chance = random.Random(seed)
    found: Commands = [(50, 0, 0, 0)] * 14 + [(0, 0, 0, USE)] * 3 + [(-50, 0, 0, 0)] * 14 + [(0, 0, 0, ATTACK)] * 8
    while len(found) < tics:
        step = (chance.choice([50, 50, 50, 25, -50, 0]), chance.choice([0, 0, 0, 40, -40]), chance.choice([0, 0, 0, 640, -640, 1280, -1280]))
        buttons = chance.choice([0, 0, USE, USE, ATTACK, ATTACK, USE | ATTACK, CHANGE | 2 << 3, CHANGE | 1 << 3])
        for turn in range(chance.randint(3, 24)):
            found.append((*step, buttons if turn % 2 == 0 else buttons & ~USE))
    return found[:tics]


@dataclass(frozen=True)
class Scenario:
    wad: str
    scene: str
    commands: Commands
    skill: int = 3
    specials: dict[int, int] = field(default_factory=dict)  # changes to make at the start: line -> special


ZOMBIE, SERGEANT, IMP, DEMON, SPECTRE, BARON = 3004, 9, 3001, 3002, 58, 3003
CACODEMON, SOUL, CYBERDEMON, SPIDER, BARREL = 3005, 3006, 16, 7, 2035
# Rocket launcher, plasma gun, BFG, ammunition, and spheres to live longer.
HEAVY = (2003, 2004, 2006, 8, 8, 17, 17, 17, 2046, 2046, 2046, 2022, 2019, 2013, 2023)

# By WAD and name: the scenes, in the order of their maps.
SCENES = {
    "shareware": {
        "courtyard": courtyard(peopled=True),
        "steps": obstacle_course(start=(6.5, 9.5, 0)),
        "passages": obstacle_course(start=(12.5, 6, 0)),
        "turned": obstacle_course(True, (6.5, 9.5, 0)),
        "switchboard": switchboard(),
        "donut": switchboard(tagged="o"),
        "infantry": arena([ZOMBIE] * 5 + [SERGEANT] * 4 + [IMP] * 5 + [DEMON] * 4 + [SPECTRE] * 3 + [BARREL] * 6, at_hand=(2002, 2048, 2048)),
        "menagerie": arena(
            [ZOMBIE, SERGEANT, IMP, DEMON, SPECTRE, BARON, CACODEMON, SOUL, CYBERDEMON, SPIDER, BARREL, BARREL], turned=True
        ),
        "souls": arena([SOUL] * 8 + [CACODEMON] * 4 + [BARON] * 3 + [BARREL] * 4),
    },
    "registered": {
        "cyberdemon": arena([CYBERDEMON], at_hand=HEAVY),
        "spider": arena([SPIDER], at_hand=HEAVY),
        "crowd": arena([IMP] * 12 + [ZOMBIE] * 8 + [BARON] * 4, at_hand=HEAVY),
        "swarm": arena([SOUL] * 10 + [CACODEMON] * 6 + [SPECTRE] * 6, True, HEAVY),
        "barons": arena([BARON] * 2, at_hand=HEAVY),
    },
}
# The maps that these are: E1M1, E1M2 and so on, except that something happens
# when the barons die on the eighth.
NUMBERS = {"shareware": [1, 2, 3, 4, 5, 6, 7, 8, 9], "registered": [1, 2, 3, 4, 8]}
BIG = (4, 5, 6, 6, 5, 4, 7, 0)  # the weapons to choose from with those
# With these seeds the bosses die: the cyberdemon after 888 tics, the spider
# after 331, and the second baron after 1318.
KILL = (6, 6, 5, 4, 6)


def scenarios() -> dict[str, Scenario]:
    found = {
        "walk-courtyard": Scenario("shareware", "courtyard", wander(3, 900)),
        "walk-steps": Scenario("shareware", "steps", wander(2, 1000)),
        "walk-passages": Scenario("shareware", "passages", wander(5, 1000)),
        "walk-turned": Scenario("shareware", "turned", wander(12, 1000)),
    }
    # Every special that a line can have, one run each.
    for number, special in enumerate(doom_info.LINE_SPECIALS):
        if special.trigger:
            scene = "donut" if doom_info.EFFECTS[special.effect] == "donut" else "switchboard"
            triggers = [line for line, each in enumerate(SCENES["shareware"][scene].lines) if each.tag == 1]
            found[f"special-{number}"] = Scenario(
                "shareware", scene, try_everything(number, 250), specials={line: number for line in triggers}
            )
    # Seeds with which chainguns fire, and sergeants, cacodemons and the player
    # are torn to pieces.
    for scene, skill, seed in (
        ("infantry", 1, 11), ("infantry", 3, 10), ("infantry", 4, 7), ("menagerie", 2, 12), ("menagerie", 3, 13),
        ("menagerie", 5, 14), ("souls", 2, 57), ("souls", 4, 6),
    ):
        found[f"{scene}-skill-{skill}"] = Scenario("shareware", scene, fight(seed, 800), skill)
    for scene, seed, tics in (("cyberdemon", 2, 950), ("spider", 7, 450), ("barons", 4, 1400)):
        found[f"{scene}-dies"] = Scenario("registered", scene, fight(seed, tics, KILL, 0.3), 1)
    for scene, skill, seed, tics in (("crowd", 5, 1, 2000), ("crowd", 3, 2, 1000), ("swarm", 2, 6, 1000)):
        found[f"{scene}-skill-{skill}"] = Scenario("registered", scene, fight(seed, tics, BIG, 0.5), skill)
    return found


SCENARIOS = scenarios()


def scenario_wad(name: str) -> tuple[bytes, list[str]]:
    """One of the WADs, and the markers of its maps in the order of SCENES."""
    wad = episode_wad(list(SCENES[name].values()), name == "registered", NUMBERS[name], screen_art(), weapon_art())
    return wad, [f"E1M{number}" for number in NUMBERS[name]]


def map_of(scenario: Scenario) -> int:
    return list(SCENES[scenario.wad]).index(scenario.scene)


def sampled(digests: list[int], screens: list[int]) -> list[int]:
    """Of the digests of all states and screens, digests of everything up to every so many tics and to the end."""
    found, total = [], 0
    for tic, (digest, screen) in enumerate(zip(digests, screens, strict=True)):
        total = (total * 16777619 + digest + 1) % (1 << 32)
        if tic and tic % SCREEN == 0:
            total = (total * 16777619 + screen + 1) % (1 << 32)
        if tic % SAMPLE == 0 or tic == len(digests) - 1:
            found.append(total)
    return found


def read_golden() -> dict[str, tuple[int, list[int]]]:
    """By scenario: how many states the original went through, and the digests of them.

    The original stops where a level ends, because a synthetic WAD has no
    artwork for what comes then.
    """
    found = {}
    for path in sorted(GOLDEN.glob("*.txt")):
        for line in path.read_text().splitlines():
            name, count, *values = line.split()
            found[name] = int(count), [int(value, 16) for value in values]
    return found


def write_golden(file: str, entries: dict[str, reference.Trace]) -> None:
    """Record the digests of all states and screens of some scenarios."""
    GOLDEN.mkdir(exist_ok=True)
    (GOLDEN / f"{file}.txt").write_text("".join(
        " ".join([name, str(len(trace.digests)), *(f"{value:08x}" for value in sampled(trace.digests, trace.screens))]) + "\n"
        for name, trace in entries.items()
    ))


def original(program: Path, scenario: Scenario, wad: bytes, metadata: dict, first: int = 1, last: int = 0) -> reference.Trace:
    """What the original does, with the states of some tics."""
    marker = f"E1M{NUMBERS[scenario.wad][map_of(scenario)]}"
    commands = scenario.commands[:last] if last >= first else scenario.commands
    return reference.run(program, wad, metadata, marker, scenario.skill, commands, first, last, specials=scenario.specials)
