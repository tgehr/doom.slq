#!/usr/bin/env python3
"""Compile Doom WAD data into deterministic, typed Silq source.

The default asset mode is the path used by the Silq game-step kernel. Optional
raw mode additionally embeds every original WAD byte in separately generated
chunks. No third-party Python packages are required.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

if __package__ in (None, ""):  # run as a script: only tools/ itself is on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import doom_info, doom_screens, music, screens, sounds
from tools.level import (
    Level, fine_sine, frames, info_constants, info_tables, level_scalars, level_tables,
)
from tools.map_mesh import MeshError, NONE as MESH_NONE, build_map_mesh, longest_walk
from tools.wad import Wad, WadError, checked_slice, name_bytes

PALETTES = 14
MAP_MARKER = re.compile(r"E[0-9]M[0-9]")
ANIMATION_SPEED = 8
# Start and end names follow Doom's p_spec.c animdefs order. Each sequence
# includes every original directory/WAD entry between its endpoints.
TEXTURE_ANIMATIONS = (
    ("BLODGR1", "BLODGR4"),
    ("SLADRIP1", "SLADRIP3"),
    ("BLODRIP1", "BLODRIP4"),
    ("FIREWALA", "FIREWALL"),
    ("GSTFONT1", "GSTFONT3"),
    ("FIRELAV3", "FIRELAVA"),
    ("FIREMAG1", "FIREMAG3"),
    ("FIREBLU1", "FIREBLU2"),
    ("ROCKRED1", "ROCKRED3"),
    ("BFALL1", "BFALL4"),
    ("SFALL1", "SFALL4"),
    ("WFALL1", "WFALL4"),
    ("DBRAIN1", "DBRAIN4"),
)
FLAT_ANIMATIONS = (
    ("NUKAGE1", "NUKAGE3"),
    ("FWATER1", "FWATER4"),
    ("SWATER1", "SWATER4"),
    ("LAVA1", "LAVA4"),
    ("BLOOD1", "BLOOD3"),
    ("RROCK05", "RROCK08"),
    ("SLIME01", "SLIME04"),
    ("SLIME05", "SLIME08"),
    ("SLIME09", "SLIME12"),
)
@dataclass(frozen=True)
class Texture:
    name: str
    width: int
    height: int
    pixels: bytes
    opaque: bytes


@dataclass(frozen=True)
class Flat:
    name: str
    pixels: bytes


@dataclass(frozen=True)
class Sprite:
    name: str
    width: int
    height: int
    left_offset: int
    top_offset: int
    pixels: bytes
    opaque: bytes


@dataclass(frozen=True)
class SpriteFrame:
    """Eight Doom rotation slots, each naming a physical lump and flip bit."""
    names: tuple[str, ...]
    flips: tuple[bool, ...]
    rotating: bool


@dataclass(frozen=True)
class AnimationGroup:
    basepic: int
    names: tuple[str, ...]
    speed: int = ANIMATION_SPEED


def grayscale_palette(palette: bytes) -> bytes:
    """Convert RGB triples to one Rec. 601 luminance byte per palette entry."""
    if len(palette) % 3:
        raise WadError("palette has a partial RGB triple")
    grayscale = bytearray()
    for offset in range(0, len(palette), 3):
        red, green, blue = palette[offset : offset + 3]
        level = (299 * red + 587 * green + 114 * blue + 500) // 1000
        grayscale.append(level)
    return bytes(grayscale)


def read_pnames(wad: Wad) -> list[str]:
    data = wad.bytes(wad.first("PNAMES"))
    checked_slice(data, 0, 4, "PNAMES header")
    count = struct.unpack_from("<i", data)[0]
    if count < 0:
        raise WadError("PNAMES has a negative patch count")
    checked_slice(data, 4, count * 8, "PNAMES entries")
    return [name_bytes(data[4 + index * 8 : 12 + index * 8]) for index in range(count)]


def decode_patch(data: bytes, name: str) -> tuple[int, int, list[list[tuple[int, bytes]]]]:
    checked_slice(data, 0, 8, f"patch {name} header")
    width, height, _, _ = struct.unpack_from("<hhhh", data)
    if width <= 0 or height <= 0:
        raise WadError(f"patch {name} has invalid dimensions {width}x{height}")
    checked_slice(data, 8, width * 4, f"patch {name} column directory")
    offsets = struct.unpack_from(f"<{width}I", data, 8)
    columns: list[list[tuple[int, bytes]]] = []
    for column, offset in enumerate(offsets):
        posts = []
        position = offset
        while True:
            checked_slice(data, position, 1, f"patch {name} column {column}")
            top = data[position]
            if top == 0xFF:
                break
            checked_slice(data, position, 3, f"patch {name} post header")
            length = data[position + 1]
            checked_slice(data, position + 3, length + 1, f"patch {name} post pixels")
            if top + length > height:
                raise WadError(f"patch {name} post exceeds its declared height")
            posts.append((top, data[position + 3 : position + 3 + length]))
            position += length + 4
        columns.append(posts)
    return width, height, columns


def read_texture_order(wad: Wad) -> list[str]:
    """Return original absolute indices in TEXTURE1-then-TEXTURE2 order."""
    texture_lumps = [wad.first("TEXTURE1")]
    try:
        texture_lumps.append(wad.first("TEXTURE2"))
    except WadError:
        pass
    ordered = []
    for lump in texture_lumps:
        data = wad.bytes(lump)
        checked_slice(data, 0, 4, f"{lump.name} header")
        count = struct.unpack_from("<i", data)[0]
        if count < 0:
            raise WadError(f"{lump.name} has a negative texture count")
        checked_slice(data, 4, count * 4, f"{lump.name} directory")
        offsets = struct.unpack_from(f"<{count}I", data, 4) if count else ()
        for offset in offsets:
            header = checked_slice(data, offset, 22, f"{lump.name} texture header")
            ordered.append(name_bytes(header[:8]))
    return ordered


def compile_textures(wad: Wad, required_names: set[str]) -> list[Texture]:
    """Compose original TEXTURE1/2 patch posts into flat palette-index images.

    This does with offsets what r_data.c does.  A column that only one patch covers
    is that patch's as it is, wherever the patch should start (R_GetColumn), such as
    the sky of the first episode.  Where patches overlap, a post that starts above
    the texture loses its end instead of its beginning (R_DrawColumnInCache).  And
    columns are counted modulo a power of two, so if the width is none, the columns
    beyond the next lower one are never seen.
    """
    pnames = read_pnames(wad)
    texture_lumps = [wad.first("TEXTURE1")]
    try:
        texture_lumps.append(wad.first("TEXTURE2"))
    except WadError:
        pass

    definitions = {}
    for lump in texture_lumps:
        data = wad.bytes(lump)
        checked_slice(data, 0, 4, f"{lump.name} header")
        count = struct.unpack_from("<i", data)[0]
        if count < 0:
            raise WadError(f"{lump.name} has a negative texture count")
        checked_slice(data, 4, count * 4, f"{lump.name} directory")
        offsets = struct.unpack_from(f"<{count}I", data, 4) if count else ()
        for offset in offsets:
            header = checked_slice(data, offset, 22, f"{lump.name} texture header")
            raw_name, _, width, height, _, patch_count = struct.unpack("<8sihhih", header)
            name = name_bytes(raw_name)
            if name not in required_names:
                continue
            if width <= 0 or height <= 0 or width * height > 16_777_216:
                raise WadError(f"texture {name} has invalid dimensions {width}x{height}")
            if patch_count < 0:
                raise WadError(f"texture {name} has a negative patch count")
            patch_data = checked_slice(data, offset + 22, patch_count * 10, f"texture {name} patches")
            patches = [struct.unpack_from("<hhhhh", patch_data, index * 10) for index in range(patch_count)]
            definitions[name] = (width, height, patches)

    missing = required_names - definitions.keys()
    if missing:
        raise WadError(f"TEXTURE1/2 is missing: {', '.join(sorted(missing))}")

    textures = []
    for name in sorted(required_names):
        width, height, patches = definitions[name]
        width = 1 << width.bit_length() - 1
        placed = []
        covered = [0] * width
        for origin_x, origin_y, patch_index, _, _ in patches:
            if patch_index < 0 or patch_index >= len(pnames):
                raise WadError(f"texture {name} references invalid patch {patch_index}")
            patch_name = pnames[patch_index]
            _, _, columns = decode_patch(wad.bytes(wad.first(patch_name)), patch_name)
            for x, posts in enumerate(columns, origin_x):
                if 0 <= x < width:
                    covered[x] += 1
                    placed.append((x, origin_y, posts))
        pixels = bytearray(width * height)
        opaque = bytearray(width * height)
        for x, origin_y, posts in placed:
            for top, values in posts:
                start = top + (origin_y if covered[x] > 1 else 0)
                shown = values[:len(values) + min(start, 0)] if len(values) + start > 0 else b""
                for y, value in enumerate(shown, max(start, 0)):
                    if y < height:
                        offset = y * width + x
                        pixels[offset] = value
                        opaque[offset] = 1
        textures.append(Texture(name, width, height, bytes(pixels), bytes(opaque)))
    return textures


def compile_flats(wad: Wad, required_names: set[str]) -> list[Flat]:
    """Read the original 64x64 palette-index floor and ceiling flat lumps."""
    flats = []
    for name in sorted(required_names):
        pixels = wad.bytes(wad.first(name))
        if len(pixels) != 64 * 64:
            raise WadError(f"flat {name} has {len(pixels)} bytes, expected 4096")
        flats.append(Flat(name, pixels))
    return flats


def read_sprite_order(wad: Wad) -> list[str]:
    """Return sprite lump names between S_START and S_END, excluding markers."""
    start = next((index for index, lump in enumerate(wad.lumps) if lump.name == "S_START"), None)
    end = next((index for index, lump in enumerate(wad.lumps) if lump.name == "S_END"), None)
    if start is None and end is None:
        return []
    if start is None or end is None or end < start:
        raise WadError("sprite namespace requires ordered S_START/S_END markers")
    return [lump.name for lump in wad.lumps[start + 1 : end]]


def resolve_sprite_frame(
    sprite_order: Sequence[str], prefix: str, frame: str,
) -> SpriteFrame | None:
    """Mirror R_InstallSpriteLump for one requested prefix/frame.

    A zero rotation fills all eight slots. Rotated frames must fill every slot
    exactly once; an A2A8-style suffix installs the same physical lump into the
    second rotation with horizontal mirroring. Missing frames return None so
    maps can omit unrelated actor artwork without making the WAD unusable.
    """
    if len(prefix) != 4 or len(frame) != 1 or not "A" <= frame <= "Z":
        raise ValueError("sprite prefix must have four characters and frame one letter")
    names: list[str | None] = [None] * 8
    flips = [False] * 8
    rotating: bool | None = None

    def install(lump_name: str, lump_frame: str, rotation: str, flipped: bool) -> None:
        nonlocal rotating
        if not "A" <= lump_frame <= "Z" or rotation not in "012345678":
            raise WadError(f"invalid sprite frame/rotation in {lump_name}")
        if lump_frame != frame:
            return
        if rotation == "0":
            if rotating is not None:
                raise WadError(f"sprite {prefix}{frame} mixes or repeats rotation zero")
            rotating = False
            for index in range(8):
                names[index] = lump_name
                flips[index] = flipped
            return
        if rotating is False:
            raise WadError(f"sprite {prefix}{frame} mixes rotation zero and rotations")
        rotating = True
        index = int(rotation) - 1
        if names[index] is not None:
            raise WadError(f"sprite {prefix}{frame} has duplicate rotation {rotation}")
        names[index] = lump_name
        flips[index] = flipped

    for lump_name in sprite_order:
        if not lump_name.startswith(prefix):
            continue
        if len(lump_name) < 6 or len(lump_name) == 7 or len(lump_name) > 8:
            raise WadError(f"invalid sprite lump name {lump_name!r}")
        install(lump_name, lump_name[4], lump_name[5], False)
        if len(lump_name) == 8:
            install(lump_name, lump_name[6], lump_name[7], True)

    if rotating is None:
        return None
    if rotating and any(name is None for name in names):
        missing = ", ".join(str(index + 1) for index, name in enumerate(names) if name is None)
        raise WadError(f"sprite {prefix}{frame} is missing rotations: {missing}")
    return SpriteFrame(tuple(names), tuple(flips), rotating)


def compile_sprites(wad: Wad, required_names: set[str]) -> list[Sprite]:
    """Compose required original sprite posts with independent transparency."""
    available = set(read_sprite_order(wad))
    missing = required_names - available
    if missing:
        raise WadError(f"S_START/S_END is missing: {', '.join(sorted(missing))}")
    return [compose_patch(wad, name) for name in sorted(required_names)]


def compose_patch(wad: Wad, name: str) -> Sprite:
    """The pixels of a single patch, and which of them it has."""
    data = wad.bytes(wad.first(name))
    width, height, left_offset, top_offset = struct.unpack("<hhhh", checked_slice(data, 0, 8, f"patch {name} header"))
    _, _, columns = decode_patch(data, name)
    pixels = bytearray(width * height)
    opaque = bytearray(width * height)
    for x, posts in enumerate(columns):
        for top, values in posts:
            for row, value in enumerate(values):
                offset = (top + row) * width + x
                pixels[offset] = value
                opaque[offset] = 1
    return Sprite(name, width, height, left_offset, top_offset, bytes(pixels), bytes(opaque))


def compile_pictures(wad: Wad, names: Sequence[str]) -> list[Sprite]:
    """The artwork that is drawn in front of the view; what the WAD lacks is empty."""
    present = {lump.name for lump in wad.lumps}
    return [compose_patch(wad, name) if name in present else Sprite(name, 0, 0, 0, 0, b"", b"") for name in names]


def read_flat_order(wad: Wad) -> list[str]:
    """Return original flat indices between F_START and F_END, excluding markers."""
    start = next((index for index, lump in enumerate(wad.lumps) if lump.name == "F_START"), None)
    end = next((index for index, lump in enumerate(wad.lumps) if lump.name == "F_END"), None)
    if start is None and end is None:
        # Early synthetic fixtures predate flat animation and have no namespace
        # markers. They contain no animated names, so no ordering is needed.
        return []
    if start is None or end is None or end < start:
        raise WadError("flat namespace requires ordered F_START/F_END markers")
    return [lump.name for lump in wad.lumps[start + 1 : end]]


def select_animation_groups(
    required_names: set[str],
    ordered_names: Sequence[str],
    definitions: Sequence[tuple[str, str]],
    label: str,
) -> list[AnimationGroup]:
    """Mirror P_InitPicAnims, retaining only groups referenced by this map."""
    original_indices = {}
    for index, name in enumerate(ordered_names):
        original_indices.setdefault(name, index)
    selected = []
    for start_name, end_name in definitions:
        if start_name not in original_indices:
            continue
        if end_name not in original_indices:
            raise WadError(f"{label} animation {start_name} has no end frame {end_name}")
        basepic = original_indices[start_name]
        picnum = original_indices[end_name]
        count = picnum - basepic + 1
        if count < 2:
            raise WadError(f"{label} animation {start_name}..{end_name} has fewer than two frames")
        names = tuple(ordered_names[basepic : picnum + 1])
        if required_names.isdisjoint(names):
            continue
        selected.append(AnimationGroup(basepic, names))
    return selected


def animation_tables(
    asset_names: Sequence[str],
    ordered_names: Sequence[str],
    generated_indices: dict[str, int],
    groups: Sequence[AnimationGroup],
) -> tuple[list[int], list[int], list[int], list[int], list[int]]:
    """Build per-asset phase metadata and flattened generated frame indices."""
    original_indices = {}
    for index, name in enumerate(ordered_names):
        original_indices.setdefault(name, index)
    offsets = [0] * len(asset_names)
    originals = [original_indices.get(name, 0) for name in asset_names]
    counts = [0] * len(asset_names)
    speeds = [0] * len(asset_names)
    frames = []
    for group in groups:
        offset = len(frames)
        frames.extend(generated_indices[name] for name in group.names)
        for relative, name in enumerate(group.names):
            index = generated_indices[name]
            offsets[index] = offset
            originals[index] = group.basepic + relative
            counts[index] = len(group.names)
            speeds[index] = group.speed
    return offsets, originals, counts, speeds, frames


def pack_texture_pixels(pixels: bytes) -> list[int]:
    """Pack eight adjacent palette bytes into each little-endian uint64 word."""
    return [
        int.from_bytes(pixels[start : start + 8], "little")
        for start in range(0, len(pixels), 8)
    ]


def pack_flat(pixels: bytes) -> list[int]:
    """Validate and pack one original 64x64 flat without losing source bytes."""
    if len(pixels) != 64 * 64:
        raise ValueError(f"flat has {len(pixels)} bytes, expected 4096")
    return pack_texture_pixels(pixels)


def pack_texture_opacity(opaque: bytes) -> list[int]:
    """Pack 64 opacity bits per uint64, padding only the texture's last word."""
    if any(value not in (0, 1) for value in opaque):
        raise ValueError("texture opacity must contain only zero or one")
    return [
        sum(value << bit for bit, value in enumerate(opaque[start : start + 64]))
        for start in range(0, len(opaque), 64)
    ]


