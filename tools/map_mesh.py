# SPDX-License-Identifier: GPL-2.0-or-later
"""Triangle mesh of a Doom map, for ray walking and point location.

The renderer and the movement code both need to answer "which sector is this
point in" and "what does this ray cross next".  Doom answers them with a BSP
tree and a blockmap.  A lifted Silq function cannot recurse or follow lists of
unknown length cheaply, so the kernel walks a triangulation instead: inside a
triangle a ray leaves through exactly one edge, and finding it takes one
cross product.  Every triangle corner is a map vertex, so all tests are exact
in integers.

The mesh is a Delaunay triangulation of the linedef end points in which every
linedef is forced to appear as a chain of edges.  A linedef that passes
through another vertex is split there.  No two linedefs should cross anywhere
else; if they do, both take a small bend through the nearest whole point.
Triangles are labelled with the sector of the sidedefs that bound their region,
and triangles outside every sector are dropped.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from fractions import Fraction
import math
from typing import Sequence

NONE = 0xFFFF
MOST_ATTEMPTS = 32  # at a mesh of lines that cross
Point = tuple[int, int]


class MeshError(ValueError):
    pass


class Crossing(MeshError):
    """Two segments cross where neither has a vertex."""


def orient(a: Point, b: Point, c: Point) -> int:
    """Positive when c lies to the left of the directed line a -> b."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def in_circle(a: Point, b: Point, c: Point, d: Point) -> int:
    """Positive when d lies inside the circle through counter-clockwise a, b, c."""
    adx, ady = a[0] - d[0], a[1] - d[1]
    bdx, bdy = b[0] - d[0], b[1] - d[1]
    cdx, cdy = c[0] - d[0], c[1] - d[1]
    return (
        (adx * adx + ady * ady) * (bdx * cdy - bdy * cdx)
        - (bdx * bdx + bdy * bdy) * (adx * cdy - ady * cdx)
        + (cdx * cdx + cdy * cdy) * (adx * bdy - ady * bdx)
    )


