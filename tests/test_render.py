# SPDX-License-Identifier: GPL-2.0-only
"""The ray-walking renderer against an exact reference on synthetic scenes.

Frames come from src/render.slq, run by whichever executor the suite was
started with.  Through slq2d the scenes are rendered at a useful size from many
eyes; through the interpreter, which needs seconds per pixel row, only two
small frames are.  Either way every pixel the reference is sure of must match,
and the two executors must agree exactly on two more small frames.
"""

from __future__ import annotations

from fractions import Fraction
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.map_fixtures import cell, courtyard, gallery
from tests.reference_view import ReferenceView, fine_sine
from tests.wad_fixtures import make_palette
from tools.embed_wad import Wad, emit_assets, grayscale_palette

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "slq2d" / "tests" / "differential.py"
TURN = 1 << 32
SCENES = {"courtyard": courtyard, "grounds": lambda: courtyard(blocks=True), "gallery": gallery, "cell": cell}


def view(x, y, z, turn, width=64, height=40, shading=False):
    return (round(x * 65536), round(y * 65536), round(z * 65536), int(turn * TURN), width, height, shading)


FULL_VIEWS = {
    "courtyard": [
        view(-100.37, -50.61, 41, 0.0), view(-100.37, -50.61, 41, 0.11),
        view(-250.2, 120.7, 41, 0.93), view(110.4, -40.3, 65, 0.02),
        view(640.3, -20.9, 41, 0.5), view(400.6, -30.2, 57, 0.47),
        # An eye above the ceiling of the sector it is in sees no ceiling.
        view(110.4, -40.3, 120, 0.3),
        view(-20.6, 200.2, 41, 0.80, 48, 64), view(-100.37, -50.61, 120, 0.0),
        view(-100.37, -50.61, 41, 0.05, shading=True), view(640.3, -20.9, 41, 0.55, shading=True),
    ],
    "grounds": [
        view(-100.37, -50.61, 41, 0.03, 128, 80), view(400.6, -30.2, 57, 0.47, 128, 80),
        view(640.3, -20.9, 41, 0.52, 128, 80, shading=True),
    ],
    "gallery": [
        *(view(60.3, 260.7, 41, turn, 128, 80) for turn in (0.02, 0.2, 0.37, 0.52, 0.7, 0.87)),
        view(100.2, 140.6, 41, 0.6, 128, 80, shading=True), view(-30.4, 150.2, 73, 0.1, 128, 80),
        view(200.7, 300.1, 20, 0.60, 128, 80),
        # An eye below the floor of the sector it is in sees no floor.
        view(-24.3, 132.4, 20, 0.1, 128, 80),
    ],
    "cell": [
        view(48.3, 96.6, 41, 0.02, shading=True), view(200.4, 30.2, 41, 0.4, shading=True),
        view(128.5, 96.5, 57, 0.2, shading=True), view(30.7, 170.2, 41, 0.9),
        # A step ten units ahead: its edge is drawn at three times its size.
        view(85.3, 96.6, 20, 0.02),
    ],
}
# Frames small enough for the interpreter.  Only flat colours leave the
# reference sure of most pixels at this size; lighting and texture grids are
# covered by requiring the two executors to agree.
SMALL_VIEWS = {
    "courtyard": [view(-100.37, -50.61, 41, 0.05, 12, 8)],
    "cell": [view(200.4, 30.2, 41, 0.4, 12, 8)],
}
AGREEMENT_VIEWS = {
    "courtyard": [view(-100.37, -50.61, 41, 0.05, 10, 6, shading=True)],
    "gallery": [view(60.3, 260.7, 41, 0.2, 10, 6)],
}


def ray_through(vertex, column, steps, width=16, height=10):
    """An eye, looking east, whose given column runs exactly through a vertex."""
    offset = 2 * column + 1 - width
    sine, cosine = fine_sine(0), fine_sine(2048)
    dx, dy = cosine * width + sine * offset, sine * width - cosine * offset
    return (vertex[0] * 65536 - steps * dx, vertex[1] * 65536 - steps * dy, 41 * 65536, 0, width, height, False)


# Eyes on a two-sided line, on its end point, and with a ray through a vertex.
AWKWARD_VIEWS = [
    view(128, 64, 41, 0.1), view(128, 64, 41, 0.6), view(160, 100, 57, 0.45), view(128, 64, 17, 0.1),
    view(96, 64, 41, 0.05), view(96, 64, 41, 0.3), view(96, 64, 41, 0.55), view(96, 64, 41, 0.8),
    ray_through((160, 64), 9, 8), ray_through((96, 128), 5, 5), ray_through((96, 64), 8, 3),
]


def call(spec) -> str:
    x, y, z, angle, width, height, shading = spec
    return (
        f"renderStill[{width},{height},{'true' if shading else 'false'}]"
        f"({x}:int[32],{y}:int[32],{z}:int[32],{angle}:uint[32])"
    )


