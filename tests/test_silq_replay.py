from __future__ import annotations

import ast
import importlib.util
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from tools.embed_wad import (
    MAP_LUMPS,
    Wad,
    compile_flats,
    compile_sprites,
    compile_textures,
    emit_assets,
    grayscale_palette,
    read_pnames,
)
from tests.wad_fixtures import (
    make_animated_portal_wad, make_animated_wad, make_masked_portal_wad,
    make_portal_wad, make_rotating_sprite_wad, make_sky_portal_wad, make_sky_wad,
    make_sprite_portal_wad, make_sprite_wad, make_wad,
)


ROOT = Path(__file__).resolve().parents[1]
PREVIEW_DIRECTORY = Path(os.environ.get("SILQ_DOOM_TEST_OUTPUT", ROOT / "test-output"))
PREVIEW_PALETTE = os.environ.get("SILQ_DOOM_PREVIEW_PALETTE", "both")


def silq_div(numerator: int, denominator: int) -> int:
    """Match Silq's floor division for the renderer's positive divisors."""
    return numerator // denominator


def write_png(
    path: Path,
    width: int,
    height: int,
    pixels: list[int],
    mode: str,
    scale: int = 12,
):
    """Serialize RGB triples or single-channel grayscale pixels as a PNG."""
    if mode not in ("color", "grayscale"):
        raise ValueError("mode must be color or grayscale")
    channels = 3 if mode == "color" else 1
    if len(pixels) != width * height * channels:
        raise ValueError("frame dimensions do not match its byte count")
    if scale <= 0:
        raise ValueError("scale must be positive")
    if any(not 0 <= value <= 255 for value in pixels):
        raise ValueError("frame byte is outside the uint[8] range")
    scanlines = bytearray()
    for y in range(height):
        row = pixels[y * width * channels : (y + 1) * width * channels]
        pixel_row = bytearray()
        for x in range(width):
            encoded = bytes(row[x * channels : (x + 1) * channels])
            pixel_row.extend(encoded * scale)
        for _ in range(scale):
            scanlines.append(0)  # PNG filter: None
            scanlines.extend(pixel_row)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    png = bytearray(b"\x89PNG\r\n\x1a\n")
    color_type = 2 if mode == "color" else 0
    png.extend(chunk(b"IHDR", struct.pack(">IIBBBBB", width * scale, height * scale, 8, color_type, 0, 0, 0)))
    png.extend(chunk(b"IDAT", zlib.compress(bytes(scanlines), level=9)))
    png.extend(chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


# Independent oracle for the artificial two-room map. These records deliberately
# describe the fixture geometry instead of reading embed_wad.py's output tables.
PORTAL_TEST_WALLS = (
    (-128, -128, 64, -128, "TESTWALL", 0),
    (64, -128, 64, -64, "TESTWALL", 0),
    (64, 64, 64, 128, "TESTWALL", 0),
    (64, 128, -128, 128, "TESTWALL", 0),
    (-128, 128, -128, -128, "TESTWALL", 0),
    (64, 128, 96, 128, "TESTBACK", 1),
    (96, 128, 96, -128, "TESTBACK", 1),
    (96, -128, 64, -128, "TESTBACK", 1),
)
# x1, y1, x2, y2, length, front sector, back sector, approached from right.
PORTAL_TEST_PORTALS = (
    (64, 64, 64, -64, 128, 0, 1, 1),
    (64, 64, 64, -64, 128, 1, 0, 0),
)
# floor, ceiling, floor flat, ceiling flat.
PORTAL_TEST_SECTORS = (
    (0, 128, "FLOOR0_1", "CEIL1_1"),
    (16, 96, "FLOOR0_1", "CEIL1_1"),
)
# Independent animation oracle: canonical fixture role, referenced original name,
# original basepic, and all source frames in original absolute-index order.
ANIMATION_TEXTURE_REFERENCES = {
    "TESTWALL": ("SLADRIP3", 0, ("SLADRIP1", "SLADRIP2", "SLADRIP3")),
    "TESTBACK": ("SLADRIP3", 0, ("SLADRIP1", "SLADRIP2", "SLADRIP3")),
    "TESTUP": ("BLODRIP2", 3, ("BLODRIP1", "BLODRIP2", "BLODRIP3", "BLODRIP4")),
    "TESTLOW": ("FIREBLU2", 7, ("FIREBLU1", "FIREBLU2")),
    "TESTMID": ("WFALL3", 9, ("WFALL1", "WFALL2", "WFALL3", "WFALL4")),
}
ANIMATION_FLAT_REFERENCES = {
    "FLOOR0_1": ("NUKAGE3", 0, ("NUKAGE1", "NUKAGE2", "NUKAGE3")),
    "CEIL1_1": ("FWATER2", 3, ("FWATER1", "FWATER2", "FWATER3", "FWATER4")),
}
# x, y, z, source sprite, sector light, fullbright. These independent records
# describe initial map Things, including an intentionally occluded third Thing.
SPRITE_ROOM_THINGS = (
    (64, 17, 0, "STIMA0", 160, False),
    (80, 18, 0, "SOULA0", 160, True),
    (160, 17, 0, "STIMA0", 160, False),
)
SPRITE_PORTAL_THINGS = (
    (32, 9, 0, "STIMA0", 160, False),
    (80, 18, 16, "SOULA0", 200, True),
    (112, 26, 16, "STIMA0", 200, False),
)
# Independent eight-slot frame description: physical synthetic patch and flip.
ROTATION_SLOTS = (
    ("POSSA1", False), ("POSSA2A8", False),
    ("POSSA3A7", False), ("POSSA4A6", False),
    ("POSSA5", False), ("POSSA4A6", True),
    ("POSSA3A7", True), ("POSSA2A8", True),
)
# Rotating records add the already quantized 32-bit spawn angle as field six.
ROTATING_THINGS = (
    (64, 14, 0, ROTATION_SLOTS, 160, False, 0),
    (-64, -14, 0, ROTATION_SLOTS, 160, False, 0x60000000),
)
PORTAL_TEST_LIGHTS = (160, 200)


def animated_name(reference, tic):
    original_name, basepic, frames = reference
    original_index = basepic + frames.index(original_name)
    return frames[(tic // 8 + original_index) % len(frames)]


def animation_aliases(tic):
    return (
        {role: animated_name(reference, tic) for role, reference in ANIMATION_TEXTURE_REFERENCES.items()},
        {role: animated_name(reference, tic) for role, reference in ANIMATION_FLAT_REFERENCES.items()},
    )


def expected_point_angle(dx, dy):
    """Independent integer-map-unit transcription of Doom's R_PointToAngle."""
    if dx == 0 and dy == 0:
        return 0

    def angle(num, den):
        slope = min(2048, silq_div(num * 2048, den))
        ratio = math.atan(slope / 2048) / (3.141592657 * 2)
        ratio = struct.unpack("<f", struct.pack("<f", ratio))[0]
        return int(0x100000000 * ratio)

    if dx >= 0:
        if dy >= 0:
            return angle(dy, dx) if dx > dy else 0x40000000 - 1 - angle(dx, dy)
        ay = -dy
        return (-angle(ay, dx)) & 0xFFFFFFFF if dx > ay else 0xC0000000 + angle(dx, ay)
    ax = -dx
    if dy >= 0:
        return 0x80000000 - 1 - angle(dy, ax) if ax > dy else 0x40000000 + angle(ax, dy)
    ay = -dy
    return 0x80000000 + angle(ay, ax) if ax > ay else 0xC0000000 - 1 - angle(ax, ay)


def expected_rotation(dx, dy, thing_angle):
    return (expected_point_angle(dx, dy) - thing_angle + 0x90000000 & 0xFFFFFFFF) >> 29


def selected_expected_sprite(thing, dx, dy):
    if isinstance(thing[3], str):
        return thing[3], False
    return thing[3][expected_rotation(dx, dy, thing[6])]


def expected_thing_hits(width, px, py, angle, column, things, sprites):
    """Independently select, project, flip, and retain four stable Thing hits."""
    projection = max(1, silq_div(width, 2))
    center = silq_div(width, 2)
    view_cos = round(math.cos(2 * math.pi * angle / 1024) * 65536)
    view_sin = round(math.sin(2 * math.pi * angle / 1024) * 65536)
    hits = []
    for thing_index, thing in enumerate(things):
        thing_x, thing_y = thing[:2]
        dx, dy = thing_x - px, thing_y - py
        sprite_name, flip = selected_expected_sprite(thing, dx, dy)
        sprite = sprites[sprite_name]
        depth = silq_div(dx * view_cos + dy * view_sin, 65536)
        if depth < 4:
            continue
        lateral = silq_div(dy * view_cos - dx * view_sin, 65536)
        xscale = silq_div(projection * 65536, depth)
        x1 = center + silq_div((lateral - sprite.left_offset) * xscale, 65536)
        x2 = center + silq_div(
            (lateral - sprite.left_offset + sprite.width) * xscale, 65536
        ) - 1
        if x1 <= column <= x2:
            iscale = silq_div(65536 * 65536, xscale)
            texture_x = silq_div((column - x1) * iscale, 65536)
            if flip:
                texture_x = silq_div(
                    sprite.width * 65536 - 1 - (column - x1) * iscale, 65536
                )
            hits.append((depth, thing_index, sprite_name, texture_x, iscale))
    hits.sort(key=lambda hit: hit[0])
    return hits[:4]


def expected_shade(color, distance, light, colormap):
    """Apply the renderer's documented coarse original-COLORMAP selection."""
    level = (256 - light) // 8 if light < 256 else 32
    for threshold, increment in ((64, 1), (128, 2), (256, 4), (512, 8), (1024, 16)):
        if distance > threshold:
            level += increment
    level = min(level, len(colormap) // 256 - 1)
    return colormap[level * 256 + color]


def composite_expected_things(
    pixel, scene_depth, row, center, eye_height, hits, things, sprites,
    shading=False, colormap=None,
):
    """Resolve near-to-far sprite posts against one independently traced scene pixel."""
    resolved = False
    for depth, thing_index, sprite_name, texture_x, iscale in hits:
        if resolved:
            continue
        if depth >= scene_depth:
            continue
        thing = things[thing_index]
        sprite = sprites[sprite_name]
        texture_mid = thing[2] + sprite.top_offset - eye_height
        texture_y = texture_mid + silq_div((row - center) * iscale, 65536)
        if not (0 <= texture_x < sprite.width and 0 <= texture_y < sprite.height):
            continue
        offset = texture_y * sprite.width + texture_x
        if not sprite.opaque[offset]:
            continue
        pixel = sprite.pixels[offset]
        if shading and not thing[5]:
            pixel = expected_shade(pixel, depth, thing[4], colormap)
        resolved = True
    return pixel


def portal_intersection(record, px, py, rx, ry, directed=False):
    x1, y1, x2, y2 = record[:4]
    qx, qy = x1 - px, y1 - py
    sx, sy = x2 - x1, y2 - y1
    denominator = rx * sy - ry * sx
    if denominator == 0:
        return None
    t_numerator = qx * sy - qy * sx
    u_numerator = qx * ry - qy * rx
    if denominator > 0:
        valid = t_numerator > 0 and 0 <= u_numerator <= denominator
    else:
        valid = t_numerator < 0 and denominator <= u_numerator <= 0
    if not valid:
        return None
    if directed:
        from_right = record[7]
        if (from_right and t_numerator >= 0) or (not from_right and t_numerator <= 0):
            return None
        length = record[4]
    else:
        length = round(math.hypot(sx, sy))
    return (
        silq_div(t_numerator * 65536, denominator),
        silq_div(u_numerator * length, denominator),
    )


def expected_portal_indices(
    width, height, px, py, angle, textures, flats, masked=False, lower_unpegged=False,
    sky=None, texture_aliases=None, flat_aliases=None, things=(), sprites=None,
    shading=False, colormap=None,
):
    """Reproduce fixture source bytes with independent ray/portal arithmetic."""
    projection = max(1, silq_div(width, 2))
    center = silq_div(height, 2)
    sectors = list(PORTAL_TEST_SECTORS)
    if sky is not None:
        sectors[0] = (0, 128, "FLOOR0_1", "F_SKY1")
    texture_aliases = texture_aliases or {}
    flat_aliases = flat_aliases or {}
    columns = []

    def sample_texture(name, x, y):
        texture = textures[texture_aliases.get(name, name)]
        return texture.pixels[(y % texture.height) * texture.width + (x % texture.width)]

    def sample_masked_texture(name, x, y):
        texture = textures[texture_aliases.get(name, name)]
        if not 0 <= y < texture.height:
            return None
        offset = y * texture.width + (x % texture.width)
        if not texture.opaque[offset]:
            return None
        return texture.pixels[offset]

    def sample_flat(name, x, y):
        return flats[flat_aliases.get(name, name)][(y % 64) * 64 + (x % 64)]

    def sample_plane(name, rx, ry, correction, distance):
        if name == "F_SKY1":
            assert sky is not None
            scale = silq_div(320 * 65536, width)
            fraction = 100 * 65536 + (row - center) * scale
            texture_y = silq_div(fraction, 65536)
            return sky.pixels[
                (texture_y % sky.height) * sky.width + ray_angle % sky.width
            ]
        world_x = px + silq_div(rx * distance, correction)
        world_y = py + silq_div(ry * distance, correction)
        return sample_flat(name, world_x, world_y)

    for column in range(width):
        ray_offset = (896 + silq_div(column * 256, width)) % 1024
        ray_angle = (angle + ray_offset) % 1024
        rx = round(math.cos(2 * math.pi * ray_angle / 1024) * 65536)
        ry = round(math.sin(2 * math.pi * ray_angle / 1024) * 65536)
        correction = round(math.cos(2 * math.pi * ray_offset / 1024) * 65536)
        hits = []
        for index, wall in enumerate(PORTAL_TEST_WALLS):
            intersection = portal_intersection(wall, px, py, rx, ry)
            if intersection is not None:
                distance, texture_x = intersection
                hits.append((distance, False, index, texture_x))
        for index, portal in enumerate(PORTAL_TEST_PORTALS):
            intersection = portal_intersection(portal, px, py, rx, ry, directed=True)
            if intersection is not None:
                distance, texture_x = intersection
                hits.append((distance, True, index, texture_x))
        # Python's sort is stable, matching insertion order for equal distances.
        hits = sorted(hits, key=lambda hit: hit[0])[:4]
        _, first_portal, first_index, _ = hits[0]
        first_sector = (
            PORTAL_TEST_PORTALS[first_index][5]
            if first_portal else PORTAL_TEST_WALLS[first_index][5]
        )
        eye_height = sectors[first_sector][0] + 41
        thing_hits = (
            expected_thing_hits(width, px, py, angle, column, things, sprites)
            if sprites is not None else []
        )
        column_indices = []

        for row in range(height):
            pixel = 0
            resolved = False
            scene_depth = 2147483647
            scene_light = PORTAL_TEST_LIGHTS[first_sector]
            scene_fullbright = False
            start_distance = 0
            for distance, is_portal, index, texture_x in hits:
                if resolved:
                    continue
                perpendicular = max(1, silq_div(distance * correction, 65536))
                next_start = perpendicular
                if is_portal:
                    portal = PORTAL_TEST_PORTALS[index]
                    front = sectors[portal[5]]
                    back = sectors[portal[6]]
                    ceiling_height = front[1] - eye_height
                    floor_distance = eye_height - front[0]
                    back_ceiling = back[1] - eye_height
                    back_floor_distance = eye_height - back[0]
                    top = center - silq_div(ceiling_height * projection, perpendicular)
                    bottom = center + silq_div(floor_distance * projection, perpendicular)
                    back_top = center - silq_div(back_ceiling * projection, perpendicular)
                    back_bottom = center + silq_div(back_floor_distance * projection, perpendicular)
                    if row < top:
                        plane_distance = silq_div(
                            abs(ceiling_height) * projection,
                            max(1, center - row),
                        )
                        plane_distance = max(plane_distance, start_distance)
                        pixel = sample_plane(front[3], rx, ry, correction, plane_distance)
                        scene_depth = plane_distance
                        scene_light = PORTAL_TEST_LIGHTS[portal[5]]
                        scene_fullbright = front[3] == "F_SKY1"
                        resolved = True
                    elif row >= bottom:
                        plane_distance = silq_div(
                            abs(floor_distance) * projection,
                            max(1, row - center),
                        )
                        plane_distance = max(plane_distance, start_distance)
                        pixel = sample_plane(front[2], rx, ry, correction, plane_distance)
                        scene_depth = plane_distance
                        scene_light = PORTAL_TEST_LIGHTS[portal[5]]
                        scene_fullbright = front[2] == "F_SKY1"
                        resolved = True
                    elif back_top > top and row < back_top:
                        # The fixture's upper texture is pegged to back_top.
                        texture_y = silq_div((row - back_top) * perpendicular, projection)
                        texture_y += textures[texture_aliases.get("TESTUP", "TESTUP")].height
                        pixel = sample_texture("TESTUP", texture_x, texture_y)
                        scene_depth = perpendicular
                        scene_light = PORTAL_TEST_LIGHTS[portal[5]]
                        resolved = True
                    elif back_bottom < bottom and row >= back_bottom:
                        texture_y = silq_div((row - back_bottom) * perpendicular, projection)
                        pixel = sample_texture("TESTLOW", texture_x, texture_y)
                        scene_depth = perpendicular
                        scene_light = PORTAL_TEST_LIGHTS[portal[5]]
                        resolved = True
                    elif masked:
                        # TESTMID's opacity is checked independently of palette
                        # index zero; exercise both Doom anchoring conventions.
                        if lower_unpegged:
                            middle_top = min(bottom, back_bottom)
                            middle_top -= silq_div(
                                textures[texture_aliases.get("TESTMID", "TESTMID")].height * projection, perpendicular
                            )
                        else:
                            middle_top = max(top, back_top)
                        texture_y = silq_div((row - middle_top) * perpendicular, projection)
                        masked_pixel = sample_masked_texture("TESTMID", texture_x, texture_y)
                        if masked_pixel is not None:
                            pixel = masked_pixel
                            scene_depth = perpendicular
                            scene_light = PORTAL_TEST_LIGHTS[portal[5]]
                            resolved = True
                else:
                    wall = PORTAL_TEST_WALLS[index]
                    sector = sectors[wall[5]]
                    ceiling_height = sector[1] - eye_height
                    floor_distance = eye_height - sector[0]
                    top = center - silq_div(ceiling_height * projection, perpendicular)
                    bottom = center + silq_div(floor_distance * projection, perpendicular)
                    if row < top:
                        plane_distance = silq_div(
                            abs(ceiling_height) * projection,
                            max(1, center - row),
                        )
                        plane_distance = max(plane_distance, start_distance)
                        pixel = sample_plane(sector[3], rx, ry, correction, plane_distance)
                        scene_depth = plane_distance
                        scene_light = PORTAL_TEST_LIGHTS[wall[5]]
                        scene_fullbright = sector[3] == "F_SKY1"
                        resolved = True
                    elif row >= bottom:
                        plane_distance = silq_div(
                            abs(floor_distance) * projection,
                            max(1, row - center),
                        )
                        plane_distance = max(plane_distance, start_distance)
                        pixel = sample_plane(sector[2], rx, ry, correction, plane_distance)
                        scene_depth = plane_distance
                        scene_light = PORTAL_TEST_LIGHTS[wall[5]]
                        scene_fullbright = sector[2] == "F_SKY1"
                        resolved = True
                    else:
                        texture_y = silq_div((row - top) * perpendicular, projection)
                        pixel = sample_texture(wall[4], texture_x, texture_y)
                        scene_depth = perpendicular
                        scene_light = PORTAL_TEST_LIGHTS[wall[5]]
                        resolved = True
                start_distance = next_start
            if shading and not scene_fullbright:
                pixel = expected_shade(pixel, scene_depth, scene_light, colormap)
            pixel = composite_expected_things(
                pixel, scene_depth, row, center, eye_height, thing_hits,
                things, sprites, shading=shading, colormap=colormap,
            )
            column_indices.append(pixel)
        columns.append(column_indices)

    return [columns[column][row] for row in range(height) for column in range(width)]


def expected_animated_room_indices(
    width, height, angle, wall, ceiling, floor, things=(), sprites=None,
    shading=False, colormap=None, px=0, py=0,
):
    """Independent solid-room oracle using already selected animation frames."""
    projection = max(1, silq_div(width, 2))
    center = silq_div(height, 2)
    walls = (
        (-128, -128, 128, -128), (128, -128, 128, 128),
        (128, 128, -128, 128), (-128, 128, -128, -128),
    )
    columns = []
    for column in range(width):
        ray_offset = (896 + silq_div(column * 256, width)) % 1024
        ray_angle = (angle + ray_offset) % 1024
        rx = round(math.cos(2 * math.pi * ray_angle / 1024) * 65536)
        ry = round(math.sin(2 * math.pi * ray_angle / 1024) * 65536)
        correction = round(math.cos(2 * math.pi * ray_offset / 1024) * 65536)
        hits = []
        for segment in walls:
            intersection = portal_intersection(segment, px, py, rx, ry)
            if intersection is not None:
                hits.append(intersection)
        distance, texture_x = min(hits, key=lambda hit: hit[0])
        perpendicular = max(1, silq_div(distance * correction, 65536))
        top = center - silq_div(87 * projection, perpendicular)
        bottom = center + silq_div(41 * projection, perpendicular)
        thing_hits = (
            expected_thing_hits(width, px, py, angle, column, things, sprites)
            if sprites is not None else []
        )
        column_indices = []
        for row in range(height):
            scene_depth = 2147483647
            if row < top:
                plane_distance = silq_div(87 * projection, max(1, center - row))
                world_x = px + silq_div(rx * plane_distance, correction)
                world_y = py + silq_div(ry * plane_distance, correction)
                pixel = ceiling[(world_y % 64) * 64 + (world_x % 64)]
                scene_depth = plane_distance
            elif row >= bottom:
                plane_distance = silq_div(41 * projection, max(1, row - center))
                world_x = px + silq_div(rx * plane_distance, correction)
                world_y = py + silq_div(ry * plane_distance, correction)
                pixel = floor[(world_y % 64) * 64 + (world_x % 64)]
                scene_depth = plane_distance
            else:
                texture_y = silq_div((row - top) * perpendicular, projection)
                pixel = wall.pixels[
                    (texture_y % wall.height) * wall.width + texture_x % wall.width
                ]
                scene_depth = perpendicular
            if shading:
                pixel = expected_shade(pixel, scene_depth, 160, colormap)
            pixel = composite_expected_things(
                pixel, scene_depth, row, center, 41, thing_hits,
                things, sprites, shading=shading, colormap=colormap,
            )
            column_indices.append(pixel)
        columns.append(column_indices)
    return [columns[column][row] for row in range(height) for column in range(width)]


def expected_sky_room_frame(width, height, angle, wall, sky, floor, px=0, py=0):
    """Independent solid-room oracle with Doom's angular/fullbright sky mapping."""
    projection = max(1, silq_div(width, 2))
    center = silq_div(height, 2)
    walls = (
        (-128, -128, 128, -128),
        (128, -128, 128, 128),
        (128, 128, -128, 128),
        (-128, 128, -128, -128),
    )
    indices = []
    sky_mask = []
    for column in range(width):
        ray_offset = (896 + silq_div(column * 256, width)) % 1024
        ray_angle = (angle + ray_offset) % 1024
        rx = round(math.cos(2 * math.pi * ray_angle / 1024) * 65536)
        ry = round(math.sin(2 * math.pi * ray_angle / 1024) * 65536)
        correction = round(math.cos(2 * math.pi * ray_offset / 1024) * 65536)
        hits = []
        for segment in walls:
            intersection = portal_intersection(segment, px, py, rx, ry)
            if intersection is not None:
                hits.append(intersection)
        distance, texture_x = min(hits, key=lambda hit: hit[0])
        perpendicular = max(1, silq_div(distance * correction, 65536))
        top = center - silq_div(87 * projection, perpendicular)
        bottom = center + silq_div(41 * projection, perpendicular)
        for row in range(height):
            is_sky = row < top
            if is_sky:
                scale = silq_div(320 * 65536, width)
                fraction = 100 * 65536 + (row - center) * scale
                texture_y = silq_div(fraction, 65536)
                pixel = sky.pixels[
                    (texture_y % sky.height) * sky.width + ray_angle % sky.width
                ]
            elif row >= bottom:
                plane_distance = silq_div(41 * projection, max(1, row - center))
                world_x = px + silq_div(rx * plane_distance, correction)
                world_y = py + silq_div(ry * plane_distance, correction)
                pixel = floor[(world_y % 64) * 64 + (world_x % 64)]
            else:
                texture_y = silq_div((row - top) * perpendicular, projection)
                pixel = wall.pixels[
                    (texture_y % wall.height) * wall.width + texture_x % wall.width
                ]
            indices.append(pixel)
            sky_mask.append(is_sky)
    return (
        [indices[column * height + row] for row in range(height) for column in range(width)],
        [sky_mask[column * height + row] for row in range(height) for column in range(width)],
    )


class SilqReplayTests(unittest.TestCase):
    """Regression tests use synthetic assets; real-WAD previews are opt-in."""

    @classmethod
    def setUpClass(cls):
        compiler = os.environ.get("SILQ", "silq")
        cls.silq = shutil.which(compiler)
        if cls.silq is None:
            raise unittest.SkipTest(f"Silq executable not found: {compiler}; set SILQ to its path")

        cls.temporary_directory = tempfile.TemporaryDirectory(prefix="silq-doom-tests-")
        cls.project = Path(cls.temporary_directory.name)
        # SILQ_DOOM_EXECUTOR=slq2d runs every expression as compiled D instead of
        # in the interpreter. The expected values below do not depend on which.
        cls.executor = os.environ.get("SILQ_DOOM_EXECUTOR") or "silq"
        if cls.executor not in ("silq", "slq2d"):
            raise ValueError("SILQ_DOOM_EXECUTOR must be silq or slq2d")
        if cls.executor == "slq2d":
            harness = ROOT / "slq2d" / "tests" / "differential.py"
            if not harness.is_file():
                raise unittest.SkipTest("slq2d submodule not checked out; run `git submodule update --init`")
            spec = importlib.util.spec_from_file_location("slq2d_differential", harness)
            cls.differential = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = cls.differential
            spec.loader.exec_module(cls.differential)
            cls.tools = cls.differential.find_tools()
            cls.build_directory = Path(tempfile.mkdtemp(prefix="build-", dir=cls.project))
            cls.build_count = 0
        (cls.project / "src").mkdir()
        (cls.project / "generated").mkdir()
        for name in ("doom.slq", "replay.slq"):
            shutil.copyfile(ROOT / "src" / name, cls.project / "src" / name)
        wad = Wad(make_wad(), "synthetic-test.wad")
        source, _ = emit_assets(wad, "E1M1")
        (cls.project / "generated" / "doom1_assets.slq").write_text(source, encoding="utf-8")
        palette = wad.bytes(wad.first("PLAYPAL"))[:768]
        cls.color_palette = [tuple(palette[index : index + 3]) for index in range(0, 768, 3)]
        cls.grayscale_palette = list(grayscale_palette(palette))
        cls.colormap = wad.bytes(wad.first("COLORMAP"))
        cls.source_texture = compile_textures(wad, {"TESTWALL"})[0]
        cls.source_flats = {
            flat.name: flat.pixels
            for flat in compile_flats(wad, {"FLOOR0_1", "CEIL1_1"})
        }
        cls.synthetic_source = source

        sky_wad = Wad(make_sky_wad(), "synthetic-sky-test.wad")
        cls.sky_source, _ = emit_assets(sky_wad, "E1M1")
        cls.sky_texture = compile_textures(sky_wad, {"SKY1"})[0]

        sky_portal_wad = Wad(make_sky_portal_wad(), "synthetic-sky-portal-test.wad")
        cls.sky_portal_source, _ = emit_assets(sky_portal_wad, "E1M1")
        cls.sky_portal_textures = {
            texture.name: texture
            for texture in compile_textures(
                sky_portal_wad, {"TESTWALL", "TESTUP", "TESTLOW", "TESTBACK", "SKY1"}
            )
        }
        cls.sky_portal_flats = {
            flat.name: flat.pixels
            for flat in compile_flats(
                sky_portal_wad, {"FLOOR0_1", "CEIL1_1", "F_SKY1"}
            )
        }

        portal_wad = Wad(make_portal_wad(), "synthetic-portal-test.wad")
        portal_source, _ = emit_assets(portal_wad, "E1M1")
        cls.portal_source = portal_source
        cls.portal_textures = {
            texture.name: texture
            for texture in compile_textures(
                portal_wad, {"TESTWALL", "TESTUP", "TESTLOW", "TESTBACK"}
            )
        }
        cls.portal_flats = {
            flat.name: flat.pixels
            for flat in compile_flats(portal_wad, {"FLOOR0_1", "CEIL1_1"})
        }

        masked_wad = Wad(make_masked_portal_wad(), "synthetic-masked-portal-test.wad")
        masked_source, _ = emit_assets(masked_wad, "E1M1")
        cls.masked_source = masked_source
        masked_lower_wad = Wad(
            make_masked_portal_wad(lower_unpegged=True),
            "synthetic-masked-lower-portal-test.wad",
        )
        cls.masked_lower_source, _ = emit_assets(masked_lower_wad, "E1M1")
        cls.masked_textures = {
            texture.name: texture
            for texture in compile_textures(
                masked_wad, {"TESTWALL", "TESTUP", "TESTLOW", "TESTBACK", "TESTMID"}
            )
        }
        cls.masked_flats = {
            flat.name: flat.pixels
            for flat in compile_flats(masked_wad, {"FLOOR0_1", "CEIL1_1"})
        }

        sprite_wad = Wad(make_sprite_wad(), "synthetic-sprite-test.wad")
        cls.sprite_source, cls.sprite_metadata = emit_assets(sprite_wad, "E1M1")
        cls.sprites = {
            sprite.name: sprite
            for sprite in compile_sprites(sprite_wad, {"STIMA0", "SOULA0"})
        }
        rotating_wad = Wad(make_rotating_sprite_wad(), "synthetic-rotating-sprite-test.wad")
        cls.rotating_source, cls.rotating_metadata = emit_assets(rotating_wad, "E1M1")
        cls.rotating_sprites = {
            sprite.name: sprite
            for sprite in compile_sprites(
                rotating_wad, set(cls.rotating_metadata["sprite_names"])
            )
        }
        sprite_portal_wad = Wad(make_sprite_portal_wad(), "synthetic-sprite-portal-test.wad")
        cls.sprite_portal_source, cls.sprite_portal_metadata = emit_assets(
            sprite_portal_wad, "E1M1"
        )
        cls.portal_sprites = {
            sprite.name: sprite
            for sprite in compile_sprites(sprite_portal_wad, {"STIMA0", "SOULA0"})
        }
        cls.sprite_portal_textures = {
            texture.name: texture
            for texture in compile_textures(
                sprite_portal_wad, {"TESTWALL", "TESTUP", "TESTLOW", "TESTBACK", "TESTMID"}
            )
        }
        cls.sprite_portal_flats = {
            flat.name: flat.pixels
            for flat in compile_flats(sprite_portal_wad, {"FLOOR0_1", "CEIL1_1"})
        }

        animated_wad = Wad(make_animated_wad(), "synthetic-animated-test.wad")
        cls.animated_source, cls.animated_metadata = emit_assets(animated_wad, "E1M1")
        animated_portal_wad = Wad(make_animated_portal_wad(), "synthetic-animated-portal-test.wad")
        cls.animated_portal_source, cls.animated_portal_metadata = emit_assets(
            animated_portal_wad, "E1M1"
        )
        cls.animated_textures = {
            texture.name: texture
            for texture in compile_textures(
                animated_portal_wad, set(cls.animated_portal_metadata["texture_names"])
            )
        }
        cls.animated_flats = {
            flat.name: flat.pixels
            for flat in compile_flats(
                animated_portal_wad, set(cls.animated_portal_metadata["flat_names"])
            )
        }

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "temporary_directory"):
            cls.temporary_directory.cleanup()

    def run_silq(self, expression: str, source: str = "src/replay.slq", timeout: int = 120):
        if self.executor == "slq2d":
            type(self).build_count += 1
            binary = self.differential.build_expression(
                self.tools, self.build_directory, self.project, [source], expression, f"e{self.build_count}"
            )
            ran = self.differential.run_binary(binary, timeout)
            if ran.returncode:
                self.fail(f"slq2d program failed with exit status {ran.returncode}\nstderr:\n{ran.stderr}")
            try:
                return ast.literal_eval(ran.stdout.strip())
            except (SyntaxError, ValueError) as error:
                self.fail(f"unexpected slq2d output {ran.stdout!r}: {error}")
        result = subprocess.run(
            [self.silq, f"--run={expression}", source],
            cwd=self.project,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            self.fail(
                f"Silq run failed with exit status {result.returncode}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
            )
        try:
            return ast.literal_eval(result.stdout.strip())
        except (SyntaxError, ValueError) as error:
            self.fail(f"unexpected Silq output {result.stdout!r}: {error}")

    def run_with_assets(self, source: str, expression: str, timeout: int = 120):
        generated = self.project / "generated" / "doom1_assets.slq"
        original = generated.read_text(encoding="utf-8")
        try:
            generated.write_text(source, encoding="utf-8")
            return self.run_silq(expression, "src/doom.slq", timeout=timeout)
        finally:
            generated.write_text(original, encoding="utf-8")

    def run_replay(self, expression: str):
        return self.run_silq(expression)

    def test_replay_is_deterministic(self):
        expression = "runReplay[2,2,false,false,true]([1,64]:!uint[16][])"
        self.assertEqual(self.run_replay(expression), self.run_replay(expression))

    def test_movement_tics_and_shot_count(self):
        state, _, _, collisions = self.run_replay(
            "runReplay[2,2,false,false,true]([1,64]:!uint[16][])"
        )
        self.assertEqual(state, (4, 0, 0, 100, 2, 1))
        self.assertEqual(collisions, [0, 0])

    def test_audio_does_not_change_gameplay_or_frames(self):
        disabled = self.run_replay("runReplay[2,2,false,false,true]([1,64]:!uint[16][])")
        enabled = self.run_replay("runReplay[2,2,true,false,true]([1,64]:!uint[16][])")
        self.assertEqual(enabled[0], disabled[0])
        self.assertEqual(enabled[1], disabled[1])
        self.assertEqual(enabled[3], disabled[3])
        self.assertEqual(enabled[2][0], disabled[2][0])
        self.assertNotEqual(enabled[2][1], disabled[2][1])

    def test_shading_changes_frames_not_gameplay(self):
        plain = self.run_replay("runReplay[4,4,false,false,true]([0]:!uint[16][])")
        shaded = self.run_replay("runReplay[4,4,false,true,true]([0]:!uint[16][])")
        self.assertNotEqual(shaded[1], plain[1])
        self.assertEqual(shaded[0], plain[0])
        self.assertEqual(shaded[2], plain[2])
        self.assertEqual(shaded[3], plain[3])

    def test_sky_rendering_uses_original_texture_and_stays_fullbright(self):
        width, height = 8, 16
        indices, sky_mask = expected_sky_room_frame(
            width, height, 0, self.source_texture, self.sky_texture,
            self.source_flats["FLOOR0_1"],
        )
        self.assertTrue(any(sky_mask))
        self.assertTrue(any(not value for value in sky_mask))
        expected_color = [
            channel
            for index in indices
            for channel in self.color_palette[index]
        ]
        expected_gray = [self.grayscale_palette[index] for index in indices]
        color = self.run_with_assets(
            self.sky_source,
            "measure(renderFrame[8,16,false,true](0:int[32],0:int[32],0:uint[10]))",
            timeout=180,
        )
        gray = self.run_with_assets(
            self.sky_source,
            "measure(renderFrame[8,16,false,false](0:int[32],0:int[32],0:uint[10]))",
            timeout=180,
        )
        shaded = self.run_with_assets(
            self.sky_source,
            "measure(renderFrame[8,16,true,false](0:int[32],0:int[32],0:uint[10]))",
            timeout=180,
        )
        self.assertEqual(color, expected_color)
        self.assertEqual(gray, expected_gray)
        self.assertEqual(len(color), width * height * 3)
        self.assertEqual(len(gray), width * height)
        self.assertNotEqual(shaded, gray)
        for index, is_sky in enumerate(sky_mask):
            if is_sky:
                self.assertEqual(shaded[index], gray[index])
        self.assertTrue(any(
            shaded[index] != gray[index]
            for index, is_sky in enumerate(sky_mask)
            if not is_sky
        ))
        color_path = PREVIEW_DIRECTORY / "synthetic-sky-room-color.png"
        gray_path = PREVIEW_DIRECTORY / "synthetic-sky-room-grayscale.png"
        write_png(color_path, width, height, color, "color")
        write_png(gray_path, width, height, gray, "grayscale")
        self.assertTrue(color_path.is_file())
        self.assertTrue(gray_path.is_file())

    def test_sky_rendering_through_portal(self):
        width, height = 8, 16
        indices = expected_portal_indices(
            width, height, 0, 0, 0,
            self.sky_portal_textures, self.sky_portal_flats, sky=self.sky_texture,
        )
        # The first pixel is above the near portal in the front F_SKY1 sector.
        scale = silq_div(320 * 65536, width)
        texture_y = silq_div(100 * 65536 - silq_div(height, 2) * scale, 65536)
        self.assertEqual(
            indices[0],
            self.sky_texture.pixels[(texture_y % 128) * 256 + 896 % 256],
        )
        gray = self.run_with_assets(
            self.sky_portal_source,
            "measure(renderFrame[8,16,false,false](0:int[32],0:int[32],0:uint[10]))",
            timeout=360,
        )
        self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])

    def test_animation_selectors_match_original_indices_and_eight_tic_phase(self):
        texture_indices = {
            name: index for index, name in enumerate(self.animated_portal_metadata["texture_names"])
        }
        flat_indices = {
            name: index for index, name in enumerate(self.animated_portal_metadata["flat_names"])
        }
        expressions = []
        expected = []
        for tic in (0, 1, 7, 8, 16):
            for role in ("TESTWALL", "TESTUP", "TESTLOW", "TESTMID"):
                original_name = ANIMATION_TEXTURE_REFERENCES[role][0]
                selected_name = animated_name(ANIMATION_TEXTURE_REFERENCES[role], tic)
                expressions.append(
                    f"animatedTexture({texture_indices[original_name]}:uint[16],{tic}:uint[32])"
                )
                expected.append(texture_indices[selected_name])
            for role in ("FLOOR0_1", "CEIL1_1"):
                original_name = ANIMATION_FLAT_REFERENCES[role][0]
                selected_name = animated_name(ANIMATION_FLAT_REFERENCES[role], tic)
                expressions.append(
                    f"animatedFlat({flat_indices[original_name]}:uint[16],{tic}:uint[32])"
                )
                expected.append(flat_indices[selected_name])
        actual = self.run_with_assets(
            self.animated_portal_source,
            f"measure(({','.join(expressions)}))",
            timeout=120,
        )
        self.assertEqual(actual, expected)

    def test_animated_solid_rendering_matches_source_bytes(self):
        width = height = 4
        frames = {}
        for tic in (0, 8, 16):
            texture_aliases, flat_aliases = animation_aliases(tic)
            indices = expected_animated_room_indices(
                width, height, 0,
                self.animated_textures[texture_aliases["TESTWALL"]],
                self.animated_flats[flat_aliases["CEIL1_1"]],
                self.animated_flats[flat_aliases["FLOOR0_1"]],
            )
            entry = "renderFrame" if tic == 0 else "renderFrameAtTic"
            arguments = "[4,4,false,false](0:int[32],0:int[32],0:uint[10]"
            if tic:
                arguments += f",{tic}:uint[32]"
            arguments += ")"
            gray = self.run_with_assets(
                self.animated_source, f"measure({entry}{arguments})", timeout=180
            )
            self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])
            frames[tic] = gray
            if tic == 16:
                write_png(
                    PREVIEW_DIRECTORY / "synthetic-animated-room-tic16-grayscale.png",
                    width, height, gray, "grayscale",
                )
        self.assertEqual(len({tuple(frame) for frame in frames.values()}), 3)

        texture_aliases, flat_aliases = animation_aliases(8)
        indices = expected_animated_room_indices(
            width, height, 0,
            self.animated_textures[texture_aliases["TESTWALL"]],
            self.animated_flats[flat_aliases["CEIL1_1"]],
            self.animated_flats[flat_aliases["FLOOR0_1"]],
        )
        color = self.run_with_assets(
            self.animated_source,
            "measure(renderFrameAtTic[4,4,false,true](0:int[32],0:int[32],0:uint[10],8:uint[32]))",
            timeout=180,
        )
        expected_color = [channel for index in indices for channel in self.color_palette[index]]
        self.assertEqual(color, expected_color)
        write_png(
            PREVIEW_DIRECTORY / "synthetic-animated-room-tic8-color.png",
            width, height, color, "color",
        )

    def test_animated_portal_rendering_matches_source_bytes(self):
        width, height = 4, 8
        frames = {}
        for tic in (0, 8, 16):
            texture_aliases, flat_aliases = animation_aliases(tic)
            indices = expected_portal_indices(
                width, height, 0, 0, 0,
                self.animated_textures, self.animated_flats, masked=True,
                texture_aliases=texture_aliases, flat_aliases=flat_aliases,
            )
            gray = self.run_with_assets(
                self.animated_portal_source,
                f"measure(renderFrameAtTic[4,8,false,false](0:int[32],0:int[32],0:uint[10],{tic}:uint[32]))",
                timeout=240,
            )
            self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])
            frames[tic] = gray
            if tic == 8:
                write_png(
                    PREVIEW_DIRECTORY / "synthetic-animated-portal-tic8-grayscale.png",
                    width, height, gray, "grayscale",
                )
        self.assertEqual(len({tuple(frame) for frame in frames.values()}), 3)

    def test_game_step_renders_with_previous_tic_before_increment(self):
        tic = 7
        texture_aliases, flat_aliases = animation_aliases(tic)
        indices = expected_animated_room_indices(
            1, 1, 0,
            self.animated_textures[texture_aliases["TESTWALL"]],
            self.animated_flats[flat_aliases["CEIL1_1"]],
            self.animated_flats[flat_aliases["FLOOR0_1"]],
        )
        result = self.run_with_assets(
            self.animated_source,
            "measure(gameStep[1,1,false,false,false]("
            "(0:int[32],0:int[32],0:uint[10],100:int[32],7:uint[32],0:uint[32]):DoomState,"
            "0:uint[16]))",
            timeout=180,
        )
        self.assertEqual(result[0], (0, 0, 0, 100, 8, 0))
        self.assertEqual(result[1], [self.grayscale_palette[index] for index in indices])
        self.assertEqual(result[3], 0)

    def test_sprite_sampling_projection_and_scene_depth_resolution(self):
        near = "(true:𝔹,64:int[64],0:uint[16],1:uint[16],0:int[64],65536:int[64]):ThingHit"
        far = "(true:𝔹,80:int[64],1:uint[16],0:uint[16],0:int[64],65536:int[64]):ThingHit"
        expressions = [
            "sampleSprite(1:uint[16],0:int[64],0:int[64])",
            "sampleSprite(1:uint[16],0:int[64],2:int[64])",
            "sampleSprite(1:uint[16],2:int[64],1:int[64])",
            "sampleSprite(1:uint[16],-1:int[64],0:int[64])",
            "sampleSprite(1:uint[16],4:int[64],0:int[64])",
            f"resolveThingHit[true](37:uint[8],false:𝔹,{near},0:int[64],2:int[64],128:int[64],41:int[64])",
            f"resolveThingHit[true](37:uint[8],false:𝔹,{near},0:int[64],2:int[64],64:int[64],41:int[64])",
            f"resolveThingHit[true](37:uint[8],false:𝔹,{near},2:int[64],2:int[64],128:int[64],41:int[64])",
            f"resolveThingHit[true](37:uint[8],false:𝔹,{far},2:int[64],2:int[64],128:int[64],41:int[64])",
            "projectThings(0:int[32],0:int[32],0:uint[10],4:int[64],8:int[64],4:int[64])",
        ]
        actual = self.run_with_assets(
            self.sprite_source, f"measure(({','.join(expressions)}))", timeout=180
        )
        stim = self.sprites["STIMA0"]
        self.assertEqual(actual[:5], (
            (stim.pixels[0], 1),
            (0, 0),
            (stim.pixels[6], 1),
            (0, 0),
            (0, 0),
        ))
        # Non-fullbright STIM is shaded; fullbright SOUL is not. A transparent
        # near post and a Thing at equal scene depth both leave the base pixel.
        self.assertEqual(actual[5], (148, 1))
        self.assertEqual(actual[6], (37, 0))
        self.assertEqual(actual[7], (37, 0))
        self.assertEqual(actual[8], (192, 1))
        sprite_ids = {"SOULA0": 0, "STIMA0": 1}
        projected = [
            (1, depth, thing, sprite_ids[sprite_name], texture_x, iscale)
            for depth, thing, sprite_name, texture_x, iscale in expected_thing_hits(
                8, 0, 0, 0, 4, SPRITE_ROOM_THINGS, self.sprites
            )
        ]
        projected.extend([(0, 0, 0, 0, 0, 0)] * (4 - len(projected)))
        self.assertEqual(actual[9], projected)

    def test_static_sprite_room_matches_source_in_color_and_grayscale(self):
        width, height = 8, 16
        base = expected_animated_room_indices(
            width, height, 0, self.source_texture,
            self.source_flats["CEIL1_1"], self.source_flats["FLOOR0_1"],
        )
        indices = expected_animated_room_indices(
            width, height, 0, self.source_texture,
            self.source_flats["CEIL1_1"], self.source_flats["FLOOR0_1"],
            things=SPRITE_ROOM_THINGS, sprites=self.sprites,
        )
        self.assertNotEqual(indices, base)
        self.assertEqual(indices[8 * width + 4], self.sprites["SOULA0"].pixels[0])
        color = self.run_with_assets(
            self.sprite_source,
            "measure(renderFrame[8,16,false,true](0:int[32],0:int[32],0:uint[10]))",
            timeout=240,
        )
        gray = self.run_with_assets(
            self.sprite_source,
            "measure(renderFrame[8,16,false,false](0:int[32],0:int[32],0:uint[10]))",
            timeout=240,
        )
        self.assertEqual(color, [
            channel for index in indices for channel in self.color_palette[index]
        ])
        self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])
        self.assertEqual(len(color), width * height * 3)
        self.assertEqual(len(gray), width * height)
        write_png(PREVIEW_DIRECTORY / "synthetic-sprite-room-color.png", width, height, color, "color")
        write_png(PREVIEW_DIRECTORY / "synthetic-sprite-room-grayscale.png", width, height, gray, "grayscale")

    def test_static_sprites_through_masked_portal_match_source_bytes(self):
        width, height = 8, 16
        base = expected_portal_indices(
            width, height, 0, 0, 0,
            self.sprite_portal_textures, self.sprite_portal_flats, masked=True,
        )
        indices = expected_portal_indices(
            width, height, 0, 0, 0,
            self.sprite_portal_textures, self.sprite_portal_flats, masked=True,
            things=SPRITE_PORTAL_THINGS, sprites=self.portal_sprites,
        )
        self.assertNotEqual(indices, base)
        # The near STIM post is transparent, the portal opening exposes the back
        # sector's floor-placed SOUL, and the farther wall still wins at x=112.
        self.assertEqual(base[8 * width + 4], self.sprite_portal_textures["TESTBACK"].pixels[0])
        self.assertEqual(indices[8 * width + 4], self.portal_sprites["SOULA0"].pixels[0])
        gray = self.run_with_assets(
            self.sprite_portal_source,
            "measure(renderFrame[8,16,false,false](0:int[32],0:int[32],0:uint[10]))",
            timeout=300,
        )
        self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])
        write_png(
            PREVIEW_DIRECTORY / "synthetic-sprite-portal-grayscale.png",
            width, height, gray, "grayscale",
        )

    def test_sprite_game_step_is_deterministic_and_preserves_gameplay_state(self):
        expression = (
            "measure(gameStep[1,1,false,false,false]("
            "(0:int[32],0:int[32],0:uint[10],100:int[32],9:uint[32],2:uint[32]):DoomState,"
            "0:uint[16]))"
        )
        first = self.run_with_assets(self.sprite_source, expression, timeout=180)
        second = self.run_with_assets(self.sprite_source, expression, timeout=180)
        self.assertEqual(first, second)
        self.assertEqual(first[0], (0, 0, 0, 100, 10, 2))
        self.assertEqual(first[2], [0, 0, 0, 0])
        self.assertEqual(first[3], 0)
        self.assertEqual(len(first[1]), 1)

    def test_exact_point_angles_all_rotations_and_spawn_angle_changes(self):
        vectors = [
            (0, 0), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0),
            (-1, -1), (0, -1), (1, -1),
        ]
        # Exercise both sides of the 22.5-degree lookup boundary and every
        # reflected octant. Values are independent integer map coordinates.
        for num in (847, 848, 849):
            vectors.extend((
                (2048, num), (num, 2048), (-num, 2048), (-2048, num),
                (-2048, -num), (-num, -2048), (num, -2048), (2048, -num),
            ))
        point_expressions = [
            f"doomPointAngle({dx}:int[64],{dy}:int[64])" for dx, dy in vectors
        ]
        directions = (
            (-64, 0), (-64, -64), (0, -64), (64, -64),
            (64, 0), (64, 64), (0, 64), (-64, 64),
        )
        rotation_expressions = [
            f"doomRotation({dx}:int[64],{dy}:int[64],0:uint[32])"
            for dx, dy in directions
        ]
        spawn_angles = (0, 0x20000000, 0x20000000, 0x40000000)
        rotation_expressions.extend(
            f"doomRotation(64:int[64],0:int[64],{angle}:uint[32])"
            for angle in spawn_angles
        )
        actual = self.run_with_assets(
            self.rotating_source,
            f"measure(({','.join(point_expressions + rotation_expressions)}))",
            timeout=240,
        )
        split = len(vectors)
        self.assertEqual(actual[:split], [expected_point_angle(*vector) for vector in vectors])
        self.assertEqual(actual[split:split + 8], list(range(8)))
        self.assertEqual(actual[split + 8:], [4, 3, 3, 2])

    def test_rotating_projection_selects_sprite_and_mirrors_fixed_point_x(self):
        expressions = (
            "projectThings(0:int[32],0:int[32],0:uint[10],4:int[64],8:int[64],4:int[64])",
            "projectThings(0:int[32],0:int[32],512:uint[10],4:int[64],8:int[64],4:int[64])",
            "resolveThingHit[false](37:uint[8],false:𝔹,"
            "(true:𝔹,64:int[64],1:uint[16],3:uint[16],3:int[64],1048576:int[64]):ThingHit,"
            "8:int[64],8:int[64],128:int[64],41:int[64])",
        )
        actual = self.run_with_assets(
            self.rotating_source, f"measure(({','.join(expressions)}))", timeout=240,
        )
        sprite_ids = {
            name: index for index, name in enumerate(sorted(self.rotating_sprites))
        }
        for view_index, view_angle in enumerate((0, 512)):
            expected = [
                (1, depth, thing, sprite_ids[sprite_name], texture_x, iscale)
                for depth, thing, sprite_name, texture_x, iscale in expected_thing_hits(
                    8, 0, 0, view_angle, 4, ROTATING_THINGS, self.rotating_sprites,
                )
            ]
            expected.extend([(0, 0, 0, 0, 0, 0)] * (4 - len(expected)))
            self.assertEqual(actual[view_index], expected)
        self.assertEqual(actual[0][0][3], sprite_ids["POSSA5"])
        self.assertEqual(actual[1][0][3], sprite_ids["POSSA4A6"])
        self.assertEqual((actual[0][0][4], actual[1][0][4]), (0, 3))
        self.assertEqual(actual[2], (211, 1))

    def test_rotating_sprite_frames_match_independent_color_grayscale_and_shading(self):
        width, height = 8, 16
        views = (
            # name, px, py, view angle, shading, color mode.
            ("back-color", 0, 0, 0, False, True),
            ("mirrored-grayscale", 0, 0, 512, False, False),
            ("mirrored-shaded-grayscale", 0, 0, 512, True, False),
            ("front-color", 96, 22, 512, False, True),
        )
        for name, px, py, angle, shading, color_enabled in views:
            with self.subTest(view=name):
                indices = expected_animated_room_indices(
                    width, height, angle, self.source_texture,
                    self.source_flats["CEIL1_1"], self.source_flats["FLOOR0_1"],
                    things=ROTATING_THINGS, sprites=self.rotating_sprites,
                    shading=shading, colormap=self.colormap, px=px, py=py,
                )
                expected = (
                    [channel for index in indices for channel in self.color_palette[index]]
                    if color_enabled else [self.grayscale_palette[index] for index in indices]
                )
                actual = self.run_with_assets(
                    self.rotating_source,
                    f"measure(renderFrame[8,16,{str(shading).lower()},{str(color_enabled).lower()}]"
                    f"({px}:int[32],{py}:int[32],{angle}:uint[10]))",
                    timeout=300,
                )
                self.assertEqual(actual, expected)
                self.assertEqual(len(actual), width * height * (3 if color_enabled else 1))
                if not shading:
                    write_png(
                        PREVIEW_DIRECTORY / f"synthetic-rotating-sprite-{name}.png",
                        width, height, actual, "color" if color_enabled else "grayscale",
                    )
        # Distinct physical rotations and a mirror must alter actual frames.
        back = expected_animated_room_indices(
            width, height, 0, self.source_texture,
            self.source_flats["CEIL1_1"], self.source_flats["FLOOR0_1"],
            things=ROTATING_THINGS, sprites=self.rotating_sprites,
        )
        mirrored = expected_animated_room_indices(
            width, height, 512, self.source_texture,
            self.source_flats["CEIL1_1"], self.source_flats["FLOOR0_1"],
            things=ROTATING_THINGS, sprites=self.rotating_sprites,
        )
        self.assertNotEqual(back, mirrored)
        self.assertEqual(back[8 * width + 4], 224)
        self.assertEqual(mirrored[8 * width + 4], 211)

    def test_rotating_sprite_game_step_is_deterministic(self):
        expression = (
            "measure(gameStep[1,1,false,false,false]("
            "(0:int[32],0:int[32],512:uint[10],100:int[32],9:uint[32],2:uint[32]):DoomState,"
            "0:uint[16]))"
        )
        first = self.run_with_assets(self.rotating_source, expression, timeout=180)
        second = self.run_with_assets(self.rotating_source, expression, timeout=180)
        self.assertEqual(first, second)
        self.assertEqual(first[0], (0, 0, 512, 100, 10, 2))
        self.assertEqual(first[2], [0, 0, 0, 0])
        self.assertEqual(first[3], 0)
        self.assertEqual(len(first[1]), 1)

    def test_texture_sampling_matches_fixture_bytes_and_wraps(self):
        coordinates = ((0, 0), (-1, -1), (4, 5), (7, 6))
        samples = ",".join(
            f"sampleTexture(0:uint[16],{x}:int[64],{y}:int[64])"
            for x, y in coordinates
        )
        actual = self.run_silq(f"measure(({samples}))", "src/doom.slq")
        expected = tuple(
            self.source_texture.pixels[(y % 4) * 4 + (x % 4)]
            for x, y in coordinates
        )
        self.assertEqual(actual, list(expected))

    def test_flat_sampling_matches_fixture_bytes_and_wraps(self):
        coordinates = ((0, 0), (-1, -1), (64, 65), (127, -2))
        samples = ",".join(
            f"sampleFlat({index}:uint[16],{x}:int[64],{y}:int[64])"
            for index, (x, y) in zip((0, 1, 0, 1), coordinates)
        )
        actual = self.run_silq(f"measure(({samples}))", "src/doom.slq")
        names = ("CEIL1_1", "FLOOR0_1", "CEIL1_1", "FLOOR0_1")
        expected = [
            self.source_flats[name][(y % 64) * 64 + (x % 64)]
            for name, (x, y) in zip(names, coordinates)
        ]
        self.assertEqual(actual, expected)

    def test_plane_sampling_uses_world_coordinates(self):
        actual = self.run_silq(
            "measure((samplePlane(1:uint[16],0:int[32],0:int[32],"
            "65536:int[32],0:int[32],65536:int[64],72:int[64]),"
            "samplePlane(1:uint[16],0:int[32],1:int[32],"
            "46341:int[32],-46341:int[32],46341:int[64],64:int[64])))",
            "src/doom.slq",
        )
        floor = self.source_flats["FLOOR0_1"]
        self.assertEqual(actual, [floor[8], floor[64]])

    def test_renderer_produces_rgb_or_single_channel_grayscale_in_silq(self):
        color = self.run_silq(
            "measure(renderFrame[4,4,false,true](0:int[32],0:int[32],0:uint[10]))",
            "src/doom.slq",
        )
        gray = self.run_silq(
            "measure(renderFrame[4,4,false,false](0:int[32],0:int[32],0:uint[10]))",
            "src/doom.slq",
        )
        # One ceiling row, one wall row containing synthetic patch source
        # indices, and two floor rows. Independently reproduce the plane mapping
        # from the fixture's 128-unit sector and fixed 41-unit eye height.
        wall_indices = [96, 98, 96, 97]
        indices = []
        for row in range(4):
            for column in range(4):
                if row == 1:
                    indices.append(wall_indices[column])
                    continue
                ray_offset = (896 + column * 256 // 4) % 1024
                theta = 2 * math.pi * ray_offset / 1024
                rx = round(math.cos(theta) * 65536)
                ry = round(math.sin(theta) * 65536)
                correction = rx  # The player angle is zero in this fixture.
                if row == 0:
                    flat = self.source_flats["CEIL1_1"]
                    plane_distance = silq_div(87 * 2, 2 - row)
                else:
                    flat = self.source_flats["FLOOR0_1"]
                    plane_distance = silq_div(41 * 2, max(1, row - 2))
                world_x = silq_div(rx * plane_distance, correction)
                world_y = silq_div(ry * plane_distance, correction)
                indices.append(flat[(world_y % 64) * 64 + (world_x % 64)])
        expected_color = [
            channel
            for index in indices
            for channel in self.color_palette[index]
        ]
        self.assertEqual(color, expected_color)
        self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])
        self.assertTrue(any(
            color[offset] != color[offset + 1] or color[offset] != color[offset + 2]
            for offset in range(0, len(color), 3)
        ))
        self.assertTrue(all(0 <= pixel <= 255 for pixel in gray))

    def test_portal_rendering_matches_source_bytes_in_color_and_grayscale(self):
        width, height = 8, 16
        indices = expected_portal_indices(
            width, height, 0, 0, 0, self.portal_textures, self.portal_flats
        )
        center = [indices[row * width + 4] for row in range(height)]
        # These are calculated source bytes, not sampled output snapshots: the
        # open band must expose the farther room between both portal textures.
        self.assertEqual(center[3], self.portal_textures["TESTUP"].pixels[0])
        self.assertEqual(center[4], self.portal_textures["TESTUP"].pixels[0])
        self.assertEqual(center[6], self.portal_textures["TESTBACK"].pixels[0])
        self.assertEqual(center[7], self.portal_textures["TESTBACK"].pixels[0])
        self.assertEqual(center[8], self.portal_textures["TESTBACK"].pixels[0])
        self.assertEqual(center[9], self.portal_textures["TESTLOW"].pixels[0])
        expected_color = [
            channel
            for index in indices
            for channel in self.color_palette[index]
        ]
        expected_gray = [self.grayscale_palette[index] for index in indices]
        generated = self.project / "generated" / "doom1_assets.slq"
        original = generated.read_text(encoding="utf-8")
        try:
            generated.write_text(self.portal_source, encoding="utf-8")
            color = self.run_silq(
                "measure(renderFrame[8,16,false,true](0:int[32],0:int[32],0:uint[10]))",
                "src/doom.slq",
            )
            gray = self.run_silq(
                "measure(renderFrame[8,16,false,false](0:int[32],0:int[32],0:uint[10]))",
                "src/doom.slq",
            )
        finally:
            generated.write_text(original, encoding="utf-8")
        self.assertEqual(color, expected_color)
        self.assertEqual(gray, expected_gray)
        self.assertEqual(len(color), width * height * 3)
        self.assertEqual(len(gray), width * height)
        color_path = PREVIEW_DIRECTORY / "synthetic-portal-room-color.png"
        gray_path = PREVIEW_DIRECTORY / "synthetic-portal-room-grayscale.png"
        write_png(color_path, width, height, color, "color")
        write_png(gray_path, width, height, gray, "grayscale")
        self.assertTrue(color_path.is_file())
        self.assertTrue(gray_path.is_file())

    def test_portal_rendering_traverses_from_the_back_sector(self):
        width, height = 8, 16
        indices = expected_portal_indices(
            width, height, 80, 0, 512, self.portal_textures, self.portal_flats
        )
        center = [indices[row * width + 4] for row in range(height)]
        # Looking west from x=80 must use the opposite directed portal and reveal
        # the front room's TESTWALL, rather than the TESTBACK wall behind the eye.
        self.assertIn(self.portal_textures["TESTWALL"].pixels[0], center)
        self.assertNotIn(self.portal_textures["TESTBACK"].pixels[0], center)
        gray = self.run_with_assets(
            self.portal_source,
            "measure(renderFrame[8,16,false,false](80:int[32],0:int[32],512:uint[10]))",
        )
        self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])

    def test_masked_middle_textures_preserve_transparency_and_occlusion(self):
        width, height = 8, 16
        indices = expected_portal_indices(
            width, height, 0, 0, 0, self.masked_textures, self.masked_flats, masked=True
        )
        center = [indices[row * width + 4] for row in range(height)]
        middle = self.masked_textures["TESTMID"]
        back = self.masked_textures["TESTBACK"]
        # At these independently calculated texture coordinates, opaque TESTMID
        # rows alternate with transparent holes revealing the farther TESTBACK.
        self.assertEqual(middle.opaque[0], 1)
        self.assertEqual(middle.opaque[16 * 64], 0)
        self.assertEqual(middle.opaque[32 * 64], 1)
        self.assertEqual(middle.opaque[48 * 64], 0)
        self.assertEqual(center[5], middle.pixels[0])
        self.assertEqual(center[6], back.pixels[0])
        self.assertEqual(center[7], middle.pixels[32 * 64])
        self.assertEqual(center[8], back.pixels[0])
        expected_color = [
            channel
            for index in indices
            for channel in self.color_palette[index]
        ]
        expected_gray = [self.grayscale_palette[index] for index in indices]
        generated = self.project / "generated" / "doom1_assets.slq"
        original = generated.read_text(encoding="utf-8")
        try:
            generated.write_text(self.masked_source, encoding="utf-8")
            color = self.run_silq(
                "measure(renderFrame[8,16,false,true](0:int[32],0:int[32],0:uint[10]))",
                "src/doom.slq",
                timeout=180,
            )
            gray = self.run_silq(
                "measure(renderFrame[8,16,false,false](0:int[32],0:int[32],0:uint[10]))",
                "src/doom.slq",
                timeout=180,
            )
        finally:
            generated.write_text(original, encoding="utf-8")
        self.assertEqual(color, expected_color)
        self.assertEqual(gray, expected_gray)
        color_path = PREVIEW_DIRECTORY / "synthetic-masked-portal-color.png"
        gray_path = PREVIEW_DIRECTORY / "synthetic-masked-portal-grayscale.png"
        write_png(color_path, width, height, color, "color")
        write_png(gray_path, width, height, gray, "grayscale")
        self.assertTrue(color_path.is_file())
        self.assertTrue(gray_path.is_file())

    def test_masked_middle_texture_works_from_back_sector_when_lower_unpegged(self):
        width, height = 8, 16
        indices = expected_portal_indices(
            width, height, 80, 0, 512, self.masked_textures, self.masked_flats,
            masked=True, lower_unpegged=True,
        )
        unmasked = expected_portal_indices(
            width, height, 80, 0, 512, self.masked_textures, self.masked_flats
        )
        self.assertNotEqual(indices, unmasked)
        gray = self.run_with_assets(
            self.masked_lower_source,
            "measure(renderFrame[8,16,false,false](80:int[32],0:int[32],512:uint[10]))",
            timeout=180,
        )
        self.assertEqual(gray, [self.grayscale_palette[index] for index in indices])

    def test_writes_viewable_png_previews(self):
        modes = {
            "color": ("color",),
            "grayscale": ("grayscale",),
            "both": ("color", "grayscale"),
        }.get(PREVIEW_PALETTE)
        if modes is None:
            self.fail("SILQ_DOOM_PREVIEW_PALETTE must be color, grayscale, or both")
        texture = self.source_texture
        source_color = [
            channel
            for index in texture.pixels
            for channel in self.color_palette[index]
        ]
        source_gray = [self.grayscale_palette[index] for index in texture.pixels]
        color_reference = PREVIEW_DIRECTORY / "synthetic-texture-source-color.png"
        gray_reference = PREVIEW_DIRECTORY / "synthetic-texture-source-grayscale.png"
        write_png(color_reference, texture.width, texture.height, source_color, "color", scale=48)
        write_png(gray_reference, texture.width, texture.height, source_gray, "grayscale", scale=48)
        self.assertTrue(color_reference.is_file())
        self.assertTrue(gray_reference.is_file())
        flat_indices = []
        for y in range(64):
            for name in ("FLOOR0_1", "CEIL1_1"):
                flat = self.source_flats[name]
                flat_indices.extend(flat[y * 64 : (y + 1) * 64])
        flat_color = [
            channel
            for index in flat_indices
            for channel in self.color_palette[index]
        ]
        flat_gray = [self.grayscale_palette[index] for index in flat_indices]
        flat_color_reference = PREVIEW_DIRECTORY / "synthetic-flats-source-color.png"
        flat_gray_reference = PREVIEW_DIRECTORY / "synthetic-flats-source-grayscale.png"
        write_png(flat_color_reference, 128, 64, flat_color, "color", scale=4)
        write_png(flat_gray_reference, 128, 64, flat_gray, "grayscale", scale=4)
        self.assertTrue(flat_color_reference.is_file())
        self.assertTrue(flat_gray_reference.is_file())
        frames = {}
        # Separate simulator runs avoid holding multiple quantum frames alive.
        for mode in modes:
            color_enabled = "true" if mode == "color" else "false"
            for view, angle in (("room", 0), ("room-turned", 64)):
                frame = self.run_silq(
                    f"measure(renderFrame[32,20,false,{color_enabled}]"
                    f"(0:int[32],0:int[32],{angle}:uint[10]))",
                    "src/doom.slq",
                    timeout=240,
                )
                self.assertEqual(len(frame), 32 * 20 * (3 if mode == "color" else 1))
                if mode == "grayscale":
                    self.assertTrue(all(0 <= pixel <= 255 for pixel in frame))
                frames[view, mode] = frame
                path = PREVIEW_DIRECTORY / f"synthetic-{view}-{mode}.png"
                write_png(path, 32, 20, frame, mode)
                self.assertTrue(path.is_file())
        if PREVIEW_PALETTE == "both":
            self.assertNotEqual(frames["room", "color"], frames["room", "grayscale"])
        print(f"Rendered {PREVIEW_PALETTE} PNG previews in Silq: {PREVIEW_DIRECTORY}")

    def test_optional_real_texture_preview(self):
        if os.environ.get("SILQ_DOOM_REAL_PREVIEW") != "1":
            self.skipTest("set SILQ_DOOM_REAL_PREVIEW=1 and DOOM1_WAD to render original textures")
        path = os.environ.get("DOOM1_WAD")
        if not path:
            self.fail("SILQ_DOOM_REAL_PREVIEW=1 requires DOOM1_WAD")
        real_wad = Wad(Path(path).read_bytes(), path)
        fixture = Wad(make_wad(), "synthetic-test.wad")
        map_names = {"E1M1", *MAP_LUMPS}
        lumps = []
        for lump in fixture.lumps:
            if lump.name not in map_names:
                continue
            data = fixture.bytes(lump)
            if lump.name == "SIDEDEFS":
                data = data.replace(b"TESTWALL", b"STARTAN3")
            elif lump.name == "SECTORS":
                data = data.replace(b"FLOOR0_1", b"FLOOR1_1")
                data = data.replace(b"CEIL1_1", b"CEIL3_5")
            lumps.append((lump.name, data))
        asset_names = {
            "PLAYPAL", "COLORMAP", "PNAMES", "TEXTURE1", "TEXTURE2",
            "FLOOR1_1", "CEIL3_5", *read_pnames(real_wad),
        }
        lumps.extend(
            (lump.name, real_wad.bytes(lump))
            for lump in real_wad.lumps
            if lump.name in asset_names
        )
        body = bytearray()
        directory = bytearray()
        for name, data in lumps:
            directory.extend(struct.pack(
                "<II8s",
                12 + len(body),
                len(data),
                name.encode("ascii").ljust(8, b"\0"),
            ))
            body.extend(data)
        header = struct.pack("<4sII", b"IWAD", len(lumps), 12 + len(body))
        combined = Wad(header + body + directory, "synthetic-room-with-real-assets.wad")
        real_source, metadata = emit_assets(combined, "E1M1")
        self.assertEqual(metadata["texture_names"], ["STARTAN3"])
        self.assertEqual(metadata["flat_names"], ["CEIL3_5", "FLOOR1_1"])

        texture = compile_textures(real_wad, {"STARTAN3"})[0]
        palette = real_wad.bytes(real_wad.first("PLAYPAL"))[:768]
        triples = [tuple(palette[index : index + 3]) for index in range(0, 768, 3)]
        source_color = [channel for index in texture.pixels for channel in triples[index]]
        source_path = PREVIEW_DIRECTORY / "original-startan3-texture.png"
        write_png(source_path, texture.width, texture.height, source_color, "color", scale=2)

        generated = self.project / "generated" / "doom1_assets.slq"
        try:
            generated.write_text(real_source, encoding="utf-8")
            frame = self.run_silq(
                "measure(renderFrame[32,20,false,true](0:int[32],0:int[32],0:uint[10]))",
                "src/doom.slq",
                timeout=240,
            )
            self.assertEqual(len(frame), 32 * 20 * 3)
            output = PREVIEW_DIRECTORY / "original-startan3-room-color.png"
            write_png(output, 32, 20, frame, "color")
            self.assertTrue(output.is_file())
        finally:
            generated.write_text(self.synthetic_source, encoding="utf-8")
        print(f"Rendered original STARTAN3 room and source texture: {PREVIEW_DIRECTORY}")

    def test_collision_trace_stops_at_synthetic_wall(self):
        inputs = ",".join(["257"] * 16)  # run + forward, from x=0 toward x=128
        state, _, _, collisions = self.run_replay(
            f"runReplay[1,1,false,false,false]([{inputs}]:!uint[16][])"
        )
        self.assertEqual(state, (120, 0, 0, 100, 16, 0))
        self.assertEqual(collisions, [0] * 15 + [1])


if __name__ == "__main__":
    unittest.main()
