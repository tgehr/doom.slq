# SPDX-License-Identifier: GPL-2.0-or-later
"""The ray-walking renderer against an exact reference on synthetic scenes.

Frames come from src/render.slq.  Every pixel that the reference is sure of
must match.
"""

from __future__ import annotations

from fractions import Fraction
import unittest

from tests.map_fixtures import cell, courtyard, gallery, haunted, moving_pictures
from tests.reference_view import ReferenceView, fine_sine
from tests.silq_runner import Project
from tests.wad_fixtures import make_palette
from tools.embed_wad import Wad, emit_assets, grayscale_palette

TURN = 1 << 32
SCENES = {
    "courtyard": courtyard, "grounds": lambda: courtyard(blocks=True), "gallery": gallery, "cell": cell,
    "crowd": lambda: courtyard(peopled=True), "gratings": lambda: gallery(furnished=True),
    "pictures": moving_pictures, "haunted": haunted,
}
# fuzzoffset in r_draw.c: whether a blurred pixel comes from below or above.
FUZZ = "+-+-++-++-+++-+++----+--++++-+-++--++----++++-++-+"


def view(x, y, z, turn, width=64, height=40, shading=False):
    return (round(x * 65536), round(y * 65536), round(z * 65536), int(turn * TURN), width, height, shading)


VIEWS = {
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
    # Things in front of, behind, on and beyond a platform, a pillar, a window.
    "crowd": [
        view(-250.4, -100.6, 41, 0.04, 96, 60), view(-20.3, -170.7, 41, 0.17, 96, 60),
        view(230.6, 120.3, 41, 0.62, 96, 60), view(700.2, -20.4, 41, 0.49, 96, 60),
        view(-300.1, 60.8, 41, 0.97, 96, 60, shading=True), view(400.6, -30.2, 57, 0.47, 96, 60, shading=True),
        view(110.4, -40.3, 65, 0.02, 96, 60), view(-20.6, 200.2, 41, 0.80, 48, 64),
        view(-180.2, 90.4, 20, 0.95, 96, 60), view(200.7, -150.3, 100, 0.4, 96, 60),
        # Tops cut off by a lower ceiling in between; a floor edge that must not cut.
        view(393.37, -28.39, 76, 0.41, 96, 60), view(527.37, 23.61, 76, 0.43, 96, 60),
        view(124.37, 120.61, 25, 0.67, 96, 60), view(348.37, 48.61, 26, 0.61, 96, 60),
    ],
    # The same through hanging and standing gratings, from both sides.
    "gratings": [
        *(view(60.3, 260.7, 41, turn, 96, 60) for turn in (0.52, 0.6, 0.7, 0.8)),
        view(240.2, 200.6, 41, 0.52, 96, 60), view(-20.3, 128.4, 73, 0.05, 96, 60),
        view(-20.3, 128.4, 73, 0.2, 96, 60, shading=True), view(90.2, 90.6, 41, 0.4, 96, 60, shading=True),
        view(-120.6, 230.3, 41, 0.9, 96, 60),
        view(12.37, 208.61, 10, 0.79, 96, 60), view(29.37, 172.61, 25, 0.57, 96, 60),
    ],
}

# The same eye at tics on both sides of every kind of change of picture.
MOVING_VIEWS = [(view(30.3, 200.6, 41, 0.12, 96, 60), tic) for tic in (0, 7, 8, 16, 24, 95)] + [
    (view(200.7, 330.4, 65, 0.55, 96, 60), tic) for tic in (0, 9, 20)
]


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


