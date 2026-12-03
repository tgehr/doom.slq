from __future__ import annotations

import ast
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from tools.embed_wad import Wad, emit_assets
from tests.wad_fixtures import make_wad


ROOT = Path(__file__).resolve().parents[1]
PREVIEW_DIRECTORY = Path(os.environ.get("SILQ_DOOM_TEST_OUTPUT", ROOT / "test-output"))


def write_palette_png(
    path: Path,
    width: int,
    height: int,
    pixels: list[int],
    palette: list[tuple[int, int, int]],
    scale: int = 12,
):
    """Write an enlarged RGB PNG using only the Python standard library."""
    if len(pixels) != width * height:
        raise ValueError("frame dimensions do not match its pixel count")
    scanlines = bytearray()
    for y in range(height):
        row = pixels[y * width : (y + 1) * width]
        rgb_row = bytearray()
        for index in row:
            for _ in range(scale):
                rgb_row.extend(palette[index])
        for _ in range(scale):
            scanlines.append(0)  # PNG filter: None
            scanlines.extend(rgb_row)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    png = bytearray(b"\x89PNG\r\n\x1a\n")
    png.extend(chunk(b"IHDR", struct.pack(">IIBBBBB", width * scale, height * scale, 8, 2, 0, 0, 0)))
    png.extend(chunk(b"IDAT", zlib.compress(bytes(scanlines), level=9)))
    png.extend(chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


class SilqReplayTests(unittest.TestCase):
    """Interpreter tests use an original synthetic WAD, never doom1.wad."""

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
        palette = wad.bytes(wad.first("PLAYPAL"))
        cls.palette = [tuple(palette[index : index + 3]) for index in range(0, 768, 3)]

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "temporary_directory"):
            cls.temporary_directory.cleanup()

    def run_silq(self, expression: str, source: str = "src/replay.slq"):
        result = subprocess.run(
            [self.silq, f"--run={expression}", source],
            cwd=self.project,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=120,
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
        expression = "runReplay[2,2,false,false]([1,64]:!uint[16][])"
        self.assertEqual(self.run_replay(expression), self.run_replay(expression))

    def test_movement_tics_and_shot_count(self):
        state, _, _, collisions = self.run_replay(
            "runReplay[2,2,false,false]([1,64]:!uint[16][])"
        )
        self.assertEqual(state, (4, 0, 0, 100, 2, 1))
        self.assertEqual(collisions, [0, 0])

    def test_audio_does_not_change_gameplay_or_frames(self):
        disabled = self.run_replay("runReplay[2,2,false,false]([1,64]:!uint[16][])")
        enabled = self.run_replay("runReplay[2,2,true,false]([1,64]:!uint[16][])")
        self.assertEqual(enabled[0], disabled[0])
        self.assertEqual(enabled[1], disabled[1])
        self.assertEqual(enabled[3], disabled[3])
        self.assertEqual(enabled[2][0], disabled[2][0])
        self.assertNotEqual(enabled[2][1], disabled[2][1])

    def test_shading_changes_frames_not_gameplay(self):
        plain = self.run_replay("runReplay[4,4,false,false]([0]:!uint[16][])")
        shaded = self.run_replay("runReplay[4,4,false,true]([0]:!uint[16][])")
        self.assertNotEqual(shaded[1], plain[1])
        self.assertEqual(shaded[0], plain[0])
        self.assertEqual(shaded[2], plain[2])
        self.assertEqual(shaded[3], plain[3])

    def test_renderer_samples_patch_pixels_and_sector_heights(self):
        frame = self.run_silq(
            "measure(renderFrame[4,4,false](0:int[32],0:int[32],0:uint[10]))",
            "src/doom.slq",
        )
        # One ceiling row, one wall row containing original patch values, and
        # two floor rows for the 128-unit-high synthetic sector.
        self.assertEqual(
            frame,
            [23, 23, 23, 23, 96, 98, 96, 97, 59, 59, 59, 59, 59, 59, 59, 59],
        )

    def test_writes_viewable_png_previews(self):
        # Separate simulator runs avoid holding two large quantum frames alive.
        plain = self.run_silq(
            "measure(renderFrame[32,20,false](0:int[32],0:int[32],0:uint[10]))",
            "src/doom.slq",
        )
        turned = self.run_silq(
            "measure(renderFrame[32,20,false](0:int[32],0:int[32],64:uint[10]))",
            "src/doom.slq",
        )
        self.assertEqual((len(plain), len(turned)), (32 * 20, 32 * 20))
        self.assertNotEqual(plain, turned)
        outputs = (
            ("synthetic-room.png", plain),
            ("synthetic-room-turned.png", turned),
        )
        for name, frame in outputs:
            write_palette_png(PREVIEW_DIRECTORY / name, 32, 20, frame, self.palette)
            self.assertTrue((PREVIEW_DIRECTORY / name).is_file())
        print(f"Rendered PNG previews: {PREVIEW_DIRECTORY}")

    def test_collision_trace_stops_at_synthetic_wall(self):
        inputs = ",".join(["257"] * 16)  # run + forward, from x=0 toward x=128
        state, _, _, collisions = self.run_replay(
            f"runReplay[1,1,false,false]([{inputs}]:!uint[16][])"
        )
        self.assertEqual(state, (120, 0, 0, 100, 16, 0))
        self.assertEqual(collisions, [0] * 15 + [1])


if __name__ == "__main__":
    unittest.main()
