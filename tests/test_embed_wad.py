from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from tools.embed_wad import (
    Wad,
    WadError,
    compile_flats,
    compile_textures,
    emit_assets,
    emit_raw,
    grayscale_palette,
    main,
    pack_flat,
)
from tests.wad_fixtures import make_flats, make_wad


class EmbedWadTests(unittest.TestCase):
    def setUp(self):
        self.data = make_wad()
        self.wad = Wad(self.data, "fixture.wad")

    def test_extracts_original_map_records(self):
        source, metadata = emit_assets(self.wad, "E1M1")
        self.assertEqual(metadata["one_sided_walls"], 4)
        self.assertEqual(metadata["sectors"], 1)
        self.assertEqual(metadata["player_start"], {"x": 0, "y": 0, "doom_angle": 0, "angle_units": 0})
        self.assertIn("def assetWallCount():!ℕ ⇒ 4;", source)
        self.assertIn("assetPalette0:=(", source)
        self.assertIn("assetGrayscale0:=(", source)
        self.assertIn("assetColormap:=(", source)
        self.assertIn("def assetTextureCount():!ℕ ⇒ 1;", source)
        self.assertIn("def assetFlatCount():!ℕ ⇒ 2;", source)
        self.assertIn("assetFlatPacked:=(", source)
        self.assertEqual(metadata["flat_names"], ["CEIL1_1", "FLOOR0_1"])
        self.assertEqual(metadata["flat_pixels"], 8192)
        self.assertEqual(metadata["flat_packed_words"], 1024)
        self.assertEqual(emit_assets(self.wad, "E1M1"), (source, metadata))

    def test_composes_synthetic_patch_pixels(self):
        textures = compile_textures(self.wad, {"TESTWALL"})
        self.assertEqual(len(textures), 1)
        self.assertEqual((textures[0].width, textures[0].height), (4, 4))
        self.assertEqual(textures[0].pixels, bytes(range(96, 112)))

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
        self.assertGreater(metadata["one_sided_walls"], 0)
        self.assertEqual(metadata["map"], "E1M1")
        self.assertEqual(metadata["colormaps"], 34)
        self.assertGreater(metadata["textures"], 0)
        self.assertGreater(metadata["texture_pixels"], 0)
        self.assertEqual(metadata["flats"], 22)
        self.assertEqual(metadata["flat_pixels"], 22 * 4096)
        self.assertEqual(metadata["flat_packed_words"], 22 * 512)


if __name__ == "__main__":
    unittest.main()
