# SPDX-License-Identifier: GPL-2.0-or-later
"""The asset generator: its tables against the synthetic maps they come from."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import unittest

from tests.map_fixtures import SKY_TEXTURE, Pattern, Sector, Scene, Thing, courtyard, episode_wad, gallery, moving_pictures
from tests.screen_fixtures import demo, screen_art, screen_flats
from tests.sound_fixtures import sound_lump
from tests.wad_fixtures import build_wad, make_palette, name, read_tables
from tools import doom_info, doom_screens, sounds
from tools.embed_wad import (
    Wad, WadError, compile_flats, compile_sprites, compile_textures, emit_assets, emit_raw, grayscale_palette, main,
    pack_flat, pack_texture_opacity, resolve_sprite_frame, silq_array, tangent_angle_table,
)
from tools.level import fine_sine, spawn_angle

NONE = 0xFFFF
FIXED = 65536


def replaced(wad: Wad, **changes: bytes) -> Wad:
    return Wad(build_wad([(lump.name, changes.get(lump.name, wad.bytes(lump))) for lump in wad.lumps]), "changed.wad")


def patch(columns: list[list[tuple[int, bytes]]], height: int, left: int = 0, top: int = 0) -> bytes:
    """A Doom patch from its columns, each a list of (first row, pixels)."""
    bodies = [
        b"".join(bytes((row, len(pixels), 0)) + pixels + b"\0" for row, pixels in column) + b"\xff" for column in columns
    ]
    position = 8 + 4 * len(columns)
    offsets = []
    for body in bodies:
        offsets.append(position)
        position += len(body)
    return struct.pack(f"<hhhh{len(columns)}I", len(columns), height, left, top, *offsets) + b"".join(bodies)


class MapTableTests(unittest.TestCase):
    def test_lines_sides_and_sectors(self):
        scene = gallery()
        source, metadata = emit_assets(Wad(scene.wad(), "gallery.wad"), "E1M1")
        tables = read_tables(source)
        self.assertEqual(emit_assets(Wad(scene.wad(), "gallery.wad"), "E1M1"), (source, metadata))
        self.assertEqual(metadata["format"], 15)
        self.assertEqual(metadata["maps"][0]["linedefs"], len(scene.lines))
        textures, flats = metadata["texture_names"], metadata["flat_names"]
        self.assertEqual(textures, sorted(scene.textures))
        self.assertEqual(flats, sorted(scene.flats))
        self.assertEqual(tables["assetMapLines"], [len(scene.lines)])
        self.assertEqual(tables["assetMapSectors"], [len(scene.sectors)])
        for number, line in enumerate(scene.lines):
            (ax, ay), (bx, by) = scene.vertices[line.v1], scene.vertices[line.v2]
            self.assertEqual(
                [tables[f"assetLine{part}"][number] for part in ("X", "Y", "DX", "DY", "Flags", "Special", "Tag")],
                [ax * FIXED, ay * FIXED, (bx - ax) * FIXED, (by - ay) * FIXED, line.flags, line.special, line.tag],
            )
            for which, side in enumerate((line.right, line.left)):
                place = 2 * number + which
                got = [tables[f"assetSide{part}"][place] for part in ("Sector", "Upper", "Lower", "Middle", "XOffset", "YOffset")]
                if side is None:
                    self.assertEqual(got, [NONE, NONE, NONE, NONE, 0, 0])
                else:
                    self.assertEqual(got, [
                        side.sector, *(NONE if each == "-" else textures.index(each) for each in (side.upper, side.lower, side.middle)),
                        side.x_offset, side.y_offset,
                    ])
        for number, sector in enumerate(scene.sectors):
            self.assertEqual(
                [tables[f"assetSector{part}"][number] for part in ("Floor", "Ceiling", "FloorFlat", "CeilingFlat", "Light", "Special", "Tag")],
                [
                    sector.floor * FIXED, sector.ceiling * FIXED, flats.index(sector.floor_flat),
                    flats.index(sector.ceiling_flat), sector.light, sector.special, sector.tag,
                ],
            )
            first, count = tables["assetSectorLineFirst"][number], tables["assetSectorLineCount"][number]
            around = [
                index for index, line in enumerate(scene.lines)
                if number in (line.right.sector, None if line.left is None else line.left.sector)
            ]
            self.assertEqual(tables["assetSectorLines"][first:first + count], around)
            points = [scene.vertices[v] for index in around for v in (scene.lines[index].v1, scene.lines[index].v2)]
            for axis, table in enumerate(("assetSectorCentreX", "assetSectorCentreY")):
                values = [point[axis] for point in points]
                self.assertEqual(tables[table][number], (min(values) + max(values)) * FIXED // 2)

    def test_wall_contrast_follows_the_axes(self):
        # Doom brightens walls that run north-south and darkens those that run east-west.
        scene = Scene(
            [(0, 0), (128, 0), (192, 64), (0, 64)], [Sector([[0, 1, 2, 3]], 0, 64, "FLOOR", "FLOOR")],
            {"WALL": Pattern(16)}, {"FLOOR": Pattern(32)}, start=(32, 32, 0),
        )
        tables = read_tables(emit_assets(Wad(scene.wad(), "axes.wad"), "E1M1")[0])
        directions = {
            (tables["assetLineDX"][line] != 0, tables["assetLineDY"][line] != 0): tables["assetLineContrast"][line]
            for line in range(4)
        }
        self.assertEqual(directions, {(True, False): 0, (True, True): 1, (False, True): 2})

    def test_points_are_found_through_the_nodes(self):
        scene = courtyard()
        tables = read_tables(emit_assets(Wad(scene.wad(), "courtyard.wad"), "E1M1")[0])
        found = set()
        for x in range(-340, 730, 37):
            for y in range(-230, 300, 31):
                wanted = scene.sector_at(x, y)
                if wanted is None:
                    continue
                node = tables["assetMapRoot"][0]
                while node < 0x8000:
                    dx = x * FIXED - tables["assetNodeX"][node]
                    dy = y * FIXED - tables["assetNodeY"][node]
                    behind = dy * tables["assetNodeDX"][node] >= dx * tables["assetNodeDY"][node]
                    node = tables["assetNodeChild"][2 * node + behind]
                sector = tables["assetSubsectorSector"][node - 0x8000]
                self.assertEqual(sector, wanted, (x, y))
                found.add(sector)
        self.assertEqual(found, {0, 1, 2, 3})

    def test_blocks_and_blind_sectors(self):
        scene = courtyard()
        scene.blind = {(0, 3), (3, 0), (2, 1)}
        tables = read_tables(emit_assets(Wad(scene.wad(), "courtyard.wad"), "E1M1")[0])
        wad = Wad(scene.wad(), "courtyard.wad")
        words = struct.unpack(f"<{wad.map('E1M1')['BLOCKMAP'].size // 2}H", wad.bytes(wad.map("E1M1")["BLOCKMAP"]))
        self.assertEqual((tables["assetMapBlockWidth"][0], tables["assetMapBlockHeight"][0]), words[2:4])
        for block in range(words[2] * words[3]):
            start = words[4 + block]
            first, count = tables["assetBlockFirst"][block], tables["assetBlockCount"][block]
            self.assertEqual((*tables["assetBlockLines"][first:first + count], NONE), words[start:start + count + 1])
            self.assertEqual(words[start], 0)  # every list starts with line 0, as in the original
        stride = tables["assetSectorStride"]
        blind = {
            (looker, target) for looker in range(4) for target in range(4)
            if tables["assetReject"][looker * (stride // 64)] >> target & 1
        }
        self.assertEqual(blind, scene.blind)

    def test_several_maps_share_one_numbering(self):
        first, second = courtyard(), courtyard(peopled=True)
        # One line more than a power of two in the first map must not disturb the second.
        wad = Wad(episode_wad([first, second]), "both.wad")
        source, metadata = emit_assets(wad, ["E1M1", "E1M2"])
        both = read_tables(source)
        alone = read_tables(emit_assets(wad, "E1M2")[0])
        self.assertEqual([each["name"] for each in metadata["maps"]], ["E1M1", "E1M2"])
        self.assertEqual(both["assetMapNumber"], [1, 2])
        lines, sectors = both["assetLineStride"], both["assetSectorStride"]
        self.assertGreaterEqual(lines, both["assetLineLimit"])
        self.assertEqual(lines & (lines - 1), 0)
        for number in range(len(second.lines)):
            self.assertEqual(both["assetLineX"][lines + number], alone["assetLineX"][number])
            self.assertEqual(both["assetLineFlags"][lines + number], alone["assetLineFlags"][number])
            for which in (0, 1):
                sector = alone["assetSideSector"][2 * number + which]
                self.assertEqual(
                    both["assetSideSector"][2 * (lines + number) + which], NONE if sector == NONE else sectors + sector
                )
        for number in range(len(second.sectors)):
            place = both["assetSectorLineFirst"][sectors + number]
            here = alone["assetSectorLineFirst"][number]
            count = alone["assetSectorLineCount"][number]
            self.assertEqual(
                both["assetSectorLines"][place:place + count],
                [lines + line for line in alone["assetSectorLines"][here:here + count]],
            )
        self.assertEqual(both["assetMapSpawnFirst"], [0, 1])
        self.assertEqual(both["assetMapSpawns"], [1, len(second.things) + 1])
        self.assertEqual(both["assetSpawnX"][1:], alone["assetSpawnX"])
        self.assertEqual(both["assetMapTriangleFirst"], [0, both["assetMapTriangles"][0]])

    def test_switches_bring_their_other_face(self):
        scene = gallery()
        scene.textures["SW1STRTN"], scene.textures["SW2STRTN"] = Pattern(7), Pattern(8)
        scene.textures["SW1BRCOM"], scene.textures["SW2BRCOM"] = Pattern(9), Pattern(10)
        scene.lines[0].right.middle, scene.lines[1].right.middle = "SW1STRTN", "SW2BRCOM"
        source, metadata = emit_assets(Wad(scene.wad(), "switch.wad"), "E1M1")
        tables, names = read_tables(source), metadata["texture_names"]
        for off, on in (("SW1STRTN", "SW2STRTN"), ("SW1BRCOM", "SW2BRCOM")):
            self.assertEqual(tables["assetSwitchOther"][names.index(off)], names.index(on))
            self.assertEqual(tables["assetSwitchOther"][names.index(on)], names.index(off))
        order = tables["assetSwitchOrder"]
        self.assertEqual(order[names.index("WALL")], NONE)
        self.assertLess(order[names.index("SW1BRCOM")], order[names.index("SW2BRCOM")])
        self.assertLess(order[names.index("SW2BRCOM")], order[names.index("SW1STRTN")])


class ThingTableTests(unittest.TestCase):
    def spawns(self, things: list[Thing]) -> tuple[list[tuple], dict]:
        scene = courtyard()
        scene.things = things
        source, metadata = emit_assets(Wad(scene.wad(), "things.wad"), "E1M1")
        tables = read_tables(source)
        parts = [tables[f"assetSpawn{part}"] for part in ("X", "Y", "Angle", "Type", "Options")]
        return [(x // FIXED, y // FIXED, angle, doom_info.TYPES[kind].name, options) for x, y, angle, kind, options in zip(*parts)], metadata

    def test_only_what_single_player_games_have(self):
        found, metadata = self.spawns([
            Thing(10, 20, 90, 3001, 7), Thing(11, 21, 225, 2035, 4), Thing(12, 22, 0, 3004, 1 | 8),
            Thing(13, 23, 0, 3004, 7 | 16),  # multiplayer only
            Thing(14, 24, 0, 2), Thing(15, 25, 0, 11),  # other players' starts
            Thing(16, 26, 0, 3004, 8),  # on no skill level
        ])
        self.assertEqual(found, [
            (-100, -50, 0, "PLAYER", 7), (10, 20, 0x40000000, "TROOP", 7),
            (11, 21, 0xA0000000 - (1 << 32), "BARREL", 4), (12, 22, 0, "POSSESSED", 9),
        ])
        types = metadata["maps"][0]["object_types"]
        self.assertIn("TROOPSHOT", types)  # what an imp throws
        self.assertIn("CLIP", types)  # what a zombie drops
        self.assertNotIn("SHOTGUY", types)
        self.assertNotIn("TFOG", types)  # no teleporter in this map

    def test_unknown_things_and_missing_starts_are_errors(self):
        with self.assertRaisesRegex(WadError, r"unknown type 4711 at \(1, 2\)"):
            self.spawns([Thing(1, 2, 0, 4711)])
        wad = Wad(courtyard().wad(), "start.wad")
        with self.assertRaisesRegex(WadError, "no player-one start"):
            emit_assets(replaced(wad, THINGS=struct.pack("<hhHHH", 0, 0, 0, 3004, 7)), "E1M1")

    def test_spawn_angles_round_like_the_original(self):
        self.assertEqual(
            [spawn_angle(angle) for angle in (0, 44, 45, 89, 90, 134, 135, 179, 180, 359, 360)],
            [0, 0, 0x20000000, 0x20000000, 0x40000000, 0x40000000, 0x60000000, 0x60000000, 0x80000000, 0xE0000000, 0],
        )

    def test_states_know_their_pictures(self):
        scene = courtyard()
        scene.things = [Thing(10, 20, 0, 3004)]
        source, metadata = emit_assets(Wad(scene.wad(), "zombie.wad"), "E1M1")
        tables, names = read_tables(source), metadata["sprite_names"]
        self.assertEqual(tables["assetStateNext"][tables["S_POSS_STND"]], tables["S_POSS_STND2"])
        self.assertEqual(tables["assetStateAction"][tables["S_POSS_STND"]], tables["A_LOOK"])
        frame = tables["assetStateFrame"][tables["S_POSS_STND"]]
        self.assertEqual(tables["assetFrameRotates"][frame], 1)
        self.assertEqual(
            [names[sprite] for sprite in tables["assetFrameSprite"][8 * frame:8 * frame + 8]],
            ["POSSA1", "POSSA2A8", "POSSA3A7", "POSSA4A6", "POSSA5", "POSSA4A6", "POSSA3A7", "POSSA2A8"],
        )
        self.assertEqual(tables["assetFrameFlip"][8 * frame:8 * frame + 8], [0, 0, 0, 0, 0, 1, 1, 1])
        dead = tables["assetStateFrame"][tables["S_POSS_DIE5"]]
        self.assertEqual(tables["assetFrameRotates"][dead], 0)
        # Nothing here can turn into an imp, so its pictures stay out.
        self.assertEqual(tables["assetStateFrame"][tables["S_TROO_STND"]], NONE)


class ImageTests(unittest.TestCase):
    def test_sky_and_animations_keep_the_order_of_the_wad(self):
        scene = moving_pictures()
        source, metadata = emit_assets(Wad(scene.wad(), "pictures.wad"), "E1M1")
        tables = read_tables(source)
        self.assertEqual(metadata["skies"], [SKY_TEXTURE])
        self.assertEqual(tables["assetMapSky"], [metadata["texture_names"].index(SKY_TEXTURE)])
        self.assertEqual(
            [(group["start"], group["basepic"], group["numpics"], group["speed"]) for group in metadata["texture_animations"]],
            [("SLADRIP1", 5, 3, 8), ("BLODRIP1", 0, 4, 8)],
        )
        self.assertEqual([group["start"] for group in metadata["flat_animations"]], ["NUKAGE1"])
        # An animation that the map does not use stays out, and so does an unused frame's group.
        self.assertEqual(tables["assetTextureAnimationCount"][metadata["texture_names"].index("WALL")], 0)
        flat = metadata["flat_names"].index("NUKAGE2")
        offset, count = tables["assetFlatAnimationOffset"][flat], tables["assetFlatAnimationCount"][flat]
        self.assertEqual(
            [metadata["flat_names"][each] for each in tables["assetFlatAnimationFrames"][offset:offset + count]],
            ["NUKAGE1", "NUKAGE2", "NUKAGE3"],
        )

    def test_each_episode_has_its_sky(self):
        scene = courtyard()
        data = scene.wad().replace(b"E1M1", b"E2M1").replace(name("SKY1"), name("SKY2"))
        self.assertEqual(emit_assets(Wad(data, "two.wad"), "E2M1")[1]["skies"], ["SKY2"])

    def test_composes_textures_from_patches(self):
        # Two overlapping patches: the later one wins, what sticks out below is cut
        # off, and a column with nothing in it stays transparent.
        first = patch([[(0, bytes((1, 2, 3)))], [(1, bytes((4, 5)))]], 3)
        second = patch([[(0, bytes((6, 7)))], [], [(1, bytes((8,)))]], 2)
        entries = [
            struct.pack("<8sihhih", name(texture), 0, width, 3, 0, 2)
            + struct.pack("<hhhhh", 0, rise, 0, 1, 0) + struct.pack("<hhhhh", 1, fall, 1, 1, 0)
            for texture, width, rise, fall in (("LOWERED", 4, 0, 2), ("RAISED", 5, -1, -1))
        ]
        wad = Wad(build_wad([
            ("ONE", first), ("TWO", second), ("PNAMES", struct.pack("<i", 2) + name("ONE") + name("TWO")),
            ("TEXTURE1", struct.pack("<iII", 2, 12, 12 + len(entries[0])) + b"".join(entries)),
        ]), "patches.wad")
        lowered, raised = compile_textures(wad, {"LOWERED", "RAISED"})
        self.assertEqual((lowered.width, lowered.height), (4, 3))
        # The original ignores how high a patch is placed where it is the only one,
        # which are the first and the last column here.
        self.assertEqual(list(lowered.pixels), [1, 0, 0, 0, 2, 4, 0, 8, 3, 6, 0, 0])
        self.assertEqual(list(lowered.opaque), [1, 0, 0, 0, 1, 1, 0, 1, 1, 1, 0, 0])
        # What starts above the texture loses its end, not its beginning, where
        # there are others; and of five columns only four are ever seen.
        self.assertEqual((raised.width, raised.height), (4, 3))
        self.assertEqual(list(raised.pixels), [1, 6, 0, 0, 2, 5, 0, 8, 3, 0, 0, 0])
        self.assertEqual(list(raised.opaque), [1, 1, 0, 0, 1, 1, 0, 1, 1, 0, 0, 0])
        with self.assertRaisesRegex(WadError, "is missing: OTHER"):
            compile_textures(wad, {"OTHER"})

    def test_sprites_keep_colour_zero_apart_from_transparency(self):
        art = patch([[(0, bytes((0, 9)))], [(1, bytes((0,)))]], 2, left=3, top=-4)
        sprite = compile_sprites(Wad(build_wad([("S_START", b""), ("ZEROA0", art), ("S_END", b"")]), "s.wad"), {"ZEROA0"})[0]
        self.assertEqual((sprite.width, sprite.height, sprite.left_offset, sprite.top_offset), (2, 2, 3, -4))
        self.assertEqual((sprite.pixels, sprite.opaque), (bytes((0, 0, 9, 0)), bytes((1, 0, 1, 1))))

    def test_rejects_invalid_sprite_rotation_frames(self):
        for order in (
            ["POSSA0", "POSSA1"], ["POSSA1", "POSSA2A8", "POSSA0"], ["POSSA1", "POSSA1"], ["POSSA1", "POSSA2A8"],
            ["POSSA0A1"], ["POSSA9"], ["POSSA1B"],
        ):
            with self.subTest(order=order), self.assertRaises(WadError):
                resolve_sprite_frame(order, "POSS", "A")
        plain = resolve_sprite_frame(["STIMA0"], "STIM", "A")
        self.assertEqual((plain.names, plain.flips, plain.rotating), (("STIMA0",) * 8, (False,) * 8, False))
        self.assertIsNone(resolve_sprite_frame(["SOULA0"], "STIM", "A"))

    def test_numbers_have_to_fit_the_type_of_their_table(self):
        for values, kind in (([0, 65535], "uint[16]"), ([-128, 127], "int[8]"), ([], "uint[8]"), ([2 ** 64 - 1], "uint[64]")):
            self.assertEqual(read_tables(silq_array("table", values, kind))["table"], values)
        for values, kind in (([65536], "uint[16]"), ([-1], "uint[16]"), ([0, 128], "int[8]"), ([-129, 0], "int[8]")):
            with self.subTest(values=values, kind=kind), self.assertRaisesRegex(WadError, "table has numbers .* do not fit"):
                silq_array("table", values, kind)

    def test_packing_is_lossless(self):
        flat = bytes((x * 7 + y * 13) % 256 for y in range(64) for x in range(64))
        packed = pack_flat(flat)
        self.assertEqual(len(packed), 512)
        self.assertEqual(bytes(word >> 8 * byte & 255 for word in packed for byte in range(8)), flat)
        opaque = bytes((index * 7) % 2 for index in range(130))
        bits = bytes(word >> bit & 1 for word in pack_texture_opacity(opaque) for bit in range(64))
        self.assertEqual((bits[:130], bits[130:]), (opaque, bytes(62)))
        with self.assertRaises(ValueError):
            pack_texture_opacity(b"\x02")

    def test_flats_are_complete(self):
        wad = replaced(Wad(gallery().wad(), "gallery.wad"), FLOOR=bytes(4095))
        with self.assertRaisesRegex(WadError, "flat FLOOR.*expected 4096"):
            compile_flats(wad, {"FLOOR"})

    def test_pictures(self):
        art = screen_art()
        there = {lump: each for lump, each in art.items() if lump != "STKEYS4"}
        source, metadata = emit_assets(Wad(episode_wad([gallery()], pictures=there), "pictures.wad"), "E1M1")
        tables = read_tables(source)
        self.assertEqual(metadata["missing_pictures"], ["STKEYS4"])
        for number, lump in enumerate(doom_screens.pictures(1)):
            self.assertEqual(tables[f"PIC_{lump}"], number)
            size = [tables[f"assetPicture{part}"][number] for part in ("Width", "Height", "LeftOffset", "TopOffset")]
            if lump == "STKEYS4":
                self.assertEqual(size, [0, 0, 0, 0])
                continue
            pattern = art[lump].pattern
            self.assertEqual(size, [pattern.width, pattern.height, art[lump].left, art[lump].top])
            words = tables["assetPicturePacked"][tables["assetPicturePackedOffset"][number]:][:(pattern.width * pattern.height + 7) // 8]
            pixels = b"".join(word.to_bytes(8, "little") for word in words)
            opacity = tables["assetPictureOpaquePacked"][tables["assetPictureOpaqueOffset"][number]:]
            for place in range(pattern.width * pattern.height):
                v, u = divmod(place, pattern.width)
                self.assertEqual(opacity[place // 64] >> place % 64 & 1, pattern.opaque(u, v))
                if pattern.opaque(u, v):
                    self.assertEqual(pixels[place], pattern.at(u, v))
    def test_grayscale_palette(self):
        tables = read_tables(emit_assets(Wad(gallery().wad(), "gallery.wad"), "E1M1")[0])
        palettes = [make_palette(number) for number in range(14)]
        self.assertEqual(bytes(tables["assetPalettes"]), b"".join(palettes))
        self.assertEqual(bytes(tables["assetGrayscales"]), b"".join(map(grayscale_palette, palettes)))
        # Without the others, the first palette has to do for everything.
        single = replaced(Wad(gallery().wad(), "gallery.wad"), PLAYPAL=palettes[0])
        self.assertEqual(bytes(read_tables(emit_assets(single, "E1M1")[0])["assetPalettes"]), palettes[0] * 14)
        self.assertEqual(grayscale_palette(bytes((255, 0, 0, 0, 255, 0, 0, 0, 255))), bytes((76, 150, 29)))
        with self.assertRaises(WadError):
            grayscale_palette(b"\x00\x00")


class ScreenTableTests(unittest.TestCase):
    """What there is around the levels: texts, menus, the way from level to level, demos."""

    def tables(self, episode: int, numbers: list[int], **extra: bytes) -> tuple[dict, dict]:
        wad = episode_wad(
            [gallery()] * len(numbers), numbers=numbers, episode=episode, pictures=screen_art(episode),
            extra_flats=screen_flats(episode), extra=extra,
        )
        source, metadata = emit_assets(Wad(wad, "around.wad"), [f"E{episode}M{number}" for number in numbers])
        return read_tables(source), metadata

    def test_texts(self):
        tables, _ = self.tables(3, [1])
        texts = [*doom_info.MESSAGES, *doom_screens.texts(3)]
        self.assertEqual(len(tables["assetTextLine"]), len(texts))
        for number, (key, text) in enumerate(texts):
            first = tables["assetTextLine"][number]
            lines = []
            for line in range(first, first + tables["assetTextLines"][number]):
                codes = tables["assetText"][tables["assetLineFirst"][line]:][:tables["assetLineLength"][line]]
                lines.append("".join(" " if code == 255 else chr(code + 33) for code in codes))
            self.assertEqual("\n".join(lines), text.upper())
            if number >= len(doom_info.MESSAGES):
                self.assertEqual(tables[f"TEXT_{key}"], number)

    def test_menus(self):
        tables, _ = self.tables(1, [1])
        menus = doom_screens.menus(False)
        names = [menu.name for menu in menus]
        for number, menu in enumerate(menus):
            self.assertEqual(tables[f"MENU_{menu.name}"], number)
            self.assertEqual(
                [tables[f"assetMenu{part}"][number] for part in ("X", "Y", "Start", "Previous")],
                [menu.x, menu.y, menu.start, names.index(menu.previous) if menu.previous else -1],
            )
            self.assertEqual(tables["assetMenuItems"][number], len(menu.items))
            for place, item in enumerate(menu.items, tables["assetMenuFirst"][number]):
                self.assertEqual(
                    [tables[f"assetItem{part}"][place] for part in ("Picture", "Action", "Slider", "Key")],
                    [
                        tables[f"PIC_{item.picture}"] if item.picture else -1,
                        tables[f"DO_{item.action.upper()}"] if item.action else 0, int(item.slider), item.key,
                    ],
                )

    def test_from_level_to_level(self):
        tables, _ = self.tables(2, [1, 2, 6, 9])
        # By number: the place of a map among the embedded ones (0 if it is not there), and what comes after it.
        self.assertEqual(tables["assetMapOfNumber"], [0, 0, 1, 0, 0, 0, 2, 0, 0, 3])
        self.assertEqual(tables["assetMapAfter"], [NONE, 2, 3, 4, 5, 6, 7, 8, 9, 6])
        self.assertEqual(tables["assetParTime"], [0, 90, 90, 90, 120, 90, 360, 240, 30, 170])
        self.assertEqual((tables["assetSpotX"][8], tables["assetSpotY"][8]), (235, 158))
        first = [tables[f"PIC_WIA1{number:02d}00"] for number in (0, 1, 2, 3, 4, 5, 6, 7, 4)]
        self.assertEqual(tables["assetMotionFirst"], first)
        self.assertEqual(tables["assetMotionLevel"], [1, 2, 3, 4, 5, 6, 7, 8, 8])
        self.assertEqual(
            [tables[name] for name in ("PIC_LEVELS", "PIC_BETWEEN", "PIC_ENDING")],
            [tables[name] for name in ("PIC_WILV10", "PIC_WIMAP1", "PIC_VICTORY2")],
        )
        flats = self.tables(2, [1])[1]["flat_names"]
        self.assertEqual([flats[tables["FLAT_ENDING"]], flats[tables["FLAT_BORDER"]]], ["SFLR6_1", "FLOOR7_2"])

    def test_demos(self):
        commands = [(50, -40, -1280, 1), (-25, 24, 640, 0x3E), (0, 0, 0, 0)]
        good = demo(4, 1, 2, commands)
        tables, metadata = self.tables(1, [1, 2], DEMO1=good, DEMO2=demo(5, 1, 7, commands), DEMO3=b"\x6d\x01", DEMO4=b"\x68" + good[1:])
        self.assertEqual(metadata["demos"], [3, None, None, None])
        self.assertEqual(tables["assetDemoMap"], [1, -1, -1, -1])
        self.assertEqual((tables["assetDemoSkill"][0], tables["assetDemoTics"], tables["assetDemoFirst"]), (4, [3, 0, 0, 0], [0, 3, 3, 3]))
        read = [struct.unpack("<bbbB", word.to_bytes(4, "little")) for word in tables["assetDemoCommands"]]
        self.assertEqual(read, [(50, -40, -5, 1), (-25, 24, 2, 0x3E), (0, 0, 0, 0)])


class SoundTests(unittest.TestCase):
    def test_what_can_be_played(self):
        samples = bytes(range(100, 140))
        self.assertEqual(sounds.decode(sound_lump(samples)), samples)
        # At twice the rate two samples become one; at a lower one some come twice.
        self.assertEqual(sounds.decode(sound_lump(samples, 22050)), bytes(range(100, 140, 2)))
        slow = sounds.decode(sound_lump(samples, 8000))
        self.assertEqual((len(slow), slow[:6]), (40 * 11025 // 8000, bytes((100, 100, 101, 102, 102, 103))))
        good = sound_lump(samples)
        for bad in (b"", good[:7], b"\x02" + good[1:], sound_lump(samples, length=48), sound_lump(samples, length=len(good) - 7)):
            self.assertEqual(sounds.decode(bad), b"")

    def test_tables(self):
        scene = courtyard()
        scene.things = [Thing(10, 20, 0, 3004)]
        lumps = {"DSPISTOL": sound_lump(bytes(range(90))), "DSPOSIT2": sound_lump(bytes(range(50, 153))), "DSCYBSIT": sound_lump(bytes(99))}
        source, metadata = emit_assets(Wad(episode_wad([scene], extra=lumps), "sounds.wad"), "E1M1")
        tables = read_tables(source)
        self.assertEqual(metadata["sounds"], 2)  # no cyberdemon in this map
        packed = struct.pack(f"<{len(tables['assetSoundPacked'])}Q", *tables["assetSoundPacked"])
        for name, wanted in (("PISTOL", bytes(range(90))), ("POSIT2", bytes(range(50, 153))), ("CYBSIT", b""), ("SHOTGN", b"")):
            number = tables[f"SFX_{name}"]
            first, length = tables["assetSoundFirst"][number], tables["assetSoundLength"][number]
            self.assertEqual(packed[first:first + length], wanted)
        self.assertIn("shotgn", metadata["missing_sounds"])
        self.assertEqual(tables["assetSoundPriority"][tables["SFX_SAWIDL"]], 118)

    def test_every_sound_that_the_port_starts_is_embedded(self):
        started = set(re.findall(r"SFX_([A-Z0-9]+)", "".join(path.read_text() for path in Path("src").glob("*.slq")))) - {"NONE"}
        self.assertGreater(len(started), 40)
        kinds = {kind.name for kind in doom_info.TYPES if doom_info.TYPES.index(kind) in doom_info.TYPE_OF_THING.values()}
        everything = sounds.audible(doom_info.companions(kinds, set(range(8))), set(range(8)))
        self.assertEqual({name.lower() for name in started} - everything, set())


SINE_DIGEST = "a2a1181edd988c7f3f8220c8ffa82801d7c3bbf7ca9564551e90d877728a2ebb"


class TableTests(unittest.TestCase):
    """Tables of the original that are computed here instead of copied."""

    def digest(self, values: list[int], kind: str) -> str:
        return hashlib.sha256(struct.pack(f"<{len(values)}{kind}", *values)).hexdigest()

    def test_tangent_angles(self):
        table = tangent_angle_table()
        self.assertEqual(self.digest(table, "I"), "ba4346ce3ac3dcb24c460bcf0ed98d3f8351203ca3bcc1dec1cb822f9dee7e11")
        self.assertEqual([table[index] for index in (0, 512, 1024, 2048)], [0, 0x09FB3860, 0x12E40520, 0x20000000])

    def test_sines(self):
        table = fine_sine()
        self.assertEqual(self.digest(table, "i"), SINE_DIGEST)
        self.assertEqual([table[index] for index in (0, 1, 2047, 2048, 4096, 8191)], [25, 75, 65535, 65535, -25, -25])


class FileTests(unittest.TestCase):
    def test_raw_embedding_is_an_exact_round_trip(self):
        data = gallery().wad()
        source = emit_raw(Wad(data, "gallery.wad"), 256)
        chunks = re.findall(r"def rawWadChunk\d+\(\):!uint\[8\]\[\] \{\s*return \(\[(.*?)\]", source, re.S)
        self.assertEqual(bytes(int(value) for chunk in chunks for value in re.findall(r"\d+", chunk)), data)
        self.assertIn(f"def rawWadSize():!ℕ ⇒ {len(data)};", source)

    def test_command_line(self):
        wad = Wad(episode_wad([courtyard(), courtyard(peopled=True)]), "both.wad")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "doom1.wad").write_bytes(wad.data)
            output, raw = root / "assets.slq", root / "raw.slq"
            self.assertEqual(main([str(root / "doom1.wad"), "--output", str(output), "--raw-output", str(raw)]), 0)
            manifest = json.loads(output.with_suffix(".json").read_text())
            self.assertEqual((manifest["sha256"], manifest["wad_size"]), (wad.sha256, len(wad.data)))
            self.assertEqual([each["name"] for each in manifest["maps"]], ["E1M1"])
            self.assertTrue(raw.is_file())
            self.assertEqual(main([str(root / "doom1.wad"), "--output", str(output), "--episode", "1"]), 0)
            manifest = json.loads(output.with_suffix(".json").read_text())
            self.assertEqual([each["name"] for each in manifest["maps"]], ["E1M1", "E1M2"])
            self.assertEqual(main([str(root / "doom1.wad"), "--output", str(output), "--map", "E1M7"]), 2)

    def test_malformed_inputs(self):
        data = gallery().wad()
        for bad in (b"", b"NOPE" + bytes(20), data[:8] + b"\xff\xff\xff\xff" + data[12:]):
            with self.subTest(size=len(bad)), self.assertRaises(WadError):
                Wad(bad, "bad.wad")
        wad = Wad(data, "gallery.wad")
        for change, message in (
            ({"NODES": b""}, None), ({"SEGS": b""}, "node builder"), ({"BLOCKMAP": b""}, "no usable BLOCKMAP"),
            ({"SIDEDEFS": bytes(29)}, "not a multiple of 30"), ({"SECTORS": b""}, "invalid sector"),
            ({"COLORMAP": bytes(256)}, "fewer than 32"), ({"PLAYPAL": bytes(767)}, "complete first palette"),
        ):
            if message is not None:
                with self.subTest(change=list(change)), self.assertRaisesRegex(WadError, message):
                    emit_assets(replaced(wad, **change), "E1M1")

    def test_optional_real_wad(self):
        path = os.environ.get("DOOM1_WAD")
        if not path:
            self.skipTest("set DOOM1_WAD to validate a real shareware WAD")
        wad = Wad(Path(path).read_bytes(), path)
        markers = [f"E1M{number}" for number in range(1, 10)]
        source, metadata = emit_assets(wad, markers)
        self.assertEqual(metadata["game"], "shareware")
        self.assertEqual([each["linedefs"] for each in metadata["maps"]], [475, 1033, 1026, 830, 825, 1352, 958, 333, 653])
        self.assertEqual([each["sectors"] for each in metadata["maps"]], [85, 200, 177, 139, 143, 250, 170, 74, 147])
        self.assertEqual(
            [metadata[kind] for kind in ("textures", "flats", "sprites", "frames", "colormaps")], [117, 53, 401, 215, 34]
        )
        # S_LIGHTDONE lasts no time and names a frame that does not exist.
        self.assertEqual(metadata["missing_frames"], ["SHTGE"])
        self.assertEqual(metadata["skies"], ["SKY1"])
        self.assertEqual(metadata["missing_pictures"], ["M_EPI4"])  # of The Ultimate Doom
        self.assertEqual(metadata["demos"], [5026, 3836, 2134, None])
        self.assertEqual((metadata["sounds"], metadata["missing_sounds"]), (53, []))


if __name__ == "__main__":
    unittest.main()
