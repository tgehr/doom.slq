# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic levels for the tests.

A ``Scene`` is a level described the way one would draw it: every sector is a
list of loops, counter-clockwise around its inside (so holes run clockwise),
and the linedefs follow from which loops share an edge.  A ``TileScene`` is
drawn as text instead, one character per square, which suits levels with many
rooms.  Either can place things and give lines and sectors special effects.

Textures, flats and sprites are generated patterns whose colour says which one
was hit and roughly where, so that a frame can be checked against geometry
without any real artwork.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from fractions import Fraction
import itertools
import struct

from tests.map_build import build_blockmap, build_reject, build_tree
from tests.wad_fixtures import build_wad, make_palette, name
from tools import doom_info
from tools.doom_screens import CAST, DOOM_2
from tools.level import ONLY_NETGAMES, place_of

BLOCKING = 1
TWO_SIDED = 4
UPPER_UNPEGGED = 8
LOWER_UNPEGGED = 16
SKY_FLAT = "F_SKY1"
SKY_TEXTURE = "SKY1"
NO_TEXTURE = "AADUMMY"  # comes first, and the original does not draw the first texture


@dataclass(frozen=True)
class Pattern:
    """A texture, flat or sprite: ``base`` plus a 4x4 grid of ``block``-sized squares.

    With ``holes`` every other square of the grid is transparent.  With ``grain``, neighbours
    hardly ever have the same colour, so that it shows if a pixel comes from the one beside it.
    """

    base: int
    width: int = 64
    height: int = 64
    block: int = 0  # 0 paints the whole surface in ``base``
    holes: bool = False
    grain: bool = False

    def at(self, u: int, v: int) -> int:
        if self.grain:
            return self.base // 16 * 16 + ((u % self.width * 73856093 ^ v % self.height * 19349663) >> 7) % 16
        if not self.block:
            return self.base
        return self.base + (u % self.width) // self.block % 4 + 4 * ((v % self.height) // self.block % 4)

    def opaque(self, u: int, v: int) -> bool:
        return not self.holes or (u // self.block + v // self.block) % 2 == 0


@dataclass(frozen=True)
class Patchwork:
    """A texture of several patches, each with the place of its upper left corner."""

    width: int
    height: int
    patches: tuple[tuple[int, int, Pattern], ...]


@dataclass(frozen=True)
class SpriteArt:
    """What one sprite lump looks like, and where its origin is."""

    pattern: Pattern
    left: int
    top: int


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
    special: int = 0
    tag: int = 0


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
    special: int = 0
    tag: int = 0


@dataclass(frozen=True)
class Thing:
    x: int
    y: int
    angle: int  # degrees, as in a map
    kind: int  # map thing number
    options: int = 7


@dataclass
class Scene:
    vertices: list[tuple[int, int]]
    sectors: list[Sector]
    textures: dict[str, Pattern | Patchwork]
    flats: dict[str, Pattern]
    start: tuple[int, int, int] = (0, 0, 90)
    # (a, b) -> changes for the line that has the directed loop edge a -> b:
    # "flags" is or-ed in; "x_offset", "y_offset", "upper", "lower" and "middle"
    # apply to the side facing the sector whose loop contains a -> b, and a
    # "special" (with its "tag") makes that side the front of the line.
    overrides: dict[tuple[int, int], dict] = field(default_factory=dict)
    things: list[Thing] = field(default_factory=list)
    # Sprite lump name -> artwork; None draws every sprite the things can need.
    sprites: dict[str, SpriteArt] | None = None
    # (looker, target) sectors that REJECT declares blind.
    blind: set[tuple[int, int]] = field(default_factory=set)
    has_reject: bool = True  # whether there is anything in it
    # Whether lines whose sides are alike have the same entry of SIDEDEFS, as some tools leave it.
    shares_sides: bool = False
    # Lines without sides, from one vertex to another, which are only in the way.
    loose: list[tuple[int, int]] = field(default_factory=list)
    gap: int = 0  # so many numbers that mean nothing in BLOCKMAP
    has_blockmap: bool = True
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
            tweak = self.overrides.get((a, b), {})
            back_tweak = self.overrides.get((b, a), {})
            if (b, a) in owner:
                if "special" in back_tweak or ("special" not in tweak and (b, a) < (a, b)):
                    continue  # emitted from the other direction
            self.add_line(a, b, inside, owner.get((b, a)), tweak, back_tweak)

    def add_line(self, a: int, b: int, inside: int, other: int | None, tweak: dict, back_tweak: dict) -> None:
        """The line along a -> b, which has the sector ``inside`` on its left."""
        here = self.sectors[inside]
        flags = BLOCKING | tweak.get("flags", 0) | back_tweak.get("flags", 0)
        # The sector lies to the left of a -> b, so it owns the right side of b -> a.
        right = Side(inside, x_offset=tweak.get("x_offset", 0), y_offset=tweak.get("y_offset", 0))
        left = None
        if other is None:
            right.middle = here.wall
        else:
            there = self.sectors[other]
            blocking = (tweak.get("flags", 0) | back_tweak.get("flags", 0)) & BLOCKING
            flags = (flags & ~BLOCKING) | TWO_SIDED | blocking
            right.upper, right.lower = here.upper, here.lower
            left = Side(
                other, upper=there.upper, lower=there.lower,
                x_offset=back_tweak.get("x_offset", 0), y_offset=back_tweak.get("y_offset", 0),
            )
        for side, changes in ((right, tweak), (left, back_tweak)):
            for key in ("upper", "lower", "middle"):
                if side is not None and key in changes:
                    setattr(side, key, changes[key])
        self.lines.append(Line(b, a, flags, right, left, tweak.get("special", 0), tweak.get("tag", 0)))

    def sector_at(self, x, y) -> int | None:
        """Sector containing a point that is on no line (even-odd rule per sector)."""
        crossed: dict[int, int] = {}
        for line in self.lines:
            (ax, ay), (bx, by) = self.vertices[line.v1], self.vertices[line.v2]
            if (ay > y) == (by > y):
                continue
            sign = 1 if by > ay else -1
            if (x - ax) * (by - ay) * sign < (bx - ax) * (y - ay) * sign:
                for side in (line.right, line.left):
                    if side is not None:
                        crossed[side.sector] = crossed.get(side.sector, 0) + 1
        inside = [sector for sector, count in crossed.items() if count % 2]
        return min(inside) if inside else None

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

    def sprite_art(self) -> dict[str, SpriteArt]:
        """The sprite lumps of this level by name."""
        if self.sprites is not None:
            return self.sprites
        kinds = {
            doom_info.TYPES[doom_info.TYPE_OF_THING[thing.kind]].name
            for thing in self.things if thing.kind in doom_info.TYPE_OF_THING
        }
        if "BOSSBRAIN" in kinds:  # after its death all monsters are shown
            kinds |= {kind for _, kind in CAST}
        if any(2 <= thing.kind <= 4 for thing in self.things):  # there is somebody else to be seen
            kinds.add("PLAYER")
        frames = set()
        for kind in doom_info.companions(kinds | {"PUFF", "BLOOD", "TFOG", "IFOG"}, {*range(9)}):
            for state in doom_info.object_states(doom_info.TYPES[doom_info.TYPE_NUMBER[kind]]):
                entry = doom_info.STATES[doom_info.STATE_NUMBER[state]]
                frames.add((entry.sprite, entry.frame))
        # The original does not start if one before the last frame of a sprite is missing.
        frames |= {(sprite, chr(frame)) for sprite, last in frames for frame in range(ord("A"), ord(last))}
        art = {}
        for number, (sprite, frame) in enumerate(sorted(frames)):
            # Walking and attacking frames of what can be shot are drawn from
            # eight sides, five of them real and three mirrored, as in the game.
            sides = ["0"]
            if sprite in ("POSS", "SPOS", "TROO", "SARG", "PLAY") and frame <= "F":
                sides = ["1", "28", "37", "46", "5"]
            if sprite == "BSPI" and frame <= "F":
                # The other three frames of these are the first three in a mirror, as in the
                # game, so one of each pair is mirrored from in front.
                if frame > "C":
                    continue
                other = chr(ord(frame) + 3)
                sides = [f"{digit}{other}{(9 - digit) % 8 + 1 if digit > 1 else 1}" for digit in range(1, 9)]
            for turn, side in enumerate(sides):
                suffix = frame + side if len(side) == 3 else "".join(frame + digit for digit in side)
                pattern = Pattern((40 + 24 * number + 7 * turn) % 224, 32, 48, 8, True)
                art[f"{sprite}{suffix}"] = SpriteArt(pattern, 16 + turn, 44)
                if sprite.startswith("GOR"):  # what hangs from the ceiling reaches up to it
                    art[f"{sprite}{suffix}"] = SpriteArt(Pattern(pattern.base, 32, 80, 8, True), 16, 68)
        return art

    def map_lumps(self, marker: str) -> list[tuple[str, bytes]]:
        """The marker and the lumps of the map itself."""
        sides: list[Side] = []
        linedefs = []
        for line in self.lines:
            numbers = []
            for side in (line.right, line.left):
                if side is None:
                    numbers.append(0xFFFF)
                elif self.shares_sides and side in sides:
                    numbers.append(sides.index(side))
                else:
                    numbers.append(len(sides))
                    sides.append(side)
            linedefs.append(struct.pack("<HHHHHHH", line.v1, line.v2, line.flags, line.special, line.tag, *numbers))
        linedefs += [struct.pack("<HHHHHHH", *ends, BLOCKING, 0, 0, 0xFFFF, 0xFFFF) for ends in self.loose]
        x, y, angle = self.start
        outline = [
            (line.v1, line.v2, line.right.sector, None if line.left is None else line.left.sector)
            for line in self.lines
        ]
        segs, subsectors, nodes, vertices = build_tree(self.vertices, outline)
        return [
            (marker, b""),
            ("THINGS", struct.pack("<hhHHH", x, y, angle, 1, 7) + b"".join(
                struct.pack("<hhHHH", thing.x, thing.y, thing.angle, thing.kind, thing.options)
                for thing in self.things
            )),
            ("LINEDEFS", b"".join(linedefs)),
            ("SIDEDEFS", b"".join(
                struct.pack(
                    "<hh8s8s8sH", side.x_offset, side.y_offset,
                    name(side.upper), name(side.lower), name(side.middle), side.sector,
                )
                for side in sides
            )),
            ("VERTEXES", b"".join(struct.pack("<hh", *vertex) for vertex in vertices)),
            ("SEGS", segs),
            ("SSECTORS", subsectors),
            ("NODES", nodes),
            ("SECTORS", b"".join(
                struct.pack(
                    "<hh8s8sHHH", sector.floor, sector.ceiling,
                    name(sector.floor_flat), name(sector.ceiling_flat), sector.light, sector.special, sector.tag,
                )
                for sector in self.sectors
            )),
            ("REJECT", build_reject(len(self.sectors), self.blind) if self.has_reject else b""),
            ("BLOCKMAP", build_blockmap(self.vertices, [*outline, *((*ends, None, None) for ends in self.loose)], self.gap) if self.has_blockmap else b""),
        ]

    def wad(self) -> bytes:
        """A complete one-map WAD: geometry, nodes, generated artwork, palette."""
        return game_wad([self])


def game_wad(
    scenes: list[Scene], maps: list[str] | None = None, registered: bool = False,
    pictures: dict[str, SpriteArt] | None = None, weapons: dict[str, SpriteArt] | None = None,
    extra_flats: dict[str, Pattern] | None = None, extra: dict[str, bytes] | None = None, grain: bool = False,
) -> bytes:
    """The scenes as the given maps, or as E1M1, E1M2 and so on, with the artwork of all of them.

    ``pictures`` and ``weapons`` are what is drawn in front of the view, and
    ``extra`` are further lumps.  With ``grain``, everything in the view has it.

    Where scenes give one name to different patterns the first one counts, but
    the sizes have to agree, since the game can depend on them.
    """
    # The original does not start without a sky, whether or not a map shows it.
    textures: dict[str, Pattern | Patchwork] = {NO_TEXTURE: Pattern(255)}
    flats: dict[str, Pattern] = dict(extra_flats or {})
    sprites: dict[str, SpriteArt] = {}
    maps = maps or [f"E1M{number}" for number in range(1, len(scenes) + 1)]
    episodes = {place_of(marker)[0] for marker in maps}
    skies = [f"SKY{number}" for number in ((1, 2, 3) if DOOM_2 in episodes else sorted(episodes))]
    for scene in scenes:
        for texture, pattern in {**{sky: Pattern(240, 256, 128) for sky in skies}, **scene.textures}.items():
            known = textures.setdefault(texture, pattern)
            if (known.width, known.height) != (pattern.width, pattern.height):
                raise ValueError(f"the scenes have {texture} in different sizes")
        for flat, pattern in {SKY_FLAT: Pattern(250), **scene.flats}.items():
            flats.setdefault(flat, pattern)
        for lump, art in scene.sprite_art().items():
            sprites.setdefault(lump, art)
    sprites.update(weapons or {})
    if grain:
        def grainy(pattern: Pattern) -> Pattern:
            return replace(pattern, grain=True)

        flats = {flat: grainy(pattern) for flat, pattern in flats.items()}
        sprites = {lump: replace(art, pattern=grainy(art.pattern)) for lump, art in sprites.items()}
        textures = {
            texture: grainy(made) if isinstance(made, Pattern)
            else replace(made, patches=tuple((x, y, grainy(pattern)) for x, y, pattern in made.patches))
            for texture, made in textures.items()
        }
    entries, patches = [], []
    for texture, made in sorted(textures.items()):
        placed = ((0, 0, made),) if isinstance(made, Pattern) else made.patches
        entries.append(
            struct.pack("<8sihhih", name(texture), 0, made.width, made.height, 0, len(placed))
            + b"".join(struct.pack("<hhhhh", x, y, len(patches) + number, 1, 0) for number, (x, y, _) in enumerate(placed))
        )
        patches += [pattern for _, _, pattern in placed]
    offsets = []
    position = 4 + 4 * len(entries)
    for entry in entries:
        offsets.append(position)
        position += len(entry)
    lumps = [lump for marker, scene in zip(maps, scenes, strict=True) for lump in scene.map_lumps(marker)]
    if registered and "E3M1" not in (name for name, _ in lumps):  # tells the registered game, which has all weapons
        lumps.append(("E3M1", b""))
    lumps += [(f"P{index}", _patch(pattern)) for index, pattern in enumerate(patches)]
    lumps.append(("F_START", b""))
    lumps += [
        (flat, bytes(pattern.at(u, v) for v in range(64) for u in range(64)))
        for flat, pattern in sorted(flats.items())
    ]
    lumps += [("F_END", b""), *((lump, _patch(art.pattern, art.left, art.top)) for lump, art in (pictures or {}).items())]
    lumps.append(("S_START", b""))
    lumps += [(lump, _patch(art.pattern, art.left, art.top)) for lump, art in sorted(sprites.items())]
    lumps += [
        ("S_END", b""),
        ("PNAMES", struct.pack("<i", len(patches)) + b"".join(name(f"P{index}") for index in range(len(patches)))),
        ("TEXTURE1", struct.pack(f"<i{len(entries)}I", len(entries), *offsets) + b"".join(entries)),
        ("PLAYPAL", b"".join(make_palette(number) for number in range(14))),
        ("COLORMAP", bytes(max(0, index - level) for level in range(34) for index in range(256))),
        *(extra or {}).items(),
    ]
    return build_wad(lumps)


def _patch(pattern: Pattern, left: int = 0, top: int = 0) -> bytes:
    columns = []
    for u in range(pattern.width):
        column = b""
        v = 0
        while v < pattern.height:
            end = v
            while end < pattern.height and end - v < 128 and pattern.opaque(u, end):
                end += 1
            if end > v:
                column += bytes((v, end - v, 0)) + bytes(pattern.at(u, w) for w in range(v, end)) + b"\0"
            v = max(end, v + 1)
        columns.append(column + b"\xff")
    position = 8 + 4 * pattern.width
    offsets = []
    for column in columns:
        offsets.append(position)
        position += len(column)
    return (
        struct.pack("<hhhh", pattern.width, pattern.height, left, top)
        + struct.pack(f"<{pattern.width}I", *offsets) + b"".join(columns)
    )


@dataclass
class TileScene(Scene):
    """A level drawn as text.

    ``rows`` go from north to south, one character per square of ``cell``
    units; a space is solid.  Every character is one sector, described by
    ``sectors`` in the order of ``keys``.  ``borders`` maps (front, back)
    characters to changes for the lines between them, with the keys of
    ``Scene.overrides``; the back is a space for an outer wall.

    With ``turned`` the plan is rotated by the angle of a 4-1 slope and
    scaled by its length, which keeps every corner on the integer grid and
    leaves no wall parallel to an axis.
    """

    rows: list[str] = field(default_factory=list)
    keys: str = ""
    borders: dict[tuple[str, str], dict] = field(default_factory=dict)
    cell: int = 64
    turned: bool = False

    def place(self, column, row) -> tuple[int, int]:
        """Map coordinates of a point given in squares from the south-west corner."""
        x, y = column * self.cell, row * self.cell
        if self.turned:
            x, y = Fraction(4 * x + y) / 4, Fraction(4 * y - x) / 4
        return round(x), round(y)

    def at(self, column: int, row: int) -> str:
        line = len(self.rows) - 1 - row
        if 0 <= line < len(self.rows) and 0 <= column < len(self.rows[line]):
            return self.rows[line][column]
        return " "

    def __post_init__(self) -> None:
        self.lines = []
        self.vertices = []
        number: dict[tuple[int, int], int] = {}

        def vertex(corner: tuple[int, int]) -> int:
            if corner not in number:
                number[corner] = len(self.vertices)
                self.vertices.append(self.place(*corner))
            return number[corner]

        width = max(len(row) for row in self.rows)
        height = len(self.rows)
        # Runs of equal borders become one line; a corner that anything else
        # touches ends the run, so that every vertex is one of all its lines.
        edges = {}
        for row in range(height + 1):
            for column in range(width + 1):
                here = self.at(column, row)
                if here != self.at(column, row - 1):
                    edges[((column, row), (column + 1, row))] = (here, self.at(column, row - 1))
                if here != self.at(column - 1, row):
                    edges[((column, row + 1), (column, row))] = (here, self.at(column - 1, row))
        touching: dict[tuple[int, int], list] = {}
        for edge in edges:
            for corner in edge:
                touching.setdefault(corner, []).append(edge)

        def runs_on(edge, corner, step):
            """The edge that continues this one beyond a corner, if nothing else meets there."""
            if len(touching[corner]) != 2:
                return None
            other = next(each for each in touching[corner] if each != edge)
            straight = (other[1][0] - other[0][0], other[1][1] - other[0][1]) == step
            return other if straight and edges[other] == edges[edge] else None

        done = set()
        for edge, (left, right) in edges.items():
            if edge in done:
                continue
            step = (edge[1][0] - edge[0][0], edge[1][1] - edge[0][1])
            first = last = edge
            done.add(edge)
            while (other := runs_on(first, first[0], step)) is not None:
                first = other
                done.add(first)
            while (other := runs_on(last, last[1], step)) is not None:
                last = other
                done.add(last)
            a, b, inside, outside = first[0], last[1], left, right
            if inside == " " or "special" in self.borders.get((outside, inside), {}):
                a, b, inside, outside = b, a, outside, inside
            self.add_line(
                vertex(a), vertex(b), self.keys.index(inside),
                None if outside == " " else self.keys.index(outside),
                self.borders.get((inside, outside), {}), self.borders.get((outside, inside), {}),
            )


def courtyard(blocks: bool = False, peopled: bool = False) -> Scene:
    """Five-sided hall with a raised platform, a pillar, and a window onto two
    open-air rooms.  No three vertices are collinear except along the window
    wall, and no wall is axis-aligned.

    With ``blocks`` the floors and ceilings carry coordinate grids instead of
    flat colours.  The walls never do: their lengths are not whole numbers, so
    texture columns along them cannot be stated exactly.  ``peopled`` puts
    things in every sector.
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
    things = [
        Thing(-50, -80, 45, 3004), Thing(110, -55, 200, 2035), Thing(150, -70, 0, 2028),
        Thing(420, -30, 180, 9), Thing(640, 20, 270, 3001), Thing(-180, 130, 0, 2012),
        Thing(20, 60, 0, 54), Thing(-20, 120, 0, 2014), Thing(620, -90, 0, 2013), Thing(230, 0, 0, 63),
    ] if peopled else []
    return Scene(vertices, sectors, textures, flats, start=(-100, -50, 0), things=things)


def together(scene: Scene, starts: list[tuple[int, int, int, int]], more: list[tuple[int, int, int, int]] = ()) -> Scene:
    """A scene for several players, with where they start (x, y, angle and player), and ``more`` that is only there for them."""
    scene.things = [
        *(Thing(*start) for start in starts), *(Thing(*thing, 7 | ONLY_NETGAMES) for thing in more), *scene.things,
    ]
    return scene


def company() -> Scene:
    """Four players in the courtyard, and somebody else in the same colours."""
    scene = courtyard()
    scene.start = (-20, 20, 200)
    scene.things = [Thing(35, -20, 20, 2), Thing(10, 70, 300, 3), Thing(-40, -100, 110, 4), Thing(60, 40, 90, 3004)]
    art = scene.sprite_art()
    scene.sprites = {
        name: SpriteArt(Pattern(106 + number % 3 * 3, 32, 48, 8, True), each.left, each.top)
        for number, (name, each) in enumerate(sorted(art.items()))
    }
    return scene


def multitude() -> Scene:
    """The peopled courtyard with more things in the places that it has, and with more
    than 300 in the yard, half of them placed before the others and half after them.
    Walls hide those from most places."""
    scene = courtyard(peopled=True)
    yard = [Thing(x, y, 0, 2014) for x in range(545, 721, 12) for y in range(-168, 121, 12) if scene.sector_at(x, y) == 3]
    again = [Thing(20, 60, 0, 2028), Thing(-180, 130, 0, 2035), Thing(20, 60, 0, 2012)]
    scene.things = [*yard[::2], *scene.things, *again, *yard[1::2]]
    return scene


def haunted() -> Scene:
    """A demon on easy and a spectre in its place on hard; nobody on medium."""
    scene = courtyard(blocks=True)
    scene.things = [Thing(40, 20, 200, 3002, options=1), Thing(40, 20, 200, 58, options=4)]
    return scene


def gallery(furnished: bool = False) -> Scene:
    """Walls of whole-number length and awkward pegging, for texture alignment.

    A 3-4-5 room with a closed door recess, a step whose riser is unpegged, and
    offsets on some sides.  Furnished, it has gratings on both edges of the
    step, one hanging and one standing, and things on and around it, one of which
    hangs from the ceiling and reaches down below the step.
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
    things = []
    if furnished:
        textures["GRATE"] = Pattern(80, width=32, height=64, block=8, holes=True)
        for edge, change in (
            ((9, 10), {"middle": "GRATE", "x_offset": 3}), ((10, 9), {"middle": "GRATE"}),
            ((10, 11), {"middle": "GRATE", "y_offset": 5}), ((11, 10), {"middle": "GRATE"}),
        ):
            overrides[edge] = {**overrides.get(edge, {}), **change}
        things = [
            Thing(20, 200, 200, 3004), Thing(-40, 130, 45, 2035), Thing(110, 260, 0, 2012),
            Thing(-60, 200, 90, 9), Thing(24, 152, 300, 3001), Thing(180, 200, 10, 2028), Thing(40, 173, 0, 63),
        ]
    scene = Scene(vertices, sectors, textures, flats, start=(60, 260, 270), overrides=overrides, things=things)
    if furnished:
        art = scene.sprite_art()
        scene.sprites = {**art, "GOR1A0": SpriteArt(replace(art["GOR1A0"].pattern, height=112), 16, 68)}
    return scene


def moving_pictures() -> Scene:
    """A room open to a patterned sky, whose textures and flats are animated.

    Every vertex is on a 3-4-5 slope, and one wall of each kind takes part:
    solid, upper, lower and masked middle.  One of the frames used is not the
    first of its group, which matters to how Doom counts.
    """
    vertices = [
        (0, 0), (240, 180), (60, 420), (-180, 240),       # room: sides 300, 300, 300, 300
        (320, 240), (140, 480),                            # annex beyond 1-2: 100 deep
    ]
    textures = {
        "WALL": Pattern(16, block=8), SKY_TEXTURE: Pattern(224, 256, 128, 16),
        **{f"BLODRIP{n + 1}": Pattern(32 + 16 * n, block=8) for n in range(4)},
        **{f"SLADRIP{n + 1}": Pattern(96 + 8 * n, 32, 32, 8, holes=True) for n in range(3)},
    }
    flats = {
        **{f"NUKAGE{n + 1}": Pattern(136 + 16 * n, block=16) for n in range(3)},
        "GRASS": Pattern(184, block=16), SKY_FLAT: Pattern(250),
    }
    sectors = [
        Sector([[0, 1, 2, 3]], 0, 128, "NUKAGE2", SKY_FLAT, 192, wall="WALL", upper="BLODRIP1", lower="BLODRIP3"),
        Sector([[1, 4, 5, 2]], 24, 96, "GRASS", "NUKAGE1", 192, wall="BLODRIP2", upper="BLODRIP4", lower="BLODRIP4"),
    ]
    overrides = {(1, 2): {"middle": "SLADRIP2"}, (2, 1): {"middle": "SLADRIP1"}}
    return Scene(vertices, sectors, textures, flats, start=(30, 200, 0), overrides=overrides)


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


def patchwork() -> TileScene:
    """A room with every kind of texture that the original has to put together, or reads beyond the end of.

    In the middle are two gratings, of which one starts to the left of its texture, and one wall scrolls.
    """
    rows = [
        "aabbaacca",
        "aabbaacca",
        "aaaaaaaaa",
        "ddaaeaaff",
        "ddaaaaaff",
        "aaagagaaa",
        "aaagagaaa",
        "aaaaaaaaa",
    ]
    textures = {
        # Of two patches that overlap, and a third one beside them that starts above the texture, and ends early.
        "QUILT": Patchwork(128, 128, ((0, 0, Pattern(16, 80, 128)), (56, 20, Pattern(48, 40, 70, 8, True)), (96, -30, Pattern(80, 40, 100)))),
        # Low ones: what follows the pixels of a column shows, or in the second one the next column.
        "LOW": Pattern(112, 64, 40), "DEEP": Patchwork(64, 72, ((0, 0, Pattern(128, 64, 72)), (-8, 8, Pattern(144, 72, 24)))),
        # Not a power of two wide, with posts on a wall, and with columns that no patch covers.
        "NARROW": Pattern(160, 48, 128), "HOLES": Pattern(176, 64, 128, 16, True), "BARE": Patchwork(64, 128, ((8, 0, Pattern(192, 40, 128)), (30, 0, Pattern(208, 20, 128)))),
        "UPPER": Pattern(32), "LOWER": Pattern(48), "FENCE": Pattern(64, 32, 88, 8, True), "SHIFTED": Patchwork(64, 100, ((-16, 10, Pattern(96, 40, 90, 6, True)), (24, 0, Pattern(32, 40, 100, 10, True)))),
    }
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112), "DECK": Pattern(128)}
    sectors = [
        Sector([], 0, 160, "FLOOR", "CEIL", 192, wall="QUILT", upper="LOW", lower="DEEP"),
        Sector([], 0, 40, "FLOOR", "DECK", 160, wall="NARROW", upper="NARROW"), Sector([], 0, 200, "DECK", "CEIL", 224, wall="LOW", upper="HOLES"),
        Sector([], 24, 160, "DECK", "CEIL", 176, wall="HOLES", lower="DEEP"), Sector([], 100, 160, "FLOOR", "CEIL", 208, lower="BARE"),
        Sector([], -30, 130, "DECK", "DECK", 144, wall="DEEP", lower="HOLES"), Sector([], 8, 120, "DECK", "CEIL", 176, upper="QUILT", lower="NARROW"),
    ]
    scene = TileScene(
        [], sectors, textures, flats, rows=rows, keys="abcdefg", cell=64,
        borders={
            ("a", "g"): {"middle": "FENCE", "x_offset": 7}, ("g", "a"): {"middle": "SHIFTED", "flags": LOWER_UNPEGGED, "y_offset": -4},
            ("a", " "): {"special": 48, "x_offset": 3, "y_offset": 9}, ("a", "c"): {"upper": "HOLES", "flags": UPPER_UNPEGGED},
            ("a", "e"): {"lower": "BARE", "flags": LOWER_UNPEGGED},
        },
    )
    scene.start = (*scene.place(4.5, 1.5), 90)
    scene.things = [Thing(*scene.place(*place), angle, kind) for *place, angle, kind in (
        (3.5, 2, 0, 2035), (4.5, 6.2, 270, 3004), (0.6, 3.5, 0, 2012), (8.2, 4, 180, 3001), (5.5, 2.4, 0, 2014), (2.6, 7.4, 0, 2028),
    )]
    return scene