def check_range(name: str, values: Sequence[int], silq_type: str) -> None:
    """Silq would take the low bits of a number that does not fit."""
    kind, bits = re.fullmatch(r"(u?int)\[(\d+)\]", silq_type).groups()
    least = 0 if kind == "uint" else -(1 << int(bits) - 1)
    if values and not least <= min(values) <= max(values) < least + (1 << int(bits)):
        raise WadError(f"{name} has numbers from {min(values)} to {max(values)}, which do not fit {silq_type}")


def silq_array_function(name: str, values: Sequence[int], silq_type: str) -> str:
    check_range(name, values, silq_type)
    lines = [f"def {name}():!{silq_type}[] {{"]
    if not values:
        lines.append(f"\treturn []:!{silq_type}[];")
    else:
        lines.append("\treturn ([")
        for start in range(0, len(values), 16):
            chunk = ",".join(str(value) for value in values[start : start + 16])
            lines.append(f"\t\t{chunk},")
        lines.append(f"\t]:!{silq_type}[]);")
    lines.append("}")
    return "\n".join(lines)


def silq_array(name: str, values: Sequence[int], silq_type: str) -> str:
    """Emit a global classical array, avoiding reconstruction at every lookup."""
    check_range(name, values, silq_type)
    if not values:
        return f"{name}:=[]:!{silq_type}[];"
    lines = [f"{name}:=(["]
    for start in range(0, len(values), 16):
        chunk = ",".join(str(value) for value in values[start : start + 16])
        lines.append(f"\t{chunk},")
    lines.append(f"]:!{silq_type}[]);")
    return "\n".join(lines)