def call(spec, tic=0) -> str:
    x, y, z, angle, width, height, shading = spec
    angle -= TURN * (angle >> 31)
    return (
        f"renderStill[{width},{height},{'true' if shading else 'false'}]"
        f"({x}:int[32],{y}:int[32],{z}:int[32],({angle}):int[32],{tic}:int[32])"
    )


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenes = {name: make() for name, make in SCENES.items()}
        cls.projects = {}
        for name, scene in cls.scenes.items():
            assets, _ = emit_assets(Wad(scene.wad(), f"{name}.wad"), "E1M1")
            cls.projects[name] = Project(assets)

    @classmethod
    def tearDownClass(cls):
        for project in getattr(cls, "projects", {}).values():
            project.close()

    def frames(self, name: str, specs: list) -> list[list[int]]:
        return self.projects[name].evaluate([f"measure({call(spec)})" for spec in specs], "src/render.slq")

    def assert_matches_reference(self, name: str, spec, frame: list[int], least: float, nudge=Fraction(0), tic=0):
        x, y, z, angle, width, height, shading = spec
        expected = ReferenceView(self.scenes[name], x, y, z, angle, width, height, shading, nudge, tic).decided()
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
        for name, specs in VIEWS.items():
            for spec, frame in zip(specs, self.frames(name, specs)):
                with self.subTest(scene=name, view=spec):
                    self.assert_matches_reference(name, spec, frame, 0.45)

    def test_awkward_eyes_see_what_a_nudged_eye_sees(self):
        for spec, frame in zip(AWKWARD_VIEWS, self.frames("cell", AWKWARD_VIEWS)):
            with self.subTest(view=spec):
                self.assertNotIn(0, frame, "a pixel was left undrawn")
                self.assert_matches_reference("cell", spec, frame, 0.6, nudge=Fraction(1, 1 << 30))

    def test_sky_and_animated_pictures(self):
        frames = self.projects["pictures"].evaluate(
            [f"measure({call(spec, tic)})" for spec, tic in MOVING_VIEWS], "src/render.slq"
        )
        for (spec, tic), frame in zip(MOVING_VIEWS, frames):
            with self.subTest(view=spec, tic=tic):
                self.assert_matches_reference("pictures", spec, frame, 0.3, tic=tic)
        self.assertEqual(frames[0], frames[1])  # nothing changes within eight tics
        self.assertNotEqual(frames[1], frames[2])

    def test_present_frame_applies_the_palette(self):
        frame = call(view(-100.37, -50.61, 41, 0.05, 4, 3))
        indexed, color, gray = self.projects["courtyard"].evaluate(
            [f"measure({each})" for each in (frame, f"presentFrame[true]({frame},9:int[32])", f"presentFrame[false]({frame},9:int[32])")],
            ["src/images.slq", "src/render.slq"],
        )
        palette = make_palette(9)
        self.assertGreater(len(set(indexed)), 1)
        self.assertEqual(color, [palette[3 * index + channel] for index in indexed for channel in range(3)])
        self.assertEqual(gray, [grayscale_palette(palette)[index] for index in indexed])

    def test_partly_invisible_things_blur_what_is_behind_them(self):
        x, y, z, angle, *_ = view(-40.4, -20.6, 41, 0.07)
        width, height, tic = 96, 72, 5

        def seen(skill: int) -> str:
            eye = ",".join(f"({value}):int[32]" for value in (x, y, z, angle, tic, 0, 0))
            return f"measure(renderView[{width},{height},false](furnishedLevel(newPlayer(0:int[32],{skill}:int[32])),({eye}):Eye))"

        nobody, demon, spectre = self.projects["haunted"].evaluate(
            [seen(3), seen(1), seen(4)], ["src/world.slq", "src/render.slq"]
        )
        covered = [before != after for before, after in zip(nobody, demon)]
        self.assertGreater(sum(covered), 200)
        expected = list(nobody)
        for column in range(width):
            for row in range(height):
                if covered[row * width + column]:
                    step = 1 if FUZZ[(row + 7 * column + tic) % 50] == "+" else -1
                    source = min(max(row + step, 0), height - 1)
                    expected[row * width + column] = max(0, expected[source * width + column] - 6)
        self.assertEqual(spectre, expected)

    def test_colour_maps_and_added_light(self):
        x, y, z, angle, *_ = view(-250.4, -100.6, 41, 0.04)

        def seen(extra: int, colormap: int, shading: str) -> str:
            eye = ",".join(f"({value}):int[32]" for value in (x, y, z, angle, 0, extra, colormap))
            return f"measure(renderView[64,40,{shading}](furnishedLevel(newPlayer(0:int[32],3:int[32])),({eye}):Eye))"

        plain, inverse, dim, bright, brighter = self.projects["crowd"].evaluate(
            [seen(0, 0, "false"), seen(0, 32, "true"), seen(0, 0, "true"), seen(1, 0, "true"), seen(9, 0, "true")],
            ["src/world.slq", "src/render.slq"],
        )
        # The fixture's colour map n subtracts n; the sky (240) is never mapped.
        self.assertEqual(inverse, [c if c == 240 else max(0, c - 32) for c in plain])
        self.assertTrue(all(a <= b <= c for a, b, c in zip(dim, bright, plain)))
        self.assertNotEqual(dim, bright)
        self.assertEqual(brighter, plain)


if __name__ == "__main__":
    unittest.main()
