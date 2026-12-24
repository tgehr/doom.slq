# SPDX-License-Identifier: GPL-2.0-or-later
"""The ray-walking renderer against an exact reference on synthetic scenes.

Frames come from src/render.slq.  Every pixel that the reference is sure of
must match.
"""

from __future__ import annotations

from fractions import Fraction
import unittest

from tests.map_fixtures import cell, company, courtyard, gallery, haunted, moving_pictures, multitude
from tests.reference_view import ReferenceView, fine_sine
from tests.silq_runner import Project
from tests.wad_fixtures import brightness, make_palette, shown_colors
from tools.embed_wad import Wad, emit_assets

TURN = 1 << 32
SCENES = {
    "courtyard": courtyard, "grounds": lambda: courtyard(blocks=True), "gallery": gallery, "cell": cell,
    "crowd": lambda: courtyard(peopled=True), "gratings": lambda: gallery(furnished=True),
    "pictures": moving_pictures, "haunted": haunted, "multitude": multitude, "company": company,
}
PLAYERS = {"company": 4}  # that there is room for, if it is not one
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
        # What hangs beyond the edge of the step covers it, grating or not.
        view(-20.3, 128.4, 73, 0.1, 64, 64),
    ],
    # More things ahead than the original can draw at once, though not than it sees.
    "multitude": [
        view(-250.4, -100.6, 41, 0.04, 96, 60), view(-20.3, -170.7, 41, 0.17, 96, 60),
        view(-120.7, 40.2, 41, 0.03, 96, 60), view(700.2, -20.4, 41, 0.49, 96, 60), view(100.4, 200.3, 41, 0.53, 96, 60),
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


# Views that take a part of a larger frame, some with two columns for every ray.
WINDOWS = {
    "crowd": [(view(-250.4, -100.6, 41, 0.04, 64, 40), False), (view(230.6, 120.3, 41, 0.62, 96, 60, shading=True), True)],
    "gallery": [(view(60.3, 260.7, 41, 0.37, 48, 30, shading=True), False), (view(60.3, 260.7, 41, 0.87, 64, 40), True)],
    "gratings": [(view(60.3, 260.7, 41, 0.6, 80, 50), False), (view(240.2, 200.6, 41, 0.52, 80, 50, shading=True), True)],
    "cell": [(view(48.3, 96.6, 41, 0.02, 32, 40), False), (view(200.4, 30.2, 41, 0.4, 64, 30), True)],
}
FRAME = (100, 64)  # of those

# Eyes on a two-sided line, on its end point, and with a ray through a vertex.
# Several players, seen by nobody in particular.
COMPANY = [
    view(-100.37, -50.61, 41, 0.06, 96, 60), view(110.4, -61.3, 65, 0.44, 96, 60), view(-60.3, 100.7, 41, 0.87, 96, 60, shading=True),
]
AWKWARD_VIEWS = [
    view(128, 64, 41, 0.1), view(128, 64, 41, 0.6), view(160, 100, 57, 0.45), view(128, 64, 17, 0.1),
    view(96, 64, 41, 0.05), view(96, 64, 41, 0.3), view(96, 64, 41, 0.55), view(96, 64, 41, 0.8),
    ray_through((160, 64), 9, 8), ray_through((96, 128), 5, 5), ray_through((96, 64), 8, 3),
]


def integers(*values: int) -> str:
    return ",".join(f"({value}):int[32]" for value in values)


def eye(spec, tic=0, extra=0, colormap=0) -> str:
    x, y, z, angle, *_ = spec
    return f"({integers(x, y, z, angle - TURN * (angle >> 31), tic, extra, colormap)}):Eye"


def call(spec, tic=0) -> str:
    x, y, z, angle, width, height, shading = spec
    return f"renderStill[{width},{height},{str(shading).lower()}]({integers(x, y, z, angle - TURN * (angle >> 31), tic)})"


def level(skill: int = 3) -> str:
    return f"furnishedLevel(newPlayers(0:int[32],{skill}:int[32]))"


def seen(spec, skill=3, extra=0, colormap=0, tic=0) -> str:
    return f"renderView[{spec[4]},{spec[5]},{str(spec[6]).lower()}]({level(skill)},{eye(spec, tic, extra, colormap)})"


def window(spec, low: bool) -> str:
    return (
        f"renderWindow[{FRAME[0]},{FRAME[1]},{str(spec[6]).lower()}]({level()},{eye(spec)},"
        f"{spec[4]}:int[64],{spec[5]}:int[64],{str(low).lower()}:𝔹)"
    )


SMALL = view(-100.37, -50.61, 41, 0.05, 4, 3)
HAUNTED, BLUR_TIC = view(-40.4, -20.6, 41, 0.07, 96, 72), 5
PLAIN, SHADED = (view(-250.4, -100.6, 41, 0.04, shading=shading) for shading in (False, True))
# What the tests want to know about each scene, so that one program per scene has to be built.
ASKED = {
    name: {
        **{("view", spec): call(spec) for spec in VIEWS.get(name, [])},
        **{("window", *each): window(*each) for each in WINDOWS.get(name, [])},
        **{
            "courtyard": {
                "indexed": call(SMALL), **{
                    (kind, gamma): f"presentFrame[{enabled}]({call(SMALL)},9:int[32],{gamma}:int[32])"
                    for kind, enabled in (("color", "true"), ("gray", "false")) for gamma in (0, 2, 4)
                },
            },
            "cell": {("awkward", spec): call(spec) for spec in AWKWARD_VIEWS},
            "pictures": {("moving", spec, tic): call(spec, tic) for spec, tic in MOVING_VIEWS},
            "haunted": {skill: seen(HAUNTED, skill, tic=BLUR_TIC) for skill in (3, 1, 4)},
            "company": {
                ("together", spec): f"renderView[{spec[4]},{spec[5]},{str(spec[6]).lower()}](startNetGame(0:int[32],3:int[32],4:int[32],(0,0,0):int[32]^3)[0],{eye(spec)})"
                for spec in COMPANY
            },
            "crowd": {
                "plain": seen(PLAIN), "inverse": seen(SHADED, colormap=32), "dim": seen(SHADED),
                "bright": seen(SHADED, extra=1), "brighter": seen(SHADED, extra=9),
            },
        }.get(name, {}),
    }
    for name in SCENES
}


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenes = {name: make() for name, make in SCENES.items()}
        cls.got = {}
        for name, scene in cls.scenes.items():
            project = Project(emit_assets(Wad(scene.wad(), f"{name}.wad"), "E1M1", players=PLAYERS.get(name, 1))[0])
            try:
                values = project.evaluate(
                    [f"measure({each})" for each in ASKED[name].values()], ["src/world.slq", "src/images.slq", "src/render.slq", "src/game.slq"]
                )
            finally:
                project.close()
            cls.got[name] = dict(zip(ASKED[name], values))

    def assert_matches_reference(self, name: str, spec, frame: list[int], least: float, nudge=Fraction(0), tic=0, low=False):
        x, y, z, angle, width, height, shading = spec
        expected = ReferenceView(self.scenes[name], x, y, z, angle, width, height, shading, nudge, tic).decided(low)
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
            for spec in specs:
                with self.subTest(scene=name, view=spec):
                    self.assert_matches_reference(name, spec, self.got[name]["view", spec], 0.45)

    def test_players_have_clothes_of_their_own(self):
        views = [(spec, self.got["company"]["together", spec]) for spec in COMPANY]
        for spec, frame in views:
            with self.subTest(view=spec):
                self.assert_matches_reference("company", spec, frame, 0.4)
        # Between them, these show some of the changed colours of each.
        shown = {color for spec, frame in views if not spec[6] for color in frame}
        for first in (32, 64, 96):
            self.assertTrue(shown & {*range(first, first + 16)}, first)

    def test_views_that_do_not_fill_the_frame(self):
        for name, windows in WINDOWS.items():
            for spec, low in windows:
                frame, lines = self.got[name]["window", spec, low]
                x, y, z, angle, width, height, shading = spec
                with self.subTest(scene=name, view=spec, low=low):
                    rows = [frame[FRAME[0] * row:FRAME[0] * (row + 1)] for row in range(FRAME[1])]
                    self.assert_matches_reference(name, spec, [each for row in rows[:height] for each in row[:width]], 0.4, low=low)
                    self.assertEqual({each for row in rows[:height] for each in row[width:]} | {each for row in rows[height:] for each in row}, {0})
                    if low:
                        self.assertTrue(all(row[0:width:2] == row[1:width:2] for row in rows[:height]))
                        continue
                    # Each line that a ray has met is marked for the automap.
                    met = ReferenceView(self.scenes[name], x, y, z, angle, width, height, shading).met_lines()
                    marked = {line for line in range(len(self.scenes[name].lines)) if lines[2 * line + 1] & 8}
                    self.assertEqual(marked, met)
                    self.assertTrue(0 < len(met) < len(self.scenes[name].lines))

    def test_awkward_eyes_see_what_a_nudged_eye_sees(self):
        for spec in AWKWARD_VIEWS:
            frame = self.got["cell"]["awkward", spec]
            with self.subTest(view=spec):
                self.assertNotIn(0, frame, "a pixel was left undrawn")
                self.assert_matches_reference("cell", spec, frame, 0.6, nudge=Fraction(1, 1 << 30))

    def test_sky_and_animated_pictures(self):
        frames = [self.got["pictures"]["moving", spec, tic] for spec, tic in MOVING_VIEWS]
        for (spec, tic), frame in zip(MOVING_VIEWS, frames):
            with self.subTest(view=spec, tic=tic):
                self.assert_matches_reference("pictures", spec, frame, 0.3, tic=tic)
        self.assertEqual(frames[0], frames[1])  # nothing changes within eight tics
        self.assertNotEqual(frames[1], frames[2])

    def test_present_frame_applies_the_palette(self):
        got = self.got["courtyard"]
        self.assertGreater(len(set(got["indexed"])), 1)
        for gamma, exponent in ((0, 1), (2, 0.75), (4, 0.5)):
            colors = shown_colors(make_palette(9), exponent)
            self.assertEqual(got["color", gamma], [part for index in got["indexed"] for part in colors[index]])
            self.assertEqual(got["gray", gamma], [brightness(colors[index]) for index in got["indexed"]])

    def test_partly_invisible_things_blur_what_is_behind_them(self):
        width, height = HAUNTED[4:6]
        nobody, demon, spectre = (self.got["haunted"][skill] for skill in (3, 1, 4))
        covered = [before != after for before, after in zip(nobody, demon)]
        self.assertGreater(sum(covered), 200)
        expected = list(nobody)
        for column in range(width):
            for row in range(height):
                if covered[row * width + column]:
                    step = 1 if FUZZ[(row + 7 * column + BLUR_TIC) % 50] == "+" else -1
                    source = min(max(row + step, 0), height - 1)
                    expected[row * width + column] = max(0, expected[source * width + column] - 6)
        self.assertEqual(spectre, expected)

    def test_colour_maps_and_added_light(self):
        plain, inverse, dim, bright, brighter = (
            self.got["crowd"][name] for name in ("plain", "inverse", "dim", "bright", "brighter")
        )
        # The fixture's colour map n subtracts n; the sky (240) is never mapped.
        self.assertEqual(inverse, [c if c == 240 else max(0, c - 32) for c in plain])
        self.assertTrue(all(a <= b <= c for a, b, c in zip(dim, bright, plain)))
        self.assertNotEqual(dim, bright)
        self.assertEqual(brighter, plain)


if __name__ == "__main__":
    unittest.main()