def oddities() -> TileScene:
    """Under one sky: a sector whose ceiling is below its floor, one with the sky below, too, sides that are
    missing or that the line does not admit or only claims, walls without textures, sides that several lines
    have, and many heights and lights."""
    rows = [
        "aaaaaaaaaaaa",
        "aabbaaaaccaa",
        "aabbaaaaccaa",
        "aaaaaaaaaaaa",
        "aaaaddeeaaaa",
        "aaaaffggaaaa",
        "aaaaaaaaaaaa",
        "aahhaaaaiiaa",
        "aahhaaaaiiaa",
        "aaaaaaaaaaaa",
    ]
    textures = {"BRICK": Pattern(16, 64, 128), "UPPER": Pattern(32), "RISE": Pattern(48, 64, 128), "GLASS": Pattern(64, 32, 120, 8, True)}
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112), "DECK": Pattern(128)}
    sectors = [
        Sector([], floor, ceiling, low, high, light, wall="BRICK", lower="RISE") for floor, ceiling, low, high, light in (
            (0, 128, "FLOOR", SKY_FLAT, 176), (24, 8, "DECK", SKY_FLAT, 176), (0, 96, SKY_FLAT, SKY_FLAT, 176), (12, 128, "DECK", SKY_FLAT, 176),
            (18, 100, "FLOOR", "CEIL", 200), (-9, 128, "FLOOR", SKY_FLAT, 120), (20, 140, "DECK", "DECK", 64), (-20, 160, "DECK", SKY_FLAT, 240),
            (30, 41, "DECK", "CEIL", 176),
        )
    ]
    scene = TileScene(
        [], sectors, textures, flats, rows=rows, keys="abcdefghi", cell=80,
        borders={("a", "h"): {"lower": "-"}, ("a", "g"): {"upper": "-", "lower": "-"}, ("d", "e"): {"upper": "-"}},
    )
    # One line has two sides and is solid all the same.
    solid = next(line for line in scene.lines if line.left and {line.right.sector, line.left.sector} == {3, 5})
    solid.flags &= ~TWO_SIDED
    solid.right.middle = "RISE"
    # Others have one side, and say that there is another.
    walls = [line for line in scene.lines if not line.left and line.right.sector == 0]
    for line, middle, upper, lower, flags in zip(walls[::3], itertools.cycle(("GLASS", "-", "GLASS")), itertools.cycle(("UPPER", "-")), itertools.cycle(("RISE", "BRICK", "-")), itertools.cycle((0, 24))):
        line.flags |= TWO_SIDED | flags
        line.right.middle, line.right.upper, line.right.lower = middle, upper, lower
    # The rest of them share a side, which moves once a tic for each that is meant to.
    scene.shares_sides = True
    for line in walls[1::3]:
        line.special = 48
    scene.start = (*scene.place(6, 1), 90)
    scene.things = [Thing(*scene.place(*place), angle, kind) for *place, angle, kind in (
        (3, 7.8, 270, 2035), (9, 7.5, 0, 3004), (5, 4.5, 0, 2012), (7, 5.5, 180, 58), (3, 2, 90, 2028), (9.2, 1.8, 0, 2014),
    )]
    return scene