def scalar(name: str, value: int, silq_type: str = "!ℕ") -> str:
    literal = str(value) if silq_type in ("!ℕ", "!ℤ") else f"({value}:{silq_type})"
    return f"def {name}():{silq_type} ⇒ {literal};"


def tangent_angle_table() -> list[int]:
    """Reproduce Doom's 2,049-entry tantoangle table without copying data.

    The original table was generated with a single-precision intermediate for
    atan(slope)/(2*pi), followed by multiplication by 2^32 and truncation.
    """
    values = []
    for index in range(2049):
        ratio = math.atan(index / 2048) / (3.141592657 * 2)
        ratio = struct.unpack("<f", struct.pack("<f", ratio))[0]
        values.append(int(0x100000000 * ratio))
    return values


def frame_tables(
    wad: Wad, wanted: Sequence[tuple[str, str]],
) -> tuple[list[tuple[str, str]], list[Sprite], list[tuple[str, str, list[int]]]]:
    """Artwork for the wanted (sprite, frame) pairs that the WAD has."""
    order = read_sprite_order(wad)
    found = []
    resolved = []
    for prefix, letter in wanted:
        frame = resolve_sprite_frame(order, prefix, letter)
        if frame is not None:
            found.append((prefix, letter))
            resolved.append(frame)
    sprites = compile_sprites(wad, {name for frame in resolved for name in frame.names})
    number = {sprite.name: index for index, sprite in enumerate(sprites)}
    return found, sprites, [
        ("assetFrameRotates", "uint[8]", [int(frame.rotating) for frame in resolved]),
        ("assetFrameSprite", "uint[16]", [number[name] for frame in resolved for name in frame.names]),
        ("assetFrameFlip", "uint[8]", [int(flip) for frame in resolved for flip in frame.flips]),
    ]


