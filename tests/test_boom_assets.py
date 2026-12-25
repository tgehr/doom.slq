# SPDX-License-Identifier: GPL-2.0-or-later
"""What the generator makes of WADs by the rules of Boom.

What that does to the game is in tests/test_boom.py.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import random
import struct
import tempfile
import unittest

from tests.map_fixtures import Pattern, Scene, Thing, courtyard, game_wad, switchboard
from tests.screen_fixtures import demo
from tests.test_embed_wad import replaced
from tests.wad_fixtures import build_wad, read_tables
from tools import boom, doom_info, screens
from tools.dehacked import Patch
from tools.embed_wad import Wad, WadError, emit_assets, frame_from_all, main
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

    def test_the_height_of_a_surface(self):
        front = switchboard().lines[MIDDLE].right.sector
        tagged = [number for number, sector in enumerate(switchboard().sectors) if sector.tag == 1]
        found = tables(Wad(with_line(242).wad(), "scene.wad"))
        self.assertEqual(found["assetHeightSector"], [front if number in tagged else NONE for number in range(len(switchboard().sectors))])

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