class Triangulation:
    """Constrained Delaunay triangulation over integer points.

    ``apex[(a, b)]`` is the third corner of the counter-clockwise triangle
    that has the directed edge a -> b.  Four extra points, appended after the
    caller's, form a box around everything so that no insertion ever lands on
    the outer boundary.
    """

    def __init__(self, points: Sequence[Point]):
        if len(set(points)) != len(points):
            raise MeshError("triangulation points must be distinct")
        if len(points) < 3:
            raise MeshError("a mesh needs at least three points")
        self.points: list[Point] = list(points)
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        margin = max(max(xs) - min(xs), max(ys) - min(ys)) + 64
        n = len(points)
        self.points += [
            (min(xs) - margin, min(ys) - margin), (max(xs) + margin, min(ys) - margin),
            (max(xs) + margin, max(ys) + margin), (min(xs) - margin, max(ys) + margin),
        ]
        self.apex: dict[tuple[int, int], int] = {}
        self.fixed: set[frozenset[int]] = set()
        self._add(n, n + 1, n + 2)
        self._add(n, n + 2, n + 3)
        self._last = (n, n + 1)
        for index in range(n):
            self._insert(index)

    def _add(self, a: int, b: int, c: int) -> None:
        self.apex[(a, b)] = c
        self.apex[(b, c)] = a
        self.apex[(c, a)] = b

    def _remove(self, a: int, b: int, c: int) -> None:
        del self.apex[(a, b)], self.apex[(b, c)], self.apex[(c, a)]

    def _locate(self, p: Point) -> tuple[int, int, int]:
        a, b = self._last if self._last in self.apex else next(iter(self.apex))
        points = self.points
        for _ in range(4 * len(self.apex) + 16):
            c = self.apex[(a, b)]
            for u, v in ((a, b), (b, c), (c, a)):
                if orient(points[u], points[v], p) < 0:
                    a, b = v, u
                    break
            else:
                return a, b, c
        raise MeshError("point location did not terminate")

    def _insert(self, index: int) -> None:
        points = self.points
        p = points[index]
        a, b, c = self._locate(p)
        on_edge = [
            (u, v) for u, v in ((a, b), (b, c), (c, a))
            if orient(points[u], points[v], p) == 0
        ]
        if len(on_edge) > 1:
            raise MeshError("triangulation points must be distinct")
        if on_edge:
            u, v = on_edge[0]
            w, d = self.apex[(u, v)], self.apex[(v, u)]
            self._remove(u, v, w)
            self._remove(v, u, d)
            self._add(u, index, w)
            self._add(index, v, w)
            self._add(v, index, d)
            self._add(index, u, d)
            stack = [(w, u), (v, w), (d, v), (u, d)]
        else:
            self._remove(a, b, c)
            self._add(a, b, index)
            self._add(b, c, index)
            self._add(c, a, index)
            stack = [(a, b), (b, c), (c, a)]
        while stack:
            u, v = stack.pop()
            if self.apex.get((u, v)) != index:
                continue
            self._last = (u, v)
            if (v, u) not in self.apex:
                continue
            d = self.apex[(v, u)]
            if in_circle(points[u], points[v], p, points[d]) > 0:
                self._remove(u, v, index)
                self._remove(v, u, d)
                self._add(u, d, index)
                self._add(d, v, index)
                stack += [(u, d), (d, v)]

    def insert_segment(self, u: int, v: int) -> list[int]:
        """Force u-v into the mesh; return the chain of vertices it runs through."""
        chain = [u]
        while u != v:
            w = self._advance(u, v)
            self.fixed.add(frozenset((u, w)))
            chain.append(w)
            u = w
        return chain

    def _advance(self, u: int, v: int) -> int:
        if (u, v) in self.apex:
            return v
        points = self.points
        pu, pv = points[u], points[v]

        def ahead(q: Point) -> bool:
            return (q[0] - pu[0]) * (pv[0] - pu[0]) + (q[1] - pu[1]) * (pv[1] - pu[1]) > 0

        for (start, a), b in list(self.apex.items()):
            if start != u:
                continue
            side_a = orient(pu, points[a], pv)
            side_b = orient(pu, points[b], pv)
            if side_a == 0 and ahead(points[a]):
                return a
            if side_b == 0 and ahead(points[b]):
                return b
            if side_a > 0 and side_b < 0:
                return self._recover(u, v, a, b)
        raise MeshError("constraint does not leave its start vertex")

    def _recover(self, u: int, v: int, a: int, b: int) -> int:
        points = self.points
        pu, pv = points[u], points[v]
        crossed = []
        while True:
            if frozenset((a, b)) in self.fixed:
                raise Crossing(f"linedefs cross without a shared vertex near {points[a]} {points[b]}")
            crossed.append((a, b))
            x = self.apex[(b, a)]
            if x == v:
                w = v
                break
            side = orient(pu, pv, points[x])
            if side == 0:
                w = x
                break
            if side > 0:
                b = x
            else:
                a = x
        pw = points[w]
        queue = deque(crossed)
        budget = 64 * (len(crossed) + 8) ** 2
        while queue:
            budget -= 1
            if budget < 0:
                raise MeshError("constraint recovery did not terminate")
            p, q = queue.popleft()
            x, y = self.apex[(p, q)], self.apex[(q, p)]
            if orient(points[y], points[x], points[p]) * orient(points[y], points[x], points[q]) < 0:
                self._remove(p, q, x)
                self._remove(q, p, y)
                self._add(p, y, x)
                self._add(y, q, x)
                if (
                    x not in (u, w) and y not in (u, w)
                    and orient(pu, pw, points[x]) * orient(pu, pw, points[y]) < 0
                ):
                    queue.append((x, y))
            else:
                queue.append((p, q))
        return w

    def triangles(self) -> list[tuple[int, int, int]]:
        return sorted(
            (a, b, c) for (a, b), c in self.apex.items() if a < b and a < c
        )


@dataclass
class MapMesh:
    """Flattened mesh tables; every per-edge list has three entries per triangle.

    Edge k of a triangle runs from corner k to corner k+1, counter-clockwise,
    so a viewer inside the triangle sees corner k on the right and corner k+1
    on the left.  ``edge_side`` indexes ``sides`` (linedef, 0 right / 1 left)
    for the sidedef facing into the triangle, ``edge_offset`` is the distance
    from that sidedef's left end to corner k+1, which is where texture columns
    are counted from, and ``edge_length`` is the length of the edge itself.
    ``link`` packs the neighbour as 4 * triangle + edge.
    """

    x: list[int] = field(default_factory=list)
    y: list[int] = field(default_factory=list)
    neighbor: list[int] = field(default_factory=list)
    neighbor_edge: list[int] = field(default_factory=list)
    edge_side: list[int] = field(default_factory=list)
    edge_offset: list[int] = field(default_factory=list)
    edge_length: list[int] = field(default_factory=list)
    sector: list[int] = field(default_factory=list)
    sides: list[tuple[int, int]] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.sector)

    @property
    def link(self) -> list[int]:
        return [4 * n + e for n, e in zip(self.neighbor, self.neighbor_edge)]

    def corner(self, triangle: int, k: int) -> Point:
        return self.x[3 * triangle + k % 3], self.y[3 * triangle + k % 3]

    def locate(self, px: int, py: int, scale: int = 1) -> int:
        """Triangle holding the point nudged by (eps, eps^2); NONE outside the map.

        The nudge makes the answer unique when the point lies on an edge or a
        vertex, and matches the tie rule used when walking rays from it.
        """
        for triangle in range(self.count):
            inside = True
            for k in range(3):
                ax, ay = self.corner(triangle, k)
                bx, by = self.corner(triangle, k + 1)
                ex, ey = bx - ax, by - ay
                value = ex * (py - ay * scale) - ey * (px - ax * scale)
                if value < 0 or (value == 0 and not (ey < 0 or (ey == 0 and ex > 0))):
                    inside = False
                    break
            if inside:
                return triangle
        return NONE

    def walk(self, triangle: int, px: int, py: int, dx: int, dy: int, scale: int = 1):
        """Yield (triangle, edge) for every edge a ray leaves through, in order.

        Stops after the edge of a one-sided line or when the ray leaves the
        mesh.  ``solid`` tells which sides stop a ray.
        """
        tie_left = dy > 0 or (dy == 0 and dx < 0)

        def left(k: int) -> bool:
            cx, cy = self.corner(triangle, k)
            value = dx * (cy * scale - py) - dy * (cx * scale - px)
            return value > 0 or (value == 0 and tie_left)

        sides = [left(k) for k in range(3)]
        exits = [k for k in range(3) if not sides[k] and sides[(k + 1) % 3]]
        if len(exits) != 1:
            return
        edge = exits[0]
        while True:
            yield triangle, edge
            nxt = self.neighbor[3 * triangle + edge]
            if nxt == NONE:
                return
            entered = self.neighbor_edge[3 * triangle + edge]
            triangle = nxt
            edge = (entered + 1) % 3 if left(entered + 2) else (entered + 2) % 3


