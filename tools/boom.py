# SPDX-License-Identifier: GPL-2.0-or-later
"""What levels for Boom have on top of what the original knows.

This follows P_SpawnScrollers, P_SpawnFriction, P_SpawnPushers, P_SpawnSpecials and
P_InitPicAnims of p_spec.c, P_InitSwitchList of p_switch.c, P_LoadSideDefs2,
P_LoadLineDefs2 and P_CreateBlockMap of p_setup.c, R_InitTranMap of r_data.c, and
r_patch.c in PrBoom+ 2.6.66 (Copyright (C) 1999 by id Software, Chi Hoang, Lee
Killough, Jim Flynn, Rand Phares, Ty Halderman; Copyright (C) 1999-2006 by Colin
Phipps, Florian Schulze, Andrey Budko and others), at compatibility level 9, which is
Boom 2.02.
"""

from __future__ import annotations

from dataclasses import dataclass
import functools
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from tools.level import Level, Line

from tools.wad import Wad, name_bytes, records

UNIT = 65536
CARRYFACTOR = 6144  # 0.09375: how much slower things move than the floor below them
# What moves (enum in scroll_t), and then what else acts on things.
SIDE, FLOOR, CEILING, CARRY, FRICTION, PUSH, WIND, CURRENT = range(8)


@dataclass(frozen=True)
class Current:
    """Something that moves a texture or things all the time (scroll_t, friction_t, pusher_t)."""
    kind: int
    dx: int  # of FRICTION, the friction, and the factor for moves
    dy: int
    target: int  # a sector, or a side by its number in the WAD
    control: int = -1  # the sector whose heights decide about it
    accelerates: bool = False


def _wrapped(value: int) -> int:
    return (value + 2 ** 31) % 2 ** 32 - 2 ** 31


def fixed_mul(a: int, b: int) -> int:
    return _wrapped(a * b >> 16)


def fixed_div(a: int, b: int) -> int:
    if abs(a) >> 14 >= abs(b):
        return -(2 ** 31) if (a < 0) != (b < 0) else 2 ** 31 - 1
    quotient = (abs(a) << 16) // abs(b)
    return _wrapped(-quotient if (a < 0) != (b < 0) else quotient)


def distance(dx: int, dy: int) -> int:
    """P_AproxDistance."""
    dx, dy = abs(dx), abs(dy)
    return dx + dy - (min(dx, dy) >> 1)


def along_wall(level: Level, line: int, dx: int, dy: int) -> tuple[int, int]:
    """Add_WallScroller: how a texture moves so that it goes with something that moves over the map."""
    from tools.level import fine_sine
    from tools.embed_wad import tangent_angle_table

    lx, ly = level.reach(line)
    longer, shorter = max(abs(lx), abs(ly)), min(abs(lx), abs(ly))
    angle = tangent_angle_table()[fixed_div(shorter, longer) >> 5]
    length = fixed_div(longer, fine_sine()[(angle + 2 ** 30) % 2 ** 32 >> 19])
    return (
        -fixed_div(fixed_mul(dy, ly) + fixed_mul(dx, lx), length),
        -fixed_div(fixed_mul(dx, ly) - fixed_mul(dy, lx), length),
    )


