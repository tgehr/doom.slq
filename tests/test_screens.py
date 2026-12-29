# SPDX-License-Identifier: GPL-2.0-or-later
"""What is drawn in front of the view and instead of it, at sizes that the original does not have.

At the original's size tests/test_original.py compares it with the original.
"""

from __future__ import annotations

import unittest

from tests.map_fixtures import SpriteArt, courtyard, game_wad
from tests.screen_fixtures import screen_art, weapon_art
from tests.silq_runner import Project
from tools import doom_info, doom_screens
from tools.embed_wad import Wad, emit_assets

SIZES = [(320, 200), (640, 400), (200, 133), (37, 29), (330, 50)]
MELTING = [(position, tics) for position in (0, 77, 250) for tics in (1, 5, 13, 24, 40)]
MAPS = [(320, 200), (640, 400), (130, 70)]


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


def melted(width: int, height: int, old: list[int], new: int, position: int, tics: int) -> list[int]:
    """The old screen on its way down in front of one with the colour ``new``, after so many tics of f_wipe.c."""
    chance = (doom_info.RANDOM[(position + 1 + number) % 256] for number in range(320))
    starts = [-(next(chance) % 16)]
    while len(starts) < 160:
        starts.append(max(-15, min(0, starts[-1] + next(chance) % 3 - 1)))
    depths = []
    for start in starts:
        depth = 0
        for tic in range(tics + start):
            depth += min(depth + 1 if depth < 16 else 8, 200 - depth)
        depths.append(depth)
    pixels = []
    for row in range(height):
        for column in range(width):
            depth = depths[(2 * column + 1) * 320 // (2 * width) // 2]
            covered = sum((2 * each + 1) * 200 // (2 * height) < depth for each in range(height))
            pixels.append(new if row < covered else old[(row - covered) * width + column])
    return pixels


def filled(size: tuple[int, int], color: int) -> str:
    """A frame in one colour, in Silq."""
    return f"frameOf[{size[0]},{size[1]}](vector({size[0] * size[1]},{color}:uint[8]))"


def pixels(size: tuple[int, int], frame: str) -> str:
    """What is in a frame, with a number for each pixel."""
    return f"measure(pixelsOf[{size[0]},{size[1]}]({frame}))"


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        art = screen_art()
        cls.art = [art[lump] for lump in doom_screens.pictures([1])]
        wad = game_wad([courtyard()], pictures=art, weapons=weapon_art())
        # A card and the shotgun, a message that is too long for a line, and part of a picture.
        state = "furnished(initialDoomState())"
        pictures = f"partPlaced(overBackground({state}[0][0],{state}[1][0]),PIC_STBAR,20:int[32],3:int[32],100:int[32],5:int[32],33:int[32],20:int[32])"
        title = "painted[96,64](blackFrame[96,64](),placed(noPictures(),PIC_TITLEPIC,0:int[32],0:int[32]),-(1:int[32]),vector(96,0:int[32]))[0]"
        # The lines of the first view have been seen when the map is opened.
        opened = "playKeys(screenOf[320,200,true](initialDoomState(),0)[1],single(8192:uint[64]))"
        looked = f"{opened}[0],recordFor({opened}[0][0],0:int[32]),{opened}[1][0]"
        expressions = {
            "pictures": f"measure({pictures})", "title": pixels((96, 64), title),
            **{
                ("pictures", size): pixels(size, f"painted[{size[0]},{size[1]}]({filled(size, 77)},{pictures},-(1:int[32]),vector({size[0]},0:int[32]))[0]")
                for size in SIZES
            },
            **{
                ("melt", *case): pixels((96, 64), f"melted[96,64]({title},{filled((96, 64), 250)},{case[0]}:int[32],{case[1]}:int[32])[0]")
                for case in MELTING
            },
            **{
                ("map", size): pixels(size, f"mapView[{size[0]},{size[1]},viewRows({size[1]})]({looked})[0]")
                for size in MAPS
            },
        }
        project = Project(emit_assets(Wad(wad, "screens.wad"), "E1M1")[0])
        try:
            values = project.evaluate(list(expressions.values()), [
                "generated/doom1_assets.slq", "src/world.slq", "src/frames.slq", "src/pictures.slq", "src/melt.slq", "src/automap.slq", "src/game.slq",
                "src/display.slq", "src/doom.slq", "src/trace.slq",
            ])
        finally:
            project.close()
        cls.got = dict(zip(expressions, values))

    def test_pictures(self):
        # In a list are two words with four numbers for each picture (Pictures in src/pictures.slq).
        words, count, _ = self.got["pictures"]
        numbers = [[(word >> 16 * k) % (1 << 16) for word in words[2 * number:2 * number + 2] for k in range(4)] for number in range(count)]
        entries = [
            [picture, *(each - (each >> 15 << 16) for each in (x, y)), left * 256 + top, width * 256 + height]
            for picture, x, y, _, left, top, width, height in numbers
        ]
        self.assertGreater(len(entries), 50)
        self.assertEqual(entries[-1][1:], [20, 3, 100 * 256 + 5, 33 * 256 + 20])
        pictures = [(self.art[number], place) for number, *place in entries]
        self.assertLessEqual(max(x + (size >> 8) for _, (x, _, _, size) in pictures[:-1]), 320)
        for width, height in SIZES:
            with self.subTest((width, height)):
                self.assertEqual(self.got["pictures", (width, height)], painted(width, height, pictures, 77))

    def test_melting(self):
        old = self.got["title"]
        self.assertGreater(len(set(old)), 8)
        for position, tics in MELTING:
            with self.subTest(position=position, tics=tics):
                self.assertEqual(self.got["melt", position, tics], melted(96, 64, old, 250, position, tics))

    def test_automap(self):
        """The same lines at any size: what is lit in one picture is next to something of the same colour in another."""
        def lit(size: tuple[int, int]) -> dict[int, set[tuple[int, int]]]:
            """Pixels by colour, in places of the original's screen."""
            found: dict[int, set[tuple[int, int]]] = {}
            for place, color in enumerate(self.got["map", size]):
                if color:
                    row, column = divmod(place, size[0])
                    found.setdefault(color, set()).add(((2 * column + 1) * 160 // size[0], (2 * row + 1) * 100 // size[1]))
            return found

        original = lit(MAPS[0])
        self.assertLessEqual({96, 176, 209}, set(original))  # middle, walls and the player
        self.assertLess(max(y for places in original.values() for _, y in places), 168)
        for size in MAPS[1:]:
            other, reach = lit(size), max(2, 2 * 320 // size[0], 2 * 200 // size[1])
            with self.subTest(size):
                for color, places in original.items():
                    if color == 96:
                        continue
                    for one, two in ((places, other[color]), (other[color], places)):
                        for x, y in one:
                            # The middle covers one pixel of a line at most.
                            self.assertTrue(any((x + dx, y + dy) in two for dx in range(-reach, reach + 1) for dy in range(-reach, reach + 1)), (color, x, y))


if __name__ == "__main__":
    unittest.main()
