# SPDX-License-Identifier: GPL-2.0-or-later
"""Exact reference for the ray-walking renderer.

This works straight from a ``Scene``: no triangle mesh, no generated tables and
no fixed point.  A column's ray is intersected with every sidedef of the
sector it is in, using rationals, and each pixel is then decided by where its
own ray meets the floor, the ceiling or the next line (``Scene.crossings``
does the search).  It states the same projection, pegging and light rules as
src/render.slq, so the two can only agree by both being right about the
geometry.

The kernel rounds where this does not, so a pixel is only compared when its
centre and four points a quarter of a pixel away all give the same answer.
"""

from __future__ import annotations

from fractions import Fraction
import math

from tests.map_fixtures import LOWER_UNPEGGED, SKY_FLAT, SKY_TEXTURE, UPPER_UNPEGGED, Scene

QUARTER = Fraction(1, 4)
OFFSETS = ((0, 0), (-QUARTER, -QUARTER), (QUARTER, -QUARTER), (-QUARTER, QUARTER), (QUARTER, QUARTER))


def fine_sine(index: int) -> int:
    return round(math.sin((index + 0.5) * math.pi / 4096) * 65536)


class ReferenceView:
    def __init__(self, scene: Scene, x: int, y: int, z: int, angle: int,
                 width: int, height: int, shading: bool, nudge: Fraction = Fraction(0)):
        """x, y, z are 16.16 fixed point and angle is a 32-bit binary angle.

        ``nudge`` moves the eye by (nudge, nudge**2).  The kernel breaks ties
        as if the eye were nudged like that by an infinitesimal amount, so a
        tiny value here gives the picture it must produce from an eye that
        sits exactly on a line or sends a ray exactly through a vertex.
        """
        self.scene = scene
        self.px, self.py, self.pz = Fraction(x, 65536) + nudge, Fraction(y, 65536) + nudge ** 2, Fraction(z, 65536)
        self.sine = fine_sine(angle >> 19)
        self.cosine = fine_sine((angle >> 19) + 2048)
        self.width, self.height, self.shading = width, height, shading
        self._columns: dict[Fraction, list] = {}

    def direction(self, sx):
        offset = 2 * sx + 1 - self.width
        return (
            Fraction(self.cosine * self.width + self.sine * offset, 65536),
            Fraction(self.sine * self.width - self.cosine * offset, 65536),
        )

    def crossings(self, sx) -> list[tuple]:
        if sx not in self._columns:
            self._columns[sx] = self.scene.crossings(self.px, self.py, *self.direction(sx))
        return self._columns[sx]

    def sample(self, column: int, row: int, ox=0, oy=0) -> int:
        scene = self.scene
        sx, sy = column + ox, row + oy
        dx, dy = self.direction(sx)
        slope = 2 * sy + 1 - self.height  # positive below the horizon
        for t, front_index, line, which, along in self.crossings(sx):
            front = scene.sectors[front_index]
            side = line.right if which == 0 else line.left
            other = line.left if which == 0 else line.right
            back = None if other is None else scene.sectors[other.sector]
            z = self.pz - slope * t
            sky_front = front.ceiling_flat == SKY_FLAT
            top = front.ceiling
            if back is not None and sky_front and back.ceiling_flat == SKY_FLAT:
                top = back.ceiling
            if z > top:
                if sky_front:
                    return scene.textures[SKY_TEXTURE].at(0, 0)
                if front.ceiling > self.pz:
                    return self._plane(front.ceiling_flat, front, front.ceiling - self.pz, slope, dx, dy)
                continue
            if z <= front.floor:
                if front.floor < self.pz:
                    return self._plane(front.floor_flat, front, self.pz - front.floor, slope, dx, dy)
                continue
            if back is None:
                texture, peg = side.middle, top
                if line.flags & LOWER_UNPEGGED:
                    peg = front.floor + scene.textures[texture].height
            elif side.upper != "-" and z > back.ceiling:
                texture, peg = side.upper, top
                if not line.flags & UPPER_UNPEGGED:
                    peg = back.ceiling + scene.textures[texture].height
            elif side.lower != "-" and z <= back.floor:
                texture, peg = side.lower, back.floor
                if line.flags & LOWER_UNPEGGED:
                    peg = top
            else:
                continue
            (ax, ay), (bx, by) = scene.vertices[line.v1], scene.vertices[line.v2]
            squared = (bx - ax) ** 2 + (by - ay) ** 2
            length = math.isqrt(squared)
            if length * length != squared:
                length = Fraction(math.sqrt(squared))  # good enough for flat colours only
            u = side.x_offset + (along if which == 0 else 1 - along) * length
            v = peg - z + side.y_offset
            color = scene.textures[texture].at(math.floor(u), math.floor(v))
            if not self.shading:
                return color
            lightnum = (front.light >> 4) + (-1 if ay == by else 1 if ax == bx else 0)
            scale = min(max(Fraction(65536) / (2 * t) if t else 1 << 22, 256), 1 << 22)
            index = min(math.floor(scale) >> 12, 47)
            level = (15 - min(max(lightnum, 0), 15)) * 4 - index * 320 // self.width // 2
            return max(0, color - min(max(level, 0), 31))
        return 0

    def _plane(self, flat: str, sector, drop, slope, dx, dy) -> int:
        reach = drop / abs(slope)
        wx, wy = self.px + dx * reach, self.py + dy * reach
        color = self.scene.flats[flat].at(math.floor(wx) & 63, math.floor(-wy) & 63)
        if not self.shading:
            return color
        index = min(math.floor(reach * self.width / 16), 127)
        level = (15 - min(sector.light >> 4, 15)) * 4 - 80 // (index + 1)
        return max(0, color - min(max(level, 0), 31))

    def decided(self) -> list[int | None]:
        """Per pixel in row order: its palette index, or None near a boundary."""
        pixels = []
        for row in range(self.height):
            for column in range(self.width):
                values = {self.sample(column, row, ox, oy) for ox, oy in OFFSETS}
                pixels.append(values.pop() if len(values) == 1 else None)
        return pixels