def obstacle_course(turned: bool = False, start: tuple[float, float, int] = (5.5, 0.5, 90)) -> TileScene:
    """Everything that can stop or drop a walking player, in one room.

    Steps of 16 and exactly 24 units, one of 25 that is too high, a pit, a
    passage of exactly the player's height and one a unit lower, gaps one and
    two squares wide (the player is 32 wide), and solid things to walk into.
    The start is given in squares.
    """
    rows = [
        "aaaaaaaaaaaaaaaaaaaa",
        "aa  aaabbbbccccdddda",
        "aa  aaabbbbccccdddda",
        "aaaaaaabbbbccccaaaaa",
        "aaa aaaaaaaaaaaaaaaa",
        "a  aaaaaaeeeaafffaaa",
        "aaaaaaaaaeeeaafffaaa",
        "aggggaaaaeeeaafff aa",
        "aggggaaaa   aa    aa",
        "aggggahhaaaaaaaaaaaa",
        "aggggahhaaaaaa aaaaa",
        "aaaaaaaaaaaaaa  aaaa",
    ]
    textures = {"WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48)}
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112)}

    def sector(floor: int, ceiling: int) -> Sector:
        return Sector([], floor, ceiling, "FLOOR", "CEIL")

    sectors = [
        sector(0, 128), sector(16, 128), sector(40, 128), sector(65, 160),  # a: ground, b and c: steps, d: too high
        sector(0, 56), sector(0, 55), sector(-120, 128), sector(24, 100),  # e: fits, f: does not, g: pit, h: block
    ]
    scene = TileScene([], sectors, textures, flats, rows=rows, keys="abcdefgh", cell=36, turned=turned)
    scene.start = (*scene.place(*start[:2]), start[2])
    scene.things = [
        Thing(*scene.place(*place), 0, kind) for place, kind in (
            ((4, 8.5), 2028), ((8.5, 5), 2035), ((13, 4.5), 48), ((9.5, 1), 48), ((16, 6.5), 2035),
        )
    ]
    return scene


