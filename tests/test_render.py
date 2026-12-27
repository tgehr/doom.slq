# SPDX-License-Identifier: GPL-2.0-or-later
"""The view on screens that the original does not have, that from anywhere, and the way from a frame to the screen.

What the view should be is what the original draws, on a screen of another size when other numbers
for that are compiled into it (see ``resized`` in tests/reference).  At its own size, tests/test_original.py
compares what somebody sees who plays.
"""

from __future__ import annotations

import unittest
import zlib

from tests import reference, scenarios
from tests.silq_runner import Project
from tests.test_original import runs
from tests.wad_fixtures import brightness, make_palette, shown_colors
from tools.embed_wad import Wad, emit_assets

FRAME = [0, 1, 37, 96, 128, 200, 254, 255, 3, 60, 90, 17, 41, 199, 2, 100, 250, 249, 9, 11, 222, 121]
SIZE = "11,2"
GAMMAS = ((0, 1), (2, 0.75), (4, 0.5))  # settings, and the exponents that they stand for


def call(size: tuple[int, int], scenario: scenarios.Scenario, first: int = 1, last: int = 0) -> str:
    commands = scenario.commands[:last] if last >= first else scenario.commands
    return (
        f"traceView[{size[0]},{size[1]}]({scenarios.map_of(scenario)}:!int[32],{scenario.skill}:!int[32],"
        f"[{runs(commands)}]:!int[32][],{first},{last})"
    )


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wad, markers = scenarios.scenario_wad("views")
        source, cls.metadata = emit_assets(Wad(cls.wad, "views.wad"), markers)
        cls.project = Project(source)
        cls.addClassCleanup(cls.project.close)
        presented = {
            (kind, gamma): f"measure({call}(frameOf[{SIZE}]({FRAME}:uint[8]^{len(FRAME)}),9:int[32],{gamma}:int[32]))"
            for kind, call in (("color", f"presentFrame[{SIZE},true]"), ("gray", f"presentFrame[{SIZE},false]"), ("words", f"presentWords[{SIZE}]"))
            for gamma, _ in GAMMAS
        }
        asked = {name: call(*each) for name, each in scenarios.VIEWS.items()} | presented
        cls.got = dict(zip(asked, cls.project.evaluate(list(asked.values()), ["src/trace.slq", "src/frames.slq"])))

    def test_views_of_other_sizes(self):
        golden = scenarios.read_golden()
        original = reference.program() is not None
        for name, view in scenarios.VIEWS.items():
            with self.subTest(name):
                screens = [0, *self.got[name][0]]
                wanted, got = golden[name], (len(screens), scenarios.sampled([0] * len(screens), screens))
                if original:
                    there = scenarios.original_view(view, self.wad, self.metadata)
                    self.assertEqual((len(there.digests), scenarios.sampled(there.digests, there.screens)), wanted, "the recorded digests are out of date")
                if got == wanted:
                    continue
                if not original:
                    self.fail("set DOOMGENERIC to a checkout of doomgeneric to see what the difference is")
                bad = next(tic for tic, (a, b) in enumerate(zip(there.screens, screens)) if tic and a != b)
                here = self.project.evaluate([call(*view, bad, bad)], "src/trace.slq")[0][1][0]
                there = scenarios.original_view(view, self.wad, self.metadata, bad, bad)
                self.fail(f"first difference after tic {bad}\n" + "\n".join(reference.picture_differences(there.pictures[bad], bytes(here), view[0][0])))

    def test_views_from_anywhere(self):
        wad, markers, eyes = scenarios.anywhere()
        source, metadata = emit_assets(Wad(wad, "anywhere.wad"), markers)
        project = Project(source)
        try:
            lists = (",".join(f"({value})" for eye in each for value in eye) for each in eyes)
            results = project.evaluate([f"viewsFrom({level}:!int[32],3:!int[32],[{each}]:!int[32][])" for level, each in enumerate(lists)], "src/trace.slq")
        finally:
            project.close()
        golden = scenarios.read_golden()
        for marker, places, views in zip(markers, eyes, results):
            with self.subTest(marker):
                if reference.program() is not None:
                    there = reference.run(reference.program(), wad, metadata, marker, 3, [], eyes=places).pictures
                    for number, place in enumerate(places):
                        self.assertEqual(bytes(views[number]), there[number], f"from {place}")
                self.assertEqual((len(views), [zlib.crc32(bytes(view)) for view in views]), golden[f"anywhere-{marker}"])

    def test_present_frame_applies_the_palette(self):
        for gamma, exponent in GAMMAS:
            colors = shown_colors(make_palette(9), exponent)
            self.assertEqual(self.got["color", gamma], [part for index in FRAME for part in colors[index]])
            self.assertEqual(self.got["gray", gamma], [brightness(colors[index]) for index in FRAME])
            # Here are eight bytes in a number, and zeros at the end of a row that does not fill the last one.
            padded = [index for row in range(0, 22, 11) for index in [*FRAME[row:row + 11], *[0] * 5]]
            self.assertEqual(b"".join((word % (1 << 64)).to_bytes(8, "little") for word in self.got["words", gamma]), bytes(part for index in padded for part in colors[index]))


if __name__ == "__main__":
    unittest.main()