def load_harness():
    if not HARNESS.is_file():
        raise unittest.SkipTest("slq2d submodule not checked out; run `git submodule update --init`")
    spec = importlib.util.spec_from_file_location("slq2d_differential", HARNESS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiled = os.environ.get("SILQ_DOOM_EXECUTOR", "silq") == "slq2d"
        cls.builds = 0
        cls.temporary_directory = tempfile.TemporaryDirectory(prefix="silq-doom-render-")
        cls.work = Path(cls.temporary_directory.name)
        cls.scenes = {name: make() for name, make in SCENES.items()}
        for name, scene in cls.scenes.items():
            project = cls.work / name
            (project / "src").mkdir(parents=True)
            (project / "generated").mkdir()
            for source in ("doom.slq", "render.slq"):
                shutil.copyfile(ROOT / "src" / source, project / "src" / source)
            assets, _ = emit_assets(Wad(scene.wad(), f"{name}.wad"), "E1M1")
            (project / "generated" / "doom1_assets.slq").write_text(assets, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.temporary_directory.cleanup()

    def evaluate(self, name: str, expression: str, compiled: bool):
        """The value of a Silq expression in a scene's project, as nested lists."""
        # Unmeasured, a value of quantum type is printed as a state, not as a value.
        expression = f"measure({expression})"
        if compiled:
            harness = load_harness()
            type(self).builds += 1
            binary = harness.build_expression(
                harness.find_tools(), self.work, self.work / name, ["src/render.slq"], expression,
                f"render-{self.builds}",
            )
            result = harness.run_binary(binary)
        else:
            silq = shutil.which(os.environ.get("SILQ") or "silq")
            if silq is None:
                raise unittest.SkipTest("Silq executable not found; set SILQ")
            result = subprocess.run(
                [str(Path(silq).absolute()), f"--run={expression}", "src/render.slq"],
                cwd=self.work / name, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=900, check=False,
            )
        self.assertEqual(result.returncode, 0, result.stdout[-2000:])
        return json.loads(result.stdout.replace("(", "[").replace(")", "]"))

    def compiled_frames(self, name: str, specs: list) -> list[list[int]]:
        frames = self.evaluate(name, "(" + ",".join(call(spec) for spec in specs) + ")", True)
        return frames if len(specs) > 1 else [frames]

    def interpreted_frame(self, name: str, spec) -> list[int]:
        return self.evaluate(name, call(spec), False)

    def assert_matches_reference(self, name: str, spec, frame: list[int], least: float, nudge=Fraction(0)):
        x, y, z, angle, width, height, shading = spec
        expected = ReferenceView(self.scenes[name], x, y, z, angle, width, height, shading, nudge).decided()
        self.assertEqual(len(frame), len(expected))
        wrong = [
            (index % width, index // width, want, got)
            for index, (want, got) in enumerate(zip(expected, frame))
            if want is not None and want != got
        ]
        self.assertEqual(wrong, [], f"{name} {spec}: (column, row, reference, kernel)")
        decided = sum(want is not None for want in expected)
        self.assertGreaterEqual(decided, least * len(expected), f"{name} {spec}: too few pixels are decided")
        self.assertGreater(len({want for want in expected if want is not None}), 2, f"{name} {spec}: nothing to see")

    def test_views_match_the_reference(self):
        if self.compiled:
            for name, specs in FULL_VIEWS.items():
                for spec, frame in zip(specs, self.compiled_frames(name, specs)):
                    with self.subTest(scene=name, view=spec):
                        self.assert_matches_reference(name, spec, frame, 0.5)
        else:
            for name, specs in SMALL_VIEWS.items():
                for spec in specs:
                    with self.subTest(scene=name, view=spec):
                        self.assert_matches_reference(name, spec, self.interpreted_frame(name, spec), 0.5)

    def test_awkward_eyes_see_what_a_nudged_eye_sees(self):
        if not self.compiled:
            self.skipTest("needs many frames; run with EXECUTOR=slq2d")
        for spec, frame in zip(AWKWARD_VIEWS, self.compiled_frames("cell", AWKWARD_VIEWS)):
            with self.subTest(view=spec):
                self.assertNotIn(0, frame, "a pixel was left undrawn")
                self.assert_matches_reference("cell", spec, frame, 0.6, nudge=Fraction(1, 1 << 30))

    def test_interpreter_and_slq2d_render_the_same_frames(self):
        for name, specs in AGREEMENT_VIEWS.items():
            compiled = self.compiled_frames(name, specs)
            for spec, frame in zip(specs, compiled):
                with self.subTest(scene=name, view=spec):
                    self.assertEqual(self.interpreted_frame(name, spec), frame)

    def test_present_frame_applies_the_palette(self):
        frame = call(view(-100.37, -50.61, 41, 0.05, 4, 3))
        indexed, color, gray = self.evaluate(
            "courtyard", f"({frame},presentFrame[true]({frame}),presentFrame[false]({frame}))", self.compiled
        )
        palette = make_palette()
        self.assertGreater(len(set(indexed)), 1)
        self.assertEqual(color, [palette[3 * index + channel] for index in indexed for channel in range(3)])
        self.assertEqual(gray, [grayscale_palette(palette)[index] for index in indexed])


if __name__ == "__main__":
    unittest.main()