def join_crossings(points: list[Point], chains: list[list[int]]) -> None:
    """Wherever two chains of points cross between them, put the nearest whole point into both.

    That bends them a little, so they can meet others then, until this has been repeated.
    """
    number = {point: index for index, point in enumerate(points)}
    pieces = {(min(piece, key=points.__getitem__), max(piece, key=points.__getitem__)) for chain in chains for piece in zip(chain, chain[1:])}
    found: dict[tuple[int, int], set[int]] = {}
    near: list[tuple[int, int]] = []  # those to the left that reach as far as this one
    for piece in sorted(pieces, key=lambda piece: (points[piece[0]], points[piece[1]])):
        a, b = points[piece[0]], points[piece[1]]
        near = [other for other in near if points[other[1]][0] >= a[0]]
        for other in near:
            c, d = points[other[0]], points[other[1]]
            if max(c[1], d[1]) < min(a[1], b[1]) or min(c[1], d[1]) > max(a[1], b[1]):
                continue
            before, after = orient(c, d, a), orient(c, d, b)
            if before * after < 0 and orient(a, b, c) * orient(a, b, d) < 0:
                along = Fraction(before, before - after)
                place = tuple(round(start + (end - start) * along) for start, end in zip(a, b))
                middle = number.setdefault(place, len(points))
                if middle == len(points):
                    points.append(place)
                for each in (piece, other):
                    if middle not in each:
                        found.setdefault(each, set()).add(middle)
        near.append(piece)
    for chain in chains:
        joined = chain[:1]
        for start, end in zip(chain, chain[1:]):
            between = found.get((start, end)) or found.get((end, start)) or ()
            joined += [*sorted(between, key=lambda middle: math.dist(points[start], points[middle])), end]
        chain[:] = joined


def triangulate(points: list[Point], ends: list[tuple[int, int]]) -> tuple[Triangulation, list[list[int]]]:
    """A mesh of the points with all lines between two of them in it, and the vertices that each line runs through."""
    points = list(points)
    chains = [[start, end] for start, end in ends]
    for _ in range(MOST_ATTEMPTS):
        mesh = Triangulation(points)
        try:
            return mesh, [
                [start, *(vertex for piece in zip(chain, chain[1:]) for vertex in mesh.insert_segment(*piece)[1:])]
                for chain, (start, _) in zip(chains, ends)
            ]
        except Crossing:
            join_crossings(points, chains)
    raise MeshError("there are too many linedefs that cross")


