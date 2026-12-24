# SPDX-License-Identifier: GPL-2.0-or-later
"""The map triangulation: validity, sector labels, point location, ray walks."""

from __future__ import annotations

from fractions import Fraction
import math
import random
import unittest

from tests.map_fixtures import cell, courtyard, game_wad, gallery
from tests.wad_fixtures import read_tables
from tools.embed_wad import NO_TRIANGLE, Wad, emit_assets, mesh_tables
from tools.level import Level
from tools.map_mesh import NONE, MeshError, Triangulation, build_map_mesh, orient
from tools.tables import silq_array

SCENES = {"courtyard": courtyard, "gallery": gallery, "cell": cell}


def mesh_of(scene):
    return build_map_mesh(
        scene.vertices,
        [(line.v1, line.v2, line.right.sector, line.left.sector if line.left else None) for line in scene.lines],
    )


class TriangulationTests(unittest.TestCase):
    def test_every_triangle_is_counter_clockwise_and_the_box_is_covered(self):
        rng = random.Random(3)
        points = list({(rng.randrange(-90, 90), rng.randrange(-90, 90)) for _ in range(120)})
        # A lattice adds many collinear and cocircular points.
        points += [(x, y) for x in range(100, 150, 10) for y in range(100, 150, 10)]
        tri = Triangulation(points)
        doubled = 0
        for a, b, c in tri.triangles():
            area = orient(tri.points[a], tri.points[b], tri.points[c])
            self.assertGreater(area, 0)
            doubled += area
        xs = [p[0] for p in tri.points]
        ys = [p[1] for p in tri.points]
        self.assertEqual(doubled, 2 * (max(xs) - min(xs)) * (max(ys) - min(ys)))
        for (a, b) in tri.apex:
            on_hull = a >= len(points) and b >= len(points)
            self.assertEqual((b, a) in tri.apex, not on_hull)

    def test_a_segment_through_a_vertex_becomes_a_chain(self):
        tri = Triangulation([(0, 0), (10, 0), (20, 0), (5, 7), (15, -6), (30, 0)])
        self.assertEqual(tri.insert_segment(0, 5), [0, 1, 2, 5])
        self.assertEqual(tri.insert_segment(5, 0), [5, 2, 1, 0])
        self.assertLessEqual({frozenset((0, 1)), frozenset((1, 2)), frozenset((2, 5))}, tri.fixed)

    def test_a_segment_across_many_triangles_is_forced_in(self):
        lattice = [(x, y) for x in range(8) for y in range(6)]
        tri = Triangulation(lattice)
        a, b = lattice.index((0, 0)), lattice.index((7, 5))
        self.assertNotIn((a, b), tri.apex)
        self.assertEqual(tri.insert_segment(a, b), [a, b])
        self.assertIn((a, b), tri.apex)
        self.assertIn((b, a), tri.apex)
        for p, q, r in tri.triangles():
            self.assertGreater(orient(tri.points[p], tri.points[q], tri.points[r]), 0)

    def test_segments_that_cross_are_rejected(self):
        tri = Triangulation([(0, 0), (10, 10), (0, 10), (10, 0), (5, 30)])
        tri.insert_segment(0, 1)
        with self.assertRaisesRegex(MeshError, "cross"):
            tri.insert_segment(2, 3)


