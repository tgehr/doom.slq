# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic multi-sector maps for the mesh and ray-walking renderer tests.

A scene is described the way one would draw it: every sector is a list of
loops, counter-clockwise around its inside (so holes run clockwise), and the
linedefs follow from which loops share an edge.  Textures and flats are
generated patterns whose colour says which one was hit and roughly where, so a
frame can be checked against geometry without any real artwork.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import struct

from tests.wad_fixtures import build_wad, make_palette, name

TWO_SIDED = 4
UPPER_UNPEGGED = 8
LOWER_UNPEGGED = 16
SKY_FLAT = "F_SKY1"
SKY_TEXTURE = "SKY1"


@dataclass(frozen=True)
class Pattern:
    """A texture or flat: ``base`` plus a 4x4 grid of ``block``-sized squares."""

    base: int
    width: int = 64
    height: int = 64
    block: int = 0  # 0 paints the whole surface in ``base``

    def at(self, u: int, v: int) -> int:
        if not self.block:
            return self.base
        return self.base + (u % self.width) // self.block % 4 + 4 * ((v % self.height) // self.block % 4)


@dataclass
class Sector:
    loops: list[list[int]]
    floor: int
    ceiling: int
    floor_flat: str
    ceiling_flat: str
    light: int = 160
    wall: str = "WALL"
    upper: str = "UPPER"
    lower: str = "LOWER"


@dataclass
class Side:
    sector: int
    upper: str = "-"
    lower: str = "-"
    middle: str = "-"
    x_offset: int = 0
    y_offset: int = 0


@dataclass
class Line:
    v1: int
    v2: int
    flags: int
    right: Side
    left: Side | None


