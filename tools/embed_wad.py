#!/usr/bin/env python3
"""Compile Doom WAD data into deterministic, typed Silq source.

The default asset mode is the path used by the Silq game-step kernel. Optional
raw mode additionally embeds every original WAD byte in separately generated
chunks. No third-party Python packages are required.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

try:
    from tools.map_mesh import MeshError, NONE as MESH_NONE, build_map_mesh, longest_walk
except ModuleNotFoundError:  # run as a script: tools/ itself is on the path
    from map_mesh import MeshError, NONE as MESH_NONE, build_map_mesh, longest_walk

ANGLE_BITS = 10
ANGLE_COUNT = 1 << ANGLE_BITS
FIXED_ONE = 1 << 16
MAP_LUMPS = (
    "THINGS", "LINEDEFS", "SIDEDEFS", "VERTEXES", "SEGS",
    "SSECTORS", "NODES", "SECTORS", "REJECT", "BLOCKMAP",
)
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
# doomednum, spawn sprite prefix/frame, fullbright, mobj height, spawn-ceiling.
# Derived from Doom's states[] and mobjinfo[]. The complete initial spawn mapping
# is kept; both rotation-zero and eight-way spawn frames are embedded.
_THING_SPRITE_DATA = """
3004 POSS A 0 56 0
9 SPOS A 0 56 0
64 VILE A 0 56 0
66 SKEL A 0 56 0
67 FATT A 0 64 0
65 CPOS A 0 56 0
3001 TROO A 0 56 0
3002 SARG A 0 56 0
58 SARG A 0 56 0
3005 HEAD A 0 56 0
3003 BOSS A 0 64 0
69 BOS2 A 0 64 0
3006 SKUL A 1 56 0
7 SPID A 0 100 0
68 BSPI A 0 64 0
16 CYBR A 0 110 0
71 PAIN A 0 56 0
84 SSWV A 0 56 0
72 KEEN A 0 72 1
88 BBRN A 0 16 0
89 SSWV A 0 32 0
87 TROO A 0 32 0
2035 BAR1 A 0 42 0
14 TROO A 0 16 0
2018 ARM1 A 0 16 0
2019 ARM2 A 0 16 0
2014 BON1 A 0 16 0
2015 BON2 A 0 16 0
5 BKEY A 0 16 0
13 RKEY A 0 16 0
6 YKEY A 0 16 0
39 YSKU A 0 16 0
38 RSKU A 0 16 0
40 BSKU A 0 16 0
2011 STIM A 0 16 0
2012 MEDI A 0 16 0
2013 SOUL A 1 16 0
2022 PINV A 1 16 0
2023 PSTR A 1 16 0
2024 PINS A 1 16 0
2025 SUIT A 1 16 0
2026 PMAP A 1 16 0
2045 PVIS A 1 16 0
83 MEGA A 1 16 0
2007 CLIP A 0 16 0
2048 AMMO A 0 16 0
2010 ROCK A 0 16 0
2046 BROK A 0 16 0
2047 CELL A 0 16 0
17 CELP A 0 16 0
2008 SHEL A 0 16 0
2049 SBOX A 0 16 0
8 BPAK A 0 16 0
2006 BFUG A 0 16 0
2002 MGUN A 0 16 0
2005 CSAW A 0 16 0
2003 LAUN A 0 16 0
2004 PLAS A 0 16 0
2001 SHOT A 0 16 0
82 SGN2 A 0 16 0
85 TLMP A 1 16 0
86 TLP2 A 1 16 0
2028 COLU A 1 16 0
30 COL1 A 0 16 0
31 COL2 A 0 16 0
32 COL3 A 0 16 0
33 COL4 A 0 16 0
37 COL6 A 0 16 0
36 COL5 A 0 16 0
41 CEYE A 1 16 0
42 FSKU A 1 16 0
43 TRE1 A 0 16 0
44 TBLU A 1 16 0
45 TGRN A 1 16 0
46 TRED A 1 16 0
55 SMBT A 1 16 0
56 SMGT A 1 16 0
57 SMRT A 1 16 0
47 SMIT A 0 16 0
48 ELEC A 0 16 0
34 CAND A 1 16 0
35 CBRA A 1 16 0
49 GOR1 A 0 68 1
50 GOR2 A 0 84 1
51 GOR3 A 0 84 1
52 GOR4 A 0 68 1
53 GOR5 A 0 52 1
59 GOR2 A 0 84 1
60 GOR4 A 0 68 1
61 GOR3 A 0 52 1
62 GOR5 A 0 52 1
63 GOR1 A 0 68 1
22 HEAD L 0 16 0
15 PLAY N 0 16 0
18 POSS L 0 16 0
21 SARG N 0 16 0
23 SKUL K 0 16 0
20 TROO M 0 16 0
19 SPOS L 0 16 0
10 PLAY W 0 16 0
12 PLAY W 0 16 0
28 POL2 A 0 16 0
24 POL5 A 0 16 0
27 POL4 A 0 16 0
29 POL3 A 1 16 0
25 POL1 A 0 16 0
26 POL6 A 0 16 0
54 TRE2 A 0 16 0
70 FCAN A 1 16 0
73 HDB1 A 0 88 1
74 HDB2 A 0 88 1
75 HDB3 A 0 64 1
76 HDB4 A 0 64 1
77 HDB5 A 0 64 1
78 HDB6 A 0 64 1
79 POB1 A 0 16 0
80 POB2 A 0 16 0
"""
THING_SPRITES = {
    int(number): (prefix, frame, int(fullbright), int(height), int(ceiling))
    for number, prefix, frame, fullbright, height, ceiling in (
        line.split() for line in _THING_SPRITE_DATA.splitlines() if line.strip()
    )
}


class WadError(ValueError):
    """Raised for malformed or unsupported WAD input."""


@dataclass(frozen=True)
class Lump:
    name: str
    offset: int
    size: int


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


class Wad:
    def __init__(self, data: bytes, source: str):
        self.data = data
        self.source = source
        self.sha256 = hashlib.sha256(data).hexdigest()
        if len(data) < 12:
            raise WadError("WAD is shorter than its 12-byte header")
        if data[:4] not in (b"IWAD", b"PWAD"):
            raise WadError("expected IWAD or PWAD magic")
        count, directory_offset = struct.unpack_from("<II", data, 4)
        directory_size = count * 16
        if directory_offset > len(data) or directory_size > len(data) - directory_offset:
            raise WadError("lump directory lies outside the file")
        lumps = []
        for index in range(count):
            offset, size, raw_name = struct.unpack_from("<II8s", data, directory_offset + index * 16)
            if offset > len(data) or size > len(data) - offset:
                raise WadError(f"lump {index} lies outside the file")
            name = raw_name.split(b"\0", 1)[0].decode("ascii", "strict").upper()
            lumps.append(Lump(name, offset, size))
        self.lumps = tuple(lumps)

    def bytes(self, lump: Lump) -> bytes:
        return self.data[lump.offset : lump.offset + lump.size]

    def first(self, name: str) -> Lump:
        for lump in self.lumps:
            if lump.name == name:
                return lump
        raise WadError(f"required lump {name} is missing")

    def map(self, marker: str) -> dict[str, Lump]:
        for index, lump in enumerate(self.lumps):
            if lump.name != marker:
                continue
            found: dict[str, Lump] = {}
            for candidate in self.lumps[index + 1 : index + 1 + len(MAP_LUMPS)]:
                if candidate.name in MAP_LUMPS:
                    found[candidate.name] = candidate
            missing = {"THINGS", "LINEDEFS", "SIDEDEFS", "VERTEXES", "SECTORS"} - found.keys()
            if missing:
                raise WadError(f"{marker} is missing: {', '.join(sorted(missing))}")
            return found
        raise WadError(f"map marker {marker} is missing")


def records(data: bytes, name: str, size: int, fmt: str) -> Iterable[tuple[int, ...]]:
    if len(data) % size:
        raise WadError(f"{name} has {len(data)} bytes, not a multiple of {size}")
    for offset in range(0, len(data), size):
        yield struct.unpack_from(fmt, data, offset)


def name_bytes(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("ascii", "replace").upper()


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


def checked_slice(data: bytes, offset: int, size: int, label: str) -> bytes:
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise WadError(f"{label} lies outside its lump")
    return data[offset : offset + size]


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
    """Compose original TEXTURE1/2 patch posts into flat palette-index images."""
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
        pixels = bytearray(width * height)
        opaque = bytearray(width * height)
        for origin_x, origin_y, patch_index, _, _ in patches:
            if patch_index < 0 or patch_index >= len(pnames):
                raise WadError(f"texture {name} references invalid patch {patch_index}")
            patch_name = pnames[patch_index]
            _, _, columns = decode_patch(wad.bytes(wad.first(patch_name)), patch_name)
            for patch_x, posts in enumerate(columns):
                for top, values in posts:
                    for row, value in enumerate(values):
                        x, y = origin_x + patch_x, origin_y + top + row
                        if 0 <= x < width and 0 <= y < height:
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


def doom_spawn_angle(raw_angle: int) -> int:
    """Reproduce ANG45 * (mthing->angle / 45), including C truncation."""
    angle = raw_angle - 0x10000 if raw_angle & 0x8000 else raw_angle
    octants = abs(angle) // 45
    if angle < 0:
        octants = -octants
    return (0x20000000 * octants) & 0xFFFFFFFF


def compile_sprites(wad: Wad, required_names: set[str]) -> list[Sprite]:
    """Compose required original sprite posts with independent transparency."""
    available = set(read_sprite_order(wad))
    missing = required_names - available
    if missing:
        raise WadError(f"S_START/S_END is missing: {', '.join(sorted(missing))}")
    sprites = []
    for name in sorted(required_names):
        data = wad.bytes(wad.first(name))
        width, height, left_offset, top_offset = struct.unpack("<hhhh", checked_slice(data, 0, 8, f"sprite {name} header"))
        _, _, columns = decode_patch(data, name)
        pixels = bytearray(width * height)
        opaque = bytearray(width * height)
        for x, posts in enumerate(columns):
            for top, values in posts:
                for row, value in enumerate(values):
                    offset = (top + row) * width + x
                    pixels[offset] = value
                    opaque[offset] = 1
        sprites.append(Sprite(
            name, width, height, left_offset, top_offset,
            bytes(pixels), bytes(opaque),
        ))
    return sprites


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


def silq_array_function(name: str, values: Sequence[int], silq_type: str) -> str:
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
    if not values:
        return f"{name}:=[]:!{silq_type}[];"
    lines = [f"{name}:=(["]
    for start in range(0, len(values), 16):
        chunk = ",".join(str(value) for value in values[start : start + 16])
        lines.append(f"\t{chunk},")
    lines.append(f"]:!{silq_type}[]);")
    return "\n".join(lines)


def scalar(name: str, value: int, silq_type: str = "!ℕ") -> str:
    literal = str(value) if silq_type == "!ℕ" else f"({value}:{silq_type})"
    return f"def {name}():{silq_type} ⇒ {literal};"


def trig_table(name: str, function) -> str:
    values = [round(function(2 * math.pi * index / ANGLE_COUNT) * FIXED_ONE) for index in range(ANGLE_COUNT)]
    return silq_array(name, values, "int[32]")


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


def thing_sector(
    wad: Wad, lumps: dict[str, Lump], x: int, y: int,
    linedefs: Sequence[tuple[int, ...]], sidedefs: Sequence[tuple],
    vertexes: Sequence[tuple[int, ...]], sector_count: int,
) -> int:
    """Locate a Thing's sector through the original BSP, with a geometric fallback."""
    if {"SEGS", "SSECTORS", "NODES"}.issubset(lumps):
        segs = list(records(wad.bytes(lumps["SEGS"]), "SEGS", 12, "<HHHHHH"))
        subsectors = list(records(wad.bytes(lumps["SSECTORS"]), "SSECTORS", 4, "<HH"))
        nodes = list(records(wad.bytes(lumps["NODES"]), "NODES", 28, "<hhhhhhhhhhhhHH"))
        if not subsectors:
            raise WadError("SSECTORS is empty")
        nodenum = len(nodes) - 1 if nodes else 0x8000
        while nodes and not (nodenum & 0x8000):
            if nodenum >= len(nodes):
                raise WadError("NODES contains an invalid child reference")
            node = nodes[nodenum]
            nx, ny, dx, dy = node[:4]
            if dx == 0:
                side = int(dy > 0) if x <= nx else int(dy < 0)
            elif dy == 0:
                side = int(dx < 0) if y <= ny else int(dx > 0)
            else:
                left = dy * (x - nx)
                right = (y - ny) * dx
                side = int(right >= left)
            nodenum = node[12 + side]
        subsector = nodenum & 0x7FFF
        if subsector >= len(subsectors):
            raise WadError("NODES references an invalid subsector")
        seg_index = subsectors[subsector][1]
        if seg_index >= len(segs):
            raise WadError("SSECTORS references an invalid seg")
        seg = segs[seg_index]
        if seg[3] >= len(linedefs):
            raise WadError("SEGS references an invalid linedef")
        line = linedefs[seg[3]]
        sidedef = line[5] if seg[4] == 0 else line[6]
        if sidedef == 0xFFFF or sidedef >= len(sidedefs):
            raise WadError("SEGS resolves to an invalid sidedef")
        return sidedefs[sidedef][5]

    # Small synthetic maps have no BSP. Use even/odd containment for their
    # sector polygons; an out-of-bounds Thing uses the nearest sector boundary.
    sector_segments = [[] for _ in range(sector_count)]
    for line in linedefs:
        x1, y1 = vertexes[line[0]]
        x2, y2 = vertexes[line[1]]
        for sidedef in (line[5], line[6]):
            if sidedef != 0xFFFF:
                sector_segments[sidedefs[sidedef][5]].append((x1, y1, x2, y2))
    nearest = None
    for sector, segments in enumerate(sector_segments):
        inside = False
        for x1, y1, x2, y2 in segments:
            if (y1 > y) != (y2 > y):
                crossing_x = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                if x < crossing_x:
                    inside = not inside
            segment_x, segment_y = x2 - x1, y2 - y1
            length_squared = segment_x * segment_x + segment_y * segment_y
            projection = (x - x1) * segment_x + (y - y1) * segment_y
            if length_squared and 0 < projection < length_squared:
                nearest_x = x1 + projection * segment_x / length_squared
                nearest_y = y1 + projection * segment_y / length_squared
            elif projection > 0 and length_squared:
                nearest_x, nearest_y = x2, y2
            else:
                nearest_x, nearest_y = x1, y1
            distance = (x - nearest_x) ** 2 + (y - nearest_y) ** 2
            candidate = (distance, sector)
            if nearest is None or candidate < nearest:
                nearest = candidate
        if inside:
            return sector
    if nearest is None:
        raise WadError("cannot locate a Thing without sector geometry")
    return nearest[1]