def currents(level: Level) -> list[Current]:
    """In the order in which they are made."""
    tagged = lambda line: [number for number, sector in enumerate(level.sectors) if sector.tag == level.lines[line].tag]
    found = []
    for number, line in enumerate(level.lines):
        special = line.special
        length = level.reach(number)
        dx, dy = (each >> 5 for each in length)
        control, accelerates = -1, False
        if 245 <= special <= 249:
            special += 5
            control = level.side_sector(number, 0)
        elif 214 <= special <= 218:
            special += 36
            control, accelerates = level.side_sector(number, 0), True
        if special == 250:
            found += [Current(CEILING, -dx, dy, sector, control, accelerates) for sector in tagged(number)]
        if special in (251, 253):
            found += [Current(FLOOR, -dx, dy, sector, control, accelerates) for sector in tagged(number)]
        if special in (252, 253):
            dx, dy = fixed_mul(dx, CARRYFACTOR), fixed_mul(dy, CARRYFACTOR)
            found += [Current(CARRY, dx, dy, sector, control, accelerates) for sector in tagged(number)]
        if special == 254:
            for other, each in enumerate(level.lines):
                if each.tag == line.tag and other != number:
                    found.append(Current(SIDE, *along_wall(level, other, dx, dy), each.sides[0], control, accelerates))
        if special == 255:
            side = level.side(number, 0)
            found.append(Current(SIDE, -side.x_offset * UNIT, side.y_offset * UNIT, line.sides[0]))
        if special in (48, 85):
            found.append(Current(SIDE, UNIT if special == 48 else -UNIT, 0, line.sides[0]))
    for number, line in enumerate(level.lines):
        if line.special == 223:
            friction = 0x1EB8 * (distance(*level.reach(number)) >> 16) // 0x80 + 0xD000
            factor = _quotient((0x10092 - friction) * 0x70, 0x158) if friction > 0xE800 else _quotient((friction - 0xDB34) * 0xA, 0x80)
            found += [Current(FRICTION, friction, factor, sector) for sector in tagged(number)]
    for number, line in enumerate(level.lines):
        if 224 <= line.special <= 226:
            kind = (WIND, CURRENT, PUSH)[line.special - 224]
            found += [Current(kind, *(each >> 16 for each in level.reach(number)), sector) for sector in tagged(number)]
    return found


def switches(wad: Wad) -> list[tuple[str, str, int]] | None:
    """P_InitSwitchList: both faces of each switch, and which games have it, if the WAD says so."""
    found = []
    place = wad.place("SWITCHES")
    for off, on, first in () if place is None else records(wad.bytes(wad.lumps[place]), "SWITCHES", 20, "<9s9sh"):
        if not first:
            break
        found.append((name_bytes(off[:8]), name_bytes(on[:8]), first))
    return None if place is None else found


def animations(wad: Wad) -> list[tuple[bool, str, str, int]] | None:
    """P_InitPicAnims: walls (or else floors and ceilings) that change, from which one to which one and after how many tics, if the WAD says so."""
    found = []
    place = wad.place("ANIMATED")
    if place is None:
        return None
    data = wad.bytes(wad.lumps[place])
    for start in range(0, len(data) - 22, 23):
        if data[start] == 0xFF:
            break
        found.append((data[start] != 0, name_bytes(data[start + 10:start + 18]), name_bytes(data[start + 1:start + 9]), int.from_bytes(data[start + 19:start + 23], "little")))
    return found


def taken_from(level: Level, special: int) -> dict[int, int]:
    """By their numbers, the sectors that have something from another one, which is in front of a line of this type: which one that is.

    Of 242 that are the heights of the surface of water, or of something like that, of 213 and 261 the light of the floor and the
    ceiling.
    """
    return {
        number: level.side_sector(place, 0)
        for place, line in enumerate(level.lines) if line.special == special
        for number, sector in enumerate(level.sectors) if sector.tag == line.tag
    }


def skies(level: Level) -> dict[int, int]:
    """By their numbers, the sectors whose sky is the upper texture in front of a line: which line that is.  This has come with MBF."""
    return {
        number: place
        for place, line in enumerate(level.lines) if line.special in (271, 272)
        for number, sector in enumerate(level.sectors) if sector.tag == line.tag
    }


WATER, FILTER = 242, 260
FILTER_SIZE = 256 * 256
PREDEFINED = ("COLORMAP", "WATERMAP")  # colour maps that there are in any case


