# SPDX-License-Identifier: GPL-2.0-or-later
"""Node builder for the synthetic maps.

Doom keeps what its simulation needs to find things quickly in lumps next to
the map: a BSP tree (SEGS, SSECTORS, NODES), a grid of line lists (BLOCKMAP)
and a table of sector pairs that cannot see each other (REJECT).  A real WAD
brings them along; for a test map they are built here, in the plainest way
that gives lumps with the same structure and the same meaning.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
import struct

SUBSECTOR = 0x8000
BLOCK = 128


@dataclass
class Seg:
    start: tuple[int, int]
    end: tuple[int, int]
    line: int
    side: int  # 0 right, 1 left


def _side(part: Seg, x, y):
    """Positive to the left of the partition, negative to the right, 0 on it."""
    px, py = part.start
    return (part.end[0] - px) * (y - py) - (part.end[1] - py) * (x - px)


def _split(part: Seg, segs: list[Seg]) -> tuple[list[Seg], list[Seg], int]:
    right: list[Seg] = []
    left: list[Seg] = []
    cuts = 0
    for seg in segs:
        a, b = _side(part, *seg.start), _side(part, *seg.end)
        if a == 0 and b == 0:
            # On the partition: to the side it faces if it runs the other way.
            along = (part.end[0] - part.start[0]) * (seg.end[0] - seg.start[0]) + (
                (part.end[1] - part.start[1]) * (seg.end[1] - seg.start[1]))
            (right if along > 0 else left).append(seg)
        elif a <= 0 and b <= 0:
            right.append(seg)
        elif a >= 0 and b >= 0:
            left.append(seg)
        else:
            t = Fraction(a, a - b)
            cut = tuple(round(s + (e - s) * t) for s, e in zip(seg.start, seg.end))
            if cut in (seg.start, seg.end):
                (right if (a + b) < 0 else left).append(seg)
                continue
            cuts += 1
            first, second = Seg(seg.start, cut, seg.line, seg.side), Seg(cut, seg.end, seg.line, seg.side)
            if a < 0:
                right.append(first)
                left.append(second)
            else:
                left.append(first)
                right.append(second)
    return right, left, cuts


def _box(segs: list[Seg]) -> tuple[int, int, int, int]:
    xs = [x for seg in segs for x in (seg.start[0], seg.end[0])]
    ys = [y for seg in segs for y in (seg.start[1], seg.end[1])]
    return max(ys), min(ys), min(xs), max(xs)  # top, bottom, left, right


def build_tree(vertices: list[tuple[int, int]], lines: list[tuple[int, int, int | None, int | None]]):
    """SEGS, SSECTORS and NODES for lines given as (v1, v2, right side, left side).

    Returns the three lumps and the vertex list with the points where segs
    were cut appended.
    """
    vertices = list(vertices)
    number = {point: index for index, point in reversed(list(enumerate(vertices)))}
    segs: list[Seg] = []
    for index, (v1, v2, right, left) in enumerate(lines):
        if right is not None:
            segs.append(Seg(vertices[v1], vertices[v2], index, 0))
        if left is not None:
            segs.append(Seg(vertices[v2], vertices[v1], index, 1))
    out_segs: list[bytes] = []
    subsectors: list[bytes] = []
    nodes: list[bytes] = []

    def vertex(point: tuple[int, int]) -> int:
        if point not in number:
            number[point] = len(vertices)
            vertices.append(point)
        return number[point]

    def leaf(group: list[Seg]) -> int:
        subsectors.append(struct.pack("<HH", len(group), len(out_segs)))
        for seg in group:
            v1, v2, _, _ = lines[seg.line]
            origin = vertices[v1] if seg.side == 0 else vertices[v2]
            dx, dy = seg.end[0] - seg.start[0], seg.end[1] - seg.start[1]
            angle = round(math.atan2(dy, dx) * 32768 / math.pi) & 0xFFFF
            out_segs.append(struct.pack(
                "<HHHHHH", vertex(seg.start), vertex(seg.end), angle, seg.line, seg.side,
                round(math.dist(origin, seg.start)),
            ))
        return SUBSECTOR | (len(subsectors) - 1)

    def grow(group: list[Seg]) -> int:
        best = None
        for part in group:
            right, left, cuts = _split(part, group)
            if not right or not left:
                continue
            score = (8 * cuts + abs(len(right) - len(left)), part.line, part.side)
            if best is None or score < best[0]:
                best = (score, part, right, left)
        if best is None:
            return leaf(group)  # convex: nothing lies behind any of its lines
        _, part, right, left = best
        children = (grow(right), grow(left))
        nodes.append(struct.pack(
            "<hhhh4h4hHH", *part.start, part.end[0] - part.start[0], part.end[1] - part.start[1],
            *_box(right), *_box(left), *children,
        ))
        return len(nodes) - 1

    grow(segs)
    return b"".join(out_segs), b"".join(subsectors), b"".join(nodes), vertices


def _touches(a: tuple[int, int], b: tuple[int, int], x: int, y: int) -> bool:
    """Whether a line meets the block with the given lower left corner."""
    if max(a[0], b[0]) < x or min(a[0], b[0]) >= x + BLOCK or max(a[1], b[1]) < y or min(a[1], b[1]) >= y + BLOCK:
        return False
    sides = [
        (b[0] - a[0]) * (cy - a[1]) - (b[1] - a[1]) * (cx - a[0])
        for cx in (x, x + BLOCK) for cy in (y, y + BLOCK)
    ]
    return min(sides) <= 0 <= max(sides)


def build_blockmap(vertices: list[tuple[int, int]], lines: list[tuple], gap: int = 0) -> bytes:
    """The lines in each block, with so many numbers that mean nothing before the first of these lists."""
    used = [vertices[vertex] for line in lines for vertex in line[:2]]
    left, bottom = min(x for x, _ in used) - 8, min(y for _, y in used) - 8
    width = (max(x for x, _ in used) - left) // BLOCK + 1
    height = (max(y for _, y in used) - bottom) // BLOCK + 1
    words = [left & 0xFFFF, bottom & 0xFFFF, width, height] + [0] * (width * height + gap)
    for block in range(width * height):
        x, y = left + BLOCK * (block % width), bottom + BLOCK * (block // width)
        words[4 + block] = len(words)
        # id's node builder starts every list with a 0, which the game reads as line 0.
        words.append(0)
        words.extend(
            index for index, line in enumerate(lines)
            if _touches(vertices[line[0]], vertices[line[1]], x, y)
        )
        words.append(0xFFFF)
    return struct.pack(f"<{len(words)}H", *words)


def build_reject(sectors: int, blind: set[tuple[int, int]] = frozenset()) -> bytes:
    """``blind`` holds the (looker, target) sector pairs that cannot see each other."""
    bits = bytearray((sectors * sectors + 7) // 8)
    for looker, target in blind:
        bit = looker * sectors + target
        bits[bit >> 3] |= 1 << (bit & 7)
    return bytes(bits)