@dataclass
class Scene:
    vertices: list[tuple[int, int]]
    sectors: list[Sector]
    textures: dict[str, Pattern]
    flats: dict[str, Pattern]
    start: tuple[int, int, int] = (0, 0, 90)
    # (a, b) -> changes for the line that has the directed loop edge a -> b:
    # "flags" is or-ed in; "x_offset", "y_offset", "upper", "lower" and "middle"
    # apply to the side facing the sector whose loop contains a -> b.
    overrides: dict[tuple[int, int], dict] = field(default_factory=dict)
    lines: list[Line] = field(init=False)

    def __post_init__(self) -> None:
        owner: dict[tuple[int, int], int] = {}
        for index, sector in enumerate(self.sectors):
            for loop in sector.loops:
                for a, b in zip(loop, loop[1:] + loop[:1]):
                    if (a, b) in owner:
                        raise ValueError(f"edge {a}->{b} is claimed twice")
                    owner[(a, b)] = index
        self.lines = []
        for (a, b), inside in owner.items():
            other = owner.get((b, a))
            if other is not None and (b, a) < (a, b):
                continue  # emitted from the other direction
            here = self.sectors[inside]
            tweak = self.overrides.get((a, b), {})
            back_tweak = self.overrides.get((b, a), {})
            flags = 1 | tweak.get("flags", 0) | back_tweak.get("flags", 0)
            # The sector lies to the left of a -> b, so it owns the right side of b -> a.
            right = Side(inside, x_offset=tweak.get("x_offset", 0), y_offset=tweak.get("y_offset", 0))
            left = None
            if other is None:
                right.middle = here.wall
            else:
                there = self.sectors[other]
                flags = (flags & ~1) | TWO_SIDED
                right.upper, right.lower = here.upper, here.lower
                left = Side(
                    other, upper=there.upper, lower=there.lower,
                    x_offset=back_tweak.get("x_offset", 0), y_offset=back_tweak.get("y_offset", 0),
                )
            for side, changes in ((right, tweak), (left, back_tweak)):
                for key in ("upper", "lower", "middle"):
                    if side is not None and key in changes:
                        setattr(side, key, changes[key])
            self.lines.append(Line(b, a, flags, right, left))

    def sector_at(self, x, y) -> int | None:
        """Sector containing a point that is on no line (even-odd rule per sector)."""
        for index, sector in enumerate(self.sectors):
            inside = False
            for loop in sector.loops:
                for a, b in zip(loop, loop[1:] + loop[:1]):
                    (ax, ay), (bx, by) = self.vertices[a], self.vertices[b]
                    if (ay > y) != (by > y) and (x - ax) * (by - ay) * (1 if by > ay else -1) < (bx - ax) * (y - ay) * (1 if by > ay else -1):
                        inside = not inside
            if inside:
                return index
        return None

    def crossings(self, px, py, dx, dy) -> list[tuple]:
        """Every line a ray from (px, py) along (dx, dy) crosses, nearest first.

        Each entry is (t, front sector, line, side, along): the ray reaches the
        line at (px, py) + t * (dx, dy), leaving the front sector through its
        right (0) or left (1) side, ``along`` of the way from v1 to v2.  The
        list ends with a one-sided line.  This searches every sidedef of the
        sector the ray is in, so it is exact for rational input and slow.
        """
        current = self.sector_at(px, py)
        found = []
        reached = 0
        while current is not None and len(found) <= 2 * len(self.lines):
            best = None
            for line in self.lines:
                for which, side in ((0, line.right), (1, line.left)):
                    if side is None or side.sector != current:
                        continue
                    ax, ay = self.vertices[line.v1]
                    bx, by = self.vertices[line.v2]
                    ex, ey = bx - ax, by - ay
                    turn = ex * dy - ey * dx
                    # A ray leaves the right side's sector by turning left of v1 -> v2.
                    if turn == 0 or (turn > 0) != (which == 0):
                        continue
                    along = Fraction((ax - px) * dy - (ay - py) * dx) / -turn
                    if along in (0, 1):
                        raise ValueError("the ray runs through a vertex")
                    if not 0 < along < 1:
                        continue
                    t = Fraction((ax - px) * ey - (ay - py) * ex) / -turn
                    if t >= reached and (best is None or t < best[0]):
                        best = (t, current, line, which, along)
            if best is None:
                break
            found.append(best)
            reached = best[0]
            other = best[2].left if best[3] == 0 else best[2].right
            current = None if other is None else other.sector
        return found

    def wad(self) -> bytes:
        """A complete one-map WAD: geometry, generated patches and flats, palette."""
        sides: list[Side] = []
        linedefs = []
        for line in self.lines:
            numbers = []
            for side in (line.right, line.left):
                if side is None:
                    numbers.append(0xFFFF)
                else:
                    numbers.append(len(sides))
                    sides.append(side)
            linedefs.append(struct.pack("<HHHHHHH", line.v1, line.v2, line.flags, 0, 0, *numbers))
        texture_names = sorted(self.textures)
        entries = []
        for patch, texture in enumerate(texture_names):
            pattern = self.textures[texture]
            entries.append(
                struct.pack("<8sihhih", name(texture), 0, pattern.width, pattern.height, 0, 1)
                + struct.pack("<hhhhh", 0, 0, patch, 1, 0)
            )
        offsets = []
        position = 4 + 4 * len(entries)
        for entry in entries:
            offsets.append(position)
            position += len(entry)
        x, y, angle = self.start
        lumps = [
            ("E1M1", b""),
            ("THINGS", struct.pack("<hhHHH", x, y, angle, 1, 7)),
            ("VERTEXES", b"".join(struct.pack("<hh", *vertex) for vertex in self.vertices)),
            ("SIDEDEFS", b"".join(
                struct.pack(
                    "<hh8s8s8sH", side.x_offset, side.y_offset,
                    name(side.upper), name(side.lower), name(side.middle), side.sector,
                )
                for side in sides
            )),
            ("LINEDEFS", b"".join(linedefs)),
            ("SECTORS", b"".join(
                struct.pack(
                    "<hh8s8sHHH", sector.floor, sector.ceiling,
                    name(sector.floor_flat), name(sector.ceiling_flat), sector.light, 0, 0,
                )
                for sector in self.sectors
            )),
        ]
        lumps += [(f"P{index}", _patch(self.textures[texture])) for index, texture in enumerate(texture_names)]
        lumps += [
            (flat, bytes(pattern.at(u, v) for v in range(64) for u in range(64)))
            for flat, pattern in sorted(self.flats.items())
        ]
        lumps += [
            ("PNAMES", struct.pack("<i", len(texture_names)) + b"".join(name(f"P{i}") for i in range(len(texture_names)))),
            ("TEXTURE1", struct.pack(f"<i{len(entries)}I", len(entries), *offsets) + b"".join(entries)),
            ("PLAYPAL", make_palette()),
            ("COLORMAP", bytes(max(0, index - level) for level in range(34) for index in range(256))),
        ]
        return build_wad(lumps)


def _patch(pattern: Pattern) -> bytes:
    columns = []
    for u in range(pattern.width):
        pixels = bytes(pattern.at(u, v) for v in range(pattern.height))
        columns.append(bytes((0, pattern.height, 0)) + pixels + bytes((0, 0xFF)))
    position = 8 + 4 * pattern.width
    offsets = []
    for column in columns:
        offsets.append(position)
        position += len(column)
    return (
        struct.pack("<hhhh", pattern.width, pattern.height, 0, 0)
        + struct.pack(f"<{pattern.width}I", *offsets) + b"".join(columns)
    )