def switchboard(tagged: str = "dpxkosl", shares_sides: bool = False) -> TileScene:
    """One of everything that a line special can work on, all with tag 1.

    A door with a closet behind it, a platform between floors of three heights,
    a teleport destination, a crusher with victims, a pillar in a ring, a
    stairwell, and two dark corners.  The line across the room, the outer
    walls of the hall and the front of the door carry tag 1 too; the tests give
    them their special.  ``tagged`` can leave out some of the sectors.
    """
    rows = [
        " ccc  qqq  xxx  ",
        " ccc  qqq  xxx  ",
        "  d   ppp  xxx  ",
        "aadaaapppaaaxaaa",
        "aaaaaapppaaaaaaa",
        "aaaaaarrraaaaaaa",
        "aaaaaaaaaaaaakka",
        "aaaaaaaaaaaaakka",
        "bbbbbbbbbbbbbbbb",
        "bnnnbbbbbbbllbbb",
        "bnonbstuvbbllbbb",
        "bnnnbbbbbbbbbbbb",
        "bbbbbbbbbbbbbbbb",
    ]
    textures = {
        "WALL": Pattern(16), "UPPER": Pattern(32), "SHORT": Pattern(48, 64, 40), "SW1STRTN": Pattern(60, 64, 128),
        "SW2STRTN": Pattern(64, 64, 128), "RISER": Pattern(68, 64, 24),
    }
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112), "STEP": Pattern(128), "WET": Pattern(144)}

    def sector(floor: int, ceiling: int, light: int = 160, riser: int = 0, flat: str = "FLOOR", special: int = 0) -> Sector:
        return Sector([], floor, ceiling, flat, "CEIL", light, special=special, lower="RISER" if riser else "SHORT")

    sectors = {
        "a": sector(0, 160), "b": sector(0, 160, 96), "c": sector(0, 120, 224), "d": sector(0, 0, riser=1),
        "p": sector(48, 160, riser=1), "q": sector(96, 160, 192, flat="STEP"), "r": sector(24, 160), "x": sector(16, 144, riser=1),
        "k": sector(0, 144, riser=1), "n": sector(-16, 160, flat="WET", special=7), "o": sector(32, 160, riser=1),
        "s": sector(0, 160, riser=1, flat="STEP"), "t": sector(0, 160, flat="STEP"), "u": sector(0, 160, flat="STEP"),
        "v": sector(0, 160, flat="STEP"), "l": sector(0, 128, 32, riser=1),
    }
    for key in tagged:
        sectors[key].tag = 1
    trigger = {"special": 0, "tag": 1}  # the key makes the hall the front of these lines
    scene = TileScene(
        [], list(sectors.values()), textures, flats, rows=rows, keys="".join(sectors), cell=64,
        borders={
            ("a", "b"): trigger, ("a", "d"): trigger, ("a", " "): {**trigger, "middle": "SW1STRTN"},
        },
        shares_sides=shares_sides,
    )
    scene.start = (*scene.place(8.5, 6.5), 270)
    scene.things = [
        Thing(*scene.place(*place), angle, kind) for kind, angle, *place in (
            (14, 90, 12.5, 11), (3001, 90, 4.5, 3.5), (3004, 180, 13.8, 6.2), (2035, 0, 14.3, 5.6), (3002, 270, 2.5, 11.5),
            (3001, 0, 9.5, 1.5), (2015, 0, 7.5, 8.5), (2012, 0, 2.5, 2.5), (2001, 0, 7.5, 5.5), (2008, 0, 9.5, 5.5),
        )
    ]
    return scene


