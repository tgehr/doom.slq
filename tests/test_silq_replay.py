from __future__ import annotations

import ast
import math
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from tools.embed_wad import (
    MAP_LUMPS,
    Wad,
    compile_flats,
    compile_textures,
    emit_assets,
    grayscale_palette,
    read_pnames,
)
from tests.wad_fixtures import make_wad


ROOT = Path(__file__).resolve().parents[1]
PREVIEW_DIRECTORY = Path(os.environ.get("SILQ_DOOM_TEST_OUTPUT", ROOT / "test-output"))
PREVIEW_PALETTE = os.environ.get("SILQ_DOOM_PREVIEW_PALETTE", "both")


def silq_div(numerator: int, denominator: int) -> int:
    """Match Silq's floor division for the renderer's positive divisors."""
    return numerator // denominator


def write_png(
    path: Path,
    width: int,
    height: int,
    pixels: list[int],
    mode: str,
    scale: int = 12,
):
    """Serialize RGB triples or single-channel grayscale pixels as a PNG."""
    if mode not in ("color", "grayscale"):
        raise ValueError("mode must be color or grayscale")
    channels = 3 if mode == "color" else 1
    if len(pixels) != width * height * channels:
        raise ValueError("frame dimensions do not match its byte count")
    if scale <= 0:
        raise ValueError("scale must be positive")
    if any(not 0 <= value <= 255 for value in pixels):
        raise ValueError("frame byte is outside the uint[8] range")
    scanlines = bytearray()
    for y in range(height):
        row = pixels[y * width * channels : (y + 1) * width * channels]
        pixel_row = bytearray()
        for x in range(width):
            encoded = bytes(row[x * channels : (x + 1) * channels])
            pixel_row.extend(encoded * scale)
        for _ in range(scale):
            scanlines.append(0)  # PNG filter: None
            scanlines.extend(pixel_row)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    png = bytearray(b"\x89PNG\r\n\x1a\n")
    color_type = 2 if mode == "color" else 0
    png.extend(chunk(b"IHDR", struct.pack(">IIBBBBB", width * scale, height * scale, 8, color_type, 0, 0, 0)))
    png.extend(chunk(b"IDAT", zlib.compress(bytes(scanlines), level=9)))
    png.extend(chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


class SilqReplayTests(unittest.TestCase):
    """Regression tests use synthetic assets; real-WAD previews are opt-in."""

    @classmethod
    def setUpClass(cls):
        compiler = os.environ.get("SILQ", "silq")
        cls.silq = shutil.which(compiler)
        if cls.silq is None:
            raise unittest.SkipTest(f"Silq executable not found: {compiler}; set SILQ to its path")

        cls.temporary_directory = tempfile.TemporaryDirectory(prefix="silq-doom-tests-")
        cls.project = Path(cls.temporary_directory.name)
        (cls.project / "src").mkdir()
        (cls.project / "generated").mkdir()
        for name in ("doom.slq", "replay.slq"):
            shutil.copyfile(ROOT / "src" / name, cls.project / "src" / name)
        wad = Wad(make_wad(), "synthetic-test.wad")
        source, _ = emit_assets(wad, "E1M1")
        (cls.project / "generated" / "doom1_assets.slq").write_text(source, encoding="utf-8")
        palette = wad.bytes(wad.first("PLAYPAL"))[:768]
        cls.color_palette = [tuple(palette[index : index + 3]) for index in range(0, 768, 3)]
        cls.grayscale_palette = list(grayscale_palette(palette))
        cls.source_texture = compile_textures(wad, {"TESTWALL"})[0]
        cls.source_flats = {
            flat.name: flat.pixels
            for flat in compile_flats(wad, {"FLOOR0_1", "CEIL1_1"})
        }
        cls.synthetic_source = source

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "temporary_directory"):
            cls.temporary_directory.cleanup()

    def run_silq(self, expression: str, source: str = "src/replay.slq", timeout: int = 120):
        result = subprocess.run(
            [self.silq, f"--run={expression}", source],
            cwd=self.project,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            self.fail(
                f"Silq run failed with exit status {result.returncode}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
            )
        try:
            return ast.literal_eval(result.stdout.strip())
        except (SyntaxError, ValueError) as error:
            self.fail(f"unexpected Silq output {result.stdout!r}: {error}")

    def run_replay(self, expression: str):
        return self.run_silq(expression)

    def test_replay_is_deterministic(self):
        expression = "runReplay[2,2,false,false,true]([1,64]:!uint[16][])"
        self.assertEqual(self.run_replay(expression), self.run_replay(expression))

    def test_movement_tics_and_shot_count(self):
        state, _, _, collisions = self.run_replay(
            "runReplay[2,2,false,false,true]([1,64]:!uint[16][])"
        )
        self.assertEqual(state, (4, 0, 0, 100, 2, 1))
        self.assertEqual(collisions, [0, 0])

    def test_audio_does_not_change_gameplay_or_frames(self):
        disabled = self.run_replay("runReplay[2,2,false,false,true]([1,64]:!uint[16][])")
        enabled = self.run_replay("runReplay[2,2,true,false,true]([1,64]:!uint[16][])")
        self.assertEqual(enabled[0], disabled[0])
        self.assertEqual(enabled[1], disabled[1])
        self.assertEqual(enabled[3], disabled[3])
        self.assertEqual(enabled[2][0], disabled[2][0])
        self.assertNotEqual(enabled[2][1], disabled[2][1])

    def test_shading_changes_frames_not_gameplay(self):
        plain = self.run_replay("runReplay[4,4,false,false,true]([0]:!uint[16][])")
        shaded = self.run_replay("runReplay[4,4,false,true,true]([0]:!uint[16][])")
        self.assertNotEqual(shaded[1], plain[1])
        self.assertEqual(shaded[0], plain[0])
        self.assertEqual(shaded[2], plain[2])
        self.assertEqual(shaded[3], plain[3])

    def test_texture_sampling_matches_fixture_bytes_and_wraps(self):
        coordinates = ((0, 0), (-1, -1), (4, 5), (7, 6))
        samples = ",".join(
            f"sampleTexture(0:uint[16],{x}:int[64],{y}:int[64])"
            for x, y in coordinates
        )
        actual = self.run_silq(f"measure(({samples}))", "src/doom.slq")
        expected = tuple(
            self.source_texture.pixels[(y % 4) * 4 + (x % 4)]
            for x, y in coordinates
        )
        self.assertEqual(actual, list(expected))

    def test_flat_sampling_matches_fixture_bytes_and_wraps(self):
        coordinates = ((0, 0), (-1, -1), (64, 65), (127, -2))
        samples = ",".join(
            f"sampleFlat({index}:uint[16],{x}:int[64],{y}:int[64])"
            for index, (x, y) in zip((0, 1, 0, 1), coordinates)
        )
        actual = self.run_silq(f"measure(({samples}))", "src/doom.slq")
        names = ("CEIL1_1", "FLOOR0_1", "CEIL1_1", "FLOOR0_1")
        expected = [
            self.source_flats[name][(y % 64) * 64 + (x % 64)]
            for name, (x, y) in zip(names, coordinates)
        ]
        self.assertEqual(actual, expected)

    def test_plane_sampling_uses_world_coordinates(self):
        actual = self.run_silq(
            "measure((samplePlane(1:uint[16],0:int[32],0:int[32],"
            "65536:int[32],0:int[32],65536:int[64],72:int[64]),"
            "samplePlane(1:uint[16],0:int[32],1:int[32],"
            "46341:int[32],-46341:int[32],46341:int[64],64:int[64])))",
            "src/doom.slq",
        )
        floor = self.source_flats["FLOOR0_1"]
        self.assertEqual(actual, [floor[8], floor[64]])

    def test_renderer_produces_rgb_or_single_channel_grayscale_in_silq(self):
        color = self.run_silq(
            "measure(renderFrame[4,4,false,true](0:int[32],0:int[32],0:uint[10]))",
            "src/doom.slq",
        )
        gray = self.run_silq(
            "measure(renderFrame[4,4,false,false](0:int[32],0:int[32],0:uint[10]))",
            "src/doom.slq",
        )
        # One ceiling row, one wall row containing synthetic patch source
        # indices, and two floor rows. Independently reproduce the plane mapping
        # from the fixture's 128-unit sector and fixed 41-unit eye height.
        wall_indices = [96, 98, 96, 97]
        indices = []
        for row in range(4):
            for column in range(4):
                if row == 1:
                    indices.append(wall_indices[column])
                    continue
                ray_offset = (896 + column * 256 // 4) % 1024
                theta = 2 * math.pi * ray_offset / 1024
                rx = round(math.cos(theta) * 65536)
                ry = round(math.sin(theta) * 65536)
                correction = rx  # The player angle is zero in this fixture.
                if row == 0:
                    flat = self.source_flats["CEIL1_1"]
                    plane_distance = silq_div(87 * 2, 2 - row)
                else:
                    flat = self.source_flats["FLOOR0_1"]
                    plane_distance = silq_div(41 * 2, max(1, row - 2))
                world_x = silq_div(rx * plane_distance, correction)
                world_y = silq_div(ry * plane_distance, correction)
                indices.append(flat[(world_y % 64) * 64 + (world_x % 64)])
        expected_color = [
            channel
            for index in indices
            for channel in self.color_palette[index]
        ]
        self.assertEqual(color, expected_color)
        self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])
        self.assertTrue(any(
            color[offset] != color[offset + 1] or color[offset] != color[offset + 2]
            for offset in range(0, len(color), 3)
        ))
        self.assertTrue(all(0 <= pixel <= 255 for pixel in gray))

    def test_writes_viewable_png_previews(self):
        modes = {
            "color": ("color",),
            "grayscale": ("grayscale",),
            "both": ("color", "grayscale"),
        }.get(PREVIEW_PALETTE)
        if modes is None:
            self.fail("SILQ_DOOM_PREVIEW_PALETTE must be color, grayscale, or both")
        texture = self.source_texture
        source_color = [
            channel
            for index in texture.pixels
            for channel in self.color_palette[index]
        ]
        source_gray = [self.grayscale_palette[index] for index in texture.pixels]
        color_reference = PREVIEW_DIRECTORY / "synthetic-texture-source-color.png"
        gray_reference = PREVIEW_DIRECTORY / "synthetic-texture-source-grayscale.png"
        write_png(color_reference, texture.width, texture.height, source_color, "color", scale=48)
        write_png(gray_reference, texture.width, texture.height, source_gray, "grayscale", scale=48)
        self.assertTrue(color_reference.is_file())
        self.assertTrue(gray_reference.is_file())
        flat_indices = []
        for y in range(64):
            for name in ("FLOOR0_1", "CEIL1_1"):
                flat = self.source_flats[name]
                flat_indices.extend(flat[y * 64 : (y + 1) * 64])
        flat_color = [
            channel
            for index in flat_indices
            for channel in self.color_palette[index]
        ]
        flat_gray = [self.grayscale_palette[index] for index in flat_indices]
        flat_color_reference = PREVIEW_DIRECTORY / "synthetic-flats-source-color.png"
        flat_gray_reference = PREVIEW_DIRECTORY / "synthetic-flats-source-grayscale.png"
        write_png(flat_color_reference, 128, 64, flat_color, "color", scale=4)
        write_png(flat_gray_reference, 128, 64, flat_gray, "grayscale", scale=4)
        self.assertTrue(flat_color_reference.is_file())
        self.assertTrue(flat_gray_reference.is_file())
        frames = {}
        # Separate simulator runs avoid holding multiple quantum frames alive.
        for mode in modes:
            color_enabled = "true" if mode == "color" else "false"
            for view, angle in (("room", 0), ("room-turned", 64)):
                frame = self.run_silq(
                    f"measure(renderFrame[32,20,false,{color_enabled}]"
                    f"(0:int[32],0:int[32],{angle}:uint[10]))",
                    "src/doom.slq",
                )
                self.assertEqual(len(frame), 32 * 20 * (3 if mode == "color" else 1))
                if mode == "grayscale":
                    self.assertTrue(all(0 <= pixel <= 255 for pixel in frame))
                frames[view, mode] = frame
                path = PREVIEW_DIRECTORY / f"synthetic-{view}-{mode}.png"
                write_png(path, 32, 20, frame, mode)
                self.assertTrue(path.is_file())
        if PREVIEW_PALETTE == "both":
            self.assertNotEqual(frames["room", "color"], frames["room", "grayscale"])
        print(f"Rendered {PREVIEW_PALETTE} PNG previews in Silq: {PREVIEW_DIRECTORY}")

    def test_optional_real_texture_preview(self):
        if os.environ.get("SILQ_DOOM_REAL_PREVIEW") != "1":
            self.skipTest("set SILQ_DOOM_REAL_PREVIEW=1 and DOOM1_WAD to render original textures")
        path = os.environ.get("DOOM1_WAD")
        if not path:
            self.fail("SILQ_DOOM_REAL_PREVIEW=1 requires DOOM1_WAD")
        real_wad = Wad(Path(path).read_bytes(), path)
        fixture = Wad(make_wad(), "synthetic-test.wad")
        map_names = {"E1M1", *MAP_LUMPS}
        lumps = []
        for lump in fixture.lumps:
            if lump.name not in map_names:
                continue
            data = fixture.bytes(lump)
            if lump.name == "SIDEDEFS":
                data = data.replace(b"TESTWALL", b"STARTAN3")
            elif lump.name == "SECTORS":
                data = data.replace(b"FLOOR0_1", b"FLOOR1_1")
                data = data.replace(b"CEIL1_1", b"CEIL3_5")
            lumps.append((lump.name, data))
        asset_names = {
            "PLAYPAL", "COLORMAP", "PNAMES", "TEXTURE1", "TEXTURE2",
            "FLOOR1_1", "CEIL3_5", *read_pnames(real_wad),
        }
        lumps.extend(
            (lump.name, real_wad.bytes(lump))
            for lump in real_wad.lumps
            if lump.name in asset_names
        )
        body = bytearray()
        directory = bytearray()
        for name, data in lumps:
            directory.extend(struct.pack(
                "<II8s",
                12 + len(body),
                len(data),
                name.encode("ascii").ljust(8, b"\0"),
            ))
            body.extend(data)
        header = struct.pack("<4sII", b"IWAD", len(lumps), 12 + len(body))
        combined = Wad(header + body + directory, "synthetic-room-with-real-assets.wad")
        real_source, metadata = emit_assets(combined, "E1M1")
        self.assertEqual(metadata["texture_names"], ["STARTAN3"])
        self.assertEqual(metadata["flat_names"], ["CEIL3_5", "FLOOR1_1"])

        texture = compile_textures(real_wad, {"STARTAN3"})[0]
        palette = real_wad.bytes(real_wad.first("PLAYPAL"))[:768]
        triples = [tuple(palette[index : index + 3]) for index in range(0, 768, 3)]
        source_color = [channel for index in texture.pixels for channel in triples[index]]
        source_path = PREVIEW_DIRECTORY / "original-startan3-texture.png"
        write_png(source_path, texture.width, texture.height, source_color, "color", scale=2)

        generated = self.project / "generated" / "doom1_assets.slq"
        try:
            generated.write_text(real_source, encoding="utf-8")
            frame = self.run_silq(
                "measure(renderFrame[32,20,false,true](0:int[32],0:int[32],0:uint[10]))",
                "src/doom.slq",
                timeout=240,
            )
            self.assertEqual(len(frame), 32 * 20 * 3)
            output = PREVIEW_DIRECTORY / "original-startan3-room-color.png"
            write_png(output, 32, 20, frame, "color")
            self.assertTrue(output.is_file())
        finally:
            generated.write_text(self.synthetic_source, encoding="utf-8")
        print(f"Rendered original STARTAN3 room and source texture: {PREVIEW_DIRECTORY}")

    def test_collision_trace_stops_at_synthetic_wall(self):
        inputs = ",".join(["257"] * 16)  # run + forward, from x=0 toward x=128
        state, _, _, collisions = self.run_replay(
            f"runReplay[1,1,false,false,false]([{inputs}]:!uint[16][])"
        )
        self.assertEqual(state, (120, 0, 0, 100, 16, 0))
        self.assertEqual(collisions, [0] * 15 + [1])


if __name__ == "__main__":
    unittest.main()
