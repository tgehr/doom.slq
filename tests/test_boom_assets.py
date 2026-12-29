# SPDX-License-Identifier: GPL-2.0-or-later
"""What the generator makes of WADs by the rules of Boom.

What that does to the game and to the view is in tests/test_boom.py.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import random
import struct
import tempfile
import unittest

from tests.map_fixtures import Pattern, Scene, Thing, courtyard, game_wad, switchboard
from tests.screen_fixtures import demo
from tests.test_embed_wad import patch, replaced
from tests.wad_fixtures import build_wad, make_palette, name, read_tables
from tools import boom, doom_info, screens
from tools.dehacked import Patch
from tools.embed_wad import Wad, WadError, compile_boom_textures, emit_assets, frame_from_all, main, posts_from
from tools.level import NONE, TWOSIDED, Level

UNIT = 65536


def level(scene: Scene, players: int = 1, **changes: bytes) -> Level:
    """A scene as Boom reads it."""
    wad = Wad(scene.wad(), "scene.wad")
    with doom_info.changed(Patch(names={}), True):
        return Level((replaced(wad, **changes) if changes else wad).for_boom(), "E1M1", players, False, True)


def tables(wad: Wad) -> dict:
    return read_tables(emit_assets(wad, "E1M1", boom=True)[0])


def with_line(special: int, tag: int = 1, **side) -> Scene:
    """The level with one of everything, whose line between both halves of the hall has this; that is line ``MIDDLE``."""
    scene = switchboard()
    line = scene.lines[MIDDLE]
    line.special, line.tag = special, tag
    for part, value in side.items():
        setattr(line.right, part, value)
    return scene


MIDDLE = next(number for number, line in enumerate(switchboard().lines) if line.tag == 1 and line.left is not None)


class LevelTests(unittest.TestCase):
    def test_lines(self):
        scene = with_line(0x8123)  # which can be any number of 16 bits
        self.assertEqual(level(scene).lines[MIDDLE].special, 0x8123)
        self.assertEqual(tables(Wad(scene.wad(), "scene.wad"))["lineSpecial"][MIDDLE] % UNIT, 0x8123)
        # One without a side in front gets the first one there is, and one without the other side is not said to have it.
        scene.loose = [(0, 5)]
        wall = next(number for number, line in enumerate(scene.lines) if line.left is None)
        scene.lines[wall].flags |= TWOSIDED
        there = level(scene)
        self.assertEqual((there.lines[-1].sides, there.lines[wall].flags & TWOSIDED, there.lines[MIDDLE].flags & TWOSIDED), ((0, NONE), 0, TWOSIDED))

    def test_things(self):
        scene = courtyard()
        # Not in a deathmatch, not in a cooperative game, nobody knows what, and a monster of Doom II.
        scene.things = [Thing(0, 0, 0, 3004, 7 | 32), Thing(0, 0, 0, 3004, 7 | 64), Thing(0, 0, 0, 9999), Thing(0, 0, 0, 68), Thing(0, 0, 0, 3001)]
        there = level(scene)
        kinds = [doom_info.TYPE_NUMBER[each] for each in ("PLAYER", "POSSESSED", "POSSESSED", "TROOP")]
        self.assertEqual([each.kind for each in there.spawns], kinds)
        self.assertEqual([each.options & 0x60 for each in there.spawns[1:]], [32, 64, 0])
        # As many can start in a deathmatch as there are places.
        scene.things += [Thing(8 * number, 0, 0, 11) for number in range(25)]
        self.assertEqual(len(level(scene, 4).arenas), 25)
        # What a number stands for is what the last type with it says.
        with doom_info.changed(Patch(names={}, things={1: {"ednum": 3001}}), True):
            self.assertEqual(doom_info.TYPE_OF_THING[3001], doom_info.TYPE_NUMBER["TROOP"])
        with doom_info.changed(Patch(names={}, things={1: {"ednum": 3001}})):
            self.assertEqual(doom_info.TYPE_OF_THING[3001], doom_info.TYPE_NUMBER["POSSESSED"])

    def test_what_moves(self):
        tagged = [number for number, sector in enumerate(switchboard().sectors) if sector.tag == 1]
        dx, dy = (each >> 5 for each in level(with_line(0)).reach(MIDDLE))
        slow = tuple(boom.fixed_mul(each, boom.CARRYFACTOR) for each in (dx, dy))

        def moved(special: int, **side) -> list[tuple]:
            found = level(with_line(special, **side)).currents
            return [(each.kind, each.dx, each.dy, each.target, each.control, each.accelerates) for each in found]

        front = switchboard().lines[MIDDLE].right.sector
        for special, control, accelerates in ((250, -1, False), (245, front, False), (214, front, True)):
            with self.subTest(special=special):
                self.assertEqual(moved(special), [(boom.CEILING, -dx, dy, each, control, accelerates) for each in tagged])
                self.assertEqual(moved(special + 1), [(boom.FLOOR, -dx, dy, each, control, accelerates) for each in tagged])
                self.assertEqual(moved(special + 2), [(boom.CARRY, *slow, each, control, accelerates) for each in tagged])
                self.assertEqual(moved(special + 3), moved(special + 1) + moved(special + 2))
        side = level(with_line(0)).lines[MIDDLE].sides[0]
        self.assertEqual(moved(48), [(boom.SIDE, UNIT, 0, side, -1, False)])
        self.assertEqual(moved(85), [(boom.SIDE, -UNIT, 0, side, -1, False)])
        self.assertEqual(moved(255, x_offset=3, y_offset=-5), [(boom.SIDE, -3 * UNIT, -5 * UNIT, side, -1, False)])
        # Along a wall that runs the same way, a texture goes back as far as the line goes in 32 tics.
        length = max(abs(dx), abs(dy))
        others = moved(254)
        self.assertEqual({each[0] for each in others}, {boom.SIDE})
        self.assertNotIn(side, [each[3] for each in others])
        self.assertTrue(all(abs(abs(x) + abs(y) - length) < 64 for _, x, y, *_ in others))
        # A line of 100 is the usual ground.  Mud is below that, and ice above.
        for length, friction, factor in ((100, 0xE7FF, 255), (50, 0xDBFF, 15), (200, 0xFFFF, 47)):
            scene = with_line(223)
            for number, line in enumerate(scene.lines):
                line.special = 223 * (number == MIDDLE)
            there = level(scene)
            there.vertices = list(there.vertices)
            first = there.vertices[there.lines[MIDDLE].v1]
            there.vertices[there.lines[MIDDLE].v2] = first[0] + length, first[1]
            found = boom.currents(there)
            self.assertEqual([each.target for each in found], tagged)
            self.assertEqual({(each.kind, each.dx, each.dy) for each in found}, {(boom.FRICTION, friction, factor)})
        for special, kind in ((224, boom.WIND), (225, boom.CURRENT), (226, boom.PUSH)):
            self.assertEqual(moved(special), [(kind, dx >> 11, dy >> 11, each, -1, False) for each in tagged])

    def test_what_comes_from_another_sector(self):
        front = switchboard().lines[MIDDLE].right.sector
        tagged = [number for number, sector in enumerate(switchboard().sectors) if sector.tag == 1]
        for special, table in ((242, "assetHeightSector"), (213, "assetFloorLight"), (261, "assetCeilingLight")):
            found = tables(Wad(with_line(special).wad(), "scene.wad"))
            self.assertEqual(found[table], [front if number in tagged else NONE for number in range(len(switchboard().sectors))])
        found = tables(Wad(with_line(271, upper="UPPER").wad(), "scene.wad"))
        self.assertEqual(found["assetSectorSky"], [MIDDLE if number in tagged else NONE for number in range(len(switchboard().sectors))])

    def test_names_in_place_of_textures(self):
        usual = bytes(max(0, index - shade) for shade in range(34) for index in range(256))
        extra = {"C_START": b"", "MUD": bytes(each // 2 for each in usual), "C_END": b"", "PINK": bytes(256 * 256), "SHORT": bytes(9)}

        def read(special: int, tag: int = 1, **side) -> tuple[dict, dict]:
            wad = Wad(game_wad([with_line(special, tag, **side)], extra=extra), "game.wad")
            source, metadata = emit_assets(wad, "E1M1", boom=True)
            return read_tables(source), metadata

        # Of a surface, the maps of colours for whoever is below it, in between and above.  What is no map stays a texture.
        front = switchboard().lines[MIDDLE].right.sector
        found, metadata = read(242, upper="MUD", middle="UPPER", lower="WATERMAP")
        self.assertEqual([found[f"assetMap{part}"][front] for part in ("Below", "Between", "Above")], [2, 0, 1])
        self.assertEqual([sum(found[f"assetMap{part}"]) for part in ("Below", "Between", "Above")], [2, 0, 1])
        self.assertEqual(metadata["colormaps"], 3 * 34)
        self.assertEqual(struct.pack("<1088Q", *found["assetColormap"][34 * 32:68 * 32]), extra["MUD"])
        textures = metadata["texture_names"]
        self.assertEqual([found[f"side{part}"][2 * MIDDLE] for part in ("Upper", "Middle", "Lower")], [NONE, textures.index("UPPER"), NONE])
        # One sees through the lines with the tag, or through this one only, and with a filter of its own, if there is one.
        tagged = [number for number, line in enumerate(switchboard().lines) if line.tag == 1]
        for middle, tag, lines, filters, left in (("PINK", 1, tagged, 2, False), ("TRANMAP", 0, [MIDDLE], 1, False), ("SHORT", 0, [MIDDLE], 1, True), ("UPPER", 1, tagged, 1, True)):
            with self.subTest(name=middle, tag=tag):
                found, metadata = read(260, tag, middle=middle)
                self.assertEqual([number for number, each in enumerate(found["assetLineFilter"]) if each], lines)
                self.assertEqual({found["assetLineFilter"][number] for number in lines}, {filters})
                self.assertEqual(len(found["assetFilters"]), filters * 256 * 256)
                self.assertEqual(found["sideMiddle"][2 * MIDDLE] != NONE, left and middle in metadata["texture_names"])

    def test_a_table_of_blocks(self):
        # Every block that a line goes through has it, and no line is far away from its blocks.
        chance = random.Random(3)
        for _ in range(20):
            scene = switchboard()
            there = level(scene)
            there.vertices = [(chance.randrange(-900, 900), chance.randrange(-700, 700)) for _ in there.vertices]
            x0, y0, wide, high, lists = boom.blockmap(there)
            self.assertEqual((x0, y0), tuple(min(each) for each in zip(*there.vertices)))
            for each in lists:
                self.assertEqual(each, sorted(set(each), reverse=True))
            for number, line in enumerate(there.lines):
                (ax, ay), (bx, by) = there.vertices[line.v1], there.vertices[line.v2]
                blocks = {place for place, each in enumerate(lists) if number in each}
                for step in range(0, 1001):
                    x, y = (a * 1000 + (b - a) * step for a, b in ((ax - x0, bx - x0), (ay - y0, by - y0)))
                    if min(x % 128000, y % 128000) > 1000 and max(x % 128000, y % 128000) < 127000:
                        self.assertIn(y // 128000 * wide + x // 128000, blocks)
                self.assertLessEqual({place % wide for place in blocks}, set(range((min(ax, bx) - x0) // 128 - 1, (max(ax, bx) - x0) // 128 + 1)))
                self.assertLessEqual({place // wide for place in blocks}, set(range((min(ay, by) - y0) // 128 - 1, (max(ay, by) - y0) // 128 + 1)))
        # That is what a level without one gets, and the first number of each list is not a line.
        own, given = level(courtyard(), BLOCKMAP=b""), level(courtyard())
        self.assertEqual((own.block_width, own.block_height), boom.blockmap(own)[2:4])
        self.assertEqual({line for each in given.block_lists for line in each}, set(range(len(given.lines))))

    def test_nothing_is_too_long_or_missing(self):
        # What is not in a table of what sees what is seen, instead of what comes after it in the memory.
        self.assertEqual(set(level(courtyard(), REJECT=b"").reject), {0})
        # Whatever the WAD has no picture for is not drawn.
        scene = courtyard()
        scene.lines[0].right.middle, scene.sectors[0].floor_flat = "NOWHERE", "NOFLAT"
        source, metadata = emit_assets(Wad(scene.wad().replace(b"NOWHERE\0", b"NOWHERE\1"), "scene.wad"), "E1M1", boom=True)
        self.assertNotIn("NOFLAT2", metadata["flat_names"])
        self.assertEqual(read_tables(source)["assetBoom"], 1)


class ImageTests(unittest.TestCase):
    def test_colour_maps(self):
        usual = bytes(random.Random(1).randrange(256) for _ in range(34 * 256))
        palette = make_palette(3)
        wad = Wad(build_wad([("COLORMAP", usual), ("C_START", b""), ("MUD", bytes(5 * 256)), ("C_END", b""), ("MUD", b"x")]), "maps.wad").for_boom()
        self.assertEqual(boom.color_map(wad, "COLORMAP", palette), usual)
        self.assertEqual(boom.color_map(wad, "MUD", palette), bytes(5 * 256) + usual[5 * 256:])  # what is too short
        wet = boom.color_map(wad, "WATERMAP", palette)
        colors = [palette[place:place + 3] for place in range(0, 768, 3)]
        for place in range(0, len(usual), 97):
            red, green, blue = colors[usual[place]]
            wanted = red // 2, min(255, green * 3 // 2), min(255, blue * 3 // 2)
            best = min(sum((a - b) ** 2 for a, b in zip(color, wanted)) for color in colors)
            self.assertEqual(sum((a - b) ** 2 for a, b in zip(colors[wet[place]], wanted)), best)
        short = Wad(build_wad([("COLORMAP", usual[:32 * 256])]), "maps.wad").for_boom()
        self.assertEqual(boom.color_map(short, "COLORMAP", palette), usual[:32 * 256] + 2 * usual[31 * 256:32 * 256])

    def test_the_colours_of_water(self):
        path = os.environ.get("DOOM1_WAD")
        if not path:
            self.skipTest("set DOOM1_WAD to compare the colours of water with those that come with Boom")
        wad = Wad(Path(path).read_bytes(), path).for_boom()
        wet = boom.color_map(wad, "WATERMAP", wad.bytes(wad.lump("PLAYPAL"))[:768])
        self.assertEqual(hashlib.sha256(wet).hexdigest(), "d80895ec8ad287c088c4bff59eac62da2e38c94c8e0bb6970068cf13c1c4b555")

    def test_a_filter(self):
        palette = make_palette(1)
        colors = [palette[place:place + 3] for place in range(0, 768, 3)]
        found = boom.filter_of(Wad(build_wad([("TRANMAP", b"too short")]), "none.wad").for_boom(), palette)
        self.assertEqual(len(found), 256 * 256)
        chance = random.Random(2)
        for _ in range(300):
            before, behind = chance.randrange(256), chance.randrange(256)
            wanted = [(2703 * a + 1393 * b) / 4096 for a, b in zip(colors[before], colors[behind])]
            errors = [sum((a - b) ** 2 for a, b in zip(color, wanted)) for color in colors]
            self.assertAlmostEqual(errors[found[256 * behind + before]], min(errors), delta=1)
        own = bytes(chance.randrange(256) for _ in range(256)) * 256
        self.assertEqual(boom.filter_of(Wad(build_wad([("TRANMAP", own)]), "own.wad").for_boom(), palette), own)

    def test_holes_in_walls(self):
        # In columns of four rows: what is above a hole fills it, then what is below, before and after it.
        self.assertEqual(boom.filled([7, -1, -1, 9], 4), bytes((7, 7, 9, 9)))
        self.assertEqual(boom.filled([-1, -1, -1, -1, 1, 2, 3, 4], 4), bytes((1, 2, 3, 4) * 2))
        self.assertEqual(boom.filled([-1] * 8, 4), bytes(8))
        whole = bytes(range(1, 13))
        self.assertEqual(boom.filled(whole, 4)[1:3], whole[1:3])

    def test_posts(self):
        def shown(column: bytes, height: int) -> list[int]:
            """What draws one: a post that does not start below the one before it says how far that is."""
            found, place, last = [-1] * height, 0, -1
            while column[place] != 0xFF:
                last = column[place] + last if column[place] <= last else column[place]
                length = column[place + 1]
                found[last:last + length] = column[place + 3:place + 3 + length]
                place += length + 4
            return found

        chance = random.Random(4)
        for height in (5, 128, 200, 255, 256, 300, 508, 700, 1000):
            for _ in range(40):
                column, solid = [], chance.random() < 0.5
                while len(column) < height:
                    column += [chance.randrange(256) if solid else -1] * chance.choice((1, 3, 40, 130, 260, 600))
                    solid = not solid
                self.assertEqual(shown(boom.with_posts(column[:height]), height), column[:height])

    def test_textures(self):
        # In the original, what sticks out above a texture that is made of several patches moves the rest of a column.
        # Here it is cut off, and what is below row 254 is there, too.
        tall = [[(0, bytes(range(1, 101))), (100, bytes([200] * 100)), (100, bytes([50] * 60))]] * 8
        extra = [
            ("P0", patch([[(0, bytes(range(40)))]] * 8, 40)), ("P1", patch(tall, 260)),
            ("PNAMES", struct.pack("<i", 2) + name("P0") + name("P1")),
        ]

        def definition(label: str, height: int, *parts: tuple[int, int, int]) -> bytes:
            return struct.pack("<8sihhih", name(label), 0, 8, height, 0, len(parts)) + b"".join(struct.pack("<hhhhh", *part, 1, 0) for part in parts)

        definitions = [definition("ONE", 40, (0, -10, 0)), definition("TWO", 40, (0, -10, 0), (4, 20, 0)), definition("TALL", 260, (0, 0, 1))]
        starts = [16, 16 + len(definitions[0]), 16 + sum(map(len, definitions[:2]))]
        wad = Wad(build_wad([*extra, ("TEXTURE1", struct.pack("<4i", 3, *starts) + b"".join(definitions))]), "walls.wad").for_boom()
        one, high, two = compile_boom_textures(wad, {"ONE", "TWO", "TALL"}, {"TWO", "TALL"})
        self.assertEqual([each.name for each in (one, high, two)], ["ONE", "TALL", "TWO"])
        self.assertEqual(one.composite[:40], bytes(range(40)))  # with one patch it starts at the upper edge all the same
        self.assertEqual(two.composite[:40], bytes(range(40)))
        self.assertEqual(two.composite[5 * 40:6 * 40], bytes((*range(10, 30), *range(20))))
        self.assertEqual(high.composite[:260], bytes((*range(1, 101), *[200] * 100, *[50] * 60)))
        self.assertEqual((len(one.posts), len(two.posts), len(high.posts)), (0, 8, 8))
        self.assertEqual([length for _, length in posts_from(high.posts[0], 0)], [254, 6])

    def test_sprites_of_several_files(self):
        def frame(*order: str):
            found = frame_from_all(order, "TROO", "A")
            return None if found is None else (*(f"{each[4:]}{'-' * flip}" for each, flip in zip(found.names, found.flips)), found.rotating)

        turned = [f"TROOA{angle}" for angle in range(1, 9)]
        self.assertEqual(frame(*turned), (*(f"A{angle}" for angle in range(1, 9)), True))
        # The last ones count, one by one, and both halves of a name.
        mirrored = ("A1", "A2A8", "A3A7", "A4A6", "A5", "A4A6-", "A3A7-", "A2A8-", True)
        self.assertEqual(frame(*turned, "TROOA1", "TROOA2A8", "TROOA3A7", "TROOA4A6", "TROOA5"), mirrored)
        self.assertEqual(frame("TROOA0"), ("A0",) * 8 + (False,))
        # One for all sides before that only takes what is left, and if there is any, it counts for them all.
        self.assertEqual(frame("TROOA0", *turned), (*(f"A{angle}" for angle in range(1, 9)), True))
        self.assertEqual(frame("TROOA0", *turned[1:]), ("A0",) * 8 + (False,))
        self.assertIsNone(frame("TROOB0", "POSSA0"))
        with self.assertRaisesRegex(WadError, "missing rotations"):
            frame(*turned[:7])


class FileTests(unittest.TestCase):
    def test_spaces(self):
        game = build_wad([(each, each.encode()) for each in "PNAMES S_START TROOA0 S_END F_START F1_START FLOOR F1_END F_END FLOOR".split()])
        more = build_wad([(each, each.encode() + b"+++++") for each in "FF_START FLOOR WET FF_END S_START TROOA0 S_END C_START WET C_END TROOA0".split()])
        wad = Wad(game, "game.wad", [(more, "more.wad")]).for_boom()

        def found(label: str, *spaces: str) -> bytes | None:
            return None if wad.place(label, *spaces) is None else wad.bytes(wad.lump(label, *spaces))

        self.assertEqual([found("FLOOR"), found("FLOOR", "F")], [b"FLOOR", b"FLOOR+++++"])
        self.assertEqual([found("WET"), found("WET", "F"), found("WET", "C"), found("WET", "S", "C")], [None, *[b"WET+++++"] * 3])
        self.assertEqual([found("TROOA0"), found("TROOA0", "S")], [b"TROOA0+++++"] * 2)
        self.assertEqual(wad.between("S_START", "S_END"), ["TROOA0"])  # one of 6 bytes is no picture
        self.assertEqual(wad.between("F_START", "F_END"), ["F1_START", "FLOOR", "F1_END", "FLOOR", "WET"])

    def test_switches_and_animations(self):
        scene = switchboard()
        for texture, pattern in (("ON", Pattern(60, 64, 128)), ("OFF", Pattern(61, 64, 128)), ("LAST", Pattern(62, 64, 128))):
            scene.textures[texture] = pattern
        scene.lines[0].right.middle = "ON"
        plain = game_wad([scene], extra={"SW": b""})
        self.assertIsNone(boom.switches(Wad(plain, "game.wad").for_boom()))
        self.assertIsNone(boom.animations(Wad(plain, "game.wad").for_boom()))

        def switch(off: bytes, on: bytes, first: int) -> bytes:
            return struct.pack("<9s9sh", off, on, first)

        def motion(wall: int, last: bytes, first: bytes, speed: int) -> bytes:
            return struct.pack("<b9s9si", wall, last, first, speed)

        lists = {
            "SWITCHES": switch(b"OFF", b"ON", 1) + switch(b"SW1STRTN", b"SW2STRTN", 3) + switch(b"", b"", 0) + switch(b"LAST", b"OFF", 1),
            "ANIMATED": motion(0, b"STEP", b"FLOOR", 5) + motion(1, b"OFF", b"LAST", 3) + b"\xff",
        }
        wad = Wad(game_wad([scene], extra=lists), "game.wad")
        self.assertEqual(boom.switches(wad.for_boom()), [("OFF", "ON", 1), ("SW1STRTN", "SW2STRTN", 3)])
        self.assertEqual(boom.animations(wad.for_boom()), [(False, "FLOOR", "STEP", 5), (True, "LAST", "OFF", 3)])
        source, metadata = emit_assets(wad, "E1M1", boom=True)
        found, textures = read_tables(source), metadata["texture_names"]
        # A switch of Doom II does nothing in the shareware game.
        pairs = {(number, other) for number, other in enumerate(found["assetSwitchOther"]) if other != number}
        on, off = textures.index("ON"), textures.index("OFF")
        self.assertEqual(pairs, {(on, off), (off, on)})
        self.assertEqual(found["assetHasFlatAnimation"], 1)

    def test_demos(self):
        commands = [[(50, -40, -1280, 1), (player, 24, 640, 0x3E)] for player in range(3)]
        good = demo(4, "E1M1", commands, console=1, rules=(2, 5), seed=0x81020304)
        self.assertEqual(good[:8], b"\xca\x1dBoom\xe6\0")

        def read(data: bytes, players: int = 2, rules: bool = True) -> screens.Demo:
            return screens.read_demo(data, [(1, 2), (1, 1)], players, rules)

        found = read(good)
        self.assertEqual((found.map, found.skill, found.who, len(found.commands)), (1, 4, 3 + (1 << 4) + (2 << 6) + (5 << 8), 6))
        self.assertEqual((found.seed, found.insured), (0x81020304 - (1 << 32), True))
        self.assertFalse(read(demo(4, "E1M1", commands, seed=1, insured=False)).insured)
        # Not with too many players or another version, in its compatible mode, or with options that change the game: whether
        # monsters remember whom they were after, whether there is ice and mud, whether guns kick, and whether there is wind.
        changed = [good[:place] + bytes((value,)) + good[place + 1:] for place, value in ((0, 201), (7, 1), (13, 0), (14, 0), (15, 1), (16, 0))]
        self.assertEqual([read(each).map for each in (*changed, good[:90])], [-1] * 7)
        self.assertEqual(read(good, 1).map, -1)
        self.assertEqual(read(good[:18] + b"\0" + good[19:]).commands, found.commands)  # bobbing is only for show
        # Those of the original are for its rules, and those of Boom for these.
        usual = demo(4, "E1M1", commands)
        self.assertEqual([read(usual).map, read(usual, rules=False).map, read(good, rules=False).map], [-1, 1, -1])

    def test_what_is_added_has_no_par_times(self):
        game = game_wad([courtyard(), courtyard()], registered=True)
        par = b"[PARS]\npar 1 1 30\n"

        def found(*added: tuple[str, bytes], rules: bool = True) -> list[int]:
            wad = Wad(game, "game.wad", [(build_wad([*added]), "more.wad")] if added else ())
            values = read_tables(emit_assets(wad, "E1M1", boom=rules)[0])
            return [values["assetAdded"], values["assetPars"]]

        self.assertEqual([found(), found(("MORE", b"x")), found(("DEHACKED", par))], [[0, 1], [1, 0], [1, 1]])
        self.assertEqual(found(("MORE", b"x"), rules=False), [0, 1])

    def test_the_text_at_the_end(self):
        texts = {"ENDOOM": bytes(range(1, 101)) * 40, "ENDBOOM": bytes(range(101, 201)) * 40}
        for lumps, wanted in ((("ENDOOM",), "ENDOOM"), (("ENDBOOM", "ENDOOM"), "ENDBOOM")):
            wad = Wad(game_wad([courtyard()], extra={name: texts[name] for name in lumps}), "game.wad")
            self.assertEqual(bytes(tables(wad)["assetTextScreen"]), texts[wanted])
        self.assertEqual(bytes(read_tables(emit_assets(wad, "E1M1")[0])["assetTextScreen"]), texts["ENDOOM"])

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as directory:
            game, output = Path(directory) / "game.wad", Path(directory) / "assets.slq"
            game.write_bytes(with_line(0x6123).wad())
            for rules, special in (("doom", 78), ("boom", 0x6123)):
                with contextlib.redirect_stderr(io.StringIO()) as complaints, contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main([str(game), "--map", "E1M1", "--rules", rules, "--output", str(output)]), 0, complaints.getvalue())
                found = read_tables(output.read_text())
                self.assertEqual((found["assetBoom"], found["lineSpecial"][MIDDLE]), (int(rules == "boom"), special))
            self.assertIn("maps", json.loads(output.with_suffix(".json").read_text()))


if __name__ == "__main__":
    unittest.main()