def grating(bars: int = 20, more: int = 120) -> Scene:
    """A corridor across which there are more lines than the original has room for.

    In the middle of it, twenty with a special are so close together that who is there touches up to
    all of them, with a door on one side of them and a lift on the other.  The numbers that are written
    over his box then lie in the corridor, too: they are about 448.  Behind that, 120 more lines are in
    the way of a shot at the baron at the end: with those who are there, 143 to 147 in all.
    """
    edges = [160, 400, *range(440, 480, 40 // bars), *range(560, 560 + 960, 960 // more), 1700]
    vertices = [(x, y) for x in edges for y in (384, 512)]
    door, lift, ribs = 1, bars + 1, bars + 2
    specials = {
        # Lights, lifts and doors of these tags come and go again and again.
        (2 * line, 2 * line + 1): {"special": (88, 90, 79, 81)[line % 4], "tag": (5, 6, 5, 6)[line % 4]} for line in range(door + 1, lift + 1)
    }
    sectors = []
    for number in range(len(edges) - 1):
        a, b = 2 * number, 2 * number + 2
        end = number == len(edges) - 2
        sectors.append(Sector(
            [[a, b, b + 1, a + 1]], 88 if end else 24 if number >= lift else 0, 200 if end else 128, "FLOOR", "CEIL",
            200 if number in (door, lift) or end else 160, tag={door: 6, lift: 5}.get(number, 0),
        ))
    assert len(edges) - 1 - ribs == more
    textures = {"WALL": Pattern(24), "UPPER": Pattern(40), "LOWER": Pattern(56)}
    scene = Scene(vertices, sectors, textures, {"FLOOR": Pattern(96), "CEIL": Pattern(112)}, start=(200, 448, 0), overrides=specials)
    scene.things = [
        Thing(200, 448, 0, 2001), *[Thing(200, 448, 0, 2049)] * 3, Thing(455, 410, 180, 3004, 15),
        Thing(460, 484, 180, 3004, 12), Thing(1600, 448, 180, 3003),  # only one of the zombies in all games
    ]
    return scene


def mosaic() -> TileScene:
    """A hall of 26 by 18 tiles, no two of which are alike, with something on nearly every one: more floors,
    parts of walls and things can be seen from the ledge at its western end than the original has room for."""
    keys = "".join(chr(0x4E00 + number) for number in range(26 * 18))
    sectors = [
        Sector([], 0 if number % 26 < 2 else -200 - 7 * number % 23, 144 + 5 * number % 31, "FLOOR", "CEIL", 96 + 8 * (number * 11 % 20))
        for number in range(len(keys))
    ]
    scene = TileScene(
        [], sectors, {"WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48)}, {"FLOOR": Pattern(96), "CEIL": Pattern(112)},
        rows=[keys[26 * row:26 * row + 26] for row in range(18)], keys=keys, cell=48,
    )
    scene.start = (*scene.place(0.5, 9.5), 0)
    kinds = (2028, 2035, 2014, 2015, 3004, 46, 2011, 48)
    scene.things = [
        Thing(*scene.place(column + 0.5, row + 0.5), 45 * ((column + row) % 8), kinds[(3 * column + row) % 8]) for column in range(2, 26) for row in range(18)
    ]
    return scene


def leftovers() -> TileScene:
    """A room with what some levels for other programs have: a line that belongs to no sector, between the player
    and who is after him, walls, floors and ceilings whose names are not in the WAD, and lists of lines that are too
    far away for the original.  A grating consists of two patches, so it has no posts to be drawn by."""
    rows = ["aaaaaaaa", "aaaacdaa", "aaaaccaa", "aaaaaaaa", "aabbaaaa"]
    grating = Patchwork(64, 32, ((0, 0, Pattern(120, 64, 32, 5)), (0, 8, Pattern(3, 64, 16, 2, True))))
    sectors = [
        Sector([], 0, 160, "FLOOR", "CEIL", 192, wall="LOST"), Sector([], 24, 160, "LOST", "CEIL", 160, lower="LOST"),
        Sector([], -8, 128, "FLOOR", "-", 208), Sector([], 64, 64, "-", "-", 176, upper="GONE", lower="LOST"),
    ]
    scene = TileScene(
        [], sectors, {"WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48), "GRATE": grating}, {"FLOOR": Pattern(96), "CEIL": Pattern(112)},
        rows=rows, keys="abcd", borders={("a", "c"): {"middle": "GRATE"}},
    )
    scene.start = (*scene.place(0.5, 2.5), 0)
    scene.things = [Thing(*scene.place(column, row), 180, kind) for column, row, kind in ((7.5, 2.5, 3001), (7.5, 1.5, 3001), (3.5, 3.5, 3004), (6.5, 4.5, 2035))]
    for ends in (((2.5, 1.5), (2.5, 3.2)), ((2.5, 3.2), (3.4, 4.2))):
        scene.vertices += [scene.place(*end) for end in ends]
        scene.loose.append((len(scene.vertices) - 2, len(scene.vertices) - 1))
    scene.gap = 0x8000
    return scene


def niches() -> TileScene:
    """A corridor between 26 niches, whose floor goes up to the next one of theirs when somebody comes into it.

    All of them are higher, which is more than the original can remember: after the 22nd, only those count that
    are higher than that one.  So it does not find the last ones, the lowest of all.  And its table of what
    can see what is empty: what comes after it in the memory keeps two of the monsters from seeing anybody.
    """
    north, south = "nopqrstuvwxyz", "abcdefghijklm"
    # In the order of their lines, first those in the south; then the numbers of the sectors, among which the corridor is the twelfth.
    heights = [40 + 5 * number % 19 for number in range(21)] + [44, 16, 12, 20, 8]
    height = dict(zip(south + north, heights))
    keys = (south + north)[:12] + "#" + (south + north)[12:] + "@"
    sectors = [
        Sector([], 0, 160, "FLOOR", "CEIL", 192, tag=key == "#") if key in "#@" else Sector([], height[key], 160, "DECK", "CEIL", 128 + 8 * (number % 9))
        for number, key in enumerate(keys)
    ]
    scene = TileScene(
        [], sectors, {"WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48)}, {"FLOOR": Pattern(96), "CEIL": Pattern(112), "DECK": Pattern(128)},
        rows=["  " + north, "@@" + "#" * 13, "@@" + "#" * 13, "  " + south], keys=keys, borders={("@", "#"): {"special": 128, "tag": 1}},
    )
    scene.has_reject = False
    scene.start = (*scene.place(0.5, 2), 0)
    scene.things = [Thing(*scene.place(column + 2.5, row), angle, kind) for column, row, angle, kind in (
        (2, 0.5, 90, 3004), (3, 0.5, 90, 3001), (6, 0.5, 90, 3004), (9, 3.5, 270, 9), (12, 3.5, 270, 3001),
    )]
    return scene


def hatch() -> TileScene:
    """A room with a line at its end that opens a door by hand, but behind it is what the tests let other lines move:
    those that cross the room, by which somebody can come and go.  The lowest floor around that is in the last of the
    niches behind it, where the original does not look when it wants to know how the floor will look."""
    rows = ["uvwxy", "zzzzz", "aaaaa", "bbbbb", "ccccc", "ccccc"]
    sectors = [
        Sector([], 0, 160, "FLOOR", "CEIL", 192), Sector([], 0, 160, "FLOOR", "CEIL", 176), Sector([], -8, 160, "DECK", "CEIL", 160, special=7),
        Sector([], 24, 128, "FLOOR", "DECK", 208, tag=1),
        *(Sector([], floor, 136, "DECK", "CEIL", 224, special=5) for floor in (48, 40, 56, 32, -16)),
    ]
    scene = TileScene(
        [], sectors, {"WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48)}, {"FLOOR": Pattern(96), "CEIL": Pattern(112), "DECK": Pattern(128)},
        rows=rows, keys="abczuvwxy", borders={("a", "z"): {"special": 1}, ("a", "b"): {"special": 0, "tag": 1}, ("b", "c"): {"special": 0, "tag": 1}},
    )
    scene.start = (*scene.place(2.5, 3.5), 90)
    scene.things = [Thing(*scene.place(4.4, 0.5), 90, 3001), Thing(*scene.place(1, 4.6), 0, 2035)]
    return scene


def pit() -> Scene:
    """A pillar in a ring up to the walls, which has no floor to rise to, and in a corner more items than one can count."""
    vertices = [(0, 0), (320, 0), (320, 320), (0, 320), (128, 128), (192, 128), (192, 192), (128, 192)]
    sectors = [
        Sector([[0, 1, 2, 3], [4, 7, 6, 5]], -24, 128, "FLOOR", "CEIL"),
        Sector([[4, 5, 6, 7]], 40, 128, "DECK", "CEIL", 200, tag=1),
    ]
    textures = {"WALL": Pattern(24), "UPPER": Pattern(40), "LOWER": Pattern(56), "SW1STRTN": Pattern(60, 64, 128), "SW2STRTN": Pattern(64, 64, 128)}
    # So many flats that there is one with number 22.
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112), "DECK": Pattern(136), **{f"SPARE{number:02}": Pattern(140 + number) for number in range(24)}}
    switch = {(0, 1): {"special": 9, "tag": 1, "middle": "SW1STRTN"}}
    scene = Scene(vertices, sectors, textures, flats, start=(160, 32, 270), overrides=switch)
    heap = [2012] * 14 + [2007] * 12 + [2008] * 10 + [8] + [2007] * 10 + [2014] * 10 + [2018] + [2011] * 9 + [2013] + [2048] * 5
    scene.things = [Thing(272 + number % 5, 272 + number % 3, 0, kind) for number, kind in enumerate(heap)] + [Thing(60, 260, 0, 3004)]
    return scene


def springboard() -> TileScene:
    """A ledge with stairs at one end; whoever steps off it anywhere else is somewhere else, which is lower but not at the bottom."""
    rows = [
        "aaaaaaaaaa",
        "aaaabbbbaa",
        "deabbbbbaa",
        "bbbbbbbbaa",
        "bbbbbbbaaa",
        "bbbaaaaaaa",
        "aaaaaaaccc",
        "aaaaaaaccc",
        "aaaaaaaccc",
    ]
    textures = {"WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48)}
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112)}
    sectors = [Sector([], floor, 200, "FLOOR", "CEIL", light, tag=tag) for floor, light, tag in (
        (0, 160, 0), (72, 192, 0), (30, 144, 5), (24, 176, 0), (48, 208, 0),
    )]
    scene = TileScene([], sectors, textures, flats, rows=rows, keys="abcde", cell=64, borders={("b", "a"): {"special": 97, "tag": 5}})
    scene.start = (*scene.place(4.5, 4.5), 0)
    scene.things = [Thing(*scene.place(*place), angle, kind) for kind, angle, *place in (
        (14, 90, 8.5, 1.5), (3002, 0, 1.5, 4.5), (3006, 270, 5.5, 6.5), (3006, 180, 2.5, 4.5), (3004, 0, 6.5, 5.5), (2002, 0, 4.5, 5.5), (2048, 0, 5, 5.5),
    )]
    return scene


def junction(guests: list[int] | None = None, at_hand: tuple[int, ...] = (), hall: int = 0) -> TileScene:
    """A small room with an exit on the left and a secret one on the right, and something to count between them.

    ``guests`` wait in a ``hall`` of that height ahead, in front of a sector with
    the tag that the death of a boss changes, and what is ``at_hand`` lies on the
    way there.
    """
    rows = [
        "eaabaas",
        "eaaaaas",
        "eaacaas",
    ]
    if guests:
        rows = [" ttttt ", *[" hhhhh "] * 5, *rows]
    textures = {"WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48)}
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112)}
    sectors = [Sector([], floor, ceiling, "FLOOR", "CEIL", light, special=special, tag=tag) for floor, ceiling, light, special, tag in (
        (0, 128, 160, 0, 0), (0, 128, 192, 0, 0), (0, 128, 144, 9, 0), (0, 128, 128, 0, 0), (0, 128, 128, 0, 0),
        (hall, 160, 176, 0, 0), (40, 40, 144, 0, 666),
    )]
    scene = TileScene(
        [], sectors[:7 if guests else 5], textures, flats, rows=rows, keys="abcesht", cell=64,
        borders={("a", "e"): {"special": 52}, ("a", "s"): {"special": 124}},
    )
    scene.start = (*scene.place(3.5, 0.5), 90)
    middle = (len(guests or ()) - 1) / 2
    scene.things = [Thing(*scene.place(*place), 270, kind) for kind, *place in (
        (2014, 3.5, 1.5), (2015, 2.5, 0.5), (2015, 4.5, 0.5), *([] if guests else [(2035, 3.5, 2.6)]),
        *((kind, 3.5 + place - middle, 5.5) for place, kind in enumerate(guests or ())), *((kind, 3.5, 1.2) for kind in at_hand),
    )]
    return scene


def battlefield(guests: list[int], at_hand: tuple[int, ...] = (), targets: bool = False) -> TileScene:
    """The small room of ``junction``, and a hall ahead where the monsters of Doom II have room to fight.

    The ``guests`` stand in rows with their backs to the room, from the middle of the
    far end on.  Behind them are a door (or a floor) with tag 666 and a floor with tag
    667, which their deaths change.  Who goes through the hall starts a ceiling that
    crushes, next to walls that nothing passes.  ``targets`` are places to which the
    brain sends its monsters.
    """
    rows = [
        "ttttthhhhhhhuuuuu",
        "hhhhhhhhhhhhhhhhh",
        "hhhhhhhhhhhhhhhhh",
        "hhh hhhhhhhhh hhh",
        "hhhhhhhhhhhhhhhhh",
        "qqqqhhhhhhhhhpppp",
        "qqqqhhhhhhhhhpppp",
        "qqqqhhhhhhhhhpppp",
        "hhh hhhhhhhhh hhh",
        "hhhhhhhhhhhhhhhhh",
        "hhhhhhhhhhhhhhhhh",
        "     eaabaas     ",
        "     eaaaaas     ",
        "     eaacaas     ",
    ]
    textures = {"WALL": Pattern(16), "UPPER": Pattern(32), "RISE": Pattern(48, 64, 72)}
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112)}
    sectors = [Sector([], floor, ceiling, "FLOOR", "CEIL", light, lower="RISE", special=special, tag=tag) for floor, ceiling, light, special, tag in (
        (0, 128, 160, 0, 0), (0, 128, 192, 0, 0), (0, 128, 144, 9, 0), (0, 128, 128, 0, 0), (0, 128, 128, 0, 0),
        (0, 192, 176, 0, 0), (32, 32 if 72 in guests else 160, 144, 0, 666), (-72, 160, 144, 0, 667), (-24, 192, 128, 7, 0), (0, 144, 200, 0, 5),
    )]
    sectors[5].ceiling_flat = SKY_FLAT
    scene = TileScene(
        [], sectors, textures, flats, rows=rows, keys="abceshtupq", cell=64,
        borders={("a", "e"): {"special": 52}, ("a", "s"): {"special": 124}, ("h", "q"): {"special": 73, "tag": 5}},
    )
    scene.start = (*scene.place(8.5, 0.5), 90)
    spots = [(column, row) for row in (12.3, 9.5, 7, 4.5) for column in (8.5, 5.5, 11.5, 2, 15)]
    scene.things = [Thing(*scene.place(*place), angle, kind) for kind, angle, *place in (
        *((kind, 90, *place) for kind, place in zip(guests, spots, strict=False)),
        *((87, 0, *place) for place in ((3, 5), (13.5, 12), (8.5, 6), (14, 4), (8.5, 0.5)) if targets),
        *((kind, 0, 8.5, 1.2) for kind in at_hand),
    )]
    return scene


