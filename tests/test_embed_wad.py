from __future__ import annotations

import hashlib
import json
import re
import struct
import tempfile
import unittest
from pathlib import Path

from tools.embed_wad import (
    Wad,
    WadError,
    compile_flats,
    compile_sprites,
    compile_textures,
    emit_assets,
    emit_raw,
    grayscale_palette,
    doom_spawn_angle,
    main,
    pack_flat,
    pack_texture_opacity,
    read_sprite_order,
    resolve_sprite_frame,
    tangent_angle_table,
    thing_sector,
)
from tests.wad_fixtures import (
    build_wad, make_animated_portal_wad, make_ceiling_sprite_wad, make_flats,
    make_masked_portal_wad, make_portal_wad, make_rotating_sprite_wad, make_sky_wad,
    make_sprite_patch, make_sprite_portal_wad, make_sprite_wad, make_wad,
)


class EmbedWadTests(unittest.TestCase):
    def setUp(self):
        self.data = make_wad()
        self.wad = Wad(self.data, "fixture.wad")

    def test_extracts_original_map_records(self):
        source, metadata = emit_assets(self.wad, "E1M1")
        self.assertEqual(metadata["format"], 10)
        self.assertEqual(metadata["one_sided_walls"], 4)
        self.assertEqual(metadata["two_sided_linedefs"], 0)
        self.assertEqual(metadata["directed_portals"], 0)
        self.assertEqual(metadata["masked_portals"], 0)
        self.assertEqual(metadata["sky_sectors"], 0)
        self.assertIsNone(metadata["sky_texture"])
        self.assertEqual(metadata["sectors"], 1)
        self.assertEqual(metadata["player_start"], {"x": 0, "y": 0, "doom_angle": 0, "angle_units": 0})
        self.assertIn("def assetWallCount():!ℕ ⇒ 4;", source)
        self.assertIn("def assetPortalCount():!ℕ ⇒ 0;", source)
        self.assertIn("assetPalette0:=(", source)
        self.assertIn("assetGrayscale0:=(", source)
        self.assertIn("assetColormap:=(", source)
        self.assertIn("def assetTextureCount():!ℕ ⇒ 1;", source)
        self.assertIn("assetTexturePacked:=(", source)
        self.assertIn("assetTextureOpaquePacked:=(", source)
        self.assertIn("def assetFlatCount():!ℕ ⇒ 2;", source)
        self.assertIn("assetFlatPacked:=(", source)
        self.assertEqual(metadata["flat_names"], ["CEIL1_1", "FLOOR0_1"])
        self.assertEqual(metadata["flat_pixels"], 8192)
        self.assertEqual(metadata["flat_packed_words"], 1024)
        self.assertEqual(emit_assets(self.wad, "E1M1"), (source, metadata))

    def test_extracts_both_directions_of_two_sided_linedefs(self):
        portal_wad = Wad(make_portal_wad(), "portal-fixture.wad")
        source, metadata = emit_assets(portal_wad, "E1M1")
        self.assertEqual(metadata["format"], 10)
        self.assertEqual(metadata["one_sided_walls"], 8)
        self.assertEqual(metadata["two_sided_linedefs"], 1)
        self.assertEqual(metadata["directed_portals"], 2)
        self.assertEqual(metadata["masked_portals"], 0)
        self.assertEqual(metadata["sectors"], 2)
        self.assertEqual(
            metadata["texture_names"],
            ["TESTBACK", "TESTLOW", "TESTUP", "TESTWALL"],
        )
        self.assertIn("def assetWallCount():!ℕ ⇒ 8;", source)
        self.assertIn("def assetPortalCount():!ℕ ⇒ 2;", source)

        def values(name, silq_type):
            match = re.search(
                rf"{name}:=\(\[(.*?)\]:!{re.escape(silq_type)}\[\]\);",
                source,
                re.S,
            )
            self.assertIsNotNone(match, name)
            return [int(value) for value in re.findall(r"-?\d+", match.group(1))]

        self.assertEqual(values("assetPortalFromRight", "uint[8]"), [1, 0])
        self.assertEqual(values("assetPortalFrontFloorHeight", "int[32]"), [0, 16])
        self.assertEqual(values("assetPortalBackFloorHeight", "int[32]"), [16, 0])
        self.assertEqual(values("assetPortalFrontCeilingHeight", "int[32]"), [128, 96])
        self.assertEqual(values("assetPortalBackCeilingHeight", "int[32]"), [96, 128])
        self.assertEqual(values("assetPortalUpperTexture", "uint[16]"), [2, 2])
        self.assertEqual(values("assetPortalLowerTexture", "uint[16]"), [1, 1])
        self.assertEqual(values("assetPortalHasMiddle", "uint[8]"), [0, 0])
        self.assertEqual(emit_assets(portal_wad, "E1M1"), (source, metadata))

    def test_preserves_masked_middle_texture_opacity(self):
        masked_wad = Wad(make_masked_portal_wad(), "masked-portal-fixture.wad")
        source, metadata = emit_assets(masked_wad, "E1M1")
        self.assertEqual(metadata["masked_portals"], 2)
        self.assertEqual(
            metadata["texture_names"],
            ["TESTBACK", "TESTLOW", "TESTMID", "TESTUP", "TESTWALL"],
        )
        self.assertEqual(metadata["texture_pixels"], 4 * 16 + 64 * 64)
        self.assertEqual(metadata["texture_packed_words"], 4 * 2 + 64 * 8)
        self.assertEqual(metadata["texture_opacity_bytes"], metadata["texture_pixels"])
        self.assertEqual(metadata["texture_opacity_packed_words"], 4 + 64)
        self.assertIn("assetTextureOpaquePacked:=(", source)
        match = re.search(r"assetPortalHasMiddle:=\(\[(.*?)\]:!uint\[8\]\[\]\);", source, re.S)
        self.assertIsNotNone(match)
        self.assertEqual(re.findall(r"\d+", match.group(1)), ["1", "1"])

        texture = compile_textures(masked_wad, {"TESTMID"})[0]
        expected_pixels = bytes(
            160 + (x + 3 * y) % 64
            for y in range(64)
            for x in range(64)
        )
        expected_opaque = bytes(
            int((x // 16 + y // 16) % 2 == 0)
            for y in range(64)
            for x in range(64)
        )
        # Opaque checker blocks contain every source byte; transparent holes are
        # zero in the color table but distinguished by the independent mask.
        for y in range(64):
            for x in range(64):
                if expected_opaque[y * 64 + x]:
                    self.assertEqual(texture.pixels[y * 64 + x], expected_pixels[y * 64 + x])
                else:
                    self.assertEqual(texture.pixels[y * 64 + x], 0)
        self.assertEqual(texture.opaque, expected_opaque)
        self.assertEqual(emit_assets(masked_wad, "E1M1"), (source, metadata))

    def test_extracts_episode_sky_texture_and_marker(self):
        data = make_sky_wad()
        sky_wad = Wad(data, "sky-fixture.wad")
        source, metadata = emit_assets(sky_wad, "E1M1")
        self.assertEqual(metadata["format"], 10)
        self.assertEqual(metadata["sky_sectors"], 1)
        self.assertEqual(metadata["sky_texture"], "SKY1")
        self.assertEqual(metadata["sky_texture_pixels"], 256 * 128)
        self.assertEqual(metadata["texture_names"], ["SKY1", "TESTWALL"])
        self.assertEqual(metadata["flat_names"], ["FLOOR0_1", "F_SKY1"])
        self.assertEqual(metadata["texture_pixels"], 256 * 128 + 16)
        self.assertEqual(metadata["texture_packed_words"], 256 * 128 // 8 + 2)
        self.assertEqual(metadata["texture_opacity_packed_words"], 256 * 128 // 64 + 1)
        self.assertIn("def assetHasSky():!ℕ ⇒ 1;", source)
        self.assertIn("def assetSkyTexture():!uint[16] ⇒ (0:!uint[16]);", source)
        match = re.search(r"assetFlatIsSky:=\(\[(.*?)\]:!uint\[8\]\[\]\);", source, re.S)
        self.assertIsNotNone(match)
        self.assertEqual(re.findall(r"\d+", match.group(1)), ["0", "1"])

        texture = compile_textures(sky_wad, {"SKY1"})[0]
        expected = bytes(
            80 + (x + 3 * y) % 128
            for y in range(128)
            for x in range(256)
        )
        self.assertEqual(texture.pixels, expected)
        self.assertEqual(texture.opaque, bytes([1]) * (256 * 128))
        self.assertEqual(emit_assets(sky_wad, "E1M1"), (source, metadata))

        episode_two_data = data.replace(b"E1M1", b"E2M1").replace(
            b"SKY1".ljust(8, b"\0"), b"SKY2".ljust(8, b"\0")
        )
        _, episode_two = emit_assets(Wad(episode_two_data, "episode-two.wad"), "E2M1")
        self.assertEqual(episode_two["sky_texture"], "SKY2")

    def test_expands_used_animation_groups_with_original_wad_indices(self):
        animated_wad = Wad(make_animated_portal_wad(), "animated-fixture.wad")
        source, metadata = emit_assets(animated_wad, "E1M1")
        self.assertEqual(metadata["format"], 10)
        self.assertEqual(metadata["one_sided_walls"], 8)
        self.assertEqual(metadata["directed_portals"], 2)
        self.assertEqual(
            [(group["start"], group["basepic"], group["numpics"], group["speed"])
             for group in metadata["texture_animations"]],
            [("SLADRIP1", 0, 3, 8), ("BLODRIP1", 3, 4, 8),
             ("FIREBLU1", 7, 2, 8), ("WFALL1", 9, 4, 8)],
        )
        self.assertEqual(
            [(group["start"], group["basepic"], group["numpics"], group["speed"])
             for group in metadata["flat_animations"]],
            [("NUKAGE1", 0, 3, 8), ("FWATER1", 3, 4, 8)],
        )
        self.assertNotIn("TESTWALL", metadata["texture_names"])
        self.assertEqual(len(metadata["texture_names"]), 13)
        self.assertEqual(len(metadata["flat_names"]), 7)

        def values(name, silq_type):
            match = re.search(
                rf"{name}:=\(\[(.*?)\]:!{re.escape(silq_type)}\[\]\);",
                source,
                re.S,
            )
            self.assertIsNotNone(match, name)
            return [int(value) for value in re.findall(r"\d+", match.group(1))]

        # Generated assets are name-sorted, while these are the original absolute
        # TEXTURE1+TEXTURE2 and F_START..F_END indices used by P_UpdateSpecials.
        self.assertEqual(
            values("assetTextureAnimationIndex", "uint[32]"),
            [3, 4, 5, 6, 7, 8, 0, 1, 2, 9, 10, 11, 12],
        )
        self.assertEqual(
            values("assetTextureAnimationFrames", "uint[16]"),
            [6, 7, 8, 0, 1, 2, 3, 4, 5, 9, 10, 11, 12],
        )
        self.assertEqual(
            values("assetFlatAnimationIndex", "uint[32]"),
            [3, 4, 5, 6, 0, 1, 2],
        )
        self.assertEqual(
            values("assetFlatAnimationFrames", "uint[16]"),
            [4, 5, 6, 0, 1, 2, 3],
        )
        self.assertIn("def assetHasTextureAnimation():!ℕ ⇒ 1;", source)
        self.assertIn("def assetHasFlatAnimation():!ℕ ⇒ 1;", source)
        self.assertEqual(emit_assets(animated_wad, "E1M1"), (source, metadata))

    def test_composes_and_selects_static_thing_sprites(self):
        data = make_sprite_wad()
        sprite_wad = Wad(data, "sprite-fixture.wad")
        source, metadata = emit_assets(sprite_wad, "E1M1")
        self.assertEqual(metadata["format"], 10)
        self.assertEqual(metadata["things"], 7)
        self.assertEqual(metadata["rendered_things"], 3)
        self.assertEqual(metadata["sprites"], 2)
        self.assertEqual(metadata["sprite_names"], ["SOULA0", "STIMA0"])
        self.assertEqual(metadata["sprite_pixels"], 32)
        self.assertEqual(metadata["sprite_packed_words"], 4)
        self.assertEqual(metadata["sprite_opacity_bytes"], 32)
        self.assertEqual(metadata["sprite_opacity_packed_words"], 2)
        self.assertIn("def assetThingCount():!ℕ ⇒ 3;", source)
        self.assertIn("def assetSpriteCount():!ℕ ⇒ 2;", source)

        sprites = compile_sprites(sprite_wad, {"STIMA0", "SOULA0"})
        self.assertEqual([sprite.name for sprite in sprites], ["SOULA0", "STIMA0"])
        for sprite, base, left, top_offset in zip(sprites, (192, 160), (1, 2), (41, 43)):
            expected_pixels = bytearray(16)
            expected_opaque = bytearray(16)
            for x in range(4):
                top, length = ((0, 2) if x == 0 else (1, 2) if x == 2 else (0, 4))
                for y in range(top, top + length):
                    expected_pixels[y * 4 + x] = base + x + 4 * y
                    expected_opaque[y * 4 + x] = 1
            self.assertEqual((sprite.width, sprite.height), (4, 4))
            self.assertEqual((sprite.left_offset, sprite.top_offset), (left, top_offset))
            self.assertEqual(sprite.pixels, bytes(expected_pixels))
            self.assertEqual(sprite.opaque, bytes(expected_opaque))

        def values(name, silq_type):
            match = re.search(
                rf"{name}:=\(\[(.*?)\]:!{re.escape(silq_type)}\[\]\);",
                source,
                re.S,
            )
            self.assertIsNotNone(match, name)
            return [int(value) for value in re.findall(r"-?\d+", match.group(1))]

        self.assertEqual(values("assetThingX", "int[32]"), [64, 80, 160])
        self.assertEqual(values("assetThingY", "int[32]"), [17, 18, 17])
        self.assertEqual(values("assetThingZ", "int[32]"), [0, 0, 0])
        self.assertEqual(values("assetThingLight", "uint[16]"), [160, 160, 160])
        self.assertEqual(values("assetThingFullbright", "uint[8]"), [0, 1, 0])
        self.assertEqual(values("assetThingAngle", "uint[32]"), [0, 0, 0])
        self.assertEqual(values("assetThingRotating", "uint[8]"), [0, 0, 0])
        self.assertEqual(values("assetThingRotationSprite", "uint[16]"), [1] * 8 + [0] * 8 + [1] * 8)
        self.assertEqual(values("assetThingRotationFlip", "uint[8]"), [0] * 24)
        self.assertEqual(values("assetSpriteLeftOffset", "int[32]"), [1, 2])
        self.assertEqual(values("assetSpriteTopOffset", "int[32]"), [41, 43])
        self.assertEqual(emit_assets(sprite_wad, "E1M1"), (source, metadata))

        # Palette entry zero is an opaque color when its independent post bit is set.
        zero_wad = Wad(build_wad([
            ("S_START", b""), ("ZEROA0", make_sprite_patch(0, 0, 0)), ("S_END", b""),
        ]), "zero-sprite.wad")
        zero = compile_sprites(zero_wad, {"ZEROA0"})[0]
        self.assertEqual(zero.pixels[0], 0)
        self.assertEqual(zero.opaque[0], 1)
        self.assertEqual(zero.opaque[2], 0)

    def test_resolves_eight_way_sprite_rotations_and_mirrored_aliases(self):
        rotating_wad = Wad(make_rotating_sprite_wad(), "rotating-sprite-fixture.wad")
        sprite_order = read_sprite_order(rotating_wad)
        frame = resolve_sprite_frame(sprite_order, "POSS", "A")
        expected_names = (
            "POSSA1", "POSSA2A8", "POSSA3A7", "POSSA4A6",
            "POSSA5", "POSSA4A6", "POSSA3A7", "POSSA2A8",
        )
        self.assertEqual(frame.names, expected_names)
        self.assertEqual(frame.flips, (False, False, False, False, False, True, True, True))
        self.assertTrue(frame.rotating)

        source, metadata = emit_assets(rotating_wad, "E1M1")
        self.assertEqual(metadata["format"], 10)
        self.assertEqual(metadata["things"], 3)
        self.assertEqual(metadata["rendered_things"], 2)
        self.assertEqual(metadata["rotating_things"], 2)
        self.assertEqual(metadata["mirrored_thing_rotations"], 6)
        self.assertEqual(metadata["sprites"], 5)
        self.assertEqual(metadata["sprite_pixels"], 80)
        self.assertEqual(metadata["sprite_packed_words"], 10)
        self.assertEqual(metadata["sprite_opacity_packed_words"], 5)

        def values(name, silq_type):
            match = re.search(
                rf"{name}:=\(\[(.*?)\]:!{re.escape(silq_type)}\[\]\);", source, re.S,
            )
            self.assertIsNotNone(match, name)
            return [int(value) for value in re.findall(r"-?\d+", match.group(1))]

        self.assertEqual(values("assetThingX", "int[32]"), [64, -64])
        self.assertEqual(values("assetThingY", "int[32]"), [14, -14])
        self.assertEqual(values("assetThingAngle", "uint[32]"), [0, 0x60000000])
        self.assertEqual(values("assetThingRotating", "uint[8]"), [1, 1])
        self.assertEqual(
            values("assetThingRotationSprite", "uint[16]"),
            [0, 1, 2, 3, 4, 3, 2, 1] * 2,
        )
        self.assertEqual(
            values("assetThingRotationFlip", "uint[8]"),
            [0, 0, 0, 0, 0, 1, 1, 1] * 2,
        )
        self.assertEqual(emit_assets(rotating_wad, "E1M1"), (source, metadata))

        nonrotating = resolve_sprite_frame(["STIMA0"], "STIM", "A")
        self.assertEqual(nonrotating.names, ("STIMA0",) * 8)
        self.assertEqual(nonrotating.flips, (False,) * 8)
        self.assertFalse(nonrotating.rotating)
        self.assertIsNone(resolve_sprite_frame(["SOULA0"], "STIM", "A"))

    def test_rejects_invalid_sprite_rotation_frames(self):
        invalid_frames = (
            ["POSSA0", "POSSA1"],
            ["POSSA1", "POSSA2A8", "POSSA0"],
            ["POSSA1", "POSSA1"],
            ["POSSA1", "POSSA2A8"],
            ["POSSA0A1"],
            ["POSSA9"],
            ["POSSA1B"],
        )
        for sprite_order in invalid_frames:
            with self.subTest(sprite_order=sprite_order):
                with self.assertRaises(WadError):
                    resolve_sprite_frame(sprite_order, "POSS", "A")

    def test_exact_tangent_angles_and_spawn_quantization(self):
        table = tangent_angle_table()
        self.assertEqual(len(table), 2049)
        self.assertEqual(
            hashlib.sha256(struct.pack("<2049I", *table)).hexdigest(),
            "ba4346ce3ac3dcb24c460bcf0ed98d3f8351203ca3bcc1dec1cb822f9dee7e11",
        )
        self.assertEqual(
            [table[index] for index in (0, 1, 512, 1024, 1536, 2048)],
            [0, 0x517CC, 0x09FB3860, 0x12E40520, 0x1A37F5C0, 0x20000000],
        )
        raw_angles = (0, 44, 45, 89, 90, 134, 135, 179, 180, 359, 360)
        self.assertEqual(
            [doom_spawn_angle(angle) for angle in raw_angles],
            [0, 0, 0x20000000, 0x20000000, 0x40000000, 0x40000000,
             0x60000000, 0x60000000, 0x80000000, 0xE0000000, 0],
        )

    def test_places_static_things_in_front_and_back_portal_sectors(self):
        portal_wad = Wad(make_sprite_portal_wad(), "sprite-portal-fixture.wad")
        source, metadata = emit_assets(portal_wad, "E1M1")
        self.assertEqual(metadata["rendered_things"], 3)
        self.assertEqual(metadata["sprite_names"], ["SOULA0", "STIMA0"])

        def values(name, silq_type):
            match = re.search(
                rf"{name}:=\(\[(.*?)\]:!{re.escape(silq_type)}\[\]\);",
                source,
                re.S,
            )
            self.assertIsNotNone(match, name)
            return [int(value) for value in re.findall(r"-?\d+", match.group(1))]

        self.assertEqual(values("assetThingX", "int[32]"), [32, 80, 112])
        self.assertEqual(values("assetThingY", "int[32]"), [9, 18, 26])
        self.assertEqual(values("assetThingZ", "int[32]"), [0, 16, 16])
        self.assertEqual(values("assetThingLight", "uint[16]"), [160, 200, 200])
        self.assertEqual(values("assetThingFullbright", "uint[8]"), [0, 1, 0])
        self.assertEqual(values("assetSpriteTopOffset", "int[32]"), [25, 43])
        self.assertEqual(emit_assets(portal_wad, "E1M1"), (source, metadata))

    def test_locates_thing_sectors_through_synthetic_bsp(self):
        bsp_wad = Wad(build_wad([
            ("SEGS", b"".join((
                struct.pack("<HHHHHH", 0, 1, 0, 0, 0, 0),
                struct.pack("<HHHHHH", 1, 0, 0, 1, 0, 0),
            ))),
            ("SSECTORS", struct.pack("<HHHH", 1, 0, 1, 1)),
            ("NODES", struct.pack(
                "<hhhhhhhhhhhhHH", 64, 0, 0, 64,
                0, 0, 0, 0, 0, 0, 0, 0, 0x8001, 0x8000,
            )),
        ]), "synthetic-bsp.wad")
        lumps = {lump.name: lump for lump in bsp_wad.lumps}
        linedefs = (
            (0, 1, 0, 0, 0, 0, 0xFFFF),
            (1, 0, 0, 0, 0, 1, 0xFFFF),
        )
        sidedefs = (
            (0, 0, "-", "-", "-", 0),
            (0, 0, "-", "-", "-", 1),
        )
        for point, expected in (((32, 9), 0), ((80, 18), 1), ((112, 26), 1)):
            with self.subTest(point=point):
                self.assertEqual(thing_sector(
                    bsp_wad, lumps, *point, linedefs, sidedefs, ((0, 0), (1, 0)), 2,
                ), expected)

    def test_places_spawn_ceiling_thing_from_mobj_height(self):
        ceiling_wad = Wad(make_ceiling_sprite_wad(), "ceiling-sprite-fixture.wad")
        source, metadata = emit_assets(ceiling_wad, "E1M1")
        self.assertEqual(metadata["rendered_things"], 4)
        self.assertEqual(metadata["sprite_names"], ["GOR1A0", "SOULA0", "STIMA0"])
        match = re.search(r"assetThingZ:=\(\[(.*?)\]:!int\[32\]\[\]\);", source, re.S)
        self.assertIsNotNone(match)
        self.assertEqual([int(value) for value in re.findall(r"-?\d+", match.group(1))], [0, 0, 0, 60])
        self.assertIn("def assetSpriteCount():!ℕ ⇒ 3;", source)
        self.assertEqual(emit_assets(ceiling_wad, "E1M1"), (source, metadata))

    def test_composes_synthetic_patch_pixels(self):
        textures = compile_textures(self.wad, {"TESTWALL"})
        self.assertEqual(len(textures), 1)
        self.assertEqual((textures[0].width, textures[0].height), (4, 4))
        self.assertEqual(textures[0].pixels, bytes(range(96, 112)))
        self.assertEqual(textures[0].opaque, bytes([1]) * 16)

    def test_reads_synthetic_flat_pixels(self):
        floor, ceiling = make_flats()
        flats = compile_flats(self.wad, {"FLOOR0_1", "CEIL1_1"})
        self.assertEqual([flat.name for flat in flats], ["CEIL1_1", "FLOOR0_1"])
        self.assertEqual([flat.pixels for flat in flats], [ceiling, floor])

    def test_packs_flat_pixels_losslessly(self):
        floor, _ = make_flats()
        packed = pack_flat(floor)
        self.assertEqual(len(packed), 512)
        unpacked = bytes(
            (word >> (8 * byte)) & 0xFF
            for word in packed
            for byte in range(8)
        )
        self.assertEqual(unpacked, floor)

    def test_packs_texture_opacity_losslessly(self):
        opaque = bytes((index * 7) % 2 for index in range(130))
        packed = pack_texture_opacity(opaque)
        self.assertEqual(len(packed), 3)
        unpacked = bytes(
            (word >> bit) & 1
            for word in packed
            for bit in range(64)
        )
        self.assertEqual(unpacked[:len(opaque)], opaque)
        self.assertEqual(unpacked[len(opaque):], bytes(64 - len(opaque) % 64))
        with self.assertRaises(ValueError):
            pack_texture_opacity(b"\x02")

    def test_rejects_partial_flat_data(self):
        class TruncatedFlatWad(Wad):
            def bytes(self, lump):
                data = super().bytes(lump)
                return data[:-1] if lump.name == "FLOOR0_1" else data

        with self.assertRaisesRegex(WadError, "flat FLOOR0_1.*expected 4096"):
            compile_flats(TruncatedFlatWad(self.data, "short-flat.wad"), {"FLOOR0_1"})

    def test_color_palette_has_a_deterministic_grayscale_alternative(self):
        source, metadata = emit_assets(self.wad, "E1M1")
        color = self.wad.bytes(self.wad.first("PLAYPAL"))[:768]
        gray = grayscale_palette(color)
        self.assertNotEqual(color, gray)
        self.assertEqual(metadata["palette_modes"], ["color", "grayscale"])
        self.assertEqual(
            metadata["pixel_format"],
            "color: uint[8][] RGB triples; grayscale: uint[8][] luminance",
        )
        self.assertEqual(len(gray), 256)
        self.assertIsNotNone(re.search(
            r"assetGrayscale0:=\(\[.*?\]:!uint\[8\]\[\]\);",
            source,
            re.S,
        ))
        self.assertEqual(
            grayscale_palette(bytes((255, 0, 0, 0, 255, 0, 0, 0, 255))),
            bytes((76, 150, 29)),
        )
        with self.assertRaises(WadError):
            grayscale_palette(b"\x00\x00")

    def test_raw_embedding_is_an_exact_round_trip(self):
        source = emit_raw(self.wad, 256)
        chunks = {}
        pattern = re.compile(r"def rawWadChunk(\d+)\(\):!uint\[8\]\[\] \{\s*return \(\[\s*(.*?)\]:!uint\[8\]\[\]\);\s*\}", re.S)
        for match in pattern.finditer(source):
            values = [int(value) for value in re.findall(r"\d+", match.group(2))]
            chunks[int(match.group(1))] = values
        restored = bytes(value for index in range(len(chunks)) for value in chunks[index])
        self.assertEqual(restored, self.data)
        self.assertIn(f"def rawWadSize():!ℕ ⇒ {len(self.data)};", source)

    def test_cli_writes_manifest_and_raw_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            wad_path = root / "doom1.wad"
            output = root / "assets.slq"
            raw = root / "raw.slq"
            wad_path.write_bytes(self.data)
            result = main([str(wad_path), "--output", str(output), "--raw-output", str(raw)])
            self.assertEqual(result, 0)
            manifest = json.loads(output.with_suffix(".json").read_text())
            self.assertEqual(manifest["sha256"], self.wad.sha256)
            self.assertEqual(manifest["wad_size"], len(self.data))
            self.assertTrue(raw.is_file())

    def test_rejects_malformed_inputs(self):
        bad_inputs = (
            b"",
            b"NOPE" + bytes(20),
            self.data[:8] + b"\xff\xff\xff\xff" + self.data[12:],
        )
        for data in bad_inputs:
            with self.subTest(size=len(data)):
                with self.assertRaises(WadError):
                    Wad(data, "bad.wad")

    def test_optional_real_wad(self):
        import os
        path = os.environ.get("DOOM1_WAD")
        if not path:
            self.skipTest("set DOOM1_WAD to validate a real shareware WAD")
        data = Path(path).read_bytes()
        _, metadata = emit_assets(Wad(data, path), "E1M1")
        self.assertEqual(metadata["one_sided_walls"], 302)
        self.assertEqual(metadata["two_sided_linedefs"], 173)
        self.assertEqual(metadata["directed_portals"], 346)
        self.assertEqual(metadata["masked_portals"], 13)
        self.assertEqual(metadata["map"], "E1M1")
        self.assertEqual(metadata["colormaps"], 34)
        self.assertEqual(metadata["textures"], 33)
        self.assertEqual(metadata["texture_pixels"], 377600)
        self.assertEqual(metadata["texture_packed_words"], 47200)
        self.assertEqual(metadata["texture_opacity_bytes"], 377600)
        self.assertEqual(metadata["texture_opacity_packed_words"], 5900)
        self.assertEqual(metadata["sky_sectors"], 7)
        self.assertEqual(metadata["sky_texture"], "SKY1")
        self.assertEqual(metadata["sky_texture_pixels"], 256 * 128)
        self.assertEqual(metadata["flats"], 24)
        self.assertEqual(metadata["flat_pixels"], 24 * 4096)
        self.assertEqual(metadata["flat_packed_words"], 24 * 512)
        self.assertEqual(metadata["rendered_things"], 91)
        self.assertEqual(metadata["rotating_things"], 6)
        self.assertEqual(metadata["mirrored_thing_rotations"], 18)
        self.assertEqual(metadata["sprites"], 28)
        self.assertEqual(metadata["sprite_pixels"], 35061)
        self.assertEqual(metadata["sprite_packed_words"], 4393)
        self.assertEqual(metadata["sprite_opacity_packed_words"], 561)
        self.assertEqual(metadata["sprite_names"], [
            "AMMOA0", "ARM1A0", "ARM2A0", "BAR1A0", "BON1A0", "BON2A0",
            "CBRAA0", "CLIPA0", "COLUA0", "ELECA0", "MEDIA0", "PLAYN0",
            "PLAYW0", "POL5A0", "POSSA1", "POSSA2A8", "POSSA3A7", "POSSA4A6",
            "POSSA5", "SBOXA0", "SHELA0", "SHOTA0", "STIMA0", "TROOA1",
            "TROOA2A8", "TROOA3A7", "TROOA4A6", "TROOA5",
        ])
        self.assertEqual(metadata["texture_animations"], [])
        self.assertEqual(
            metadata["flat_animations"],
            [{"start": "NUKAGE1", "end": "NUKAGE3", "basepic": 51,
              "numpics": 3, "speed": 8, "frames": ["NUKAGE1", "NUKAGE2", "NUKAGE3"]}],
        )


if __name__ == "__main__":
    unittest.main()
