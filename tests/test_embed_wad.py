# SPDX-License-Identifier: GPL-2.0-or-later
"""The asset generator: its tables against the synthetic maps they come from."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import struct
import tempfile
import unittest
import zlib

from tests import reference
from tests.map_fixtures import (
    NO_TEXTURE, SKY_TEXTURE, Pattern, Scene, Thing, cell, courtyard, game_wad, gallery, grating, mosaic, moving_pictures, niches, patchwork,
)
from tests.screen_fixtures import demo, screen_art, screen_flats
from tests.sound_fixtures import songs, sound_lump, sounds as made_up_sounds
from tests.wad_fixtures import build_wad, make_palette, name, read_tables
from tools import doom_info, doom_screens, sounds
from tools.embed_wad import (
    Patch, Wad, WadError, compile_flats, compile_pictures, compile_sprites, compile_textures, decode_patch, drawn_tables, emit_assets, emit_raw,
    main, pack_bits, pack_bytes, places_of, resolve_sprite_frame, tangent_angle_table,
)
from tools.doom_screens import DOOM_2
from tools.wad import Lump, merged
from tools.level import fine_sine, fine_tangent, gamma_table, marker_of, place_of, spawn_angle
from tools.tables import packed, packed_list, silq_array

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
        self.assertEqual((metadata["format"], metadata["players"]), (20, 1))
        self.assertEqual(metadata["maps"][0]["linedefs"], len(scene.lines))
        textures, flats = metadata["texture_names"], metadata["flat_names"]
        self.assertEqual(textures, sorted(scene.textures))
        self.assertEqual(flats, sorted(scene.flats))
        self.assertEqual(tables["assetMapLines"], [len(scene.lines)])
        self.assertEqual(tables["assetMapSectors"], [len(scene.sectors)])
        for number, line in enumerate(scene.lines):
            (ax, ay), (bx, by) = scene.vertices[line.v1], scene.vertices[line.v2]
            self.assertEqual(
                [tables[f"line{part}"][number] for part in ("X", "Y", "DX", "DY", "Flags", "Special", "Tag")],
                [ax, ay, bx - ax, by - ay, line.flags, line.special, line.tag],
            )
            for which, side in enumerate((line.right, line.left)):
                got = [tables[f"side{part}"][2 * number + which] for part in ("Sector", "Upper", "Lower", "Middle")]
                got += [tables[f"{('right', 'left')[which]}{axis}"][number] for axis in "XY"]
                if side is None:
                    self.assertEqual(got, [NONE, NONE, NONE, NONE, 0, 0])
                else:
                    self.assertEqual(got, [
                        side.sector, *(NONE if each == "-" else textures.index(each) for each in (side.upper, side.lower, side.middle)),
                        side.x_offset, side.y_offset,
                    ])
        for number, sector in enumerate(scene.sectors):
            self.assertEqual(
                [tables[f"sector{part}"][number] for part in ("Floor", "Ceiling", "FloorFlat", "CeilingFlat", "Light", "Special", "Tag")],
                [
                    sector.floor, sector.ceiling, flats.index(sector.floor_flat), flats.index(sector.ceiling_flat),
                    sector.light, sector.special, sector.tag,
                ],
            )
            first, count = tables["assetSectorLines"][number], tables["sectorLineCount"][number]
            around = [
                index for index, line in enumerate(scene.lines)
                if number in (line.right.sector, None if line.left is None else line.left.sector)
            ]
            self.assertEqual(tables["listedLines"][first:first + count], around)
            points = [scene.vertices[v] for index in around for v in (scene.lines[index].v1, scene.lines[index].v2)]
            for axis, table in enumerate(("sectorCentreX", "sectorCentreY")):
                values = [point[axis] for point in points]
                self.assertEqual(tables[table][number], (min(values) + max(values)) * FIXED // 2)

    def test_what_stands_for_no_texture(self):
        plain, marked = gallery(), gallery()
        for number, line in enumerate(marked.lines):
            for side in (line.right, line.left):
                for part in ("upper", "lower", "middle"):
                    if side is not None and getattr(side, part) == "-":
                        setattr(side, part, (NO_TEXTURE, "-NOTHING", "-")[number % 3])
        self.assertIn(NO_TEXTURE, {line.right.upper for line in marked.lines})
        here, there = (emit_assets(Wad(scene.wad(), "gallery.wad"), "E1M1") for scene in (plain, marked))
        self.assertEqual(read_tables(here[0]), read_tables(there[0]))
        self.assertEqual(here[1]["texture_names"], there[1]["texture_names"])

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
                while node >= 0:
                    dx, dy = x - tables["nodeX"][node], y - tables["nodeY"][node]
                    behind = dy * tables["nodeDX"][node] >= dx * tables["nodeDY"][node]
                    node = tables["nodeLeft" if behind else "nodeRight"][node]
                sector = tables["subsectorSector"][-1 - node]
                self.assertEqual(sector, wanted, (x, y))
                found.add(sector)
        self.assertEqual(found, {0, 1, 2, 3})

    def test_segs_and_boxes(self):
        scene = gallery()
        wad = Wad(scene.wad(), "gallery.wad")
        lumps = {lump: wad.bytes(place) for lump, place in wad.map("E1M1").items()}
        tables = read_tables(emit_assets(wad, "E1M1")[0])
        vertices, segs = [*struct.iter_unpack("<hh", lumps["VERTEXES"])], [*struct.iter_unpack("<HHHHHH", lumps["SEGS"])]
        self.assertGreater(len(segs), len(scene.lines))
        for number, (v1, v2, angle, line, side, offset) in enumerate(segs):
            self.assertEqual(
                [tables[f"seg{part}"][number] for part in ("X1", "Y1", "X2", "Y2", "Angle", "Offset", "Side")],
                [*vertices[v1], *vertices[v2], angle, offset, 2 * line + side],
            )
        subsectors = [*struct.iter_unpack("<HH", lumps["SSECTORS"])]
        self.assertEqual([*zip(tables["subsectorSegCount"], tables["subsectorSegs"])], subsectors)
        nodes = [*struct.iter_unpack("<hhhhhhhhhhhhHH", lumps["NODES"])]
        boxes = [*zip(*(tables[f"box{part}"] for part in ("Top", "Bottom", "Left", "Right")))]
        self.assertEqual(boxes, [box for node in nodes for box in (node[4:8], node[8:12])])

    def test_blocks_and_blind_sectors(self):
        scene = courtyard()
        scene.blind = {(0, 3), (3, 0), (2, 1)}
        tables = read_tables(emit_assets(Wad(scene.wad(), "courtyard.wad"), "E1M1")[0])
        wad = Wad(scene.wad(), "courtyard.wad")
        words = struct.unpack(f"<{wad.map('E1M1')['BLOCKMAP'].size // 2}H", wad.bytes(wad.map("E1M1")["BLOCKMAP"]))
        self.assertEqual((tables["assetMapBlockWidth"][0], tables["assetMapBlockHeight"][0]), words[2:4])
        for block in range(words[2] * words[3]):
            start = words[4 + block]
            first, count = tables["blockLines"][block], tables["blockLineCount"][block]
            self.assertEqual((*tables["listedLines"][first:first + count], NONE), words[start:start + count + 1])
            self.assertEqual(words[start], 0)  # every list starts with line 0, as in the original
        (rejected,) = tables["assetReject"]
        self.assertEqual({(place // 4, place % 4) for place in range(64) if rejected >> place & 1}, scene.blind)

    def test_several_maps_share_one_numbering(self):
        first, second = courtyard(), courtyard(peopled=True)
        wad = Wad(game_wad([first, second]), "both.wad")
        source, metadata = emit_assets(wad, ["E1M1", "E1M2"])
        both = read_tables(source)
        alone = read_tables(emit_assets(wad, "E1M2")[0])
        self.assertEqual([each["name"] for each in metadata["maps"]], ["E1M1", "E1M2"])
        self.assertEqual(both["assetMapNumber"], [1, 2])
        lines, sectors = len(first.lines), len(first.sectors)
        self.assertEqual((both["assetMapLineFirst"], both["assetMapSectorFirst"]), ([0, lines], [0, sectors]))
        for places, most in (("assetLinePlaces", "assetLineLimit"), ("assetSectorPlaces", "assetSectorLimit")):
            self.assertGreaterEqual(both[places], both[most])
            self.assertEqual(both[places] & both[places] - 1, 0)
        self.assertEqual(both["lineX"][lines:], alone["lineX"])
        self.assertEqual(both["lineFlags"][lines:], alone["lineFlags"])
        self.assertEqual(
            both["sideSector"][2 * lines:], [NONE if sector == NONE else sectors + sector for sector in alone["sideSector"]],
        )
        for first_line, count, numbers in (
            ("assetSectorLines", "sectorLineCount", range(len(second.sectors))),
            ("blockLines", "blockLineCount", range(len(alone["assetBlock"]))),
        ):
            for number in numbers:
                here, there = alone[first_line][number], both[first_line][number - len(numbers)]
                self.assertEqual(
                    both["listedLines"][there:there + alone[count][number]],
                    [lines + line for line in alone["listedLines"][here:here + alone[count][number]]],
                )
        # Subsectors are numbered from -1 down.
        nodes, subsectors = (len(both[name]) - len(alone[name]) for name in ("assetNodePlace", "assetSubsector"))
        for side in ("nodeRight", "nodeLeft"):
            self.assertEqual(both[side][nodes:], [child + nodes if child >= 0 else child - subsectors for child in alone[side]])
        self.assertEqual(both["assetMapRoot"][1], alone["assetMapRoot"][0] + nodes)
        self.assertEqual(both["assetNodeBox"][2 * nodes:], alone["assetNodeBox"])
        segs = len(both["segSide"]) - len(alone["segSide"])
        self.assertEqual(both["subsectorSegs"][subsectors:], [segs + first for first in alone["subsectorSegs"]])
        self.assertEqual(both["segSide"][segs:], [2 * lines + side for side in alone["segSide"]])
        self.assertEqual(both["assetReject"][both["assetMapRejectFirst"][1]:], alone["assetReject"])
        self.assertEqual(both["assetMapSpawnFirst"], [0, 1])
        self.assertEqual(both["assetMapSpawns"], [1, len(second.things) + 1])
        self.assertEqual(both["spawnX"][1:], alone["spawnX"])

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
    def spawns(self, things: list[Thing], players: int = 1) -> tuple[list[tuple], dict]:
        scene = courtyard()
        scene.things = things
        source, metadata = emit_assets(Wad(scene.wad(), "things.wad"), "E1M1", players=players)
        self.tables = tables = read_tables(source)
        parts = [tables[f"spawn{part}"] for part in ("X", "Y", "Octant", "Type", "Options")]
        return [(x, y, octant, doom_info.TYPES[kind].name, options) for x, y, octant, kind, options in zip(*parts)], metadata

    def test_only_what_single_player_games_have(self):
        found, metadata = self.spawns([
            Thing(10, 20, 90, 3001, 7), Thing(11, 21, 225, 2035, 4), Thing(12, 22, 0, 3004, 1 | 8),
            Thing(13, 23, 0, 3004, 7 | 16),  # multiplayer only
            Thing(14, 24, 0, 2), Thing(15, 25, 0, 11),  # other players' starts
            Thing(16, 26, 0, 3004, 8),  # on no skill level
        ])
        self.assertEqual(found, [
            (-100, -50, 0, "PLAYER", 7), (10, 20, 2, "TROOP", 7), (11, 21, 5, "BARREL", 4), (12, 22, 0, "POSSESSED", 9),
        ])
        types = metadata["maps"][0]["object_types"]
        self.assertIn("TROOPSHOT", types)  # what an imp throws
        self.assertIn("CLIP", types)  # what a zombie drops
        self.assertNotIn("SHOTGUY", types)
        self.assertIn("TFOG", types)  # when somebody comes back on the highest skill level

    def test_where_several_players_start(self):
        things = [
            Thing(13, 23, 0, 3004, 7 | 16), Thing(14, 24, 90, 2), Thing(15, 25, 0, 11), Thing(16, 26, 0, 4), Thing(17, 27, 45, 4),
            *(Thing(20 + number, 30, 180, 11, 0) for number in range(12)),
        ]
        alone, metadata = self.spawns(things)
        self.assertEqual([alone, self.tables["assetMapSpawns"]], [[(-100, -50, 0, "PLAYER", 7)], [1]])
        few = metadata["maps"][0]
        found, metadata = self.spawns(things, players=3)
        # Bit 4 of the options says that only network games have something, and of a start bits 4
        # and 5 say whose it is.
        first, ghoul, second = (-100, -50, 0, "PLAYER", 7), (13, 23, 0, "POSSESSED", 23), (14, 24, 2, "PLAYER", 23)
        third = (*first[:4], 39)  # who has no start of his own starts where the first one does
        starts = [first, second, third, (17, 27, 1, "PLAYER", 55)]  # the last one of the fourth player counts
        arenas = [(15, 25, 0, "PLAYER", 0), *((20 + number, 30, 4, "PLAYER", 0) for number in range(9))]
        self.assertEqual(found, [first, ghoul, second, third, *starts, *arenas])
        self.assertEqual([self.tables[f"assetMap{name}"] for name in ("Spawns", "StartFirst", "Arenas")], [[4], [4], [10]])
        many = metadata["maps"][0]
        self.assertGreaterEqual(many["thing_limit"], few["thing_limit"] + 96)
        self.assertEqual({"IFOG", "POSSESSED", "CLIP"} - set(few["object_types"]), {"IFOG", "POSSESSED", "CLIP"})
        self.assertLess({"TFOG", "IFOG", "POSSESSED", "CLIP", "PLAYER"}, set(many["object_types"]))
        self.assertEqual(self.tables["assetItemPlaces"], 128)
        # Where there are fewer than four places for a deathmatch, those from before count, too.
        for count in (3, 4, 1):
            found, _ = self.spawns(things[:4 + count], players=2)
            self.assertEqual(found, [first, ghoul, second, *starts, *arenas[:count], *(starts if count < 4 else [])])

    def test_there_is_more_room_where_more_happens(self):
        def limits(*kinds: int) -> tuple[int, int]:
            self.spawns([Thing(10, 20, 0, kind) for kind in kinds])
            return self.tables["assetThingLimit"], self.tables["assetEventLimit"]

        things, sounds = limits()
        # Lamps only stand there.  A barrel does not shoot, but imps do, and zombies leave something behind as well.
        self.assertEqual(limits(*[2028] * 64), (things + 64, sounds))
        self.assertEqual(limits(*[2035] * 64), (things + 64, sounds))
        self.assertEqual(limits(*[3001] * 64), (things + 3 * 64, sounds + 16))
        self.assertEqual(limits(*[3004] * 64), (things + 4 * 64, sounds + 16))

    def test_lists_without_limits(self):
        def lengths(scene: Scene, **options: bool) -> dict[str, int]:
            tables = read_tables(emit_assets(Wad(game_wad([scene], registered=True), "test.wad"), "E1M1", **options)[0])
            names = ("Overruns", "WallLimit", "PlaneLimit", "PlanePlaces", "SpriteLimit", "CrossLimit", "PathLimit", "ThingLimit")
            return {name: tables[f"asset{name}"] for name in names}

        # Those of the original, whatever is in the level.
        usual = {
            "Overruns": 1, "WallLimit": 256, "PlaneLimit": 254, "PlanePlaces": 4096, "SpriteLimit": 128, "CrossLimit": 24, "PathLimit": 189,
        }
        for scene in (courtyard(), mosaic()):
            self.assertEqual({name: each for name, each in lengths(scene).items() if name != "ThingLimit"}, usual)
        # A small level needs few of them to be longer.  The other two have more floors, things and lines in one place.
        # Those of walls and of things that can be seen are whole words of 64.
        whole = lambda most: -(-most // 64) * 64
        small = lengths(cell(), limits=False)
        self.assertEqual(small, {**usual, "Overruns": 0, "PathLimit": 1024, "SpriteLimit": whole(small["ThingLimit"]), "ThingLimit": small["ThingLimit"]})
        vast = lengths(mosaic(), limits=False)
        self.assertEqual((vast["PlaneLimit"], vast["PlanePlaces"], vast["WallLimit"], vast["CrossLimit"]), (4 * 26 * 18, 8192, 4096, 24))
        self.assertEqual(vast["SpriteLimit"], whole(vast["ThingLimit"]))
        self.assertEqual(lengths(grating(40, 240), limits=False)["CrossLimit"], 40)
        self.assertEqual(lengths(niches(), limits=False)["WallLimit"], whole(4 * 136))

    def test_a_reject_table_that_is_not_there(self):
        """The original takes what comes after it in the memory: the size of the lines around all sectors, and what such a block has."""
        scene = niches()
        source, _ = emit_assets(Wad(game_wad([scene]), "test.wad"), "E1M1")
        bits = sum(number << 64 * place for place, number in enumerate(read_tables(source)["assetReject"]))
        around = sum(1 + (line.left is not None and line.left.sector != line.right.sector) for line in scene.lines)
        self.assertEqual([bits >> 32 * place & 0xFFFFFFFF for place in range(24)], [4 * around + 24, 0, 50, 0x1D4A11, *[0] * 20])

    def test_monsters_of_doom_2(self):
        # In Doom, the original stops reading at the first of them.
        things = [Thing(10, 20, 0, 3004), Thing(11, 21, 0, 64), Thing(12, 22, 0, 3001)]
        found, _ = self.spawns(things)
        self.assertEqual([kind for *_, kind, _ in found], ["PLAYER", "POSSESSED"])
        scene = courtyard()
        scene.things = [*things, Thing(13, 23, 0, 89)]
        source, metadata = emit_assets(Wad(game_wad([scene, courtyard()], ["MAP03", "MAP30"]), "two.wad"), ["MAP03", "MAP30"])
        tables = read_tables(source)
        self.assertEqual([doom_info.TYPES[kind].name for kind in tables["spawnType"][:5]], ["PLAYER", "POSSESSED", "VILE", "TROOP", "BOSSSPIT"])
        first, last = metadata["maps"]
        self.assertLess({"FIRE", "SPAWNSHOT", "BABY", "ARACHPLAZ", "FATSO", "UNDEAD", "TRACER", "SMOKE"}, set(first["object_types"]))
        self.assertGreaterEqual(first["thing_limit"], last["thing_limit"] + 256)  # for what comes out of the cubes
        limits = [read_tables(emit_assets(Wad(game_wad([scene], ["MAP03"]), "two.wad"), "MAP03", room=room)[0])["assetThingLimit"] for room in (0, 1000)]
        self.assertEqual(limits[1], limits[0] + 1000)
        self.assertEqual(tables["assetTypeRaiseState"][tables["MT_TROOP"]], tables["S_TROO_RAISE1"])
        self.assertEqual(tables["assetTypeRaiseState"][tables["MT_VILE"]], 0)

    def test_unknown_things_and_missing_starts_are_errors(self):
        with self.assertRaisesRegex(WadError, r"unknown type 4711 at \(1, 2\)"):
            self.spawns([Thing(1, 2, 0, 4711)])
        wad = Wad(courtyard().wad(), "start.wad")
        with self.assertRaisesRegex(WadError, "no player-one start"):
            emit_assets(replaced(wad, THINGS=struct.pack("<hhHHH", 0, 0, 0, 3004, 7)), "E1M1")
        # Of a level that is only for deathmatches, one can at least look at a corner.
        things = struct.pack("<hhHHHhhHHH", 5, 6, 90, 11, 7, 7, 8, 0, 11, 7)
        tables = read_tables(emit_assets(replaced(wad, THINGS=things), "E1M1")[0])
        self.assertEqual([tables[f"spawn{part}"][0] for part in ("X", "Y", "Type", "Octant")], [5, 6, tables["MT_PLAYER"], 2])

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
            [("SLADRIP1", 6, 3, 8), ("BLODRIP1", 1, 4, 8)],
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
        # Two patches, which overlap in one or two columns.  There the later one wins, and what
        # sticks out below is cut off.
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
        # Where a patch is the only one, a column is what follows the head of its first post, wherever
        # the patch should be.  The heads of these columns are after 8 bytes and 4 for each column.
        self.assertEqual(lowered.columns, (("ONE", 16 + 3), ("", 0), ("TWO", 20 + 7 + 3), ("TWO", 20 + 7 + 1 + 3)))
        self.assertEqual(first[19:22], bytes((1, 2, 3)))
        self.assertEqual(second[31:32], bytes((8,)))
        self.assertEqual(list(lowered.composite), [0, 4, 6])
        # What starts above the texture loses its end, not its beginning, where
        # there are others; and of five columns only four are ever seen.
        self.assertEqual((raised.width, raised.height), (4, 3))
        self.assertEqual(raised.columns, lowered.columns)
        self.assertEqual(list(raised.composite), [6, 5, 0])
        with self.assertRaisesRegex(WadError, "is missing: OTHER"):
            compile_textures(wad, {"OTHER"})

    def test_columns_that_no_patch_covers(self):
        # The original looks no further, so what comes after them is what the last patch has there, and
        # they themselves are where the first column of several patches would be.
        one, wide = patch([[(0, bytes((1, 2)))]], 2), patch([[(0, bytes((number, number)))] for number in range(4)], 2)
        entry = struct.pack("<8sihhih", name("BARE"), 0, 8, 2, 0, 4) + b"".join(
            struct.pack("<hhhhh", x, 0, number, 1, 0) for x, number in ((0, 1), (1, 0), (5, 0), (5, 0))
        )
        wad = Wad(build_wad([
            ("ONE", one), ("WIDE", wide), ("PNAMES", struct.pack("<i", 2) + name("ONE") + name("WIDE")),
            ("TEXTURE1", struct.pack("<iI", 1, 8) + entry),
        ]), "bare.wad")
        (bare,) = compile_textures(wad, {"BARE"})
        place = {name: [3 + offset for offset in struct.unpack_from(f"<{size}I", data, 8)] for name, size, data in (("ONE", 1, one), ("WIDE", 4, wide))}
        self.assertEqual(bare.columns, (
            ("WIDE", place["WIDE"][0]), ("", 0), ("WIDE", place["WIDE"][2]), ("WIDE", place["WIDE"][3]), ("", 0), ("ONE", place["ONE"][0]), ("", 0), ("", 0),
        ))
        self.assertEqual(bare.composite, bytes((1, 2)))

    def test_what_columns_are_drawn_from(self):
        scene = patchwork()
        wad = Wad(scene.wad(), "patchwork.wad")
        source, metadata = emit_assets(wad, "E1M1")
        tables = read_tables(source)
        drawn = struct.pack(f"<{len(tables['assetDrawn'])}Q", *tables["assetDrawn"])
        self.assertEqual(metadata["drawn_bytes"], len(drawn))
        textures = compile_textures(wad, set(metadata["texture_names"]))
        for number, texture in enumerate(textures):
            self.assertEqual([tables[f"assetTexture{part}"][number] for part in ("Width", "Height")], [texture.width, texture.height])
            first = tables["assetTextureFirst"][number]
            for (lump, start), place in zip(texture.columns, tables["textureColumns"][first:first + texture.width], strict=True):
                # What the original finds there, and zeros where it reads beyond the end.
                block = wad.bytes(wad.lump(lump)) if lump else texture.composite
                self.assertEqual(drawn[place:place + 128], block[start:start + 128].ljust(128, b"\0"))
                if lump:
                    self.assertEqual(drawn[place - 3:place], block[start - 3:start])
        for number, lump in enumerate(metadata["sprite_names"]):
            data, first = wad.bytes(wad.lump(lump)), tables["assetSpriteFirst"][number]
            self.assertEqual([tables[f"assetSprite{part}"][number] for part in ("Width", "LeftOffset", "TopOffset")], [
                struct.unpack_from("<h", data, place)[0] for place in (0, 4, 6)
            ])
            for x, posts in enumerate(decode_patch(data, lump)[2]):
                found = self.posts_at(tables["assetPosts"], drawn, tables["spriteColumns"][first + x])
                self.assertEqual([(top, pixels) for top, pixels, _ in found], posts)

    def posts_at(self, table: list[int], drawn: bytes, place: int) -> list[tuple[int, bytes, bool]]:
        """The posts of a column as a step of the game finds them: where each starts, its pixels, and whether none of those after it starts further up."""
        found: list[tuple[int, bytes, bool]] = []
        more = place > 0
        while more:
            start, top, count, more, ordered = (table[place + len(found) + 1] >> low & (1 << bits) - 1 for low, bits in ((0, 32), (32, 16), (48, 8), (56, 1), (57, 1)))
            found.append((top, drawn[start:start + count], bool(ordered)))
        ends = [top + len(pixels) for top, pixels, _ in found]
        for step in range(16 if found else 0):
            # How many can be left out if only what is below some row matters.
            above = next((number for number, end in enumerate(ends) if end > 8 * step), None)
            self.assertEqual(table[place] >> 4 * step & 15, 15 if above is None else min(above, 14))
        return found

    def test_posts(self):
        """Many in a column, as fences have them, none, and some that are not in order or, in Boom, far below."""
        fence = [(4 * number + 4, bytes((number + 1,) * 3)) for number in range(20)]
        columns = [fence, [], [(100, b"\1\2"), (90, b"\3"), (95, b"\4\5\6")], [(0, b"\7"), (200, b"\1"), (100, b"\2\3")]]
        nothing = Wad(build_wad([]), "nothing.wad")
        for boom, below in ((False, 100), (True, 300)):
            tables, sizes = drawn_tables(nothing, [], [Patch("FENCA0", 4, 128, 0, 0, patch(columns, 128))], set(), boom)
            named = {name: values for name, _, values in tables}
            drawn = struct.pack(f"<{len(named['assetDrawn'])}Q", *named["assetDrawn"])
            places = [named["assetSpriteColumns"][x // 2] >> 32 * (x % 2) & 0xFFFFFFFF for x in range(4)]
            found = [self.posts_at(named["assetPosts"], drawn, place) for place in places]
            self.assertEqual((places[1], sizes["posts"], sizes["lowest_post"]), (0, 1 + 21 + 4 + 4, below + 2 if boom else 201))
            self.assertEqual([[(top, pixels) for top, pixels, _ in posts] for posts in found[:2]], [fence, []])
            if not boom:
                self.assertEqual(found[2], [(100, b"\1\2", False), (90, b"\3", True), (95, b"\4\5\6", True)])
            self.assertEqual(found[3], [(0, b"\7", True), (200, b"\1", boom), (below, b"\2\3", True)])

    def test_pictures_keep_colour_zero_apart_from_transparency(self):
        art = patch([[(0, bytes((0, 9)))], [(1, bytes((0,)))]], 2, left=3, top=-4)
        picture, missing = compile_pictures(Wad(build_wad([("ZERO", art)]), "s.wad"), ["ZERO", "ONE"])
        self.assertEqual((picture.width, picture.height, picture.left_offset, picture.top_offset), (2, 2, 3, -4))
        self.assertEqual((picture.pixels, picture.opaque), (bytes((0, 0, 9, 0)), bytes((1, 0, 1, 1))))
        self.assertEqual((missing.width, missing.pixels), (0, b""))

    def test_what_reaches_below_a_picture_belongs_to_it(self):
        (picture,) = compile_pictures(Wad(build_wad([("DEEP", patch([[(0, b"\1")], [(2, b"\2\3")]], 2, 1, 1))]), "deep.wad"), ["DEEP"])
        self.assertEqual((picture.width, picture.height, picture.pixels), (2, 4, bytes([1, 0, 0, 0, 0, 2, 0, 3])))

    def test_sprites_have_to_be_whole(self):
        art = patch([[(0, bytes((0, 9)))], [(1, bytes((0,)))]], 2, left=3, top=-4)
        lumps = [("S_START", b""), ("GOODA0", art), ("BADA0", art[:-3]), ("S_END", b"")]
        (sprite,) = compile_sprites(Wad(build_wad(lumps), "s.wad"), {"GOODA0"})
        self.assertEqual((sprite.width, sprite.height, sprite.left_offset, sprite.top_offset, sprite.data), (2, 2, 3, -4, art))
        with self.assertRaisesRegex(WadError, "patch BADA0"):
            compile_sprites(Wad(build_wad(lumps), "s.wad"), {"BADA0"})
        with self.assertRaisesRegex(WadError, "S_START/S_END is missing: OTHERA0"):
            compile_sprites(Wad(build_wad(lumps), "s.wad"), {"OTHERA0"})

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
        # There can be 29 frames, and an arch-vile has as many.
        self.assertEqual(resolve_sprite_frame(["VILEZ0", "VILE]0"], "VILE", "]").names[0], "VILE]0")
        with self.assertRaises(WadError):
            resolve_sprite_frame(["VILE^0"], "VILE", "A")

    def test_numbers_have_to_fit_the_type_of_their_table(self):
        for values, kind in (([0, 65535], "uint[16]"), ([-128, 127], "int[8]"), ([], "uint[8]"), ([2 ** 64 - 1], "uint[64]")):
            self.assertEqual(read_tables(silq_array("table", values, kind))["table"], values)
        for values, kind in (([65536], "uint[16]"), ([-1], "uint[16]"), ([0, 128], "int[8]"), ([-129, 0], "int[8]")):
            with self.subTest(values=values, kind=kind), self.assertRaisesRegex(WadError, "table has numbers .* do not fit"):
                silq_array("table", values, kind)
            with self.assertRaisesRegex(WadError, "table has numbers .* do not fit"):
                packed("table", ("uint[4]", [0] * len(values)), (kind, values))

    def test_several_numbers_in_an_entry(self):
        self.assertEqual(packed("table", ("int[16]", [-2, 3]), ("uint[8]", [255, 0]), ("int[32]", [-1, 5])), (
            "table", "uint[64]", [0xFFFFFFFF_FF_FFFE, 5 << 24 | 3],
        ))
        with self.assertRaises(ValueError):
            packed("table", ("int[32]", [0]), ("int[32]", [0]), ("uint[1]", [0]))
        self.assertEqual(packed_list("table", "int[32]", [1, -1, 2]), ("table", "uint[64]", [0xFFFFFFFF_00000001, 2]))
        self.assertEqual(packed_list("table", "uint[16]", [1, 2, 3, 4, 5]), ("table", "uint[64]", [0x0004_0003_0002_0001, 5]))

    def test_packing_is_lossless(self):
        flat = bytes((x * 7 + y * 13) % 256 for y in range(64) for x in range(64))
        words = pack_bytes(flat)
        self.assertEqual(len(words), 512)
        self.assertEqual(bytes(word >> 8 * byte & 255 for word in words for byte in range(8)), flat)
        opaque = bytes((index * 7) % 2 for index in range(130))
        bits = bytes(word >> bit & 1 for word in pack_bits(opaque) for bit in range(64))
        self.assertEqual((bits[:130], bits[130:]), (opaque, bytes(62)))
        with self.assertRaises(ValueError):
            pack_bits(b"\x02")

    def test_flats_are_complete(self):
        wad = replaced(Wad(gallery().wad(), "gallery.wad"), FLOOR=bytes(4095))
        with self.assertRaisesRegex(WadError, "flat FLOOR.*expected 4096"):
            compile_flats(wad, {"FLOOR"})
        # Some are larger, and nobody sees the rest.
        wad = replaced(wad, FLOOR=bytes(4096) + b"\1" * 64)
        self.assertEqual(compile_flats(wad, {"FLOOR"})[0].pixels, bytes(4096))

    def test_pictures(self):
        art = screen_art()
        there = {lump: each for lump, each in art.items() if lump != "STKEYS4"}
        source, metadata = emit_assets(Wad(game_wad([gallery()], pictures=there), "pictures.wad"), "E1M1")
        tables = read_tables(source)
        self.assertEqual(metadata["missing_pictures"], ["STKEYS4"])
        for number, lump in enumerate(doom_screens.pictures([1])):
            self.assertEqual(tables[f"PIC_{lump}"], number)
            size = [tables[f"assetPicture{part}"][number] for part in ("Width", "Height", "LeftOffset", "TopOffset")]
            if lump == "STKEYS4":
                self.assertEqual(size, [0, 0, 0, 0])
                continue
            pattern = art[lump].pattern
            self.assertEqual(size, [pattern.width, pattern.height, art[lump].left, art[lump].top])
            words = tables["assetPicturePixels"][tables["assetPictureFirst"][number]:][:(pattern.width * pattern.height + 7) // 8]
            pixels = b"".join(word.to_bytes(8, "little") for word in words)
            mask = tables["assetPictureMaskFirst"][number]
            places = [divmod(place, pattern.width) for place in range(pattern.width * pattern.height)]
            self.assertEqual(mask < 0, all(pattern.opaque(u, v) for v, u in places))
            for place, (v, u) in enumerate(places):
                if mask >= 0:
                    self.assertEqual(tables["assetPictureMasks"][mask + place // 64] >> place % 64 & 1, pattern.opaque(u, v))
                if pattern.opaque(u, v):
                    self.assertEqual(pixels[place], pattern.at(u, v))

    def test_palettes(self):
        tables = read_tables(emit_assets(Wad(gallery().wad(), "gallery.wad"), "E1M1")[0])
        palettes = [make_palette(number) for number in range(14)]
        self.assertEqual(bytes(tables["palettes"]), b"".join(palettes))
        # Without the others, the first palette has to do for everything.
        single = replaced(Wad(gallery().wad(), "gallery.wad"), PLAYPAL=palettes[0])
        self.assertEqual(bytes(read_tables(emit_assets(single, "E1M1")[0])["palettes"]), palettes[0] * 14)


class ScreenTableTests(unittest.TestCase):
    """What there is around the levels: texts, menus, the way from level to level, demos."""

    def tables(self, *maps: str, players: int = 1, **extra: bytes) -> tuple[dict, dict]:
        episodes = sorted({place_of(marker)[0] for marker in maps})
        wad = game_wad(
            [gallery()] * len(maps), list(maps), pictures=screen_art(*episodes), extra_flats=screen_flats(*episodes), extra=extra,
        )
        source, metadata = emit_assets(Wad(wad, "around.wad"), maps, players=players)
        return read_tables(source), metadata

    def test_texts(self):
        for maps, episodes, last in ((["E3M1"], [3], "e4m9: fear"), (["E1M1", "E3M1"], [1, 3], "e4m9: fear"), (["MAP01"], [DOOM_2], "level 32: grosse")):
            with self.subTest(maps=maps):
                texts = doom_screens.texts(episodes)
                self.assertEqual([text.lower() for name, text in texts if name.startswith("LEVEL")][-1], last)
                self.assertEqual(
                    [text for name, text in texts if name.startswith("ENDING")],
                    [ending.text for episode in episodes for ending in doom_screens.ENDINGS[episode]],
                )
                self.compare_texts(self.tables(*maps)[0], [*doom_info.MESSAGES, *texts])

    def test_final_doom(self):
        # A name that Doom II has not says which it is, unless it is Freedoom, or somebody knows better.
        for pack, extra in (("doom2", {}), ("tnt", {"REDTNT2": b""}), ("plutonia", {"CAMO1": b""}), ("doom2", {"REDTNT2": b"", "FREEDOOM": b""})):
            tables, metadata = self.tables("MAP01", **extra)
            self.assertEqual((metadata["pack"], tables["assetFinal"]), (pack, int(pack != "doom2")))
            self.compare_texts(tables, [*doom_info.MESSAGES, *doom_screens.texts([DOOM_2], pack)])
        wad = Wad(game_wad([gallery()], ["MAP01"], extra={"CAMO1": b""}), "level.wad")
        self.assertEqual(emit_assets(wad, "MAP01", pack="tnt")[1]["pack"], "tnt")
        self.assertEqual(self.tables("E1M1", REDTNT2=b"")[1]["pack"], "doom2")  # nothing of the kind

    def test_texts_of_the_source(self):
        """The names of the levels and the texts between them, as digests; with DOOMGENERIC, there is also what it has."""
        source = os.environ.get("DOOMGENERIC")
        header = (Path(source) / "doomgeneric" / "d_englsh.h").read_text(encoding="latin-1") if source else ""

        def there(key: str) -> str:
            found = re.search(rf'#define\s+{key}\s*\\?\n?((?:\s*"(?:[^"\\]|\\.)*"\s*\\?\n)+)', header)
            return "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', found[1])).replace("\\n", "\n").replace('\\"', '"')

        for pack, letter, digest in (("doom2", "", 0x9a1b62a8), ("tnt", "T", 0x43fa402c), ("plutonia", "P", 0x278809f2)):
            endings = doom_screens.endings([DOOM_2], pack)
            self.assertEqual([ending.level for ending in endings], [6, 11, 20, 30, 15, 31])
            mine = [*doom_screens.level_names(True, pack), *(ending.text for ending in endings)]
            with self.subTest(pack):
                if header:
                    self.assertEqual(mine, [
                        *(there(f"{letter}HUSTR_{number}") for number in range(1, 33)), *(there(f"{letter or 'C'}{number}TEXT") for number in range(1, 7)),
                    ])
                self.assertEqual(zlib.crc32("\0".join(mine).encode()), digest)

    def compare_texts(self, tables, texts):
        self.assertEqual(len(tables["assetTextLine"]), len(texts))
        for number, (key, text) in enumerate(texts):
            first = tables["assetTextLine"][number]
            lines = []
            for line in range(first, first + tables["assetTextLines"][number]):
                codes = tables["assetText"][tables["assetLineFirst"][line]:][:tables["assetLineLength"][line]]
                lines.append("".join({255: " ", 253: "\0"}.get(code) or chr(code + 33) for code in codes))
            self.assertEqual("\n".join(lines), text.upper())
            if number >= len(doom_info.MESSAGES):
                self.assertEqual(tables[f"TEXT_{key}"], number)

    def test_menus(self):
        self.compare_menus(self.tables("E1M1")[0], doom_screens.menus())
        # Doom II asks for no episode and has no help in its menu.
        menus = doom_screens.menus(commercial=True)
        self.assertEqual([item.action for item in menus[0].items], ["newgame", "options", "loadgame", "savegame", "quit"])
        self.assertEqual(next(menu.previous for menu in menus if menu.name == "SKILLS"), "MAIN")
        tables, _ = self.tables("MAP01")
        self.compare_menus(tables, menus)
        self.assertEqual(tables["PIC_HELPPAGE"], tables["PIC_HELP"])
        self.assertEqual(tables["assetQuitSound"][2], tables["SFX_BOSCUB"])

    def compare_menus(self, tables, menus):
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
                        tables[f"DO_{item.action.upper()}"] if item.action else 0, int(item.slider), ord(item.key or "\0"),
                    ],
                )

    def test_cheats(self):
        for marker, commercial, walls in (("E1M1", False, "idspispopd"), ("MAP01", True, "idclip")):
            tables, _ = self.tables(marker)
            found = [
                bytes(tables["assetCheatText"][first:first + length]).decode()
                for first, length in zip(tables["assetCheatFirst"], tables["assetCheatLength"], strict=True)
            ]
            self.assertEqual({name: found[tables[f"CHEAT_{name}"]] for name, _ in doom_screens.cheats(commercial)}, dict(doom_screens.cheats(commercial)))
            self.assertEqual((found[tables["CHEAT_NOCLIP"]], found[tables["CHEAT_POWER4"]]), (walls, "idbeholda"))
            self.assertLess(max(tables["CHEAT_MUS"], tables["CHEAT_CLEV"]), 2)  # which others are not

    def by_level(self, tables: dict, name: str) -> dict[str, int]:
        """What a table has for the levels, by their names."""
        every = [marker_of(*place) for place in doom_screens.every_level(tables["assetCommercial"] == 1)]
        first, *values = tables[f"assetLevel{name}"]
        self.assertEqual((first, len(values)), (-1 if name == "Ending" else 0, len(every)))
        return dict(zip(every, values))

    def test_from_level_to_level(self):
        maps = ["E2M1", "E2M2", "E2M6", "E2M9", "E4M3", "E4M7"]
        tables, metadata = self.tables(*maps)
        self.assertEqual([tables[f"assetMap{part}"][3:5] for part in ("Episode", "Number", "Level")], [[2, 4], [9, 3], [18, 30]])
        # The place of a map among the embedded ones, or that of the first one of its episode, if there is one.
        there = self.by_level(tables, "Map")
        self.assertEqual([there[marker] for marker in maps], [0, 1, 2, 3, 4, 5])
        self.assertEqual([there[marker] for marker in ("E1M3", "E2M3", "E3M1", "E4M1", "E4M9")], [0, 0, 0, 4, 4])
        self.assertEqual(tables["assetEpisodeMap"], [-1, -1, 0, -1, 4])
        after, secret = self.by_level(tables, "After"), self.by_level(tables, "AfterSecret")
        self.assertEqual([after[marker] for marker in ("E1M1", "E1M9", "E2M4", "E2M9", "E3M9", "E4M9")], [2, 4, 14, 15, 25, 30])
        self.assertEqual({secret[f"E{episode}M{number}"] - 9 * episode for episode in range(1, 5) for number in range(1, 10)}, {0})
        # Only the embedded episodes have texts at their ends.
        self.assertEqual({marker: text for marker, text in self.by_level(tables, "Ending").items() if text >= 0}, {"E2M8": 0, "E4M8": 1})
        self.assertEqual([metadata["flat_names"][flat] for flat in tables["assetEndingFlat"]], ["SFLR6_1", "MFLR8_3"])
        self.assertEqual(metadata["flat_names"][tables["FLAT_BORDER"]], "FLOOR7_2")
        par, songs = self.by_level(tables, "Par"), self.by_level(tables, "Song")
        self.assertEqual([par[marker] for marker in ("E1M1", "E2M7", "E3M9", "E4M9")], [30, 240, 135, 90])
        self.assertEqual([songs[marker] for marker in ("E1M1", "E3M9", "E4M1", "E4M9")], [1, 27, 22, 9])
        self.assertEqual((self.by_level(tables, "X")["E2M9"], self.by_level(tables, "Y")["E2M9"]), (235, 158))
        names = self.by_level(tables, "Picture")
        self.assertEqual([names[marker] for marker in ("E1M1", "E2M1", "E2M9", "E4M9")], [0, *(tables[f"PIC_WILV{place}"] for place in (10, 18, 38))])
        self.assertEqual(tables["assetEpisodePicture"], [0, 0, tables["PIC_WIMAP1"], 0, tables["PIC_INTERPIC"]])
        self.assertEqual(tables["assetEpisodeEnding"], [0, 0, tables["PIC_VICTORY2"], 0, tables["PIC_ENDPIC"]])

    def test_moving_pictures_between_levels(self):
        tables, _ = self.tables("E1M1", "E2M1", "E3M1")
        self.assertEqual([tables["assetEpisodeMotions"], tables["assetEpisodeMotionFirst"]], [[0, 10, 9, 6, 0], [0, 0, 10, 19, 0]])
        self.assertEqual(
            tables["assetMotionFirst"][10:20], [tables[f"PIC_WIA{place}00"] for place in ("100", "101", "102", "103", "104", "105", "106", "107", "104", "200")],
        )
        # Those of the second episode belong to the way to one level each, from E2M2 on.
        self.assertEqual(tables["assetMotionLevel"], [0] * 10 + [11, 12, 13, 14, 15, 16, 17, 18, 18] + [0] * 6)
        self.assertEqual([tables[f"assetMotion{part}"][24] for part in ("Tics", "Pictures", "X", "Y")], [8, 3, 40, 0])

    def test_from_level_to_level_in_doom_2(self):
        tables, metadata = self.tables("MAP01", "MAP15", "MAP30")
        self.assertEqual((metadata["game"], tables["assetCommercial"]), ("commercial", 1))
        self.assertEqual([tables[f"assetMap{part}"] for part in ("Episode", "Number", "Level")], [[0] * 3, [1, 15, 30], [1, 15, 30]])
        self.assertEqual(tables["assetHasSecretMaps"], 0)  # without MAP31
        self.assertEqual(self.tables("MAP01", "MAP31")[0]["assetHasSecretMaps"], 1)
        there, after, secret = (self.by_level(tables, name) for name in ("Map", "After", "AfterSecret"))
        self.assertEqual([there[marker] for marker in ("MAP01", "MAP02", "MAP15", "MAP30", "MAP32")], [0, 0, 1, 2, 0])
        self.assertEqual([after[marker] for marker in ("MAP01", "MAP15", "MAP29", "MAP31", "MAP32")], [2, 16, 30, 16, 16])
        self.assertEqual({marker: level for marker, level in secret.items() if level}, {"MAP15": 31, "MAP31": 32})
        self.assertEqual(
            {marker: text for marker, text in self.by_level(tables, "Ending").items() if text >= 0},
            {"MAP06": 0, "MAP11": 1, "MAP20": 2, "MAP30": 3, "MAP15": 4, "MAP31": 5},
        )
        flats = [metadata["flat_names"][flat] for flat in tables["assetEndingFlat"]]
        self.assertEqual((flats[0], flats[3], metadata["flat_names"][tables["FLAT_BORDER"]]), ("SLIME16", "RROCK17", "GRNROCK"))
        par, songs, names = (self.by_level(tables, name) for name in ("Par", "Song", "Picture"))
        self.assertEqual([each[marker] for each in (par, songs) for marker in ("MAP01", "MAP32")], [30, 30, 32, 63])
        self.assertEqual([names["MAP01"], names["MAP32"]], [tables["PIC_CWILV00"], tables["PIC_CWILV31"]])
        self.assertEqual([tables[f"assetEpisode{part}"][0] for part in ("Map", "Picture", "Ending", "Motions")], [0, tables["PIC_INTERPIC"], tables["PIC_BOSSBACK"], 0])
        self.assertEqual(tables["assetCastType"][0], tables["MT_POSSESSED"])
        self.assertEqual((len(tables["assetCastType"]), len(tables["assetCastState"])), (17, 26))

    def test_demos(self):
        commands = [(50, -40, -1280, 1), (-25, 24, 640, 0x3E), (0, 0, 0, 0)]
        good = demo(4, "E1M2", commands)
        tables, metadata = self.tables("E1M1", "E1M2", DEMO1=good, DEMO2=demo(5, "E1M7", commands), DEMO3=b"\x6d\x01", DEMO4=b"\x68" + good[1:])
        self.assertEqual(metadata["demos"], [3, None, None, None])
        self.assertEqual(tables["assetDemoMap"], [1, -1, -1, -1])
        self.assertEqual((tables["assetDemoSkill"][0], tables["assetDemoLength"], tables["assetDemoFirst"]), (4, [3, 0, 0, 0], [0, 3, 3, 3]))
        # They can be of any episode that is there; those of Doom II say that it is the first.
        for maps, expected in ((["E1M2", "E2M2", "E3M2"], [0, 2, 1, -1]), (["MAP01", "MAP02"], [1, -1, -1, -1])):
            demos = {f"DEMO{number}": demo(4, marker, commands) for number, marker in enumerate(("E1M2", "E3M2", "E2M2", "E4M2"), 1)}
            self.assertEqual(self.tables(*maps, **demos)[0]["assetDemoMap"], expected)
        self.assertEqual(self.commands(tables), [(50, -40, -5, 1), (-25, 24, 2, 0x3E), (0, 0, 0, 0)])

    def commands(self, tables: dict) -> list[tuple]:
        return [struct.unpack("<bbbB", word.to_bytes(4, "little")) for word in tables["assetDemoCommands"]]

    def test_demos_of_several_players(self):
        commands = [[(player, tic, 0, 0) for player in range(3)] for tic in range(5)]
        good = demo(4, "E1M1", commands, console=2)
        # Their header: whose computer it was is byte 8, and who was there bytes 9 to 12.
        gap = good[:9] + bytes((1, 0, 1, 1)) + good[13:]
        demos = {"DEMO1": good, "DEMO2": gap, "DEMO3": good[:8] + b"\3" + good[9:], "DEMO4": demo(2, "E1M1", [(9, 9, 0, 1)])}
        for players, lengths, who in ((1, [None, None, None, 1], [1]), (2, [None, None, None, 1], [1]), (4, [5, 5, None, 1], [7 + 32, 13 + 32, 1, 1])):
            with self.subTest(players=players):
                tables, metadata = self.tables("E1M1", players=players, **demos)
                self.assertEqual((metadata["players"], metadata["demos"]), (players, lengths))
                self.assertEqual(tables["assetDemoPlayers"][-len(who):], who)
        # The options are three more bytes there, and the kind of deathmatch is another one.
        rules = {"DEMO1": demo(4, "E1M1", commands, 2, (2, 5)), "DEMO2": demo(2, "E1M1", [(9, 9, 0, 1)], rules=(0, 2)), "DEMO3": demo(2, "E1M1", [(9, 9, 0, 1)], rules=(1, 0))}
        for players, expected in ((1, [1, 1 + (2 << 8), 1, 1]), (3, [7 + (2 << 4) + (2 << 6) + (5 << 8), 1 + (2 << 8), 1, 1])):
            others, metadata = self.tables("E1M1", players=players, **rules)
            self.assertEqual((others["assetDemoPlayers"], metadata["demos"][1:]), (expected, [1, None, None]))
        told = [(player, tic, 0, 0) for tic in range(5) for player in range(3)]
        self.assertEqual(self.commands(tables), [*told, *told, (9, 9, 0, 1)])
        self.assertEqual((tables["assetDemoLength"], tables["assetDemoFirst"]), ([15, 15, 0, 1], [0, 15, 30, 30]))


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
        source, metadata = emit_assets(Wad(game_wad([scene], extra=lumps), "sounds.wad"), "E1M1")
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
        everything = set().union(*(
            sounds.audible(doom_info.companions(kinds, set(range(9))), set(range(9)), commercial, several=True) for commercial in (False, True)
        ))
        self.assertEqual({name.lower() for name in started} - everything, set())


GAMMA_DIGEST = "e14a1da57838e65bcb7a5bdc3f866eea41361b9e067d1539b08557f0577de63a"
TANGENT_DIGEST = "8988638b066ed2b19a42c6ea1f7d451744e8337845bba4cbb08ac400e521a031"
SINE_DIGEST = "a2a1181edd988c7f3f8220c8ffa82801d7c3bbf7ca9564551e90d877728a2ebb"


class TableTests(unittest.TestCase):
    """Tables of the original that are computed here instead of copied."""

    def digest(self, values: list[int], kind: str) -> str:
        return hashlib.sha256(struct.pack(f"<{len(values)}{kind}", *values)).hexdigest()

    def test_tangent_angles(self):
        table = tangent_angle_table()
        self.assertEqual(self.digest(table, "I"), "ba4346ce3ac3dcb24c460bcf0ed98d3f8351203ca3bcc1dec1cb822f9dee7e11")
        self.assertEqual([table[index] for index in (0, 512, 1024, 2048)], [0, 0x09FB3860, 0x12E40520, 0x20000000])

    def test_gamma_corrections(self):
        table = gamma_table()
        self.assertEqual(self.digest(table, "B"), GAMMA_DIGEST)
        self.assertEqual([table[256 * number + step] for number in range(5) for step in (0, 63, 255)], [1, 64, 255, 2, 76, 255, 4, 90, 255, 8, 107, 255, 16, 128, 255])

    def test_tangents(self):
        table = fine_tangent()
        self.assertEqual(self.digest(table, "i"), TANGENT_DIGEST)
        self.assertEqual([table[index] for index in (0, 1024, 2047, 2048, 3072, 4095)], [-170910304, -65485, -25, 25, 65586, 170910304])

    def test_sines(self):
        table = fine_sine()
        self.assertEqual(self.digest(table, "i"), SINE_DIGEST)
        self.assertEqual([table[index] for index in (0, 1, 2047, 2048, 4096, 8191)], [25, 75, 65535, 65535, -25, -25])


class FileTests(unittest.TestCase):
    def test_raw_embedding_is_an_exact_round_trip(self):
        data = gallery().wad()
        source = emit_raw(Wad(data, "gallery.wad"), 256)
        chunks = re.findall(r"^rawWadChunk\d+:=\(\[(.*?)\]", source, re.S | re.M)
        self.assertEqual(bytes(int(value) for chunk in chunks for value in re.findall(r"\d+", chunk)), data)
        self.assertIn(f"rawWadSize:={len(data)};", source)

    def test_command_line(self):
        wad = Wad(game_wad([courtyard(), courtyard(peopled=True)]), "both.wad")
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
            (root / "doom.wad").write_bytes(game_wad([courtyard()] * 4, ["E3M1", "E1M1", "E3M2", "E2M5"]))
            (root / "doom2.wad").write_bytes(game_wad([courtyard()] * 3, ["MAP01", "MAP09", "MAP32"]))
            for file, maps, names in (
                ("doom.wad", ["--episode", "all"], ["E1M1", "E2M5", "E3M1", "E3M2"]), ("doom.wad", ["--episode", "3"], ["E3M1", "E3M2"]),
                ("doom2.wad", [], ["MAP01"]), ("doom2.wad", ["--map", "map09"], ["MAP09"]),
                *(("doom2.wad", ["--episode", every], ["MAP01", "MAP09", "MAP32"]) for every in ("1", "all")),
            ):
                self.assertEqual(main([str(root / file), "--output", str(output), *maps]), 0)
                manifest = json.loads(output.with_suffix(".json").read_text())
                self.assertEqual([each["name"] for each in manifest["maps"]], names)
            for file, episode in (("doom.wad", "4"), ("doom2.wad", "2")):
                self.assertEqual(main([str(root / file), "--output", str(output), "--episode", episode]), 2)

    def test_adding_to_a_game(self):
        with tempfile.TemporaryDirectory() as directory:
            root, output = Path(directory), Path(directory) / "assets.slq"
            for name, data in {
                "doom1.wad": gallery().wad(), "doom.wad": game_wad([courtyard()] * 4, ["E3M1", "E1M1", "E3M2", "E2M5"]),
                "doom2.wad": game_wad([courtyard()] * 2, ["MAP01", "MAP09"]), "level.wad": game_wad([gallery()], ["MAP09"]),
                "both.wad": build_wad([("MAP10", b""), ("E1M1", b"")]), "bad.wad": b"PWAD",
                "fourth.wad": build_wad([*courtyard().map_lumps("E1M1"), *courtyard().map_lumps("E4M1")]),
                "sprite.wad": build_wad([("S_START", b""), ("PUFFA0", b""), ("S_END", b"")]),
            }.items():
                (root / name).write_bytes(data)

            def embed(*files: str, more: tuple[str, ...] = ()) -> tuple[int, str]:
                with contextlib.redirect_stderr(io.StringIO()) as complaints:
                    return main([*(str(root / file) for file in files), "--output", str(output), *more]), complaints.getvalue()

            self.assertEqual(embed("doom2.wad", "level.wad", more=("--map", "MAP09")), (0, ""))
            manifest = json.loads(output.with_suffix(".json").read_text())
            self.assertEqual(manifest["source"], f"{root / 'doom2.wad'} with {root / 'level.wad'}")
            self.assertEqual(manifest["maps"][0]["linedefs"], len(gallery().lines))
            # Levels for both games are as good.  And a fourth episode does no harm, but the game does not get it.
            self.assertEqual(embed("doom2.wad", "both.wad"), (0, ""))
            self.assertEqual(embed("doom.wad", "fourth.wad", more=("--episode", "all")), (0, ""))
            manifest = json.loads(output.with_suffix(".json").read_text())
            self.assertEqual((manifest["game"], [each["name"] for each in manifest["maps"]]), ("registered", ["E1M1", "E2M5", "E3M1", "E3M2"]))
            for files, message in (
                (("fourth.wad",), "has to come after"), (("doom1.wad", "fourth.wad"), "shareware"),
                (("doom2.wad", "bad.wad"), "bad.wad: WAD is shorter"), (("doom2.wad", "missing.wad"), "missing.wad"),
                (("doom.wad", "level.wad"), "levels for Doom II"), (("doom2.wad", "fourth.wad"), "the game is Doom II"), (("doom2.wad", "sprite.wad"), "but not BFE1A, BFE1B, BFE1C; it has to be merged"),
            ):
                with self.subTest(files=files):
                    failed, complaint = embed(*files)
                    self.assertEqual(failed, 2)
                    self.assertIn(message, complaint)
            with self.assertRaises(SystemExit):
                embed("doom2.wad", "level.wad", more=("--raw-output", str(root / "raw.slq")))

    def test_the_last_lump_of_a_name_counts(self):
        extra = {"DEMO1": demo(3, "MAP02", [(1, 2, 0, 1)] * 5), **made_up_sounds(), **songs(DOOM_2)}
        whole = Wad(game_wad([courtyard(peopled=True), gallery()], ["MAP01", "MAP02"], pictures=screen_art(DOOM_2), extra=extra), "whole.wad")
        lumps = [(lump.name, whole.bytes(lump)) for lump in whole.lumps]
        second = [name for name, _ in lumps].index("MAP02")
        level, rest = lumps[second:second + 11], lumps[:second] + lumps[second + 11:]
        moved = {"TITLEPIC", "TEXTURE1", "PNAMES", "P0", "FLOOR", "DSPISTOL", "D_RUNNIN", "GENMIDI", "DEMO1", "PLAYPAL"}
        self.assertLess(moved, {name for name, _ in rest})
        # The game has all of these, too, but nothing can be made of them.
        game = build_wad([(name, b"" if name in moved else data) for name, data in rest] + [("MAP02", b""), ("THINGS", b"")])
        more = [each for each in rest if each[0] in moved]
        joined = Wad(game, "game.wad", [(build_wad(level + more[:3]), "level.wad"), (build_wad(more[3:]), "more.wad")])
        found, expected = (read_tables(emit_assets(wad, ["MAP01", "MAP02"])[0]) for wad in (joined, whole))
        self.assertEqual(found.keys(), expected.keys())
        self.assertEqual([each for each in found if found[each] != expected[each]], ["assetWadSize"])
        # Between markers, too, and one of them can be added.  Of textures the first one of a name counts.
        joined = Wad(
            build_wad([(name, b"") for name in ("F_START", "A", "B", "F_END", "C")]), "game.wad", [(build_wad([(name, b"") for name in ("B", "D", "F_END")]), "more.wad")],
        )
        found = joined.between("F_START", "F_END")
        self.assertEqual(found, ["A", "B", "F_END", "C", "B", "D"])
        self.assertEqual([places_of(found, label)["B"] for label in ("texture", "flat")], [1, 4])

    def test_merging(self):
        def lumps(*names: str, first: int = 0) -> list[Lump]:
            return [Lump(name, first + place, 1) for place, name in enumerate(" ".join(names).split())]

        def names(found: list[Lump]) -> str:
            return " ".join(f"{lump.name}{'+' * (lump.offset >= 100)}" for lump in found)

        game = lumps("PNAMES S_START TROOA1 TROOA2A8 TROOB0 POSSA0 S_END F_START F1_START FLOOR CEIL F1_END F_END E1M1 THINGS")
        # Whatever shows nothing any more goes.  Something else outside the markers stays for itself.
        more = lumps("TROOA1 FF_START CEIL WET F_END SS_START TROOA2 TROOB1 POSSA0 S_END PNAMES", first=100)
        self.assertEqual(
            names(merged(game, more)),
            "PNAMES S_START TROOA1 TROOA2A8 TROOB0 TROOA2+ TROOB1+ POSSA0+ S_END F_START F1_START FLOOR F1_END CEIL+ WET+ F_END E1M1 THINGS TROOA1+ PNAMES+",
        )
        self.assertEqual(names(merged(game, lumps("SS_START TROOA8A2 TROOB0 SS_END", first=100))).split()[2:6], ["TROOA1", "POSSA0", "TROOA8A2+", "TROOB0+"])
        with self.assertRaisesRegex(WadError, "no markers"):
            merged(lumps("S_START S_END"), more)

    def test_merging_like_chocolate_doom(self):
        def some(r: random.Random, own: bool) -> list[str]:
            """Names of lumps, some of them between markers."""
            sprites = [
                r.choice(("TROO", "POSS", "PLAY")) + r.choice("ABC") + r.choice("012345678") + (r.random() < 0.3) * (r.choice("ABCD") + r.choice("012345678"))
                if r.random() < 0.95 else r.choice(("S1_START", "X", "TROOA", "TROOA1B", "S_START")) for _ in range(r.randint(0, 25))
            ]
            parts = [("S", sprites)] * (own or r.random() < 0.8) + [("F", [f"FLOOR{r.randint(1, 9)}" for _ in range(r.randint(0, 9))])] * (own or r.random() < 0.6)
            r.shuffle(parts)
            found = r.choices(("E1M1", "THINGS", "PNAMES", "TROOA1"), k=r.randint(0, 4))
            for kind, inside in parts:
                start, end = (kind if own or r.random() < 0.5 else 2 * kind for _ in range(2))
                found += [f"{start}_START", *inside, f"{end}_END", *r.choices(("MAP01", "TEXTURE1", "FLOOR1"), k=r.randint(0, 3))]
            return found

        for seed in range(60):
            r = random.Random(seed)
            lists = [some(r, True), *(some(r, False) for _ in range(r.randint(1, 3)))]
            theirs = reference.merged(lists)
            if theirs is None:
                self.skipTest("set CHOCOLATE_DOOM to a checkout of Chocolate Doom to compare how WADs are merged")
            ours, count = [], 0
            for names in lists:
                more = [Lump(name, count + place, 1) for place, name in enumerate(names)]
                ours, count = merged(ours, more) if ours else more, count + len(names)
            self.assertEqual([lump.offset for lump in ours], theirs, f"seed {seed}")

    def test_new_sprites_and_flats(self):
        game = game_wad([courtyard(peopled=True), gallery()], ["MAP01", "MAP02"], pictures=screen_art(DOOM_2))
        there = Wad(game, "game.wad")
        art = [(name, there.bytes(there.lump(name))) for name in there.between("S_START", "S_END")]
        imp = [name for name, _ in art if name.startswith("TROO")]
        flat = there.between("F_START", "F_END")[0]
        self.assertGreater(len(imp), 5)
        # An imp that looks like others, one of whose pictures is seen from all sides now, a flat, and what is not between markers.
        more = build_wad([
            ("SS_START", b""), *((name, data) for name, (_, data) in zip(imp[1:], art)), (imp[0][:5] + "0", art[-1][1]), ("SS_END", b""),
            ("FF_START", b""), (flat, bytes(range(256)) * 16), ("NEWFLAT", bytes(4096)), ("FF_END", b""), ("DEMO1", demo(3, "MAP02", [(1, 2, 0, 1)] * 5)),
        ])
        joined = Wad(game, "game.wad", merging=[(more, "more.wad")])
        whole = Wad(build_wad([(lump.name, joined.bytes(lump)) for lump in joined.lumps]), "whole.wad")
        found, expected, before = (read_tables(emit_assets(wad, ["MAP01", "MAP02"])[0]) for wad in (joined, whole, there))
        self.assertEqual([each for each in found if found[each] != expected[each]], ["assetWadSize"])
        self.assertLessEqual({"assetDrawn", "assetFlatPacked", "assetDemoMap"}, {each for each in found if found[each] != before.get(each)})
        with tempfile.TemporaryDirectory() as directory:
            files = [Path(directory) / name for name in ("game.wad", "more.wad", "assets.slq")]
            files[0].write_bytes(game)
            files[1].write_bytes(more)
            with contextlib.redirect_stderr(io.StringIO()) as complaints:
                self.assertEqual(main([str(files[0]), "--merge", str(files[1]), "--episode", "all", "--output", str(files[2])]), 0, complaints.getvalue())
            manifest = json.loads(files[2].with_suffix(".json").read_text())
            self.assertEqual(manifest["source"], f"{files[0]} with {files[1]}")
            self.assertEqual(manifest["demos"][0], 5)

    def test_what_does_not_matter(self):
        # A side of no line in a sector that is not there, a line with a special that means nothing, and a lump without
        # contents that is said to be far away and whose name is not text.
        plain = Wad(gallery().wad(), "gallery.wad")
        sides, lines = (plain.bytes(plain.map("E1M1")[name]) for name in ("SIDEDEFS", "LINEDEFS"))
        odd = replaced(plain, SIDEDEFS=sides + struct.pack("<hh24sH", 0, 0, b"", 9999), LINEDEFS=lines[:6] + struct.pack("<h", 8193) + lines[8:])
        data = bytearray(build_wad([(lump.name, odd.bytes(lump)) for lump in odd.lumps] + [("ODD", b"")]))
        struct.pack_into("<II8s", data, len(data) - 16, 0x7FFFFFFF, 0, b"\xffODD")
        found, expected = (read_tables(emit_assets(wad, "E1M1")[0]) for wad in (Wad(bytes(data), "odd.wad"), plain))
        self.assertEqual([each for each in found if found[each] != expected[each]], ["assetWadSize", "assetLineKind", "lineSpecial"])
        self.assertEqual((found["lineSpecial"][0], found["lineSpecial"][1:]), (78, expected["lineSpecial"][1:]))
        self.assertEqual(doom_info.LINE_SPECIALS[78], doom_info.LineSpecial())

    def test_malformed_inputs(self):
        data = gallery().wad()
        for bad in (b"", b"NOPE" + bytes(20), data[:8] + b"\xff\xff\xff\xff" + data[12:]):
            with self.subTest(size=len(bad)), self.assertRaises(WadError):
                Wad(bad, "bad.wad")
        wad = Wad(data, "gallery.wad")
        for change, message in (
            ({"NODES": b""}, None), ({"SEGS": b""}, "node builder"), ({"BLOCKMAP": b""}, "no usable BLOCKMAP"),
            ({"BLOCKMAP": struct.pack("<6H", 0, 0, 1, 1, 5, 0)}, "do not end"),
            ({"SEGS": struct.pack("<6H", 0, 1, 0, 0, 2, 0)}, "side that is not there"), ({"SSECTORS": struct.pack("<2H", 1, 0x7FFF)}, "segs that are not there"),
            ({"NODES": struct.pack("<12h2H", *[0] * 13, 0x8000)}, "tree"), ({"NODES": struct.pack("<12h2H", *[0] * 12, 0x8000, 0xFFFF)}, "subsector that is not there"),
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
            [metadata[kind] for kind in ("textures", "flats", "sprites", "frames", "colormaps")], [116, 53, 401, 215, 34]
        )
        # S_LIGHTDONE lasts no time and names a frame that does not exist.
        self.assertEqual(metadata["missing_frames"], ["SHTGE"])
        self.assertEqual(metadata["skies"], ["SKY1"])
        self.assertEqual(metadata["missing_pictures"], ["M_EPI4"])  # of The Ultimate Doom
        self.assertEqual(metadata["demos"], [5026, 3836, 2134, None])
        self.assertEqual((metadata["sounds"], metadata["missing_sounds"]), (53, []))


if __name__ == "__main__":
    unittest.main()