def chorus() -> TileScene:
    """Pain elementals before somebody with a BFG, where nobody can see anybody.

    They die together, and their lost souls fly into each other.  Whoever is hit wakes up and does not
    see by whom, so he takes a step instead of attacking; and since he still flies, that hits the next one.
    With these places and the commands of the test, three of them do that in the middle of each other.
    """
    scene = battlefield([])
    x, y = scene.place(8.5, 7)
    scene.start = (x, y, 90)
    scene.things = [Thing(x, y, 0, kind) for kind in (2006, 17, 17, 17, 2022)] + [
        Thing(x + right, y + ahead, angle, 71) for right, ahead, angle in (
            (-104, 204, 90), (-223, 147, 315), (8, 106, 225), (-48, 275, 225), (153, 104, 315), (39, 169, 45),
            (153, 168, 315), (-147, 94, 45), (71, 270, 0), (-71, 112, 0), (70, 85, 135), (-34, 180, 135),
        )
    ]
    scene.blind = {(looker, target) for looker in range(len(scene.sectors)) for target in range(len(scene.sectors))}
    return scene


def arena(guests: list[int], turned: bool = False, at_hand: tuple[int, ...] = ()) -> TileScene:
    """A hall to fight in, with every weapon and item of Doom around the start.

    ``guests`` are the numbers of further things, which stand around the hall,
    and what is ``at_hand`` lies where the player starts.
    There are pillars, a pit of slime, a raised gallery with steps, a closet
    behind a door, a dark side room behind a line that stops monsters, one
    behind lines that stop sound, and rooms that hurt.
    """
    rows = [
        "eeeeeeee  gggggggg",
        "eeeeeeee  gggggggg",
        "eeeeeeeedd ggggggg",
        "hhaaaaaaaaaaaaffff",
        "hhaaaaaaaaaaaaffff",
        "hhaa aaaaaaa aaaii",
        "aaaaaaaaaaaaaaaaii",
        "aaaaaassssaaaaaaii",
        "aaaaaassssaaaaaaii",
        "aaaaaaaaaaaaaaaajj",
        "aaaa aaaaaaa aajjj",
        "aaaaaaaaaaaaaaajjj",
        "bbbbccccaaaaaaakkk",
        "bbbbccccaaaaaaakkk",
    ]
    textures = {"WALL": Pattern(16), "UPPER": Pattern(32), "LOWER": Pattern(48)}
    flats = {"FLOOR": Pattern(96), "CEIL": Pattern(112), "SLIME": Pattern(128)}

    def sector(floor: int, ceiling: int, light: int = 176, special: int = 0, flat: str = "FLOOR", sky: bool = False) -> Sector:
        return Sector([], floor, ceiling, flat, SKY_FLAT if sky else "CEIL", light, special=special)

    sectors = {
        "a": sector(0, 192), "b": sector(48, 192), "c": sector(24, 192), "d": sector(0, 0), "e": sector(0, 128, 96),
        "f": sector(0, 256, 255, sky=True), "g": sector(16, 256, 255, sky=True), "h": sector(-8, 192, 128, 5, "SLIME"),
        "i": sector(0, 128, 160, 1), "j": sector(0, 128, 144, 9), "k": sector(-24, 128, 200, 16, "SLIME"),
        "s": sector(-32, 192, 150, 7, "SLIME"),
    }
    sectors["b"].tag = 666  # goes down when the last baron dies on the eighth map
    scene = TileScene(
        [], list(sectors.values()), textures, flats, rows=rows, keys="".join(sectors), cell=96, turned=turned,
        borders={
            ("a", "d"): {"special": 1}, ("e", "d"): {"special": 1}, ("a", "i"): {"flags": 2},
            ("a", "j"): {"flags": 64}, ("j", "k"): {"flags": 64},
        },
    )
    scene.start = (*scene.place(8, 4.5), 90)
    scene.things = [Thing(*scene.start[:2], 0, kind) for kind in at_hand]
    items = [
        2001, 2002, 2003, 2004, 2005, 2006, 2007, 2008, 2010, 2011, 2012, 2013, 2014, 2015, 2018, 2019, 2022, 2023, 2024,
        2025, 2026, 2045, 2046, 2047, 2048, 2049, 8, 17, 5, 6, 13, 38, 39, 40,
    ]
    for number, kind in enumerate(items):
        scene.things.append(Thing(*scene.place(4.7 + number % 12 * 0.6, 1.2 + number // 12 * 0.8), 0, kind))
    spots = [(column + 0.5, row + 0.5) for row in range(13, 5, -1) for column in range(0, 18, 2)]
    spots = [spot for spot in spots if scene.at(int(spot[0]), int(spot[1])) not in " d"]
    for number, kind in enumerate(guests):
        column, row = spots[number * 7 % len(spots)]
        scene.things.append(Thing(*scene.place(column, row), number * 45 % 360, kind))
    return scene