class Names:
    """What stands in the place of textures on some sides (P_LoadSideDefs2): colour maps for the view under and above a surface, and filters."""

    def __init__(self, wad: Wad, lines: Sequence[Line]) -> None:
        self.wad = wad
        self.kinds = {line.sides[0]: line.special for line in lines if line.special}  # the last one counts
        self.maps: dict[int, tuple[str, str, str]] = {}  # by sector: for the eye below the floor, between it and the ceiling, and above that
        self.filters: dict[int, str] = {}  # by side

    def textures(self, side: int, sector: int, upper: bytes, lower: bytes, middle: bytes) -> tuple[bytes, bytes, bytes]:
        """What is left of the textures of a side."""
        kind = self.kinds.get(side)
        if kind == WATER:
            names = [name_bytes(name) for name in (lower, middle, upper)]
            known = [name in PREDEFINED or self.wad.place(name, "C") is not None for name in names]
            self.maps[sector] = tuple(name if there else "COLORMAP" for name, there in zip(names, known))
            lower, middle, upper = (b"-" if there else name for name, there in zip((lower, middle, upper), known))
        elif kind == FILTER:
            name = name_bytes(middle)
            place = self.wad.place(name)
            if name == "TRANMAP" or place is not None and self.wad.lumps[place].size == FILTER_SIZE:
                self.filters[side] = name
                middle = b"-"
        return upper, lower, middle


def filters(level: Level, names: Names) -> dict[int, str]:
    """By their numbers, the lines through which one can see: the name of the filter, or an empty one for that of all else (P_LoadLineDefs2)."""
    found = {}
    for number, line in enumerate(level.lines):
        if line.special == FILTER:
            name = names.filters.get(line.sides[0], "TRANMAP").replace("TRANMAP", "")
            for other, each in enumerate(level.lines) if line.tag else ((number, line),):
                if other == number or each.tag == line.tag:
                    found[other] = name
    return found


def color_map(wad: Wad, name: str, palette: bytes) -> bytes:
    """The colour maps for light by one name, and the one for invulnerability: 34 in all."""
    usual = wad.bytes(wad.lump("COLORMAP"))
    usual = (usual + usual[-256:] * 34)[:34 * 256]
    if name == "COLORMAP":
        return usual
    if name == "WATERMAP" and wad.place(name, "C") is None:
        # Boom comes with this one.  With the palette and the light of Doom, this is the same: half as much red, and
        # half as much more green and blue.
        colors = [tuple(palette[place:place + 3]) for place in range(0, 768, 3)]
        wet = []
        for red, green, blue in colors:
            wanted = red // 2, min(green * 3 // 2, 255), min(blue * 3 // 2, 255)
            errors = [sum((a - b) ** 2 for a, b in zip(color, wanted)) for color in colors]
            wet.append(errors.index(min(errors)))
        return bytes(wet[color] for color in usual)
    own = wad.bytes(wad.lump(name, "C"))
    return (own + usual[len(own):])[:34 * 256]


def filter_of(wad: Wad, palette: bytes) -> bytes:
    """R_InitTranMap: which colour one sees, by that behind a filter and then that of the filter itself."""
    place = wad.place("TRANMAP")
    if place is not None and wad.lumps[place].size == FILTER_SIZE:
        return wad.bytes(wad.lumps[place])
    return _mixed(palette, 66)


@functools.lru_cache
def _mixed(palette: bytes, percent: int) -> bytes:
    """The colour that comes closest to so much of one before the rest of another one, by the latter and then the former."""
    colors = [tuple(palette[place:place + 3]) for place in range(0, 768, 3)]
    first = (percent << 12) // 100
    second = (1 << 12) - first
    each = [(sum(part * part for part in color) << 11, *color) for color in reversed(colors)]
    known: dict[tuple[int, ...], int] = {}
    result = bytearray()
    for behind in colors:
        for before in colors:
            mixed = tuple(a * first + b * second for a, b in zip(before, behind))
            if mixed not in known:
                r, g, b = mixed
                errors = [half - x * r - y * g - z * b for half, x, y, z in each]
                known[mixed] = 255 - errors.index(min(errors))
            result.append(known[mixed])
    return bytes(result)