def build_map_mesh(
    vertexes: Sequence[Point],
    lines: Sequence[tuple[int, int, int | None, int | None]],
) -> MapMesh:
    """Mesh a map.  Each line is (v1, v2, right sector or None, left sector or None)."""
    ids: dict[Point, int] = {}
    for v1, v2, _, _ in lines:
        for vertex in (v1, v2):
            ids.setdefault(tuple(vertexes[vertex]), len(ids))
    ends = [(ids[tuple(vertexes[v1])], ids[tuple(vertexes[v2])]) for v1, v2, _, _ in lines]
    tri, chains = triangulate(list(ids), ends)
    points = tri.points

    # Directed edge a -> b maps to the side whose triangle lies on its left.
    edge_ref: dict[tuple[int, int], tuple[int, int, int]] = {}
    duplicates = 0
    for index, ((_, _, right, left), chain) in enumerate(zip(lines, chains)):
        start = points[chain[0]]
        total = math.dist(start, points[chain[-1]])
        for s, e in zip(chain, chain[1:]):
            refs = (
                ((e, s), 0, right, math.dist(start, points[s])),
                ((s, e), 1, left, total - math.dist(start, points[e])),
            )
            for key, which, sector, offset in refs:
                if sector is None:
                    continue
                if key in edge_ref:
                    duplicates += 1
                else:
                    edge_ref[key] = (index, which, round(offset))

    triangles = tri.triangles()
    edge_triangle = {}
    for number, (a, b, c) in enumerate(triangles):
        edge_triangle[(a, b)] = edge_triangle[(b, c)] = edge_triangle[(c, a)] = number

    # Regions are the areas enclosed by linedefs; their sidedefs name the sector.
    region = [-1] * len(triangles)
    region_sector: list[int | None] = []
    conflicts = 0
    for seed in range(len(triangles)):
        if region[seed] >= 0:
            continue
        number = len(region_sector)
        region[seed] = number
        claims: dict[int | None, float] = {}
        pending = [seed]
        while pending:
            a, b, c = triangles[pending.pop()]
            for u, v in ((a, b), (b, c), (c, a)):
                if frozenset((u, v)) in tri.fixed:
                    ref = edge_ref.get((u, v))
                    sector = lines[ref[0]][2 + ref[1]] if ref else None
                    claims[sector] = claims.get(sector, 0.0) + math.dist(points[u], points[v])
                elif (v, u) in edge_triangle:
                    other = edge_triangle[(v, u)]
                    if region[other] < 0:
                        region[other] = number
                        pending.append(other)
        if len(claims) > 1:
            conflicts += 1
        # Where the sidedefs disagree, the longer boundary wins; "no sector"
        # is a claim like any other, or one stray sidedef facing out of the
        # map would turn everything around the map into its sector.
        region_sector.append(max(
            claims, key=lambda sector: (claims[sector], sector is not None, sector or 0), default=None
        ))

    kept = [n for n in range(len(triangles)) if region_sector[region[n]] is not None]
    if not kept:
        raise MeshError("the map encloses no sector")
    number_of = {old: new for new, old in enumerate(kept)}
    mesh = MapMesh()
    side_index: dict[tuple[int, int], int] = {}
    for old in kept:
        corners = triangles[old]
        mesh.sector.append(region_sector[region[old]])
        for k in range(3):
            a, b = corners[k], corners[(k + 1) % 3]
            mesh.x.append(points[a][0])
            mesh.y.append(points[a][1])
            other = edge_triangle.get((b, a))
            if other is None or other not in number_of:
                mesh.neighbor.append(NONE)
                mesh.neighbor_edge.append(0)
            else:
                mesh.neighbor.append(number_of[other])
                mesh.neighbor_edge.append(triangles[other].index(b))
            ref = edge_ref.get((a, b))
            if ref is None:
                mesh.edge_side.append(NONE)
                mesh.edge_offset.append(0)
                mesh.edge_length.append(0)
            else:
                side = side_index.setdefault(ref[:2], len(side_index))
                mesh.edge_side.append(side)
                mesh.edge_offset.append(ref[2])
                mesh.edge_length.append(round(math.dist(points[a], points[b])))
    mesh.sides = sorted(side_index, key=side_index.get)
    if mesh.count >= NONE or len(mesh.sides) >= NONE:
        raise MeshError("the map is too large for 16-bit mesh indices")
    mesh.stats = {
        "triangles": mesh.count,
        "sides": len(mesh.sides),
        "points": len(points) - 4,
        "duplicate_sides": duplicates,
        "sector_conflicts": conflicts,
    }
    return mesh


def longest_walk(mesh: MapMesh, solid: Sequence[bool], directions: int = 32) -> tuple[int, int]:
    """Most triangles, and most sidedefs, crossed by sample rays from every triangle."""
    longest = 0
    most_sides = 0
    for triangle in range(mesh.count):
        cx = sum(mesh.x[3 * triangle + k] for k in range(3))
        cy = sum(mesh.y[3 * triangle + k] for k in range(3))
        for step in range(directions):
            angle = (step + 0.37) * 2 * math.pi / directions
            dx, dy = round(4096 * math.cos(angle)), round(4096 * math.sin(angle))
            steps = 0
            sides = 0
            for at, edge in mesh.walk(triangle, cx, cy, dx, dy, scale=3):
                steps += 1
                side = mesh.edge_side[3 * at + edge]
                if side != NONE:
                    sides += 1
                    if solid[side]:
                        break
            longest = max(longest, steps)
            most_sides = max(most_sides, sides)
    return longest, most_sides
