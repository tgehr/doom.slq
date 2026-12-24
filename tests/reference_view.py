# SPDX-License-Identifier: GPL-2.0-or-later
"""Exact reference for the renderer.

This works straight from a ``Scene``: no triangle mesh, no generated tables and
no fixed point.  A column's ray is intersected with every sidedef of the
sector it is in, using rationals, and each pixel is then decided by where its
own ray meets the floor, the ceiling or the next line (``Scene.crossings``
does the search).  Things and masked middle textures are painted over that, one
sample at a time.  It states the same projection, pegging, light and occlusion
rules as src/render.slq, so the two can only agree by both being right about
the geometry.

The kernel rounds more than this does, so a pixel is only compared when its
centre and four points a quarter of a pixel away all give the same answer.
"""

from __future__ import annotations

from fractions import Fraction
import math

from tests.map_fixtures import LOWER_UNPEGGED, NO_TEXTURE, SKY_FLAT, SKY_TEXTURE, UPPER_UNPEGGED, Scene, Thing
from tools import doom_info
from tools.embed_wad import FLAT_ANIMATIONS, TEXTURE_ANIMATIONS

QUARTER = Fraction(1, 4)
OFFSETS = ((0, 0), (-QUARTER, -QUARTER), (QUARTER, -QUARTER), (-QUARTER, QUARTER), (QUARTER, QUARTER))


def fine_sine(index: int) -> int:
    return round(math.sin((index + 0.5) * math.pi / 4096) * 65536)