def blockmap(level: Level) -> tuple[int, int, int, int, list[list[int]]]:
    """P_CreateBlockMap, for levels without a table of blocks or with one that is too large: where the grid starts, its size and its lists."""
    size = 128
    x0, right, y0, top = (each >> 16 for each in level.bounds())
    wide, high = (last - first + size >> 7 for first, last in ((x0, right), (y0, top)))
    lists: list[list[int]] = [[] for _ in range(wide * high)]

    def put(line: int, block: int) -> None:
        if not lists[block] or lists[block][-1] != line:
            lists[block].append(line)

    for number, line in enumerate(level.lines):
        (x1, y1), (x2, y2) = level.vertices[line.v1], level.vertices[line.v2]
        dx, dy = x2 - x1, y2 - y1
        falls, rises = (dx ^ dy) < 0, (dx ^ dy) > 0
        for x, y in ((x1, y1), (x2, y2)):
            put(number, (y - y0 >> 7) * wide + (x - x0 >> 7))
        if dx:
            for column in range(wide):
                x = x0 + column * size
                y = _quotient(_wrapped(dy * (x - x1)), dx) + y1
                row, rest = y - y0 >> 7, (y - y0) % size
                if not 0 <= row < high or not min(x1, x2) <= x <= max(x1, x2):
                    continue
                put(number, wide * row + column)
                before = column > 0 and min(x1, x2) < x
                if rest:
                    if before:
                        put(number, wide * row + column - 1)
                elif falls:
                    if row > 0 and min(y1, y2) < y:
                        put(number, wide * (row - 1) + column)
                    if before:
                        put(number, wide * row + column - 1)
                elif rises:
                    if row > 0 and before:
                        put(number, wide * (row - 1) + column - 1)
                elif not dy and before:
                    put(number, wide * row + column - 1)
        if dy:
            for row in range(high):
                y = y0 + row * size
                x = _quotient(_wrapped(dx * (y - y1)), dy) + x1
                column, rest = x - x0 >> 7, (x - x0) % size
                if not 0 <= column < wide or not min(y1, y2) <= y <= max(y1, y2):
                    continue
                put(number, wide * row + column)
                before = row > 0 and min(y1, y2) < y
                if rest:
                    if before:
                        put(number, wide * (row - 1) + column)
                elif falls:
                    if before:
                        put(number, wide * (row - 1) + column)
                    if column > 0 and min(x1, x2) < x:
                        put(number, wide * row + column - 1)
                elif not dx:
                    if before:
                        put(number, wide * (row - 1) + column)
                elif rises and column > 0 and before:
                    put(number, wide * (row - 1) + column - 1)
    # The latest line comes first in these lists.
    return x0, y0, wide, high, [each[::-1] for each in lists]


def _quotient(a: int, b: int) -> int:
    """C's division, which rounds towards zero."""
    return -(-a // b) if a < 0 else a // b


def filled(pixels: Sequence[int], height: int) -> bytes:
    """The columns of a picture, in which -1 is a hole, with what is around the holes in most of them (FillEmptySpace)."""
    size = len(pixels)
    pixels = list(pixels)
    for _ in range(8):
        holes = [place for place, value in enumerate(pixels) if value < 0]
        if not holes or len(holes) == size:
            break
        after = list(pixels)
        for place in holes:
            row = place % height
            around = (
                pixels[place - 1] if row else -1, pixels[place + 1] if row < height - 1 else -1,
                pixels[place - height] if place >= height else -1, pixels[place + height] if place + height < size else -1,
            )
            after[place] = next((value for value in around if value >= 0), -1)
        pixels = after
    for first in range(0, size, height):
        last = first + height - 1
        pixels[first], pixels[last] = (one if one >= 0 else other for one, other in ((pixels[first], pixels[last]), (pixels[last], pixels[first])))
    return bytes(max(value, 0) for value in pixels)


def with_posts(column: Sequence[int]) -> bytes:
    """A column with holes, as patches have it.  What starts beyond row 254 says how much farther that is than what is before it."""
    result = bytearray()
    row, last = 0, -1
    while row < len(column):
        if column[row] < 0:
            row += 1
            continue
        while row > 254 and row - last > min(last, 254):
            last = 254 if last < 254 else last + 254
            result.extend((254, 0, 0, 0))  # with nothing in it
        end = row
        while end < len(column) and column[end] >= 0 and end - row < 254:
            end += 1
        result.extend((row if row < 255 else row - last, end - row, column[row], *column[row:end], column[end - 1]))
        last = row
        row = end
    return bytes(result) + b"\xff"
