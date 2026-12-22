# SPDX-License-Identifier: GPL-2.0-or-later
"""What is drawn in front of the view, at sizes that the original does not have.

At the original's size tests/test_original.py compares it with the original.
"""

from __future__ import annotations

import unittest

from tests.map_fixtures import SpriteArt, courtyard, episode_wad
from tests.screen_fixtures import screen_art, weapon_art
from tests.silq_runner import Project
from tools import doom_screens
from tools.embed_wad import Wad, emit_assets

ENTRY = 5  # numbers per picture in a list (PICTURE in src/pictures.slq)


def painted(width: int, height: int, pictures: list[tuple[SpriteArt, list[int]]], background: int) -> list[int]:
    """Every pixel shows what lies under its middle on a screen of 320 by 200."""
    pixels = [background] * (width * height)
    for art, (x, y, corner, size) in pictures:
        (left, top), (columns, rows) = divmod(corner, 256), divmod(size, 256)
        for row in range(height):
            v = (2 * row + 1) * 200 // (2 * height) - y
            for column in range(width):
                u = (2 * column + 1) * 320 // (2 * width) - x
                if left <= u < left + columns and top <= v < top + rows and art.pattern.opaque(u, v):
                    pixels[row * width + column] = art.pattern.at(u, v)
    return pixels


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.art = screen_art()
        wad = episode_wad([courtyard()], pictures=cls.art, weapons=weapon_art())
        cls.project = Project(emit_assets(Wad(wad, "screens.wad"), "E1M1")[0])

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    def test_pictures_at_any_size(self):
        # A card and the shotgun, a message that is too long for a line, and part of a picture.
        state = "furnished(initialDoomState())"
        lists = f"partPlaced(overView({state}),PIC_STBAR,20:int[32],3:int[32],100:int[32],5:int[32],33:int[32],20:int[32])"
        sizes = [(320, 200), (640, 400), (200, 133), (37, 29), (330, 50)]
        listed, *frames = self.project.evaluate(
            [f"measure({lists})", *(f"measure(painted[{w},{h}](array({w}*{h},77:uint[8]),{lists}))" for w, h in sizes)],
            ["generated/doom1_assets.slq", "src/pictures.slq", "src/display.slq", "src/doom.slq", "src/trace.slq"],
        )
        count = listed[0]
        entries = [listed[1 + ENTRY * number:1 + ENTRY * (number + 1)] for number in range(count)]
        self.assertGreater(count, 50)
        self.assertEqual(entries[-1][1:], [20, 3, 100 * 256 + 5, 33 * 256 + 20])
        pictures = [(self.art[doom_screens.PICTURES[number]], place) for number, *place in entries]
        self.assertLessEqual(max(x + (size >> 8) for _, (x, _, _, size) in pictures[:-1]), 320)
        for (width, height), frame in zip(sizes, frames):
            with self.subTest((width, height)):
                self.assertEqual(frame, painted(width, height, pictures, 77))


if __name__ == "__main__":
    unittest.main()