def courtyard(blocks: bool = False) -> Scene:
    """Five-sided hall with a raised platform, a pillar, and a window onto two
    open-air rooms.  No three vertices are collinear except along the window
    wall, and no wall is axis-aligned.

    With ``blocks`` the floors and ceilings carry coordinate grids instead of
    flat colours.  The walls never do: their lengths are not whole numbers, so
    texture columns along them cannot be stated exactly.
    """
    vertices = [
        (-311, -207), (289, -233), (331, 193), (-37, 301), (-353, 151),  # 0-4 hall
        (303, -91), (317, 51),                                           # 5-6 window, on 1-2
        (60, -120), (180, -95), (165, 20), (48, -10),                    # 7-10 platform
        (-200, 60), (-150, 45), (-170, 110),                             # 11-13 pillar
        (520, -140), (560, 90),                                          # 14-15 porch
        (700, -180), (730, 130),                                         # 16-17 yard
    ]
    block = 16 if blocks else 0
    textures = {
        "WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48), "STONE": Pattern(64),
        SKY_TEXTURE: Pattern(240, width=256, height=128),
    }
    flats = {
        "FLOOR": Pattern(96, block=block), "CEIL": Pattern(112, block=block),
        "DECK": Pattern(128, block=block), "GRASS": Pattern(144, block=block),
        SKY_FLAT: Pattern(250),
    }
    sectors = [
        Sector([[0, 1, 5, 6, 2, 3, 4], [7, 10, 9, 8], [11, 13, 12]], 0, 128, "FLOOR", "CEIL", 176),
        Sector([[7, 8, 9, 10]], 24, 112, "DECK", "CEIL", 208, wall="STONE"),
        Sector([[5, 14, 15, 6]], 16, 96, "DECK", SKY_FLAT, 144, wall="STONE"),
        Sector([[14, 16, 17, 15]], 0, 160, "GRASS", SKY_FLAT, 255),
    ]
    return Scene(vertices, sectors, textures, flats, start=(-100, -50, 0))


def gallery() -> Scene:
    """Walls of whole-number length and awkward pegging, for texture alignment.

    A 3-4-5 room with a closed door recess, a step whose riser is unpegged, and
    offsets on some sides.
    """
    vertices = [
        (0, 0), (320, 240), (140, 480), (-180, 240),       # 0-3 room: sides 400, 300, 400, 300
        (80, 60), (160, 120),                              # 4-5 door, on 0-1
        (128, -4), (208, 56),                              # 6-7 door back: 4-6 and 5-7 are 80 long
        (-108, 144), (-36, 48),                            # 8-9 step, on 3-0: 3-8 is 120, 8-9 is 120
        (60, 120), (-12, 216),                             # 10-11 step inner edge
    ]
    textures = {
        "WALL": Pattern(16, block=8), "UPPER": Pattern(32, block=8),
        "LOWER": Pattern(48, block=8), "DOOR": Pattern(64, width=32, height=128, block=8),
    }
    flats = {"FLOOR": Pattern(96, block=16), "CEIL": Pattern(112, block=16), "DECK": Pattern(128, block=16)}
    sectors = [
        Sector([[0, 4, 5, 1, 2, 3, 8, 11, 10, 9]], 0, 120, "FLOOR", "CEIL", 192),
        Sector([[4, 6, 7, 5]], 0, 0, "FLOOR", "CEIL", 192),
        Sector([[8, 9, 10, 11]], 32, 120, "DECK", "CEIL", 192),
    ]
    overrides = {
        (4, 5): {"flags": UPPER_UNPEGGED, "x_offset": 5, "y_offset": 3, "upper": "DOOR"},
        (11, 10): {"flags": LOWER_UNPEGGED, "x_offset": -7, "y_offset": 11},
        (1, 2): {"flags": LOWER_UNPEGGED, "x_offset": 9},
        (2, 3): {"y_offset": -6},
    }
    return Scene(vertices, sectors, textures, flats, start=(60, 260, 270), overrides=overrides)


def cell() -> Scene:
    """Axis-aligned room around an axis-aligned block one step high.

    Every wall runs north-south or east-west, which is what Doom's wall
    contrast keys on and where rays most easily run through vertices.
    """
    vertices = [(0, 0), (256, 0), (256, 192), (0, 192), (96, 64), (160, 64), (160, 128), (96, 128)]
    textures = {"WALL": Pattern(40), "UPPER": Pattern(72), "LOWER": Pattern(104)}
    flats = {"FLOOR": Pattern(136), "CEIL": Pattern(168), "DECK": Pattern(200)}
    sectors = [
        Sector([[0, 1, 2, 3], [4, 7, 6, 5]], 0, 96, "FLOOR", "CEIL", 160),
        Sector([[4, 5, 6, 7]], 16, 80, "DECK", "CEIL", 224),
    ]
    return Scene(vertices, sectors, textures, flats, start=(48, 96, 0))
