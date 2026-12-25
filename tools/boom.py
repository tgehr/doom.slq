# SPDX-License-Identifier: GPL-2.0-or-later
"""What levels for Boom have on top of what the original knows.

This follows P_SpawnScrollers, P_SpawnFriction, P_SpawnPushers, P_SpawnSpecials and
P_InitPicAnims of p_spec.c, P_InitSwitchList of p_switch.c and P_CreateBlockMap of
p_setup.c in PrBoom+ 2.6.66 (Copyright (C) 1999 by id Software, Chi Hoang, Lee
Killough, Jim Flynn, Rand Phares, Ty Halderman; Copyright (C) 1999-2006 by Colin
Phipps, Florian Schulze, Andrey Budko and others), at compatibility level 9, which is
Boom 2.02.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tools.level import Level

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


def surfaces(level: Level) -> dict[int, int]:
    """By their numbers, the sectors with water in them, or something like that, and the sector whose heights are those of its surface."""
    return {
        number: level.side_sector(place, 0)
        for place, line in enumerate(level.lines) if line.special == 242
        for number, sector in enumerate(level.sectors) if sector.tag == line.tag
    }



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