def emit_assets(wad: Wad, marker: str) -> tuple[str, dict]:
    lumps = wad.map(marker)
    things_data = wad.bytes(lumps["THINGS"])
    linedefs_data = wad.bytes(lumps["LINEDEFS"])
    sidedefs_data = wad.bytes(lumps["SIDEDEFS"])
    vertexes_data = wad.bytes(lumps["VERTEXES"])
    sectors_data = wad.bytes(lumps["SECTORS"])

    things = list(records(things_data, f"{marker}/THINGS", 10, "<hhHHH"))
    linedefs = list(records(linedefs_data, f"{marker}/LINEDEFS", 14, "<HHHHHHH"))
    sidedefs_raw = list(records(sidedefs_data, f"{marker}/SIDEDEFS", 30, "<hh8s8s8sH"))
    vertexes = list(records(vertexes_data, f"{marker}/VERTEXES", 4, "<hh"))
    sectors_raw = list(records(sectors_data, f"{marker}/SECTORS", 26, "<hh8s8sHHH"))
    palette = wad.bytes(wad.first("PLAYPAL"))
    if len(palette) < 768:
        raise WadError("PLAYPAL does not contain a complete first palette")
    colormap = wad.bytes(wad.first("COLORMAP"))
    if not colormap or len(colormap) % 256:
        raise WadError("COLORMAP is empty or has a partial 256-byte map")

    starts = [thing for thing in things if thing[3] == 1]
    if not starts:
        raise WadError(f"{marker} has no player-one start")
    player_x, player_y, player_angle, _, _ = starts[0]

    sidedefs = []
    for xoff, yoff, upper, lower, middle, sector in sidedefs_raw:
        if sector >= len(sectors_raw):
            raise WadError(f"{marker}/SIDEDEFS references invalid sector {sector}")
        sidedefs.append((
            xoff, yoff, name_bytes(upper), name_bytes(lower),
            name_bytes(middle), sector,
        ))

    wall_records = []
    portal_records = []
    two_sided_linedefs = 0
    for v1, v2, flags, special, tag, right, left in linedefs:
        if v1 >= len(vertexes) or v2 >= len(vertexes):
            raise WadError(f"{marker}/LINEDEFS contains an invalid vertex reference")
        x1, y1 = vertexes[v1]
        x2, y2 = vertexes[v2]
        length = round(math.hypot(x2 - x1, y2 - y1))
        if left != 0xFFFF:
            if right == 0xFFFF or right >= len(sidedefs) or left >= len(sidedefs):
                raise WadError(f"{marker}/LINEDEFS contains an invalid portal sidedef reference")
            two_sided_linedefs += 1
            for front, back, from_right in ((right, left, 1), (left, right, 0)):
                xoff, yoff, upper, lower, middle, front_sector = sidedefs[front]
                back_sector = sidedefs[back][5]
                portal_records.append((
                    x1, y1, x2, y2, length, front_sector, back_sector,
                    upper, lower, middle, xoff, yoff, flags, from_right,
                ))
            continue
        if right == 0xFFFF:
            continue
        if right >= len(sidedefs):
            raise WadError(f"{marker}/LINEDEFS contains an invalid sidedef reference")
        xoff, yoff, upper, lower, middle, sector = sidedefs[right]
        wall_records.append((x1, y1, x2, y2, middle, sector, xoff, yoff, flags))

    if not wall_records:
        raise WadError(f"{marker} has no renderable one-sided linedefs")
    required_textures = {wall[4] for wall in wall_records}
    for portal in portal_records:
        required_textures.update(name for name in portal[7:10] if name != "-")
    sky_sectors = [
        sector for sector in sectors_raw
        if name_bytes(sector[2]) == "F_SKY1" or name_bytes(sector[3]) == "F_SKY1"
    ]
    sky_texture_name = None
    if sky_sectors:
        episode = int(marker[1]) if MAP_MARKER.fullmatch(marker) else 1
        sky_texture_name = f"SKY{episode}"
        required_textures.add(sky_texture_name)
    texture_order = read_texture_order(wad)
    texture_animations = select_animation_groups(
        required_textures, texture_order, TEXTURE_ANIMATIONS, "texture"
    )
    for group in texture_animations:
        required_textures.update(group.names)
    textures = compile_textures(wad, required_textures)
    texture_indices = {texture.name: index for index, texture in enumerate(textures)}
    walls = [
        (
            x1, y1, x2, y2, texture_indices[middle], sector,
            round(math.hypot(x2 - x1, y2 - y1)), xoff, yoff, flags,
        )
        for x1, y1, x2, y2, middle, sector, xoff, yoff, flags in wall_records
    ]
    portals = [
        (
            x1, y1, x2, y2, length, front_sector, back_sector,
            texture_indices.get(upper, 0), texture_indices.get(lower, 0),
            texture_indices.get(middle, 0), int(middle != "-"),
            xoff, yoff, flags, from_right,
        )
        for x1, y1, x2, y2, length, front_sector, back_sector, upper, lower, middle, xoff, yoff, flags, from_right in portal_records
    ]

    # The triangle mesh carries the same geometry for the ray-walking renderer
    # and for movement.  Its side table has one entry per sidedef in use.
    mesh_lines = [
        (
            v1, v2,
            sidedefs[right][5] if right < len(sidedefs) else None,
            sidedefs[left][5] if left < len(sidedefs) else None,
        )
        for v1, v2, _, _, _, right, left in linedefs
    ]
    try:
        mesh = build_map_mesh(vertexes, mesh_lines)
    except MeshError as error:
        raise WadError(f"{marker}: {error}") from error
    side_records = []
    for line, which in mesh.sides:
        v1, v2, flags, _, _, right, left = linedefs[line]
        xoff, yoff, upper, lower, middle, _ = sidedefs[left if which else right]
        # Doom darkens walls that run east-west and brightens north-south ones.
        contrast = 0 if vertexes[v1][1] == vertexes[v2][1] else 2 if vertexes[v1][0] == vertexes[v2][0] else 1
        side_records.append((
            texture_indices.get(upper, MESH_NONE), texture_indices.get(lower, MESH_NONE),
            texture_indices.get(middle, MESH_NONE), xoff, yoff, flags, line,
            int(mesh_lines[line][3 - which] is None), contrast,
        ))
    # Loop bounds for one ray: sampled from every triangle, then doubled.  A ray
    # that needs more simply stops early and leaves the far rows undrawn.
    walk_steps, walk_sides = longest_walk(mesh, [side[7] for side in side_records])
    ray_steps = min(mesh.count, 2 * walk_steps + 16)
    ray_sides = min(len(side_records), 2 * walk_sides + 8)

    floor_names = [name_bytes(sector[2]) for sector in sectors_raw]
    ceiling_names = [name_bytes(sector[3]) for sector in sectors_raw]
    required_flats = {*floor_names, *ceiling_names}
    flat_order = read_flat_order(wad)
    flat_animations = select_animation_groups(
        required_flats, flat_order, FLAT_ANIMATIONS, "flat"
    )
    for group in flat_animations:
        required_flats.update(group.names)
    flats = compile_flats(wad, required_flats)
    flat_indices = {flat.name: index for index, flat in enumerate(flats)}
    floors = [flat_indices[name] for name in floor_names]
    ceilings = [flat_indices[name] for name in ceiling_names]
    floor_heights = [sector[0] for sector in sectors_raw]
    ceiling_heights = [sector[1] for sector in sectors_raw]
    lights = [sector[4] for sector in sectors_raw]

    # Medium-skill, single-player initial spawn set. Spawn-state animation and
    # actor AI remain deferred; all eight spawn-frame rotations are retained.
    sprite_order = read_sprite_order(wad)
    sprite_thing_records = []
    for thing_x, thing_y, thing_angle, doomednum, thing_flags in things:
        if doomednum <= 4 or doomednum == 11:
            continue
        if (thing_flags & 16) or not (thing_flags & 2):
            continue
        spawn = THING_SPRITES.get(doomednum)
        if spawn is None:
            continue
        prefix, frame, fullbright, mobj_height, spawn_ceiling = spawn
        sprite_frame = resolve_sprite_frame(sprite_order, prefix, frame)
        if sprite_frame is None:
            continue
        sector = thing_sector(
            wad, lumps, thing_x, thing_y,
            linedefs, sidedefs, vertexes, len(sectors_raw),
        )
        thing_z = (
            ceiling_heights[sector] - mobj_height
            if spawn_ceiling else floor_heights[sector]
        )
        sprite_thing_records.append((
            thing_x, thing_y, thing_z, lights[sector], fullbright,
            doom_spawn_angle(thing_angle), sprite_frame,
        ))
    required_sprites = {
        name
        for *_, sprite_frame in sprite_thing_records
        for name in sprite_frame.names
    }
    sprites = compile_sprites(wad, required_sprites)
    sprite_indices = {sprite.name: index for index, sprite in enumerate(sprites)}
    render_things = [
        (
            x, y, z, light, fullbright, spawn_angle, int(sprite_frame.rotating),
            tuple(sprite_indices[name] for name in sprite_frame.names),
            tuple(int(flip) for flip in sprite_frame.flips),
        )
        for x, y, z, light, fullbright, spawn_angle, sprite_frame in sprite_thing_records
    ]

    angle = (player_angle * ANGLE_COUNT) // 360
    header = f"""// Generated by tools/embed_wad.py; do not edit.
// Source: {wad.source}
// SHA-256: {wad.sha256}
// Map: {marker}; original WAD bytes: {len(wad.data)}
// This module contains typed assets, not executable host I/O.
"""
    parts = [
        header,
        scalar("assetWadSize", len(wad.data)),
        scalar("assetWallCount", len(walls)),
        scalar("assetPortalCount", len(portals)),
        scalar("assetSectorCount", len(sectors_raw)),
        scalar("assetTextureCount", len(textures)),
        scalar("assetFlatCount", len(flats)),
        scalar("assetThingCount", len(render_things)),
        scalar("assetSpriteCount", len(sprites)),
        scalar("assetColormapCount", len(colormap) // 256),
        scalar("assetPlayerX", player_x, "!int[32]"),
        scalar("assetPlayerY", player_y, "!int[32]"),
        scalar("assetPlayerAngle", angle),
        scalar("assetAngleBits", ANGLE_BITS),
        scalar("assetAngleCount", ANGLE_COUNT),
        scalar("assetFixedOne", FIXED_ONE),
        scalar("assetHasSky", int(bool(sky_sectors))),
        scalar("assetSkyTexture", texture_indices.get(sky_texture_name, 0), "!uint[16]"),
        scalar("assetHasTextureAnimation", int(bool(texture_animations))),
        scalar("assetHasFlatAnimation", int(bool(flat_animations))),
    ]
    for name, index, silq_type in (
        ("X1", 0, "int[32]"), ("Y1", 1, "int[32]"),
        ("X2", 2, "int[32]"), ("Y2", 3, "int[32]"),
        ("Texture", 4, "uint[16]"), ("Sector", 5, "uint[16]"),
        ("Length", 6, "int[32]"), ("XOffset", 7, "int[32]"),
        ("YOffset", 8, "int[32]"), ("Flags", 9, "uint[16]"),
    ):
        parts.append(silq_array(f"assetWall{name}", [wall[index] for wall in walls], silq_type))
    for name, index, silq_type in (
        ("X1", 0, "int[32]"), ("Y1", 1, "int[32]"),
        ("X2", 2, "int[32]"), ("Y2", 3, "int[32]"),
        ("Length", 4, "int[32]"),
        ("UpperTexture", 7, "uint[16]"), ("LowerTexture", 8, "uint[16]"),
        ("MiddleTexture", 9, "uint[16]"), ("HasMiddle", 10, "uint[8]"),
        ("XOffset", 11, "int[32]"), ("YOffset", 12, "int[32]"),
        ("Flags", 13, "uint[16]"), ("FromRight", 14, "uint[8]"),
    ):
        parts.append(silq_array(f"assetPortal{name}", [portal[index] for portal in portals], silq_type))
    for name, values, silq_type in (
        ("FrontFloorFlat", [floors[portal[5]] for portal in portals], "uint[16]"),
        ("FrontCeilingFlat", [ceilings[portal[5]] for portal in portals], "uint[16]"),
        ("FrontFloorHeight", [floor_heights[portal[5]] for portal in portals], "int[32]"),
        ("FrontCeilingHeight", [ceiling_heights[portal[5]] for portal in portals], "int[32]"),
        ("BackFloorHeight", [floor_heights[portal[6]] for portal in portals], "int[32]"),
        ("BackCeilingHeight", [ceiling_heights[portal[6]] for portal in portals], "int[32]"),
        ("FrontLight", [lights[portal[5]] for portal in portals], "uint[16]"),
    ):
        parts.append(silq_array(f"assetPortal{name}", values, silq_type))
    for name, values, silq_type in (
        ("FloorFlat", floors, "uint[16]"),
        ("CeilingFlat", ceilings, "uint[16]"),
        ("FloorHeight", floor_heights, "int[32]"),
        ("CeilingHeight", ceiling_heights, "int[32]"),
        ("Light", lights, "uint[16]"),
    ):
        parts.append(silq_array(f"assetSector{name}", values, silq_type))
    # The renderer visits walls with a classical loop counter. Flattening the
    # sector attributes here keeps all hot-loop reads direct and explicit.
    for name, values, silq_type in (
        ("FloorFlat", floors, "uint[16]"),
        ("CeilingFlat", ceilings, "uint[16]"),
        ("FloorHeight", floor_heights, "int[32]"),
        ("CeilingHeight", ceiling_heights, "int[32]"),
        ("Light", lights, "uint[16]"),
    ):
        parts.append(silq_array(f"assetWall{name}", [values[wall[5]] for wall in walls], silq_type))
    for name, index, silq_type in (
        ("X", 0, "int[32]"), ("Y", 1, "int[32]"), ("Z", 2, "int[32]"),
        ("Light", 3, "uint[16]"), ("Fullbright", 4, "uint[8]"),
        ("Angle", 5, "uint[32]"), ("Rotating", 6, "uint[8]"),
    ):
        parts.append(silq_array(f"assetThing{name}", [thing[index] for thing in render_things], silq_type))
    parts.extend((
        silq_array(
            "assetThingRotationSprite",
            [sprite for thing in render_things for sprite in thing[7]], "uint[16]",
        ),
        silq_array(
            "assetThingRotationFlip",
            [flip for thing in render_things for flip in thing[8]], "uint[8]",
        ),
    ))
    flat_offsets = []
    flat_pixels = []
    flat_packed = []
    for flat in flats:
        flat_offsets.append(len(flat_packed))
        flat_pixels.extend(flat.pixels)
        flat_packed.extend(pack_flat(flat.pixels))
    flat_animation = animation_tables(
        [flat.name for flat in flats], flat_order, flat_indices, flat_animations
    )
    parts.extend((
        silq_array("assetFlatPackedOffset", flat_offsets, "int[32]"),
        silq_array("assetFlatPacked", flat_packed, "uint[64]"),
        silq_array("assetFlatIsSky", [int(flat.name == "F_SKY1") for flat in flats], "uint[8]"),
        silq_array("assetFlatAnimationOffset", flat_animation[0], "uint[32]"),
        silq_array("assetFlatAnimationIndex", flat_animation[1], "uint[32]"),
        silq_array("assetFlatAnimationCount", flat_animation[2], "uint[32]"),
        silq_array("assetFlatAnimationSpeed", flat_animation[3], "uint[32]"),
        silq_array("assetFlatAnimationFrames", flat_animation[4], "uint[16]"),
    ))
    texture_packed_offsets = []
    texture_packed = []
    texture_pixels = []
    texture_opaque_offsets = []
    texture_opaque_packed = []
    texture_opacity_bytes = 0
    for texture in textures:
        texture_packed_offsets.append(len(texture_packed))
        texture_packed.extend(pack_texture_pixels(texture.pixels))
        texture_pixels.extend(texture.pixels)
        texture_opaque_offsets.append(len(texture_opaque_packed))
        texture_opaque_packed.extend(pack_texture_opacity(texture.opaque))
        texture_opacity_bytes += len(texture.opaque)
    texture_animation = animation_tables(
        [texture.name for texture in textures], texture_order, texture_indices, texture_animations
    )
    sprite_packed_offsets = []
    sprite_opaque_offsets = []
    sprite_packed = []
    sprite_opaque_packed = []
    sprite_pixels = []
    sprite_opacity_bytes = 0
    for sprite in sprites:
        sprite_packed_offsets.append(len(sprite_packed))
        sprite_packed.extend(pack_texture_pixels(sprite.pixels))
        sprite_opaque_offsets.append(len(sprite_opaque_packed))
        sprite_opaque_packed.extend(pack_texture_opacity(sprite.opaque))
        sprite_pixels.extend(sprite.pixels)
        sprite_opacity_bytes += len(sprite.opaque)
    parts.extend((
        silq_array("assetTextureWidth", [texture.width for texture in textures], "int[32]"),
        silq_array("assetTextureHeight", [texture.height for texture in textures], "int[32]"),
        silq_array("assetTexturePackedOffset", texture_packed_offsets, "int[32]"),
        silq_array("assetTexturePacked", texture_packed, "uint[64]"),
        silq_array("assetTextureOpaqueOffset", texture_opaque_offsets, "int[32]"),
        silq_array("assetTextureOpaquePacked", texture_opaque_packed, "uint[64]"),
        silq_array("assetTextureAnimationOffset", texture_animation[0], "uint[32]"),
        silq_array("assetTextureAnimationIndex", texture_animation[1], "uint[32]"),
        silq_array("assetTextureAnimationCount", texture_animation[2], "uint[32]"),
        silq_array("assetTextureAnimationSpeed", texture_animation[3], "uint[32]"),
        silq_array("assetTextureAnimationFrames", texture_animation[4], "uint[16]"),
        silq_array("assetSpriteWidth", [sprite.width for sprite in sprites], "int[32]"),
        silq_array("assetSpriteHeight", [sprite.height for sprite in sprites], "int[32]"),
        silq_array("assetSpriteLeftOffset", [sprite.left_offset for sprite in sprites], "int[32]"),
        silq_array("assetSpriteTopOffset", [sprite.top_offset for sprite in sprites], "int[32]"),
        silq_array("assetSpritePackedOffset", sprite_packed_offsets, "int[32]"),
        silq_array("assetSpritePacked", sprite_packed, "uint[64]"),
        silq_array("assetSpriteOpaqueOffset", sprite_opaque_offsets, "int[32]"),
        silq_array("assetSpriteOpaquePacked", sprite_opaque_packed, "uint[64]"),
        silq_array("assetPalette0", list(palette[:768]), "uint[8]"),
        silq_array("assetGrayscale0", list(grayscale_palette(palette[:768])), "uint[8]"),
        silq_array("assetColormap", list(colormap), "uint[8]"),
        trig_table("assetSin", math.sin),
        trig_table("assetCos", math.cos),
        silq_array("assetTanToAngle", tangent_angle_table(), "uint[32]"),
    ))
    parts.extend((
        scalar("assetTriangleCount", mesh.count),
        scalar("assetSideCount", len(side_records)),
        scalar("assetRaySteps", ray_steps),
        scalar("assetRaySides", ray_sides),
        silq_array("assetTriX", mesh.x, "int[32]"),
        silq_array("assetTriY", mesh.y, "int[32]"),
        silq_array("assetTriLink", mesh.link, "uint[32]"),
        silq_array("assetTriEdgeSide", mesh.edge_side, "uint[16]"),
        silq_array("assetTriEdgeOffset", mesh.edge_offset, "int[32]"),
        silq_array("assetTriEdgeLength", mesh.edge_length, "int[32]"),
        silq_array("assetTriSector", mesh.sector, "uint[16]"),
    ))
    for index, (name, silq_type) in enumerate((
        ("Upper", "uint[16]"), ("Lower", "uint[16]"), ("Middle", "uint[16]"),
        ("XOffset", "int[32]"), ("YOffset", "int[32]"), ("Flags", "uint[16]"),
        ("Line", "uint[16]"), ("Solid", "uint[8]"), ("Contrast", "uint[8]"),
    )):
        parts.append(silq_array(f"assetSide{name}", [side[index] for side in side_records], silq_type))
    parts.extend((
        # finesine: one more quarter turn than a full circle, so cosine is the
        # same table read 2048 entries further on.
        silq_array(
            "assetFineSine",
            [round(math.sin((i + 0.5) * math.pi / 4096) * FIXED_ONE) for i in range(10240)],
            "int[32]",
        ),
        # zlight: how many colormap steps a flat brightens by distance / 16.
        silq_array("assetPlaneLight", [80 // (step + 1) for step in range(128)], "uint[8]"),
    ))
    metadata = {
        "format": 10,
        "mesh": {**mesh.stats, "ray_steps": ray_steps, "ray_sides": ray_sides},
        "source": wad.source,
        "sha256": wad.sha256,
        "wad_size": len(wad.data),
        "map": marker,
        "player_start": {"x": player_x, "y": player_y, "doom_angle": player_angle, "angle_units": angle},
        "vertices": len(vertexes),
        "linedefs": len(linedefs),
        "one_sided_walls": len(walls),
        "two_sided_linedefs": two_sided_linedefs,
        "directed_portals": len(portals),
        "masked_portals": sum(portal[10] for portal in portals),
        "sectors": len(sectors_raw),
        "things": len(things),
        "rendered_things": len(render_things),
        "rotating_things": sum(thing[6] for thing in render_things),
        "mirrored_thing_rotations": sum(sum(thing[8]) for thing in render_things),
        "thing_selection": "medium-skill single-player initial spawn sprites with eight-way rotation and mirrored aliases",
        "spawn_angle_mapping": "ANG45 * truncTowardZero(mapAngle / 45), modulo 2^32",
        "rotation_mapping": "(R_PointToAngle(dx,dy) - spawnAngle + 9*ANG45/2) >> 29 using the exact 2049-entry tantoangle table",
        "sprites": len(sprites),
        "sprite_names": [sprite.name for sprite in sprites],
        "sprite_pixels": len(sprite_pixels),
        "sprite_packed_words": len(sprite_packed),
        "sprite_opacity_bytes": sprite_opacity_bytes,
        "sprite_opacity_packed_words": len(sprite_opaque_packed),
        "sprite_packing": "8 little-endian palette bytes and 64 independent opacity bits per uint[64]",
        "sprite_traversal": "four nearest projected Things per column; transparent posts continue; nearer opaque Things and scene depth occlude",
        "textures": len(textures),
        "texture_names": [texture.name for texture in textures],
        "texture_animations": [
            {
                "start": group.names[0], "end": group.names[-1],
                "basepic": group.basepic, "numpics": len(group.names),
                "speed": group.speed, "frames": list(group.names),
            }
            for group in texture_animations
        ],
        "texture_pixels": len(texture_pixels),
        "texture_packed_words": len(texture_packed),
        "texture_packing": "8 little-endian palette bytes per uint[64]",
        "texture_opacity_bytes": texture_opacity_bytes,
        "texture_opacity_packed_words": len(texture_opaque_packed),
        "texture_opacity_packing": "64 little-endian opacity bits per uint[64]",
        "flats": len(flats),
        "flat_names": [flat.name for flat in flats],
        "flat_animations": [
            {
                "start": group.names[0], "end": group.names[-1],
                "basepic": group.basepic, "numpics": len(group.names),
                "speed": group.speed, "frames": list(group.names),
            }
            for group in flat_animations
        ],
        "flat_pixels": len(flat_pixels),
        "flat_packed_words": len(flat_packed),
        "flat_packing": "8 little-endian palette bytes per uint[64]",
        "sky_sectors": len(sky_sectors),
        "sky_texture": sky_texture_name,
        "sky_texture_pixels": (
            textures[texture_indices[sky_texture_name]].width
            * textures[texture_indices[sky_texture_name]].height
            if sky_texture_name is not None else 0
        ),
        "sky_mapping": "1024 angular columns per revolution; texture midpoint 100; fullbright",
        "animation_mapping": "basepic + ((tic/speed + absolute original index) % numpics); eight-tic groups",
        "palette_bytes": 768,
        "palette_modes": ["color", "grayscale"],
        "pixel_format": "color: uint[8][] RGB triples; grayscale: uint[8][] luminance",
        "colormaps": len(colormap) // 256,
        "angle_bits": ANGLE_BITS,
        "fixed_one": FIXED_ONE,
        "scope": "Original map geometry, one-sided walls, two-sided upper/lower and masked middle portal textures, tic-driven wall/flat animation, floor/ceiling flats, static Thing spawn sprites with eight-way rotations and mirrored aliases, and fullbright episode skies; gameplay/rendering remain a partial vertical slice.",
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
    parser.add_argument("--raw-output", type=Path, help="also emit the complete WAD as chunked Silq bytes")
    parser.add_argument("--raw-chunk-size", type=int, default=256)
    args = parser.parse_args(argv)
    if not MAP_MARKER.fullmatch(args.map.upper()):
        parser.error("--map must look like E1M1")
    try:
        data = args.wad.read_bytes()
        wad = Wad(data, str(args.wad))
        source, metadata = emit_assets(wad, args.map.upper())
        write_if_changed(args.output, source)
        manifest = args.output.with_suffix(".json")
        write_if_changed(manifest, json.dumps(metadata, indent=2, sort_keys=True) + "\n")
        if args.raw_output:
            write_if_changed(args.raw_output, emit_raw(wad, args.raw_chunk_size))
    except (OSError, UnicodeError, struct.error, WadError) as error:
        print(f"embed_wad: {error}", file=sys.stderr)
        return 2
    print(
        f"embedded {args.map.upper()}: {metadata['one_sided_walls']} solid walls, "
        f"{metadata['two_sided_linedefs']} two-sided linedefs, "
        f"{metadata['sectors']} sectors, {metadata['flats']} flats, SHA-256 {metadata['sha256']}"
    )
    if args.raw_output:
        print(f"embedded {len(data)} raw WAD bytes in chunks of {args.raw_chunk_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