class ReferenceView:
    def __init__(self, scene: Scene, x: int, y: int, z: int, angle: int,
                 width: int, height: int, shading: bool, nudge: Fraction = Fraction(0), tic: int = 0):
        """x, y, z are 16.16 fixed point and angle is a 32-bit binary angle.

        ``nudge`` moves the eye by (nudge, nudge**2).  The kernel breaks ties
        as if the eye were nudged like that by an infinitesimal amount, so a
        tiny value here gives the picture it must produce from an eye that
        sits exactly on a line or sends a ray exactly through a vertex.
        """
        self.scene = scene
        # The order of the lines along a ray is found exactly.  What happens on
        # each row then takes ordinary numbers: rounding them only matters for
        # samples so close to a boundary that the pixel is not compared.
        self.exact = Fraction(x, 65536) + nudge, Fraction(y, 65536) + nudge ** 2
        self.px, self.py, self.pz = float(self.exact[0]), float(self.exact[1]), z / 65536
        self.sine = fine_sine(angle >> 19)
        self.cosine = fine_sine((angle >> 19) + 2048)
        self.width, self.height, self.shading = width, height, shading
        self.textures = self.animated({NO_TEXTURE: None, **scene.textures}, TEXTURE_ANIMATIONS, tic)
        self.flats = self.animated(scene.flats, FLAT_ANIMATIONS, tic)
        self._columns: dict[Fraction, list] = {}
        self._windows: dict[Fraction, list] = {}
        self._overlays: dict[Fraction, list] = {}
        self._things = self.project_things()

    @staticmethod
    def animated(patterns: dict, groups, tic: int) -> dict:
        """What each name shows at a tic; the WAD has the names in sorted order."""
        order = sorted(patterns)
        shown = dict(patterns)
        for first, last in groups:
            if first in patterns:
                base, end = order.index(first), order.index(last)
                for index in range(base, end + 1):
                    shown[order[index]] = patterns[order[base + (tic // 8 + index) % (end - base + 1)]]
        return shown

    def direction(self, sx):
        offset = 2 * sx + 1 - self.width
        return (
            Fraction(self.cosine * self.width + self.sine * offset, 65536),
            Fraction(self.sine * self.width - self.cosine * offset, 65536),
        )

    def crossings(self, sx) -> list[tuple]:
        if sx not in self._columns:
            self._columns[sx] = [
                (float(t), front, line, which, float(along))
                for t, front, line, which, along in self.scene.crossings(*self.exact, *self.direction(sx))
            ]
        return self._columns[sx]

    def sample(self, column: int, row: int, ox=0, oy=0) -> int:
        sx, sy = column + ox, row + oy
        slope = float(2 * sy + 1 - self.height)
        # What is painted last is seen: look at it first.
        for top, bottom, texel in reversed(self.overlays(sx)):
            if (top is None or slope >= top) and (bottom is None or slope < bottom):
                color = texel(slope)
                if color is not None:
                    return color
        return self.scenery(sx, sy)

    def overlays(self, sx) -> list[tuple]:
        """What is painted over the scenery at sx, in order: (top, bottom, texel at slope)."""
        if sx in self._overlays:
            return self._overlays[sx]
        painted = []
        crossings = self.crossings(sx)
        masked = [i for i, (_, _, line, which, _) in reversed(list(enumerate(crossings)))
                  if line.left is not None and (line.right if which == 0 else line.left).middle != "-"]
        for thing in [*self._things, None]:  # far to near, then what is left
            if thing is not None and not self.column_of(thing, sx):
                continue
            behind = [i for i in masked if thing is None or self.is_behind(crossings[i], thing)]
            masked = [i for i in masked if i not in behind]
            painted += [entry for i in behind if (entry := self.masked_overlay(sx, i)) is not None]
            if thing is not None and (entry := self.thing_overlay(thing, sx)) is not None:
                painted.append(entry)
        self._overlays[sx] = painted
        return painted

    def project_things(self) -> list[dict]:
        """What each thing looks like from here, farthest first; of those in one place, the last that is placed.

        The things 1 to 4 are the places where players start, and the players stand there.  The
        first one only does if there are others.
        """
        seen = []
        things = self.scene.things
        if any(2 <= thing.kind <= 4 for thing in things):
            things = [Thing(*self.scene.start, 1), *things]
        for thing in reversed(things):
            player = thing.kind if thing.kind <= 4 else 0
            kind = doom_info.TYPES[doom_info.TYPE_NUMBER["PLAYER"] if player else doom_info.TYPE_OF_THING[thing.kind]]
            state = doom_info.STATES[doom_info.STATE_NUMBER[kind.spawn]]
            sector = self.scene.sectors[self.scene.sector_at(thing.x, thing.y)]
            base = sector.floor
            if kind.flags & doom_info.FLAGS["SPAWNCEILING"]:
                base = sector.ceiling - (kind.height >> 16)
            dx, dy = thing.x - self.px, thing.y - self.py
            depth = (dx * self.cosine + dy * self.sine) / 65536
            across = (dx * self.sine - dy * self.cosine) / 65536
            if depth < 4:
                continue
            turn = (math.degrees(math.atan2(dy, dx)) - thing.angle // 45 * 45 + 202.5) / 45
            name, flip = self.sprite_name(state.sprite + state.frame, math.floor(turn) % 8 + 1)
            if name is None:
                continue
            if not name.endswith("0") and abs(turn - round(turn)) < 0.02:
                raise ValueError("a thing is seen almost exactly between two of its sides")
            art = self.scene.sprite_art()[name]
            seen.append({
                "depth": depth, "left": across - art.left, "top": base + art.top, "ground": base, "art": art.pattern,
                "flip": flip, "x": thing.x, "y": thing.y, "light": None if state.bright else sector.light,
                # The green of the first player's clothes is grey, brown or red for the others.
                "clothes": {2: -16, 3: -48, 4: -80}.get(player, 0),
            })
        return sorted(seen, key=lambda each: -each["depth"])

    def sprite_name(self, frame: str, side: int) -> tuple[str | None, bool]:
        for name in self.scene.sprite_art():
            if name.startswith(frame) and name[5] in ("0", str(side)):
                return name, False
            if name.startswith(frame) and name.endswith(f"{frame[4]}{side}"):
                return name, True
        return None, False

    def column_of(self, thing: dict, sx) -> list[int]:
        """The sprite column at sx, in a list that is empty beside the sprite."""
        u = math.floor(thing["depth"] * float(2 * sx + 1 - self.width) / self.width - thing["left"])
        if not 0 <= u < thing["art"].width:
            return []
        return [thing["art"].width - 1 - u if thing["flip"] else u]

    def is_behind(self, crossing: tuple, thing: dict) -> bool:
        """Doom's rule for whether a line lies behind a thing."""
        line, which = crossing[2], crossing[3]
        ends = [self.scene.vertices[v] for v in ((line.v1, line.v2) if which == 0 else (line.v2, line.v1))]
        depths = [((x - self.px) * self.cosine + (y - self.py) * self.sine) / 65536 for x, y in ends]
        if min(depths) > thing["depth"]:
            return True
        (ax, ay), (bx, by) = ends
        in_front = (bx - ax) * (thing["y"] - ay) - (by - ay) * (thing["x"] - ax) < 0
        return max(depths) > thing["depth"] and in_front

    def windows(self, sx) -> list[tuple]:
        """Per crossing: heights over which the view passes on, and its silhouettes.

        Heights are given as slopes: the ray of slope m passes line i if
        lowest_i > m >= highest_i, with m growing downwards.
        """
        if sx in self._windows:
            return self._windows[sx]
        result = []
        top, bottom = None, None  # slopes; None while nothing limits the view

        def limit(old, height, t, pick):
            slope = (self.pz - height) / t
            return slope if old is None else pick(old, slope)

        for t, front_index, line, which, _ in self.crossings(sx):
            front = self.scene.sectors[front_index]
            side, other = (line.right, line.left) if which == 0 else (line.left, line.right)
            if other is None:
                result.append((None, None, -math.inf, math.inf, True))
                break
            back = self.scene.sectors[other.sector]
            sky = front.ceiling_flat == SKY_FLAT
            ceiling = back.ceiling if sky and back.ceiling_flat == SKY_FLAT else front.ceiling
            if sky or front.ceiling > self.pz:
                top = limit(top, ceiling, t, max)
            if front.floor < self.pz:
                bottom = limit(bottom, front.floor, t, min)
            if side.upper != "-":
                top = limit(top, back.ceiling, t, max)
            if side.lower != "-":
                bottom = limit(bottom, back.floor, t, min)
            hide_top = front.ceiling if front.ceiling < back.ceiling else -math.inf if back.ceiling < self.pz else math.inf
            hide_bottom = front.floor if front.floor > back.floor else math.inf if back.floor > self.pz else -math.inf
            if side.middle != "-":
                hide_top = -math.inf if hide_top == math.inf else hide_top
                hide_bottom = math.inf if hide_bottom == -math.inf else hide_bottom
            closed = back.ceiling <= front.floor or back.floor >= front.ceiling
            if closed:
                hide_top, hide_bottom = -math.inf, math.inf
            result.append((top, bottom, hide_top, hide_bottom, closed))
            if closed:
                break
        self._windows[sx] = result
        return result

    def masked_overlay(self, sx, index: int) -> tuple | None:
        t, front_index, line, which, along = self.crossings(sx)[index]
        window = self.windows(sx)
        if index >= len(window):
            return None  # beyond a closed line
        top, bottom, _, _, closed = window[index]
        if closed:
            return None
        front = self.scene.sectors[front_index]
        side, other = (line.right, line.left) if which == 0 else (line.left, line.right)
        back = self.scene.sectors[other.sector]
        pattern = self.textures[side.middle]
        peg = min(front.ceiling, back.ceiling)
        if line.flags & LOWER_UNPEGGED:
            peg = max(front.floor, back.floor) + pattern.height
        u = math.floor(side.x_offset + (along if which == 0 else 1 - along) * self.length(line)) % pattern.width

        def texel(slope) -> int | None:
            v = math.floor(peg - (self.pz - slope * t) + side.y_offset)
            if not 0 <= v < pattern.height or not pattern.opaque(u, v):
                return None
            return self.shade_scaled(pattern.at(u, v), front.light, self.contrast(line), t * self.width)

        return top, bottom, texel

    def thing_overlay(self, thing: dict, sx) -> tuple | None:
        top = bottom = None
        for crossing, window in zip(self.crossings(sx), self.windows(sx)):
            if self.is_behind(crossing, thing):
                continue
            if window[4]:
                return None
            if thing["ground"] < window[3]:
                bottom = window[1]
            if thing["top"] > window[2]:
                top = window[0]
        pattern = thing["art"]
        u, = self.column_of(thing, sx)

        def texel(slope) -> int | None:
            v = math.floor(thing["top"] - self.pz + thing["depth"] * slope / self.width)
            if not 0 <= v < pattern.height or not pattern.opaque(u, v):
                return None
            color = pattern.at(u, v)
            if 112 <= color < 128:
                color += thing["clothes"]
            return color if thing["light"] is None else self.shade_scaled(color, thing["light"], 0, thing["depth"])

        return top, bottom, texel

    def contrast(self, line) -> int:
        (ax, ay), (bx, by) = self.scene.vertices[line.v1], self.scene.vertices[line.v2]
        return -1 if ay == by else 1 if ax == bx else 0

    def length(self, line):
        (ax, ay), (bx, by) = self.scene.vertices[line.v1], self.scene.vertices[line.v2]
        squared = (bx - ax) ** 2 + (by - ay) ** 2
        length = math.isqrt(squared)
        # Good enough for flat colours only if it is not a whole number.
        return length if length * length == squared else math.sqrt(squared)

    def shade_scaled(self, color: int, light: int, contrast: int, depth) -> int:
        """Walls and things dim with the projection scale at their depth."""
        if not self.shading:
            return color
        lightnum = min(max((light >> 4) + contrast, 0), 15)
        scale = min(max(65536 * self.width / (2 * depth) if depth else 1 << 22, 256), 1 << 22)
        index = min(math.floor(scale) >> 12, 47)
        return max(0, color - min(max((15 - lightnum) * 4 - index * 320 // self.width // 2, 0), 31))

    def scenery(self, sx, sy) -> int:
        """Walls, floors, ceilings and sky."""
        scene = self.scene
        dx, dy = (float(part) for part in self.direction(sx))
        slope = float(2 * sy + 1 - self.height)  # positive below the horizon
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
                    turn = math.atan2(dy, dx) / (2 * math.pi) % 1
                    row = 100 + slope * 160 / self.width
                    return scene.textures[SKY_TEXTURE].at(math.floor(turn * 1024), math.floor(row))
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
                    peg = front.floor + self.textures[texture].height
            elif side.upper != "-" and z > back.ceiling:
                texture, peg = side.upper, top
                if not line.flags & UPPER_UNPEGGED:
                    peg = back.ceiling + self.textures[texture].height
            elif side.lower != "-" and z <= back.floor:
                texture, peg = side.lower, back.floor
                if line.flags & LOWER_UNPEGGED:
                    peg = top
            else:
                continue
            u = side.x_offset + (along if which == 0 else 1 - along) * self.length(line)
            v = peg - z + side.y_offset
            color = self.textures[texture].at(math.floor(u), math.floor(v))
            return self.shade_scaled(color, front.light, self.contrast(line), t * self.width)
        return 0

    def _plane(self, flat: str, sector, drop, slope, dx, dy) -> int:
        reach = drop / abs(slope)
        wx, wy = self.px + dx * reach, self.py + dy * reach
        color = self.flats[flat].at(math.floor(wx) & 63, math.floor(-wy) & 63)
        if not self.shading:
            return color
        index = min(math.floor(reach * self.width / 16), 127)
        level = (15 - min(sector.light >> 4, 15)) * 4 - 80 // (index + 1)
        return max(0, color - min(max(level, 0), 31))

    def met_lines(self) -> set[int]:
        """The lines that the rays through the middles of the columns meet before something closed."""
        found = set()
        for column in range(self.width):
            for (_, _, line, _, _), (top, bottom, _, _, closed) in zip(self.crossings(column), self.windows(column)):
                found.add(next(number for number, each in enumerate(self.scene.lines) if each is line))
                if closed or top is not None and bottom is not None and top >= bottom:
                    break
        return found

    def decided(self, pairs: bool = False) -> list[int | None]:
        """Per pixel in row order: its palette index, or None near a boundary.

        With ``pairs`` two columns always show what lies between them.
        """
        pixels = []
        for row in range(self.height):
            for column in range(self.width):
                middle = column // 2 * 2 + Fraction(1, 2) if pairs else column
                values = {self.sample(middle, row, ox, oy) for ox, oy in OFFSETS}
                pixels.append(values.pop() if len(values) == 1 else None)
        return pixels