def packed_images(kind: str, images: Sequence[Texture | Sprite]) -> tuple[list[tuple[str, str, list[int]]], dict]:
    """Pixel and opacity tables of textures, sprites or pictures, one after the other."""
    offsets, words, opaque_offsets, opaque_words = [], [], [], []
    for image in images:
        offsets.append(len(words))
        words.extend(pack_texture_pixels(image.pixels))
        opaque_offsets.append(len(opaque_words))
        opaque_words.extend(pack_texture_opacity(image.opaque))
    return [
        (f"asset{kind}Width", "int[32]", [image.width for image in images]),
        (f"asset{kind}Height", "int[32]", [image.height for image in images]),
        (f"asset{kind}PackedOffset", "int[32]", offsets),
        (f"asset{kind}Packed", "uint[64]", words),
        (f"asset{kind}OpaqueOffset", "int[32]", opaque_offsets),
        (f"asset{kind}OpaquePacked", "uint[64]", opaque_words),
    ], {
        "pixels": sum(len(image.pixels) for image in images),
        "packed_words": len(words),
        "opacity_packed_words": len(opaque_words),
    }


def mesh_tables(levels: Sequence[Level]) -> tuple[list[tuple[str, int]], list[tuple[str, str, list[int]]], list[dict]]:
    """The triangle meshes of the maps, one after the other: loop bounds, tables, statistics."""
    line_stride = dict(level_scalars(levels))["assetLineStride"]
    sector_stride = dict(level_scalars(levels))["assetSectorStride"]
    first, count, x, y, links, sides, offsets, lengths, sectors = ([] for _ in range(9))
    statistics = []
    for number, level in enumerate(levels):
        try:
            mesh = build_map_mesh(level.vertices, [
                (
                    line.v1, line.v2,
                    *(None if (side := level.side(index, which)) is None else side.sector for which in (0, 1)),
                )
                for index, line in enumerate(level.lines)
            ])
        except MeshError as error:
            raise WadError(f"{level.marker}: {error}") from error
        # Loop bounds for one ray: sampled from every triangle, then doubled.  A ray
        # that needs more simply stops early and leaves the far rows undrawn.
        one_sided = [level.side(line, 1 - which) is None for line, which in mesh.sides]
        steps, crossed = longest_walk(mesh, one_sided)
        base = len(sectors)
        first.append(base)
        count.append(mesh.count)
        x += mesh.x
        y += mesh.y
        links += [
            4 * MESH_NONE if other == MESH_NONE else 4 * (base + other) + edge
            for other, edge in zip(mesh.neighbor, mesh.neighbor_edge)
        ]
        names = [2 * (line_stride * number + line) + which for line, which in mesh.sides]
        sides += [-1 if side == MESH_NONE else names[side] for side in mesh.edge_side]
        offsets += mesh.edge_offset
        lengths += mesh.edge_length
        sectors += [sector_stride * number + sector for sector in mesh.sector]
        statistics.append({
            **mesh.stats, "ray_steps": min(mesh.count, 2 * steps + 16),
            "ray_sides": min(len(mesh.sides), 2 * crossed + 8),
        })
    if len(sectors) >= MESH_NONE:
        raise WadError("the maps have too many triangles for 16-bit numbers")
    return [
        ("assetTriangleLimit", max(count)),
        ("assetRaySteps", max(each["ray_steps"] for each in statistics)),
        ("assetRaySides", max(each["ray_sides"] for each in statistics)),
    ], [
        ("assetMapTriangleFirst", "int[32]", first),
        ("assetMapTriangles", "int[32]", count),
        ("assetTriX", "int[32]", x),
        ("assetTriY", "int[32]", y),
        ("assetTriLink", "int[32]", links),
        ("assetTriEdgeSide", "int[32]", sides),
        ("assetTriEdgeOffset", "int[32]", offsets),
        ("assetTriEdgeLength", "int[32]", lengths),
        ("assetTriSector", "uint[16]", sectors),
    ], statistics


