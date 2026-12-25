# SPDX-License-Identifier: GPL-2.0-or-later
"""Random levels with everything that is new in Boom, for comparing the port with PrBoom+.

A level is a plan of squares, as in tests/map_fixtures.py, with rooms of any size next to each
other.  Between two of them there can be any kind of line, and any kind of thing can be in them.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random
import struct
from typing import Sequence

from tests import patches, reference
from tests.map_fixtures import Pattern, Scene, Sector, Thing, TileScene, battlefield, courtyard, game_wad, switchboard
from tests.scenarios import HALLS, Scenario, fight, net_of, side_by_side, stroll, try_everything, wander
from tests.screen_fixtures import demo, screen_art, screen_flats, weapon_art
from tests.sound_fixtures import songs, sounds
from tests.wad_fixtures import build_wad
from tools import doom_info, doom_screens
from tools.doom_screens import DOOM_2
from tools.embed_wad import emit_assets, patch_of
from tools.level import marker_of
from tools.wad import Wad

LINES = range(1, 273)
# What moves things and flats, or how the ground is, and what changes the view: more of these than of the others.
CURRENTS = (48, 85, 214, 215, 216, 217, 218, 223, 224, 225, 226, 245, 246, 247, 248, 249, 250, 251, 252, 253, 254, 255)
LOOKS = (213, 242, 242, 242, 242, 260, 260, 261, 271, 272)
# Lines that say themselves what they do: floors, ceilings, doors, locked doors, lifts, stairs and crushers.
GENERAL = ((0x6000, 0x8000), (0x4000, 0x6000), (0x3C00, 0x4000), (0x3800, 0x3C00), (0x3400, 0x3800), (0x3000, 0x3400), (0x2F80, 0x3000))
SECTORS = (1, 2, 3, 4, 5, 7, 8, 9, 10, 12, 13, 14, 16, 17)
HURTS, SECRET, SLIPPERY, WINDY = 32, 128, 256, 512
PUSH, PULL, DESTINATION, SPITTER, TARGET = 5001, 5002, 14, 89, 87
ONLY_IN_DOOM_2 = {68, 64, 88, 89, 69, 67, 71, 65, 66, 84, 82}
COLOR_MAP, FILTER = "MUDMAP", "MUDTRAN"

_BLOCKS = {
    "WALL": Pattern(16, block=16), "UPPER": Pattern(32, block=16), "LOWER": Pattern(48, 64, 72, 8), "TALL": Pattern(80, 64, 200, 16),
    "SW1STRTN": Pattern(144, 64, 128, 32), "SW2STRTN": Pattern(160, 64, 128, 32), "FENCE": Pattern(176, 32, 88, 8, True),
    "PANE": Pattern(192, 64, 128, 16), "CLOUDS": Pattern(208, 256, 160, 16),
}
_FLATS = {"FLOOR": Pattern(96, block=16), "CEIL": Pattern(112, block=16), "SLIME": Pattern(128, block=16), "DECK": Pattern(224, block=16)}


@dataclass(frozen=True)
class Levels:
    game: bytes
    added: bytes  # a WAD that comes after that, since Boom has a list of switches of its own
    markers: list[str]
    scenes: list[Scene]
    players: int = 1
    patch: bytes = b""  # for DeHackEd

    def assets(self) -> tuple[str, dict]:
        """The generated module for the port, and its manifest."""
        wad = Wad(self.game, "game.wad", [(self.added, "added.wad")])
        patch = patch_of(wad, [(self.patch, "a patch")] if self.patch else [], boom=True)
        return emit_assets(wad, self.markers, players=self.players, patch=patch, boom=True)

    def played(self, program: Path, metadata: dict, level: int, game: Scenario, first: int = 1, last: int = 0) -> reference.Trace:
        """What PrBoom+ makes of a game, with the states of some tics."""
        commands = game.commands[:last] if last >= first else game.commands
        return reference.run(
            program, self.game, metadata, self.markers[level], game.skill, commands, first, last,
            specials=game.specials, net=net_of(game), added=[self.added], patch=self.patch, demo=game.scene,
        )

    def seen(self, program: Path, metadata: dict, level: int, eyes: Sequence[tuple[int, int, int, int]]) -> dict[int, bytes]:
        """What PrBoom+ shows from some places in a level."""
        return reference.run(program, self.game, metadata, self.markers[level], 3, [], added=[self.added], eyes=eyes).pictures


def _line(chance: random.Random) -> int:
    kind = chance.random()
    if kind < 0.5:
        return chance.choice(LINES)
    if kind < 0.65:
        return chance.choice(CURRENTS if kind < 0.57 else LOOKS)
    return chance.randrange(*chance.choice(GENERAL))


def _border(chance: random.Random, special: bool, open_: bool, tags: Sequence[int]) -> dict:
    """What there is to be said about the lines between two rooms, if anything."""
    found: dict = {}
    if special and chance.random() < 0.8:
        found.update(special=_line(chance), tag=chance.choice(tags))
    if chance.random() < 0.4:
        found["flags"] = chance.choice((1, 2, 2, 8, 16, 8 | 16, 32, 64, 128, 256, 512, 512, 512))  # 512: whoever uses it uses the next one, too
    if chance.random() < 0.3 and open_:
        found["middle"] = chance.choice(("FENCE", "SW1STRTN", "PANE"))
    if chance.random() < 0.2:
        found.update(x_offset=chance.randint(-70, 70), y_offset=chance.randint(-140, 140))
    if found.get("special") == 260 and open_:
        found["middle"] = chance.choice((FILTER, "TRANMAP", "PANE", "FENCE"))
    if found.get("special") == 242:
        found.update({part: chance.choice((COLOR_MAP, COLOR_MAP, "-", "WALL")) for part in ("upper", "lower", "middle") if open_ or part == "middle"})
    if found.get("special") in (271, 272) and open_:
        found["upper"] = "CLOUDS"
    return found


def _level(chance: random.Random, commercial: bool, players: int) -> TileScene:
    wide, high, count = chance.randint(5, 16), chance.randint(5, 13), chance.randint(4, 30)
    keys = "".join(chr(0x4E00 + number) for number in range(count))
    plan = [[keys[0]] * wide for _ in range(high)]
    for key in keys[1:]:
        column, row = chance.randrange(wide), chance.randrange(high)
        columns, rows = chance.choice((1, 1, 2, 2, 3, 4, 6)), chance.choice((1, 1, 2, 2, 3, 4))
        for y in range(row, min(high, row + rows)):
            for x in range(column, min(wide, column + columns)):
                plan[y][x] = key
    for _ in range(chance.randint(0, 8)):
        plan[chance.randrange(high)][chance.randrange(wide)] = " "
    ground, tags = chance.choice((0, 0, -32, 64, 200)), (0, 0, 1, 2, 3, 4, 5, 6)

    def room() -> Sector:
        floor = ground + chance.choice((0, 0, 0, 0, 8, 8, 16, 24, 24, 32, 40, 56, 72, -8, -16, -24, -48, 104, 128))
        special = chance.choice((0,) * 10 + SECTORS)
        if chance.random() < 0.5:
            special |= chance.choice((0, HURTS, 2 * HURTS, 3 * HURTS)) | chance.choice((0, 0, SECRET)) | chance.choice((0, SLIPPERY)) | chance.choice((0, WINDY))
        return Sector(
            [], floor, floor + chance.choice((0, 0, 40, 56, 64, 72, 96, 128, 128, 128, 160, 200, 300)),
            chance.choice(("FLOOR", "DECK", "SLIME", "F_SKY1" if chance.random() < 0.1 else "FLOOR")), chance.choice(("CEIL", "CEIL", "DECK", "F_SKY1")),
            chance.choice((0, 80, 128, 160, 176, 200, 255)), special=special, tag=chance.choice(tags),
            wall=chance.choice(("WALL", "TALL", "SW1STRTN")), upper=chance.choice(("UPPER", "UPPER", "WALL", "-")),
            lower=chance.choice(("LOWER", "LOWER", "WALL", "SW1STRTN", "-")),
        )

    rooms = [room() for _ in range(count)]
    pairs = set()
    for y in range(high):
        for x in range(wide):
            for a, b in ((x + 1, y), (x, y + 1), (x - 1, y), (x, y - 1)):
                other = plan[b][a] if 0 <= a < wide and 0 <= b < high else " "
                if plan[y][x] not in (" ", other):
                    pairs.add((plan[y][x], other))
    borders: dict[tuple[str, str], dict] = {}
    for front, back in sorted(pairs):
        if chance.random() < 0.55:
            found = _border(chance, "special" not in borders.get((back, front), {}), back != " ", tags)
            if found:
                borders[front, back] = found
    scene = TileScene(
        [], rooms, _BLOCKS, _FLATS, rows=["".join(row) for row in plan], keys=keys, borders=borders, cell=chance.choice((48, 64, 64, 96, 128)),
        turned=chance.random() < 0.3,
    )
    squares = [(x, high - 1 - y) for y in range(high) for x in range(wide) if plan[y][x] != " "]

    def somewhere(kind: int, options: int = 7, middle: bool = False) -> Thing:
        x, y = chance.choice(squares)
        a, b = (0.5, 0.5) if middle else (chance.random(), chance.random())
        return Thing(*scene.place(x + a, y + b), 45 * chance.randrange(8), kind, options)

    start = somewhere(1, middle=True)
    scene.start = start.x, start.y, start.angle
    # More bodies of the first player, and anything else.
    scene.things = [somewhere(1, middle=True) for _ in range(chance.randint(0, 3)) if chance.random() < 0.3]
    known = [number for number in doom_info.TYPE_OF_THING if number > 0 and (commercial or number not in ONLY_IN_DOOM_2)]
    often = (3001, 3004, 9, 2001, 2003, 2046, 2048, 2035, DESTINATION, DESTINATION, DESTINATION, 71 if commercial else DESTINATION, PUSH, PULL)
    for _ in range(chance.randint(0, 40)):
        kind = chance.choice([*known, PUSH, PUSH, PULL, PULL] if chance.random() < 0.8 else often)
        if kind not in (1, 2, 3, 4, 11):
            scene.things.append(somewhere(kind, chance.choice((7, 7, 7, 1, 2, 4, 15, 6, 23, 39, 71))))
        if kind == SPITTER:
            scene.things.append(somewhere(TARGET))
    if players > 1:
        scene.things += [somewhere(kind, middle=True) for kind in (2, 3, 4, 11, 11, 11, 11, 11, 11)]
    if chance.random() < 0.1:
        scene.has_reject = False
    if chance.random() < 0.3:
        scene.blind = {(chance.randrange(count), chance.randrange(count)) for _ in range(count)}
    scene.shares_sides = chance.random() < 0.1
    scene.has_blockmap = chance.random() >= 0.2
    return scene


def _with(scenes: Sequence[Scene], commercial: bool, players: int, patch: bytes = b"", more: dict[str, bytes] | None = None) -> Levels:
    """The scenes as the first maps of a game, whose others are empty, which is how PrBoom+ knows what game that is.

    ``more`` are further lumps of the added WAD.
    """
    every = [marker_of(*place) for place in doom_screens.every_level(commercial) if (place[0] == DOOM_2) == commercial]
    episodes = [DOOM_2] if commercial else [1, 2, 3, 4]
    usual = bytes(max(0, index - level) for level in range(34) for index in range(256))
    markers = every[:len(scenes)]
    extra = {
        **sounds(), **songs(*episodes), **{marker: b"" for marker in every[len(scenes):]},
        "C_START": b"", COLOR_MAP: bytes(value // 2 for value in usual), "C_END": b"",
        FILTER: bytes((behind + 3 * before) // 4 for behind in range(256) for before in range(256)),
    }
    game = game_wad(scenes, markers, True, screen_art(*episodes), weapon_art(commercial), screen_flats(*episodes), extra)
    added = build_wad([("SWITCHES", b"SW1STRTN\0SW2STRTN\0" + struct.pack("<h", 1) + bytes(20)), ("ANIMATED", b"\xff"), *(more or {}).items()])
    return Levels(game, b"P" + added[1:], markers, list(scenes), players, patch)


def levels(seed: int, count: int, commercial: bool = False, players: int = 1) -> Levels:
    """So many random levels as one game, for up to so many players."""
    chance, scenes = random.Random(seed), []
    while len(scenes) < count:
        scene = _level(chance, commercial, players)
        try:
            game_wad([scene], ["E1M1"], True)
        except ValueError:  # no nodes can be built for that
            continue
        scenes.append(scene)
    return _with(scenes, commercial, players)


def without_boom(there: Levels) -> Levels:
    """The same levels without what stops the original when it starts them.  It has nothing to do with most of their lines."""
    for scene in there.scenes:
        scene.things = [thing for thing in scene.things if thing.kind not in (PUSH, PULL)]
        scene.has_blockmap = True
        for side in (side for line in scene.lines for side in (line.right, line.left) if side):
            for part in ("upper", "lower", "middle"):
                if getattr(side, part) in (COLOR_MAP, FILTER, "TRANMAP"):
                    setattr(side, part, "-")
    return _with(there.scenes, there.markers[0].startswith("MAP"), there.players)


def games(seed: int, there: Levels, tics: int, each: int = 2) -> list[tuple[int, Scenario]]:
    """What to do in them: the number of a level, and commands, skill and rules."""
    chance = random.Random(seed)

    def commands() -> list:
        return chance.choice((fight, try_everything, try_everything, wander, stroll))(chance.randrange(10 ** 6), tics)

    found = []
    for number in range(each * len(there.scenes)):
        skill = chance.randint(1, 5)
        if there.players == 1:
            game = Scenario("", "", commands(), skill)
        else:
            players = chance.randint(2, there.players)
            rules = chance.choice(((0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0), (2, 2, 0), (1, 1, 0)))
            game = Scenario("", "", side_by_side(*(commands() for _ in range(players))), skill, seat=chance.randrange(players), rules=rules)
        found.append((number // each, game))
    return found


def presses(tics: int) -> dict[int, Scenario]:
    """What to do in the level that has one of everything a line can work on, by the special that some of its lines get.

    That is each that has a number, and some of those that say what they do.
    """
    chance = random.Random(1)
    lines = [number for number, line in enumerate(switchboard().lines) if line.tag == 1]
    chosen = [*LINES, *(chance.randrange(low, high) // 8 * 8 + trigger for low, high in GENERAL for trigger in range(8) for _ in range(2))]
    return {special: Scenario("", "", try_everything(special, tics), specials={line: special for line in lines}) for special in chosen}


def recorded(seed: int, there: Levels, tics: int) -> tuple[Levels, dict[str, tuple[int, Scenario]]]:
    """The same levels with four demos of Boom, one in each of the first ones, and these demos.

    As a rule, the random numbers in them depend on the time and on what they are for (demo_insurance).
    """
    chance, lumps = random.Random(seed), {}
    for number, (level, game) in enumerate(games(seed, there, tics, 1)[:4], 1):
        rules = game.rules[0], chance.choice((0, 0, 0, 1, 2))
        lumps[f"DEMO{number}"] = demo(game.skill, there.markers[level], game.commands, game.seat or 0, rules, chance.randrange(1 << 32), chance.random() < 0.8)
    found = _with(there.scenes, there.markers[0].startswith("MAP"), there.players, more=lumps)
    return found, {name.lower(): (number, Scenario("", name, [(0, 0, 0, 0)] * tics)) for number, name in enumerate(lumps)}


GROUPS = ("boom", "boom2", "boom-together", "boom-specials", "boom-demos", "boom-patched")


def group(name: str) -> tuple[Levels, dict[str, tuple[int, Scenario]]]:
    """Some levels, and by their names the games there with the number of the level, or that of a demo."""
    if name == "boom-specials":
        return _with([switchboard(), *(courtyard() for _ in range(8))], False, 1), {f"boom-special-{special}": (0, game) for special, game in presses(150).items()}
    if name == "boom-demos":
        there, demos = recorded(7, levels(7, 4, True, 4), 600)
        return there, {f"boom-{key}": each for key, each in demos.items()}
    if name == "boom-patched":
        # With this one, there are states that go round without taking any time, which Boom notices.
        chance = random.Random(113)
        there = _with([battlefield(*hall) for number, hall in HALLS.items() if number not in (30, 32)], True, 1, patches.shuffled(113, 0.12))
        return there, {
            f"boom-patched-{marker}-{turn}": (level, Scenario("", "", fight(chance.randrange(10 ** 6), 600), chance.randint(1, 5)))
            for level, marker in enumerate(there.markers) for turn in (1, 2)
        }
    seed, count, commercial, players = {"boom": (1, 8, False, 1), "boom2": (3, 8, True, 1), "boom-together": (5, 6, True, 4)}[name]
    there = levels(seed, count, commercial, players)
    return there, {f"{name}-{there.markers[level]}-{number % 2 + 1}": (level, game) for number, (level, game) in enumerate(games(seed, there, 500))}


def places(seed: int, scene: TileScene, count: int) -> list[tuple[int, int, int, int]]:
    """Where to look from: x, y, how far above the usual height, all 16.16, and angle, not too close to a wall."""
    chance, found = random.Random(seed), []
    rooms = {key: sector for key, sector in zip(scene.keys, scene.sectors) if sector.ceiling - sector.floor >= 56}
    squares = [
        (column, len(scene.rows) - 1 - row, rooms[key]) for row, line in enumerate(scene.rows) for column, key in enumerate(line) if key in rooms
    ]
    while squares and len(found) < count:
        column, row, room = chance.choice(squares)
        x, y = scene.place(column + chance.uniform(0.3, 0.7), row + chance.uniform(0.3, 0.7))
        up = min(chance.choice((0, 0, 0, -20, -34, 30, 60)), room.ceiling - room.floor - 45)
        found.append((x << 16, y << 16, up << 16, chance.randrange(-1 << 31, 1 << 31)))
    return found