class MapMeshTests(unittest.TestCase):
    def test_triangles_tile_each_sector_exactly(self):
        for name, make in SCENES.items():
            scene = make()
            mesh = mesh_of(scene)
            with self.subTest(scene=name):
                doubled = [0] * len(scene.sectors)
                for triangle in range(mesh.count):
                    area = orient(*(mesh.corner(triangle, k) for k in range(3)))
                    self.assertGreater(area, 0)
                    doubled[mesh.sector[triangle]] += area
                for index, sector in enumerate(scene.sectors):
                    shoelace = sum(
                        scene.vertices[a][0] * scene.vertices[b][1] - scene.vertices[b][0] * scene.vertices[a][1]
                        for loop in sector.loops for a, b in zip(loop, loop[1:] + loop[:1])
                    )
                    self.assertEqual(doubled[index], shoelace)

    def test_links_and_sides_are_consistent(self):
        for name, make in SCENES.items():
            scene = make()
            mesh = mesh_of(scene)
            with self.subTest(scene=name):
                self.assertEqual(
                    len(mesh.sides), sum(1 + (line.left is not None) for line in scene.lines)
                )
                for triangle in range(mesh.count):
                    for k in range(3):
                        other, edge = divmod(mesh.link[3 * triangle + k], 4)
                        side = mesh.edge_side[3 * triangle + k]
                        if side != NONE:
                            line, which = mesh.sides[side]
                            facing = scene.lines[line].left if which else scene.lines[line].right
                            self.assertEqual(facing.sector, mesh.sector[triangle])
                            self.assertEqual(other == NONE, scene.lines[line].left is None)
                        if other == NONE:
                            self.assertNotEqual(side, NONE)
                            continue
                        self.assertEqual(divmod(mesh.link[3 * other + edge], 4), (triangle, k))
                        self.assertEqual(mesh.corner(other, edge), mesh.corner(triangle, k + 1))
                        self.assertEqual(mesh.corner(other, edge + 1), mesh.corner(triangle, k))
                        if side == NONE:
                            self.assertEqual(mesh.sector[other], mesh.sector[triangle])

    def test_point_location_agrees_with_the_sector_polygons(self):
        tiny = Fraction(1, 1 << 40)
        for name, make in SCENES.items():
            scene = make()
            mesh = mesh_of(scene)
            rng = random.Random(11)
            xs = [v[0] for v in scene.vertices]
            ys = [v[1] for v in scene.vertices]
            with self.subTest(scene=name):
                inside = 0
                for _ in range(1500):
                    x = rng.randrange(64 * min(xs) - 640, 64 * max(xs) + 640)
                    y = rng.randrange(64 * min(ys) - 640, 64 * max(ys) + 640)
                    found = mesh.locate(x, y, 64)
                    expected = scene.sector_at(Fraction(x, 64), Fraction(y, 64))
                    self.assertEqual(None if found == NONE else mesh.sector[found], expected)
                    inside += expected is not None
                self.assertGreater(inside, 300)
                # On a vertex or a line the answer is where a nudge by (e, e*e) lands.
                points = list(scene.vertices) + [
                    ((scene.vertices[line.v1][0] + scene.vertices[line.v2][0]) // 2,
                     (scene.vertices[line.v1][1] + scene.vertices[line.v2][1]) // 2)
                    for line in scene.lines
                    if (scene.vertices[line.v1][0] + scene.vertices[line.v2][0]) % 2 == 0
                    and (scene.vertices[line.v1][1] + scene.vertices[line.v2][1]) % 2 == 0
                ]
                self.assertGreater(len(points), len(scene.vertices))
                for x, y in points:
                    found = mesh.locate(x, y)
                    expected = scene.sector_at(x + tiny, y + tiny * tiny)
                    self.assertEqual(None if found == NONE else mesh.sector[found], expected)

    def test_rays_cross_the_same_sides_as_a_search_over_all_lines(self):
        for name, make in SCENES.items():
            scene = make()
            mesh = mesh_of(scene)
            rng = random.Random(5)
            with self.subTest(scene=name):
                rays = 0
                longest = 0
                while rays < 600:
                    x, y = rng.randrange(-400 * 64, 760 * 64), rng.randrange(-260 * 64, 500 * 64)
                    start = mesh.locate(x, y, 64)
                    if start == NONE:
                        continue
                    rays += 1
                    dx, dy = rng.randrange(-999, 1000), rng.randrange(-999, 1000)
                    if dx == 0 and dy == 0:
                        continue
                    walked = [
                        mesh.sides[mesh.edge_side[3 * triangle + edge]]
                        for triangle, edge in mesh.walk(start, x, y, dx, dy, 64)
                        if mesh.edge_side[3 * triangle + edge] != NONE
                    ]
                    expected = [
                        (scene.lines.index(line), which)
                        for _, _, line, which, _ in scene.crossings(Fraction(x, 64), Fraction(y, 64), dx, dy)
                    ]
                    self.assertEqual(walked, expected)
                    self.assertTrue(walked)
                    longest = max(longest, len(walked))
                self.assertGreater(longest, 2)

    def test_a_stray_sidedef_does_not_claim_the_outside(self):
        # A square room, plus a wall out in the void whose sidedef names the room's sector.
        vertexes = [(0, 0), (64, 0), (64, 64), (0, 64), (200, 0), (200, 40)]
        lines = [(1, 0, 0, None), (2, 1, 0, None), (3, 2, 0, None), (0, 3, 0, None), (4, 5, 0, None)]
        mesh = build_map_mesh(vertexes, lines)
        self.assertEqual(mesh.stats["sector_conflicts"], 1)
        self.assertEqual(mesh.count, 2)
        self.assertEqual(mesh.sector, [0, 0])
        self.assertNotEqual(mesh.locate(32, 32), NONE)
        self.assertEqual(mesh.locate(150, 20), NONE)

    def test_lines_that_cross_meet_at_the_nearest_whole_point(self):
        # A room with two walls in it that meet, and a third one through both.
        room = [(0, 0), (200, 0), (200, 150), (0, 150)]
        walls = [((number + 1) % 4, number, 0, None) for number in range(4)]
        mesh = build_map_mesh([*room, (20, 20), (101, 90), (180, 20), (10, 41), (190, 50)], [*walls, (4, 5, 0, 0), (5, 6, 0, 0), (7, 8, 0, 0)])
        self.assertEqual(mesh.stats["points"], 11)
        self.assertLess({(46, 43), (148, 48)}, set(zip(mesh.x, mesh.y)))  # for 46.41, 42.82 and 148.49, 47.92
        # And lines at random, each of which still runs along where it was, on both of its sides.
        rng = random.Random(8)
        for count in (6, 20):
            points = room + [(rng.randrange(1, 200), rng.randrange(1, 150)) for _ in range(2 * count)]
            lines = walls + [(number, number + 1, 0, 0) for number in range(4, 4 + 2 * count, 2)]
            mesh = build_map_mesh(points, lines)
            doubled = [orient(*(mesh.corner(triangle, k) for k in range(3))) for triangle in range(mesh.count)]
            self.assertGreater(min(doubled), 0)
            self.assertEqual(sum(doubled), 2 * 200 * 150)
            self.assertGreater(mesh.stats["points"], len(points))
            lengths = [[0.0, 0.0] for _ in lines]
            for place, side in enumerate(mesh.edge_side):
                if side == NONE:
                    continue
                line, which = mesh.sides[side]
                start, end = (points[vertex] for vertex in lines[line][:2])
                corners = [mesh.corner(place // 3, place % 3 + more) for more in range(2)]
                self.assertLess(max(abs(orient(start, end, corner)) for corner in corners), math.dist(start, end))
                lengths[line][which] += math.dist(*corners)
            for (first, second, _, left), (right_side, left_side) in zip(lines, lengths):
                length = math.dist(points[first], points[second])
                self.assertLess(abs(right_side - length), 1)
                self.assertLess(abs(left_side - (0 if left is None else length)), 1)

    def test_generated_module_carries_the_mesh(self):
        scene = courtyard()
        mesh = mesh_of(scene)
        source, metadata = emit_assets(Wad(scene.wad(), "courtyard.wad"), "E1M1")
        statistics = metadata["maps"][0]["mesh"]
        self.assertEqual((statistics["triangles"], statistics["sides"]), (mesh.count, len(mesh.sides)))
        self.assertEqual(statistics["sector_conflicts"], 0)
        self.assertLessEqual(statistics["ray_steps"], mesh.count)
        tables = read_tables(source)
        self.assertEqual((tables["assetMapTriangleFirst"], tables["assetMapTriangles"]), ([0], [mesh.count]))
        self.assertEqual((tables["cornerX"], tables["cornerY"]), (mesh.x, mesh.y))
        self.assertEqual((tables["edgeOffset"], tables["edgeLength"]), (mesh.edge_offset, mesh.edge_length))
        self.assertEqual(tables["triangleSector"][:mesh.count], mesh.sector)
        for place, side in enumerate(mesh.edge_side):
            there = mesh.neighbor[place] != NONE
            self.assertEqual(tables["nextTriangle"][place], mesh.neighbor[place] if there else NO_TRIANGLE)
            if there:
                self.assertEqual(tables["nextEdge"][place], mesh.neighbor_edge[place])
            self.assertEqual(tables["edgeHasSide"][place], side != NONE)
            if side != NONE:
                line, which = mesh.sides[side]
                self.assertEqual(tables["edgeSide"][place], 2 * line + which)

    def test_numbers_run_through_all_maps(self):
        wad = Wad(game_wad([cell(), courtyard()]), "both.wad")
        levels = [Level(wad, "E1M1"), Level(wad, "E1M2")]
        both, alone = (
            read_tables("\n".join(silq_array(name, values, kind) for name, kind, values in mesh_tables(chosen)[1]))
            for chosen in (levels, levels[1:])
        )
        triangles = both["assetMapTriangleFirst"][1]
        self.assertEqual(triangles, both["assetMapTriangles"][0])
        self.assertEqual(both["cornerX"][3 * triangles:], alone["cornerX"])
        self.assertEqual(
            both["nextTriangle"][3 * triangles:],
            [each if each == NO_TRIANGLE else triangles + each for each in alone["nextTriangle"]],
        )
        self.assertEqual(both["edgeSide"][3 * triangles:], [
            2 * len(levels[0].lines) * lined + side for lined, side in zip(alone["edgeHasSide"], alone["edgeSide"])
        ])
        count = alone["assetMapTriangles"][0]
        self.assertEqual(
            both["triangleSector"][triangles:triangles + count],
            [len(levels[0].sectors) + sector for sector in alone["triangleSector"][:count]],
        )


if __name__ == "__main__":
    unittest.main()