def emit_assets(wad: Wad, markers: str | Sequence[str], every_song: bool = False) -> tuple[str, dict]:
    """The generated module for one or more maps, and its manifest.

    It has the songs that belong to the maps, or every song of the WAD.
    """
    markers = [markers] if isinstance(markers, str) else list(markers)
    levels = [Level(wad, marker) for marker in markers]
    palette = wad.bytes(wad.first("PLAYPAL"))
    if len(palette) < 768:
        raise WadError("PLAYPAL does not contain a complete first palette")
    # The palettes for pain, items and the radiation suit follow the first one.
    palettes = [palette[768 * number : 768 * (number + 1)] for number in range(PALETTES)]
    palettes = [each if len(each) == 768 else palettes[0] for each in palettes]
    colormap = wad.bytes(wad.first("COLORMAP"))
    if len(colormap) < 32 * 256 or len(colormap) % 256:
        raise WadError("COLORMAP has fewer than 32 maps or a partial one")

    all_sectors = [sector for level in levels for sector in level.sectors]
    required_flats = {name for sector in all_sectors for name in (sector.floor_flat, sector.ceiling_flat)}
    episode = int(markers[0][1])
    if not 1 <= episode <= 4 or any(int(marker[1]) != episode for marker in markers):
        raise WadError("the maps have to be of one episode, 1 to 4")
    numbers = [int(marker[3]) for marker in markers]
    has_sky = "F_SKY1" in required_flats
    skies = {f"SKY{marker[1]}" for marker in markers} if has_sky else set()
    required_textures = skies.union(*(level.texture_names() for level in levels))
    texture_order = read_texture_order(wad)
    texture_animations = select_animation_groups(required_textures, texture_order, TEXTURE_ANIMATIONS, "texture")
    for group in texture_animations:
        required_textures.update(group.names)
    textures = compile_textures(wad, required_textures)
    texture_indices = {texture.name: index for index, texture in enumerate(textures)}

    flat_order = read_flat_order(wad)
    ending, after_ending = doom_screens.ENDINGS[episode]
    if levels[0].retail and episode == 1:
        after_ending = "CREDIT"
    required_flats.update({ending, doom_screens.BORDER_FLAT} & set(flat_order))
    flat_animations = select_animation_groups(required_flats, flat_order, FLAT_ANIMATIONS, "flat")
    for group in flat_animations:
        required_flats.update(group.names)
    flats = compile_flats(wad, required_flats)
    flat_indices = {flat.name: index for index, flat in enumerate(flats)}

    ray_bounds, meshes, mesh_statistics = mesh_tables(levels)
    wanted_frames = frames(levels)
    embedded_frames, sprites, sprite_frames = frame_tables(wad, wanted_frames)
    texture_images, texture_sizes = packed_images("Texture", textures)
    sprite_images, sprite_sizes = packed_images("Sprite", sprites)
    pictures = compile_pictures(wad, doom_screens.pictures(episode))
    picture_images, picture_sizes = packed_images("Picture", pictures)
    picture_numbers = {picture.name: number for number, picture in enumerate(pictures)}
    demo_tables, demos = screens.demo_tables(wad, episode, numbers)
    wanted_sounds = sounds.audible(
        set().union(*(level.object_types() for level in levels)), set().union(*(level.weapons() for level in levels))
    )
    embedded_sounds = sounds.compile_sounds(wad, wanted_sounds)
    every_lump = {name for names in music.SONGS for name in names}
    songs = music.compile_songs(wad, every_lump if every_song else music.song_lumps(episode, numbers))
    texture_animation = animation_tables(
        [texture.name for texture in textures], texture_order, texture_indices, texture_animations
    )
    flat_animation = animation_tables([flat.name for flat in flats], flat_order, flat_indices, flat_animations)

    header = f"""// Generated by tools/embed_wad.py; do not edit.
// Source: {wad.source}
// SHA-256: {wad.sha256}
// Maps: {", ".join(markers)}; original WAD bytes: {len(wad.data)}
// This module contains typed assets, not executable host I/O.
"""
    parts = [
        header,
        scalar("assetWadSize", len(wad.data)),
        *(scalar(name, value) for name, value in level_scalars(levels)),
        *(scalar(name, value) for name, value in ray_bounds),
        scalar("assetTextureCount", len(textures)),
        scalar("assetFlatCount", len(flats)),
        scalar("assetFrameCount", len(embedded_frames)),
        scalar("assetSpriteCount", len(sprites)),
        scalar("assetColormapCount", len(colormap) // 256),
        scalar("assetHasSky", int(has_sky)),
        scalar("assetHasTextureAnimation", int(bool(texture_animations))),
        scalar("assetHasFlatAnimation", int(bool(flat_animations))),
        # What the original finds under texture number 0, its "no texture".
        scalar("assetNoTextureHeight", compile_textures(wad, {texture_order[0]})[0].height),
        "\n".join(f"{name}:={value}:!int[32];" for name, value in info_constants()),
        "\n".join(f"PIC_{name}:={number}:!int[32];" for name, number in picture_numbers.items()),
        "\n".join(f"{name}:={value}:!int[32];" for name, value in screens.constants(episode)),
        "\n".join(f"{name}:={value}:!int[32];" for name, value in (
            # The pictures and flats around the levels that depend on the episode.
            ("PIC_LEVELS", picture_numbers[f"WILV{episode - 1}0"]),
            ("PIC_BETWEEN", picture_numbers[f"WIMAP{episode - 1}" if episode < 4 else "INTERPIC"]),
            ("PIC_ENDING", picture_numbers[after_ending]),
            ("FLAT_ENDING", flat_indices.get(ending, MESH_NONE)),
            ("FLAT_BORDER", flat_indices.get(doom_screens.BORDER_FLAT, MESH_NONE)),
        )),
        scalar("assetMotionCount", len(doom_screens.ANIMATIONS.get(episode, ()))),
        scalar("assetSongBurst", max(1, *map(music.longest_burst, songs))),
    ]
    tables = [
        *level_tables(levels, texture_indices, flat_indices),
        *meshes,
        *info_tables(embedded_frames),
        *sprite_frames,
        *texture_images,
        ("assetTextureAnimationOffset", "uint[32]", texture_animation[0]),
        ("assetTextureAnimationIndex", "uint[32]", texture_animation[1]),
        ("assetTextureAnimationCount", "uint[32]", texture_animation[2]),
        ("assetTextureAnimationSpeed", "uint[32]", texture_animation[3]),
        ("assetTextureAnimationFrames", "uint[16]", texture_animation[4]),
        *sprite_images,
        ("assetSpriteLeftOffset", "int[32]", [sprite.left_offset for sprite in sprites]),
        ("assetSpriteTopOffset", "int[32]", [sprite.top_offset for sprite in sprites]),
        *picture_images,
        ("assetPictureLeftOffset", "int[32]", [picture.left_offset for picture in pictures]),
        ("assetPictureTopOffset", "int[32]", [picture.top_offset for picture in pictures]),
        *screens.text_tables([text for _, text in (*doom_info.MESSAGES, *doom_screens.texts(episode))]),
        *screens.menu_tables(picture_numbers, levels[0].retail),
        *screens.intermission_tables(episode, numbers, picture_numbers),
        *demo_tables,
        *sounds.sound_tables(embedded_sounds),
        *music.music_tables(wad, songs),
        ("assetFlatPacked", "uint[64]", [word for flat in flats for word in pack_flat(flat.pixels)]),
        ("assetFlatIsSky", "uint[8]", [int(flat.name == "F_SKY1") for flat in flats]),
        ("assetFlatAnimationOffset", "uint[32]", flat_animation[0]),
        ("assetFlatAnimationIndex", "uint[32]", flat_animation[1]),
        ("assetFlatAnimationCount", "uint[32]", flat_animation[2]),
        ("assetFlatAnimationSpeed", "uint[32]", flat_animation[3]),
        ("assetFlatAnimationFrames", "uint[16]", flat_animation[4]),
        ("assetPalettes", "uint[8]", [value for each in palettes for value in each]),
        ("assetGrayscales", "uint[8]", [value for each in palettes for value in grayscale_palette(each)]),
        ("assetColormap", "uint[8]", list(colormap)),
        ("assetFineSine", "int[32]", fine_sine()),
        ("assetSlopeAngle", "int[32]", tangent_angle_table()),
        # zlight: how many colormap steps a flat brightens by distance / 16.
        ("assetPlaneLight", "uint[8]", [80 // (step + 1) for step in range(128)]),
    ]
    parts.extend(silq_array(name, values, silq_type) for name, silq_type, values in tables)

    def animations(groups: Sequence[AnimationGroup]) -> list[dict]:
        return [
            {
                "start": group.names[0], "end": group.names[-1], "basepic": group.basepic,
                "numpics": len(group.names), "speed": group.speed, "frames": list(group.names),
            }
            for group in groups
        ]

    metadata = {
        "format": 15,
        "source": wad.source,
        "sha256": wad.sha256,
        "wad_size": len(wad.data),
        "game": "retail" if levels[0].retail else "shareware" if levels[0].shareware else "registered",
        "maps": [
            {
                "name": level.marker, "vertices": len(level.vertices), "linedefs": len(level.lines),
                "sidedefs": len(level.sides), "sectors": len(level.sectors), "nodes": len(level.nodes),
                "node_depth": level.node_depth(), "blockmap": [level.block_width, level.block_height],
                "things": len(level.spawns), "thing_limit": level.thing_limit(),
                "object_types": sorted(level.object_types()), "mesh": mesh,
            }
            for level, mesh in zip(levels, mesh_statistics)
        ],
        "frames": len(embedded_frames),
        "missing_frames": ["".join(frame) for frame in wanted_frames if frame not in embedded_frames],
        "sprites": len(sprites),
        "sprite_names": [sprite.name for sprite in sprites],
        **{f"sprite_{key}": value for key, value in sprite_sizes.items()},
        "demos": [len(demo.commands) if demo.map >= 0 else None for demo in demos],
        "songs": [names[0] for names, song in zip(music.SONGS, songs) if song],
        "song_events": sum(map(len, songs)),
        "sounds": sum(bool(sound.samples) for sound in embedded_sounds),
        "sound_samples": sum(len(sound.samples) for sound in embedded_sounds),
        "missing_sounds": sorted(sound.name for sound in embedded_sounds if sound.name in wanted_sounds and not sound.samples),
        "pictures": len(pictures),
        "missing_pictures": [picture.name for picture in pictures if not picture.width],
        **{f"picture_{key}": value for key, value in picture_sizes.items()},
        "textures": len(textures),
        "texture_names": [texture.name for texture in textures],
        "texture_animations": animations(texture_animations),
        **{f"texture_{key}": value for key, value in texture_sizes.items()},
        "flats": len(flats),
        "flat_names": [flat.name for flat in flats],
        "flat_animations": animations(flat_animations),
        "skies": sorted(skies),
        "packing": "8 little-endian palette bytes, or 64 opacity bits, per uint[64]",
        "colormaps": len(colormap) // 256,
    }
    return "\n\n".join(parts) + "\n", metadata


def emit_raw(wad: Wad, chunk_size: int) -> str:
    if chunk_size < 16 or chunk_size > 4096 or chunk_size & (chunk_size - 1):
        raise WadError("raw chunk size must be a power of two from 16 through 4096")
    chunks = [wad.data[start : start + chunk_size] for start in range(0, len(wad.data), chunk_size)]
    parts = [
        f"""// Generated whole-WAD embedding; do not edit.
// Source: {wad.source}
// SHA-256: {wad.sha256}
// Bytes are chunked to avoid a single multi-million-element Silq literal.
""",
        scalar("rawWadSize", len(wad.data)),
        scalar("rawWadChunkSize", chunk_size),
        scalar("rawWadChunkCount", len(chunks)),
    ]
    for index, chunk in enumerate(chunks):
        parts.append(silq_array_function(f"rawWadChunk{index}", list(chunk), "uint[8]"))
    dispatch = ["def rawWadChunk(index:!ℕ):!uint[8][] {"]
    for index in range(len(chunks)):
        dispatch.append(f"\tif index={index} {{ return rawWadChunk{index}(); }}")
    dispatch.extend(("\tassert(false);", "\treturn [];"))
    dispatch.append("}")
    parts.append("\n".join(dispatch))
    parts.append("""def rawWadByte(index:!ℕ):!uint[8] {
	assert(index<rawWadSize());
	return rawWadChunk(index div rawWadChunkSize())[index%rawWadChunkSize()];
}""")
    return "\n\n".join(parts) + "\n"


def write_if_changed(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wad", type=Path, help="input doom1.wad (or another Doom-format IWAD/PWAD)")
    parser.add_argument("--output", type=Path, default=Path("generated/doom1_assets.slq"))
    parser.add_argument("--map", default="E1M1", help="map marker (default: E1M1)")
    parser.add_argument("--episode", type=int, choices=range(1, 10), help="embed every map of an episode instead")
    parser.add_argument("--raw-output", type=Path, help="also emit the complete WAD as chunked Silq bytes")
    parser.add_argument("--raw-chunk-size", type=int, default=256)
    args = parser.parse_args(argv)
    if not MAP_MARKER.fullmatch(args.map.upper()):
        parser.error("--map must look like E1M1")
    try:
        data = args.wad.read_bytes()
        wad = Wad(data, str(args.wad))
        markers = [args.map.upper()]
        if args.episode:
            present = {lump.name for lump in wad.lumps}
            markers = [marker for map_ in range(1, 10) if (marker := f"E{args.episode}M{map_}") in present]
            if not markers:
                raise WadError(f"the WAD has no maps of episode {args.episode}")
        source, metadata = emit_assets(wad, markers)
        write_if_changed(args.output, source)
        manifest = args.output.with_suffix(".json")
        write_if_changed(manifest, json.dumps(metadata, indent=2, sort_keys=True) + "\n")
        if args.raw_output:
            write_if_changed(args.raw_output, emit_raw(wad, args.raw_chunk_size))
    except (OSError, UnicodeError, struct.error, WadError) as error:
        print(f"embed_wad: {error}", file=sys.stderr)
        return 2
    print(
        f"embedded {', '.join(markers)}: {metadata['textures']} textures, {metadata['flats']} flats, "
        f"{metadata['sprites']} sprites, SHA-256 {metadata['sha256']}"
    )
    if args.raw_output:
        print(f"embedded {len(data)} raw WAD bytes in chunks of {args.raw_chunk_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
