#!/usr/bin/env python3
"""Compile Doom WAD data into deterministic, typed Silq source.

The default asset mode is the path used by the Silq game-step kernel. Optional
raw mode additionally embeds every original WAD byte in separately generated
chunks. No third-party Python packages are required.

How pictures are put together follows r_data.c of the Doom source as distributed
with doomgeneric (Copyright (C) 1993-1996 id Software, Inc.; Copyright (C) 2005-2014
Simon Howard), and by the rules of Boom r_patch.c and r_things.c of PrBoom+ 2.6.66
(see tools/boom.py).
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Sequence

if __package__ in (None, ""):  # run as a script: only tools/ itself is on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import boom as boom_levels, dehacked, doom_info, doom_screens, music, screens, sounds
from tools.level import (
    MARKER, NONE, Level, fine_sine, fine_tangent, frames, gamma_table, info_constants, info_tables, level_scalars, level_tables, marker_of,
    pack_of, read_texture_order,
)
from tools.tables import Table, packed, packed_list, scalars, silq_array, starts
from tools.wad import Wad, WadError, checked_slice, name_bytes

PALETTES = 14
ANIMATION_SPEED = 8
DONUT_FLAT = 22  # DONUT_FLOORPIC_DEFAULT
RULES = ("doom", "boom")
REACH = 128  # how far beyond the end of a lump the original can read, where there are zeros here
END = bytes([1] * 4 + [0xFF] * 264)  # what is an end after that for who looks for posts there, wherever he does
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
    """A wall texture: for each column, the block of bytes that it is in, and where it starts there.

    The block is the lump of a patch, by its name, or if that is empty, what follows from
    several patches.
    """
    name: str
    width: int  # of the columns that can be seen: a power of two
    height: int
    columns: tuple[tuple[str, int], ...]
    composite: bytes
    posts: tuple[bytes, ...] = ()  # by the rules of Boom, its columns with their holes


@dataclass(frozen=True)
class Flat:
    name: str
    pixels: bytes


@dataclass(frozen=True)
class Patch:
    """A patch as it is in the WAD, and what its header says."""
    name: str
    width: int
    height: int
    left_offset: int
    top_offset: int
    data: bytes


@dataclass(frozen=True)
class Picture:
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


def read_pnames(wad: Wad) -> list[str]:
    data = wad.bytes(wad.lump("PNAMES"))
    checked_slice(data, 0, 4, "PNAMES header")
    count = struct.unpack_from("<i", data)[0]
    if count < 0:
        raise WadError("PNAMES has a negative patch count")
    checked_slice(data, 4, count * 8, "PNAMES entries")
    return [name_bytes(data[4 + index * 8 : 12 + index * 8]) for index in range(count)]


def decode_patch(data: bytes, name: str) -> tuple[int, int, list[list[tuple[int, bytes]]], tuple[int, ...]]:
    """Width and height, the posts of every column, and where in the lump those start."""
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
            posts.append((top, data[position + 3 : position + 3 + length]))
            position += length + 4
        columns.append(posts)
    return width, height, columns, offsets


def read_textures(wad: Wad, required_names: set[str]) -> dict[str, tuple[int, int, list[tuple[int, int, str]]]]:
    """Width, height and patches (where from, and their names) of textures, by TEXTURE1 and TEXTURE2."""
    pnames = read_pnames(wad)
    texture_lumps = [wad.lump("TEXTURE1")]
    try:
        texture_lumps.append(wad.lump("TEXTURE2"))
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
            if name not in required_names or name in definitions:
                continue
            if width <= 0 or height <= 0 or width * height > 16_777_216:
                raise WadError(f"texture {name} has invalid dimensions {width}x{height}")
            if patch_count < 0:
                raise WadError(f"texture {name} has a negative patch count")
            patch_data = checked_slice(data, offset + 22, patch_count * 10, f"texture {name} patches")
            patches = [struct.unpack_from("<hhhhh", patch_data, index * 10) for index in range(patch_count)]
            for _, _, patch, _, _ in patches:
                if patch < 0 or patch >= len(pnames):
                    raise WadError(f"texture {name} references invalid patch {patch}")
            definitions[name] = width, height, [(x, y, pnames[patch]) for x, y, patch, _, _ in patches]

    missing = required_names - definitions.keys()
    if missing:
        raise WadError(f"TEXTURE1/2 is missing: {', '.join(sorted(missing))}")
    return definitions


def compile_boom_textures(wad: Wad, required_names: set[str], gratings: set[str]) -> list[Texture]:
    """The same as PrBoom+ has it (createTextureCompositePatch), which repairs what looks wrong in the original.

    There is something for every row of a texture, whatever its height, and where patches leave holes,
    that is what is around them.  Only textures of lines with two sides (``gratings``) show these.  It
    is still like that that where there is only one patch, it starts at the upper edge.
    """
    textures = []
    for name, (width, height, patches) in sorted(read_textures(wad, required_names).items()):
        decoded = [(x, y, decode_patch(wad.bytes(wad.lump(patch, "", "S")), patch)[2]) for x, y, patch in patches]
        covered = Counter(x for origin, _, posts in decoded for x in range(origin, origin + len(posts)))
        pixels = [-1] * (width * height)
        for origin_x, origin_y, posts in decoded:
            for x, column in enumerate(posts, origin_x):
                if not 0 <= x < width:
                    continue
                last = -1
                for top, values in column:
                    last = top + last if top <= last else top
                    row = last + (origin_y if covered[x] > 1 else 0)
                    values = values[max(-row, 0):max(height - row, 0)]
                    first = x * height + max(row, 0)
                    pixels[first:first + len(values)] = values
        shown = 1 << width.bit_length() - 1
        starts_at = range(0, shown * height, height)
        posts = tuple(boom_levels.with_posts(pixels[first:first + height]) for first in starts_at) if name in gratings else ()
        textures.append(Texture(name, shown, height, tuple(("", first) for first in starts_at), boom_levels.filled(pixels, height), posts))
    return textures


def compile_textures(wad: Wad, required_names: set[str]) -> list[Texture]:
    """Where the original finds each column of a texture (R_GenerateLookup and R_GenerateComposite of r_data.c).

    A column that only one patch covers is that patch's as it is, wherever the patch should start,
    such as the sky of the first episode, and what follows it in the lump shows if the texture is
    not 128 high.  Where patches overlap, a column is put together from them, one after the
    other in one block, and a post that starts above the texture loses its end instead of its
    beginning (R_DrawColumnInCache).  And columns are counted modulo a power of two, so if the
    width is none, those beyond the next lower one are never seen.
    """
    textures = []
    for name, (width, height, patches) in sorted(read_textures(wad, required_names).items()):
        covered = [0] * width
        columns = [("", 0)] * width
        placed = []
        for origin_x, origin_y, patch_name in patches:
            data = wad.bytes(wad.lump(patch_name, "", "S"))  # in Boom also the picture of a sprite
            _, _, posts, offsets = decode_patch(data, patch_name)
            for x, (offset, column) in enumerate(zip(offsets, posts), origin_x):
                if 0 <= x < width:
                    covered[x] += 1
                    columns[x] = patch_name, offset + 3 & 0xFFFF
                    placed.append((x, origin_y, column))
        size = 0
        for x, count in enumerate(covered):
            if not count:
                break  # the original looks no further
            if count > 1:
                columns[x] = "", size
                size += height
        composite = bytearray(size)
        for x, origin_y, column in placed:
            patch_name, first = columns[x]
            if patch_name:
                continue
            for top, values in column:
                start = top + origin_y
                shown = values[:max(len(values) + min(start, 0), 0)][:max(height - max(start, 0), 0)]
                composite[first + max(start, 0):first + max(start, 0) + len(shown)] = shown
        width = 1 << width.bit_length() - 1
        textures.append(Texture(name, width, height, tuple(columns[:width]), bytes(composite)))
    return textures


def compile_flats(wad: Wad, required_names: set[str]) -> list[Flat]:
    """Read the original 64x64 palette-index floor and ceiling flat lumps."""
    flats = []
    for name in sorted(required_names):
        pixels = wad.bytes(wad.lump(name, "F"))[:64 * 64]
        if len(pixels) != 64 * 64:
            raise WadError(f"flat {name} has {len(pixels)} bytes, expected 4096")
        flats.append(Flat(name, pixels))
    return flats


def resolve_sprite_frame(
    sprite_order: Sequence[str], prefix: str, frame: str,
) -> SpriteFrame | None:
    """Mirror R_InstallSpriteLump for one requested prefix/frame.

    A zero rotation fills all eight slots. Rotated frames must fill every slot
    exactly once; an A2A8-style suffix installs the same physical lump into the
    second rotation with horizontal mirroring. Missing frames return None so
    maps can omit unrelated actor artwork without making the WAD unusable.

    Up to 29 frames are possible, so three characters after "Z" count, too.
    """
    if len(prefix) != 4 or len(frame) != 1:
        raise ValueError("sprite prefix must have four characters and frame one letter")
    if not "A" <= frame <= "]":
        return None
    prefix = doom_info.said(prefix).upper()
    names: list[str | None] = [None] * 8
    flips = [False] * 8
    rotating: bool | None = None

    def install(lump_name: str, lump_frame: str, rotation: str, flipped: bool) -> None:
        nonlocal rotating
        if not "A" <= lump_frame <= "]" or rotation not in "012345678":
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


def frame_from_all(sprite_order: Sequence[str], prefix: str, frame: str) -> SpriteFrame | None:
    """The same as Boom does it, where every WAD can replace some angles of a frame: for each the last picture counts that shows it.

    A picture for all angles only takes those that are left, but if there are any, it counts for all of them.
    """
    prefix = doom_info.said(prefix).upper()
    found: list[tuple[str, bool] | None] = [None] * 8
    rotating = True
    for lump_name in reversed(sprite_order):
        if not lump_name.startswith(prefix):
            continue
        for letter, rotation, flipped in ((lump_name[4:5], lump_name[5:6], False), (lump_name[6:7], lump_name[7:8], True)):
            if letter != frame or rotation not in tuple("012345678"):
                continue
            left = [index for index in (range(8) if rotation == "0" else [int(rotation) - 1]) if found[index] is None]
            for index in left:
                found[index] = lump_name, flipped
            if left:
                rotating = rotation != "0"
    if not any(found):
        return None
    if not rotating:
        found = found[:1] * 8
    if None in found:
        raise WadError(f"sprite {prefix}{frame} is missing rotations")
    return SpriteFrame(tuple(name for name, _ in found), tuple(flipped for _, flipped in found), rotating)


def compile_sprites(wad: Wad, required_names: set[str]) -> list[Patch]:
    """The patches of sprites, which have to be right, since what draws them only follows their offsets."""
    available = set(wad.between("S_START", "S_END"))
    missing = required_names - available
    if missing:
        raise WadError(f"S_START/S_END is missing: {', '.join(sorted(missing))}")
    sprites = []
    for name in sorted(required_names):
        data = wad.bytes(wad.lump(name, "S"))
        decode_patch(data, name)
        sprites.append(Patch(name, *struct.unpack_from("<hhhh", data), data))
    return sprites


def compose_patch(wad: Wad, name: str) -> Picture:
    """The pixels of a single patch, and which of them it has."""
    data = wad.bytes(wad.lump(name))
    width, height, left_offset, top_offset = struct.unpack("<hhhh", checked_slice(data, 0, 8, f"patch {name} header"))
    _, _, columns, _ = decode_patch(data, name)
    # What is below the height that the patch claims to have is drawn, too.
    height = max([height, *(top + len(values) for posts in columns for top, values in posts)])
    pixels = bytearray(width * height)
    opaque = bytearray(width * height)
    for x, posts in enumerate(columns):
        for top, values in posts:
            for row, value in enumerate(values):
                offset = (top + row) * width + x
                pixels[offset] = value
                opaque[offset] = 1
    return Picture(name, width, height, left_offset, top_offset, bytes(pixels), bytes(opaque))


def compile_pictures(wad: Wad, names: Sequence[str]) -> list[Picture]:
    """The artwork that is drawn in front of the view; what the WAD lacks is empty."""
    present = {lump.name for lump in wad.lumps}
    lumps = {name: doom_screens.lump_of(name) for name in names}
    return [replace(compose_patch(wad, lumps[name]), name=name) if lumps[name] in present else Picture(name, 0, 0, 0, 0, b"", b"") for name in names]


def text_screen(wad: Wad, boom: bool = False) -> bytes:
    """What the original leaves behind when it ends: a character and its colours for each of 80 columns and 25 rows.

    Levels for Boom can have another one for that.
    """
    name = "ENDBOOM" if boom and wad.place("ENDBOOM") is not None else doom_info.said("ENDOOM")
    there = [wad.bytes(lump) for lump in wad.lumps if lump.name == name]
    return there[-1] if there and len(there[-1]) == 4000 else bytes(4000)


def places_of(ordered_names: Sequence[str], label: str) -> dict[str, int]:
    """Where each name is.  Of textures with the same name the first one counts, but of flats the last."""
    places: dict[str, int] = {}
    for index, name in enumerate(ordered_names):
        if label == "flat" or name not in places:
            places[name] = index
    return places


def select_animation_groups(
    required_names: set[str],
    ordered_names: Sequence[str],
    definitions: Sequence[tuple],
    label: str,
) -> list[AnimationGroup]:
    """Mirror P_InitPicAnims, retaining only groups referenced by this map.  A definition can have a speed after the names of both ends."""
    original_indices = places_of(ordered_names, label)
    selected = []
    for definition in definitions:
        start_name, end_name = map(doom_info.said, definition[:2])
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
        selected.append(AnimationGroup(basepic, names, *definition[2:]))
    return selected


def animation_tables(
    asset_names: Sequence[str],
    ordered_names: Sequence[str],
    generated_indices: dict[str, int],
    groups: Sequence[AnimationGroup],
    label: str,
) -> tuple[list[int], list[int], list[int], list[int], list[int]]:
    """Build per-asset phase metadata and flattened generated frame indices."""
    original_indices = places_of(ordered_names, label)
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


def pack_bytes(values: bytes) -> list[int]:
    """Eight bytes in each word, and zeros after the last."""
    return [int.from_bytes(values[start : start + 8], "little") for start in range(0, len(values), 8)]


def pack_bits(values: bytes) -> list[int]:
    """64 bits in each word; the last one is only filled if the bits fill it."""
    if any(value not in (0, 1) for value in values):
        raise ValueError("bits must be zero or one")
    return [
        sum(value << bit for bit, value in enumerate(values[start : start + 64])) for start in range(0, len(values), 64)
    ]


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


def frame_tables(wad: Wad, wanted: Sequence[tuple[str, str]]) -> tuple[list[tuple[str, str]], list[Patch], list[Table]]:
    """Artwork for the wanted (sprite, frame) pairs that the WAD has."""
    order = wad.between("S_START", "S_END")
    found = []
    resolved = []
    for prefix, letter in wanted:
        frame = (frame_from_all if wad.spaces else resolve_sprite_frame)(order, prefix, letter)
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


PAGE = 8192  # words for each picture that covers the whole screen, as in src/pictures.slq


def is_page(picture: Picture) -> bool:
    return (picture.width, picture.height, picture.left_offset, picture.top_offset) == (320, 200, 0, 0) and all(picture.opaque)


def picture_tables(pictures: Sequence[Picture]) -> tuple[list[Table], dict]:
    """The pixels of pictures, one after the other, and which of them there are.

    Those that cover the whole screen come first, and each of them starts at a multiple of a power of two.  Where
    a picture has all of its pixels, that is not said for each of them.
    """
    pixels, first = [], [0] * len(pictures)
    for number, picture in sorted(enumerate(pictures), key=lambda each: not is_page(each[1])):
        first[number] = len(pixels)
        pixels += pack_bytes(picture.pixels)
        if is_page(picture):
            pixels += [0] * (first[number] + PAGE - len(pixels))
    masks = [[] if all(picture.opaque) else pack_bits(picture.opaque) for picture in pictures]
    return [
        ("assetPictureWidth", "int[32]", [picture.width for picture in pictures]),
        ("assetPictureHeight", "int[32]", [picture.height for picture in pictures]),
        ("assetPictureLeftOffset", "int[32]", [picture.left_offset for picture in pictures]),
        ("assetPictureTopOffset", "int[32]", [picture.top_offset for picture in pictures]),
        ("assetPictureFirst", "int[32]", first),
        # Who takes an entry of these two can take the next ones, too.
        ("assetPicturePixels", "uint[64]", pixels + [0] * 8),
        ("assetPictureMaskFirst", "int[32]", [start if mask else -1 for start, mask in zip(starts(map(len, masks)), masks)]),
        ("assetPictureMasks", "uint[64]", [word for each in [*masks, [0]] for word in each]),
    ], {
        "pixels": sum(len(picture.pixels) for picture in pictures),
        "words": len(pixels) + sum(map(len, masks)),
        "pages": sum(map(is_page, pictures)),
    }


def posts_from(data: bytes, place: int) -> list[tuple[int, int]]:
    """Where the pixels of each post of a column start, and how many there are (R_DrawMaskedColumn)."""
    found = []
    while data[place] != 0xFF:
        found.append((place + 3, data[place + 1]))
        place += data[place + 1] + 4
    return found


def drawn_tables(wad: Wad, textures: Sequence[Texture], sprites: Sequence[Patch], gratings: set[str], boom: bool = False) -> tuple[list[Table], dict]:
    """What columns of walls and things are drawn from.

    That is the patches as they are in the WAD, and the blocks of textures that follow from several
    patches.  The original can read beyond the end of either, but not farther than 128 bytes after the
    start of a post.  Only things and the textures of lines with two sides (``gratings``) have posts.
    The original also looks for them in a block, which has none, so it takes pixels for their heads,
    until it finds one that is the end.  That can be anywhere in the memory; here it comes 128 bytes
    after the block.  In Boom, all columns of textures are put together first.

    There are two tables of bytes, one for things and for textures with holes, and one for walls and the
    sky.  The latter has columns of its own, of 128 bytes each, and in Boom of as many as a texture has
    rows.  Each of them starts at a multiple of 16 and has a multiple of 16 bytes.  Where that takes
    eight more, a column in Boom is there twice.

    Another table has all posts of a column one after the other: where the pixels of each are, the row in
    which it starts, how many there are, whether there is one more, and whether none of those after it
    starts further up.  Before them is an entry that tells for every eighth row, up to the 120th, how many
    posts to leave out if only those matter that go on below it: 15 for all of them, or up to 14.  The first
    entry is there for columns without posts.  For ``gratings``, these numbers come after the places of the
    columns.
    """
    wall, drawn = bytearray(), bytearray()
    places: dict[tuple[bool, bytes], int] = {}  # columns that are the same are there only once

    def place_of(column: bytes, posted: bool = False) -> int:
        """Where a whole column starts."""
        table = drawn if posted else wall
        if (posted, column) not in places:
            places[posted, column] = len(table)
            table.extend(column)
            if not posted:
                table.extend(column if len(column) % 16 == 8 else bytes(-len(column) % 16))
        return places[posted, column]

    # The first one has nothing but the first colour, for a sky that has no texture.
    place_of(bytes(REACH))

    def put(table: bytearray, data: bytes, columns: Sequence[int], posted: bool = True) -> int:
        """Add a block of bytes, whose columns start at these places, to a table.  The result is where it is."""
        table.extend(bytes(8))  # something for what looks for the head of a post before the first column
        whole = bytes(8) + data + bytes(REACH) + END
        posts = [posts_from(whole, column + 8) for column in columns] if posted else []
        ends = [column + 11 for column in columns] + [start for each in posts for start, length in each if length]
        size = max(8 + len(data), *(end + REACH for end in ends))
        if any(each[-1][0] + each[-1][1] >= 8 + len(data) for each in posts if each):
            size = len(whole)
        place = len(table)
        table.extend(whole[8:size])
        table.extend(bytes(-len(table) % 8))
        return place

    posts, posts_of, lowest = [0], {}, 0

    def add_posts(place: int) -> int:
        """The number of the entry before the posts of a column whose first one has its pixels there, or 0 if it has none."""
        nonlocal lowest
        found = tuple(posts_from(drawn, place - 3))
        if found and found not in posts_of:
            tops: list[int] = []
            for start, _ in found:
                top = drawn[start - 3]
                # Boom can have longer columns, in which that is counted from the last one.
                tops.append(top + tops[-1] if boom and tops and top <= tops[-1] else top)
            ends = [top + count for top, (_, count) in zip(tops, found)]
            lowest = max(lowest, *ends)
            above = [next((min(number, 14) for number, end in enumerate(ends) if end > row), 15) for row in range(0, 128, 8)]
            posts_of[found] = len(posts)
            posts.append(sum(number << 4 * place for place, number in enumerate(above)))
            for number, (start, count) in enumerate(found, 1):
                ordered = tops[number - 1] == min(tops[number - 1:])
                posts.append(start | tops[number - 1] << 32 | count << 48 | (number < len(found)) << 56 | ordered << 57)
        return posts_of.get(found, 0)

    def original_columns() -> list[list[int]]:
        def places_in(table: bytearray, those: Sequence[Texture], posted: bool) -> dict[str, list[int]]:
            """Where the pixels of each column of these textures start."""
            used: dict[str, set[int]] = {}
            for texture in those:
                for name, start in texture.columns:
                    if name:
                        used.setdefault(name, set()).add(start - 3)
            patches = {name: put(table, wad.bytes(wad.lump(name, "", "S")), sorted(columns), posted) for name, columns in sorted(used.items())}
            places = {}
            for texture in those:
                own = [start - 3 for name, start in texture.columns if not name]
                block = put(table, texture.composite, own, posted) if own else 0
                places[texture.name] = [(patches[name] if name else block) + start for name, start in texture.columns]
            return places

        whole = bytearray()
        walls = places_in(whole, textures, False)
        whole.extend(bytes(REACH))
        hanging = places_in(drawn, [texture for texture in textures if texture.name in gratings], True)
        return [
            [place_of(bytes(whole[place:place + REACH])) for place in walls[texture.name]] + [add_posts(place) for place in hanging.get(texture.name, ())]
            for texture in textures
        ]

    def boom_columns() -> list[list[int]]:
        columns = []
        for texture in textures:
            walls = [place_of(texture.composite[start:start + texture.height]) for _, start in texture.columns]
            columns.append(walls + [add_posts(place_of(column, True) + 3) for column in texture.posts])
        drawn.extend(bytes(-len(drawn) % 8))
        return columns

    columns = boom_columns() if boom else original_columns()
    hanging = []
    for sprite in sprites:
        starts_at = struct.unpack_from(f"<{sprite.width}I", sprite.data, 8)
        place = put(drawn, sprite.data, starts_at)
        hanging.append([add_posts(place + start + 3) for start in starts_at])
    # Who takes a word can take the next one, too, and whoever takes one takes an even and an odd one.
    drawn.extend(bytes(-len(drawn) % 16 + 16))
    return [
        ("assetTextureWidth", "int[32]", [texture.width for texture in textures]),
        ("assetTextureHeight", "int[32]", [texture.height for texture in textures]),
        ("assetTextureFirst", "int[32]", starts(map(len, columns))),
        packed_list("assetTextureColumns", "uint[32]", [place for each in columns for place in each]),
        ("assetSpriteWidth", "int[32]", [sprite.width for sprite in sprites]),
        ("assetSpriteLeftOffset", "int[32]", [sprite.left_offset for sprite in sprites]),
        ("assetSpriteTopOffset", "int[32]", [sprite.top_offset for sprite in sprites]),
        ("assetSpriteFirst", "int[32]", starts(map(len, hanging))),
        packed_list("assetSpriteColumns", "uint[32]", [post for each in hanging for post in each]),
        ("assetPosts", "uint[64]", posts),
        ("assetWall", "uint[64]", pack_bytes(bytes(wall))),
        ("assetDrawn", "uint[64]", pack_bytes(bytes(drawn))),
    ], {"wall_bytes": len(wall), "drawn_bytes": len(drawn), "texture_columns": sum(map(len, columns)), "posts": len(posts), "lowest_post": lowest}


def patch_of(wad: Wad, files: Sequence[tuple[bytes, str]] = (), lumps: bool = True, boom: bool = False) -> dehacked.Patch:
    """What patches for DeHackEd change: that of Freedoom, then these files, and then those in WADs that have been added.

    That is the order of Chocolate Doom.  PrBoom+ takes the files last.  Without ``lumps``, only the files count.
    """
    patch = dehacked.Patch(names=doom_screens.macros())
    there = [lump for lump in wad.lumps if lumps and lump.name == "DEHACKED" and lump.size]
    own = [(wad.bytes(lump), "DEHACKED") for lump in there if wad.is_own(lump) and (boom or "FREEDOOM" in wad.game)]
    added = [(wad.bytes(lump), "DEHACKED") for lump in there if not wad.is_own(lump)]
    for data, source in (*own, *added, *files) if boom else (*own[-1:], *files, *added):
        dehacked.read(data, patch, source, boom)
    return patch


def emit_assets(
    wad: Wad, markers: str | Sequence[str], every_song: bool = False, players: int = 1, pack: str | None = None, patch: dehacked.Patch | None = None,
    room: int = 0, limits: bool = True, boom: bool = False, view_room: int = 1,
) -> tuple[str, dict]:
    """The generated module for one or more maps and up to so many players, and its manifest.

    It has the songs that belong to the maps, or every song of the WAD.  A ``pack`` of
    doom_screens.PACKS makes it that game, whatever is in the WAD.  Without a ``patch`` it
    is that of the WADs, if they have one.  There is ``room`` for so many things more than usual.
    Without the ``limits`` of the original, as much can be seen at once as there is.  With the
    rules of ``boom`` there are none either.  The lists for a view are ``view_room`` times as long as
    usual (src/bounds.slq).
    """
    patch = patch_of(wad, boom=boom) if patch is None else patch
    with doom_info.changed(patch, boom):
        source, metadata = _emit(wad.for_boom() if boom else wad, markers, every_song, players, pack, room, limits and not boom, boom, bool(patch.pars), view_room)
    return source, {**metadata, "ignored": patch.ignored}


def _emit(wad: Wad, markers: str | Sequence[str], every_song: bool, players: int, pack: str | None, room: int, limits: bool, boom: bool, pars: bool, view_room: int) -> tuple[str, dict]:
    markers = [markers] if isinstance(markers, str) else list(markers)
    levels = [Level(wad, marker, players, limits, boom) for marker in markers]
    palette = wad.bytes(wad.lump("PLAYPAL"))
    if len(palette) < 768:
        raise WadError("PLAYPAL does not contain a complete first palette")
    # The palettes for pain, items and the radiation suit follow the first one.
    palettes = [palette[768 * number : 768 * (number + 1)] for number in range(PALETTES)]
    palettes = [each if len(each) == 768 else palettes[0] for each in palettes]
    colors = [each[place : place + 3] for each in palettes for place in range(0, 768, 3)]
    colormap = wad.bytes(wad.lump("COLORMAP"))
    if len(colormap) < 32 * 256 or len(colormap) % 256:
        raise WadError("COLORMAP has fewer than 32 maps or a partial one")
    # In Boom, others can take its place under water, for example, and one can see through some things.
    color_maps = ["COLORMAP", *sorted({name for level in levels for names in level.color_maps.values() for name in names} - {"COLORMAP"})]
    if boom:
        colormap = b"".join(boom_levels.color_map(wad, name, palette) for name in color_maps)
    filters = ["", *sorted({name for level in levels for name in level.filters.values()} - {""})]
    filter_bytes = b"".join(wad.bytes(wad.lump(name)) if name else boom_levels.filter_of(wad, palette) for name in filters) if boom else b""

    all_sectors = [sector for level in levels for sector in level.sectors]
    required_flats = {name for sector in all_sectors for name in (sector.floor_flat, sector.ceiling_flat)}
    commercial, retail = levels[0].commercial, levels[0].retail
    pack = (pack or pack_of(wad)) if commercial else "doom2"
    places = [(level.episode, level.number) for level in levels]
    if not set(places) <= set(doom_screens.every_level(commercial)):
        raise WadError("the maps have to be of episodes 1 to 4, or MAP01 to MAP32 of Doom II")
    episodes = sorted({level.episode for level in levels})
    sky_flat = doom_info.said("F_SKY1")
    has_sky = sky_flat in required_flats
    skies = {level.sky() for level in levels} if has_sky else set()
    required_textures = skies.union(*(level.texture_names() for level in levels))
    texture_order = read_texture_order(wad)
    texture_motions, flat_motions = TEXTURE_ANIMATIONS, FLAT_ANIMATIONS
    if boom and (own := boom_levels.animations(wad)) is not None:
        texture_motions, flat_motions = ([motion for wall, *motion in own if wall == walls] for walls in (True, False))
    texture_animations = select_animation_groups(required_textures, texture_order, texture_motions, "texture")
    for group in texture_animations:
        required_textures.update(group.names)
    gratings = set().union(*(level.gratings() for level in levels))
    for group in texture_animations:
        if gratings & set(group.names):
            gratings.update(group.names)
    textures = compile_boom_textures(wad, required_textures, gratings) if boom else compile_textures(wad, required_textures)
    texture_indices = {texture.name: index for index, texture in enumerate(textures)}

    flat_order = wad.between("F_START", "F_END")
    ending_flats = [ending.flat for ending in doom_screens.endings(episodes, pack)]
    border_flat = doom_info.said(doom_screens.BORDER_FLATS[episodes[0]])
    donut_flat = flat_order[DONUT_FLAT] if len(flat_order) > DONUT_FLAT and any(level.has_donut_at_wall() for level in levels) else None
    if donut_flat and wad.lump(donut_flat, "F").size < 64 * 64:
        donut_flat = None  # a marker
    required_flats.update({*ending_flats, border_flat, donut_flat} & set(flat_order))
    flat_animations = select_animation_groups(required_flats, flat_order, flat_motions, "flat")
    for group in flat_animations:
        required_flats.update(group.names)
    flats = compile_flats(wad, required_flats)
    flat_indices = {flat.name: index for index, flat in enumerate(flats)}

    wanted_frames = frames(levels)
    embedded_frames, sprites, sprite_frames = frame_tables(wad, wanted_frames)
    drawn, drawn_sizes = drawn_tables(wad, textures, sprites, gratings, boom)
    pictures = compile_pictures(wad, doom_screens.pictures(episodes))
    picture_images, picture_sizes = picture_tables(pictures)
    picture_numbers = {picture.name: number for number, picture in enumerate(pictures)}
    demo_tables, demos = screens.demo_tables(wad, places, players, boom)
    wanted_sounds = sounds.audible(
        set().union(*(level.object_types() for level in levels)), set().union(*(level.weapons() for level in levels)),
        commercial, any(level.cast() for level in levels), players > 1,
    )
    embedded_sounds = sounds.compile_sounds(wad, wanted_sounds)
    every_lump = {name for names in music.SONGS for name in names}
    songs = music.compile_songs(wad, every_lump if every_song else music.song_lumps(places))
    texture_animation = animation_tables(
        [texture.name for texture in textures], texture_order, texture_indices, texture_animations, "texture",
    )
    flat_animation = animation_tables([flat.name for flat in flats], flat_order, flat_indices, flat_animations, "flat")

    header = f"""// Generated by tools/embed_wad.py; do not edit.
// Source: {wad.source}
// SHA-256: {wad.sha256}
// Maps: {", ".join(markers)}; original WAD bytes: {len(wad.data)}
// This module contains typed assets, not executable host I/O.
"""
    parts = [
        header,
        scalars((
            ("assetWadSize", len(wad.data)),
            *level_scalars(levels, room, limits), ("assetViewRoom", view_room),
            ("assetTextureCount", len(textures)),
            ("assetFlatCount", len(flats)),
            ("assetFrameCount", len(embedded_frames)),
            ("assetSpriteCount", len(sprites)),
            ("assetColormapCount", len(colormap) // 256),
            ("assetPages", picture_sizes["pages"]),
            ("assetPostEnd", drawn_sizes["lowest_post"]),
            # The first version of the program that came with Final Doom.
            ("assetFinal", int(pack != "doom2")),
            # Whether other WADs add to it (modifiedgame), which only matters in Boom.
            ("assetAdded", int(boom and any(not wad.is_own(lump) for lump in wad.lumps))),
            # With added levels, Boom only shows par times if a patch has some.
            ("assetPars", int(not boom or pars or all(wad.is_own(lump) for lump in wad.lumps))),
            ("assetHasSky", int(has_sky)),
            ("assetHasTextureAnimation", int(bool(texture_animations))),
            ("assetHasFlatAnimation", int(bool(flat_animations))),
            # What the original finds under texture number 0, its "no texture".
            ("assetNoTextureHeight", read_textures(wad, {texture_order[0]})[texture_order[0]][1]),
            ("assetSongBurst", max(1, *map(music.longest_burst, songs))),
            *doom_info.depths(set().union(*(level.actions() for level in levels)), set().union(*(level.weapons() for level in levels)), commercial, boom),
        )),
        "\n".join(f"{name}:={value}:!int[32];" for name, value in info_constants()),
        "\n".join(f"PIC_{name}:={number}:!int[32];" for name, number in picture_numbers.items()),
        f"PIC_HELPPAGE:={picture_numbers[doom_screens.help_picture(commercial, retail)]}:!int[32];",
        "\n".join(f"{name}:={value}:!int[32];" for name, value in screens.constants(episodes)),
        f"FLAT_BORDER:={flat_indices.get(border_flat, NONE)}:!int[32];",
        f"DONUTFLAT:=({flat_indices.get(donut_flat, -1)}):!int[32];",
        # What the original finds under flat number 0, which is nothing that can be drawn where F1_START comes first.
        f"FIRSTFLAT:=({flat_indices.get(flat_order[0], -1)}):!int[32];",
    ]
    tables = [
        *level_tables(levels, texture_indices, flat_indices, color_maps, filters),
        *info_tables(embedded_frames, boom),
        *sprite_frames,
        *drawn,
        ("assetTextureAnimationOffset", "uint[32]", texture_animation[0]),
        ("assetTextureAnimationIndex", "uint[32]", texture_animation[1]),
        ("assetTextureAnimationCount", "uint[32]", texture_animation[2]),
        ("assetTextureAnimationSpeed", "uint[32]", texture_animation[3]),
        ("assetTextureAnimationFrames", "uint[16]", texture_animation[4]),
        *picture_images,
        *screens.text_tables([*doom_info.message_texts(), *(text for _, text in doom_screens.texts(episodes, pack))]),
        *screens.menu_tables(picture_numbers, doom_screens.menus(retail, commercial), commercial),
        *screens.cheat_tables(commercial),
        *screens.way_tables(places, picture_numbers, retail),
        ("assetEndingFlat", "int[32]", [flat_indices.get(flat, NONE) for flat in ending_flats]),
        *screens.cast_tables(),
        *demo_tables,
        *sounds.sound_tables(embedded_sounds),
        *music.music_tables(wad, songs),
        ("assetFlatPacked", "uint[64]", [word for flat in flats for word in pack_bytes(flat.pixels)]),
        ("assetFlatIsSky", "uint[8]", [int(flat.name == sky_flat) for flat in flats]),
        ("assetFlatAnimationOffset", "uint[32]", flat_animation[0]),
        ("assetFlatAnimationIndex", "uint[32]", flat_animation[1]),
        ("assetFlatAnimationCount", "uint[32]", flat_animation[2]),
        ("assetFlatAnimationSpeed", "uint[32]", flat_animation[3]),
        ("assetFlatAnimationFrames", "uint[16]", flat_animation[4]),
        packed("assetPalettes", *(("uint[8]", [each[place] for each in colors]) for place in range(3))),
        ("assetGamma", "uint[8]", gamma_table()),
        ("assetTextScreen", "uint[8]", text_screen(wad, boom)),
        ("assetColormap", "uint[64]", pack_bytes(colormap)),
        ("assetBlur", "uint[64]", pack_bytes(colormap[6 * 256:7 * 256])),
        ("assetFilters", "uint[8]", list(filter_bytes)),
        ("assetFineSine", "int[32]", fine_sine()),
        ("assetFineTangent", "int[32]", fine_tangent()),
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
        "format": 20,
        "source": wad.source,
        "sha256": wad.sha256,
        "wad_size": len(wad.data),
        "pack": pack,
        "game": "commercial" if commercial else "retail" if retail else "shareware" if levels[0].shareware else "registered",
        "maps": [
            {
                "name": level.marker, "vertices": len(level.vertices), "linedefs": len(level.lines),
                "sidedefs": len(level.sides), "sectors": len(level.sectors), "nodes": len(level.nodes),
                "node_depth": level.node_depth(), "blockmap": [level.block_width, level.block_height],
                "things": len(level.spawns), "thing_limit": level.thing_limit(),
                "object_types": sorted(level.object_types()),
            }
            for level in levels
        ],
        "frames": len(embedded_frames),
        "missing_frames": ["".join(frame) for frame in wanted_frames if frame not in embedded_frames],
        "sprites": len(sprites),
        "sprite_names": [sprite.name for sprite in sprites],
        "players": players,
        "messages": doom_info.message_texts(),
        "demos": [len(demo.commands) // demo.players() if demo.map >= 0 else None for demo in demos],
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
        **drawn_sizes,
        "flats": len(flats),
        "flat_names": [flat.name for flat in flats],
        "lost": sorted(set().union(*(level.lost for level in levels))),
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
        scalars((("rawWadSize", len(wad.data)), ("rawWadChunkSize", chunk_size), ("rawWadChunkCount", len(chunks)))),
    ]
    for index, chunk in enumerate(chunks):
        parts.append(silq_array(f"rawWadChunk{index}", list(chunk), "uint[8]"))
    dispatch = ["def rawWadChunk(index:!ℕ):!uint[8][] {"]
    for index in range(len(chunks)):
        dispatch.append(f"\tif index={index} {{ return rawWadChunk{index}; }}")
    dispatch.extend(("\tassert(false);", "\treturn [];"))
    dispatch.append("}")
    parts.append("\n".join(dispatch))
    parts.append("""def rawWadByte(index:!ℕ):!uint[8] {
	assert(index<rawWadSize);
	return rawWadChunk(index div rawWadChunkSize)[index%rawWadChunkSize];
}""")
    return "\n\n".join(parts) + "\n"


def write_if_changed(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def with_added(game: Wad, added: Sequence[tuple[bytes, str]], merging: Sequence[tuple[bytes, str]] = (), boom: bool = False) -> Wad:
    """The game with WADs that add to it, unless it cannot be meant or the original would not run."""
    commercial = "MAP01" in game.game
    if not commercial and "E3M1" not in game.game:
        raise WadError("nothing can be added to the shareware version, as in the original")
    wad = Wad(game.data, game.source, added, merging)
    levels = {lump.name for data, source in (*merging, *added) for lump in Wad(data, source).lumps if MARKER.fullmatch(lump.name)}
    if {name.startswith("MAP") for name in levels} == {not commercial}:
        raise WadError(f"the game is Doom{' II' * commercial}, but what is added has levels for Doom{' II' * (not commercial)}")
    if boom:
        return wad  # which merges everything
    # Of what is between markers, the last ones count.
    used = {state.sprite for state in doom_info.STATES}
    there, here = ({name[:4] + frame for name in each.between("S_START", "S_END") for frame in name[4::2]} for each in (game, wad))
    lost = sorted(frame for frame in there - here if frame[:4] in used)
    if lost:
        raise WadError(f"what is added has sprites instead of all those in the game, but not {', '.join(lost[:3])}; it has to be merged (--merge, or MERGE= with make)")
    return wad


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wad", type=Path, help="the WAD of a game, such as doom1.wad or doom2.wad")
    parser.add_argument("added", type=Path, nargs="*", help="WADs that add to it or replace what it has, as with the original's option -file")
    parser.add_argument(
        "--merge", type=Path, action="append", default=[], metavar="FILE",
        help="a WAD with new sprites or flats, as with Chocolate Doom's option -merge; there can be several",
    )
    parser.add_argument("--output", type=Path, default=Path("generated/doom1_assets.slq"))
    parser.add_argument("--map", help="map marker; without one, E1M1 or, in Doom II, MAP01")
    parser.add_argument(
        "--episode", choices=[*map(str, range(1, 10)), "all"], help="embed every map of an episode instead, or of all; in Doom II, 1 is all of them",
    )
    parser.add_argument("--players", type=int, choices=range(1, 5), default=1, help="how many can play together (default: 1)")
    parser.add_argument(
        "--pack", choices=doom_screens.PACKS, help="take a game with the maps of Doom II for this one, as with the original's option -pack",
    )
    parser.add_argument("--deh", type=Path, action="append", default=[], metavar="FILE", help="a patch for DeHackEd; there can be several")
    parser.add_argument("--nodeh", action="store_true", help="ignore the patches that are in the WADs")
    parser.add_argument("--things", type=int, default=0, metavar="N", help="room for N more things, monsters and all, than a level usually needs")
    parser.add_argument("--view-room", type=int, default=1, metavar="N", help="make the lists for each view and the time for them N times as long, for scenes with much that is close (see src/bounds.slq)")
    parser.add_argument("--no-limits", action="store_true", help="for levels in which more can be seen and crossed at once than the original has room for")
    parser.add_argument("--rules", choices=RULES, default="doom", help="what levels can have: all that is new in Boom, or only what is in the original (default: doom)")
    parser.add_argument("--raw-output", type=Path, help="also emit the complete WAD as chunked Silq bytes")
    parser.add_argument("--raw-chunk-size", type=int, default=256)
    args = parser.parse_args(argv)
    if args.map and not MARKER.fullmatch(args.map.upper()):
        parser.error("--map must look like E1M1 or MAP01")
    if args.things < 0:
        parser.error("there cannot be less room than usual")
    if args.raw_output and (args.added or args.merge):
        parser.error("--raw-output is for a single WAD")
    try:
        data = args.wad.read_bytes()
        wad = Wad(data, str(args.wad))
        if "PLAYPAL" not in wad.game:
            raise WadError(f"{args.wad} is not the WAD of a game; if it adds to one, it has to come after that")
        if args.added or args.merge:
            wad = with_added(wad, *([(file.read_bytes(), str(file)) for file in files] for files in (args.added, args.merge)), args.rules == "boom")
        present = {lump.name for lump in wad.lumps}
        commercial = "MAP01" in wad.game
        # A fourth episode that is added to the game with three cannot be chosen.
        every = [marker_of(*place) for place in doom_screens.every_level(commercial) if place[0] != 4 or "E4M1" in wad.game]
        markers = [args.map.upper() if args.map else every[0]]
        if args.episode:
            whole = args.episode == "all" or commercial and args.episode == "1"
            markers = [marker for marker in every if marker in present and (whole or marker[1] == args.episode)]
            if not markers:
                raise WadError(f"the WAD has no maps of episode {args.episode}")
        patch = patch_of(wad, [(file.read_bytes(), str(file)) for file in args.deh], not args.nodeh, args.rules == "boom")
        source, metadata = emit_assets(
            wad, markers, players=args.players, pack=args.pack, patch=patch, room=args.things, limits=not args.no_limits, boom=args.rules == "boom", view_room=args.view_room,
        )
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
    if metadata["lost"]:
        print(f"not in the WAD, so there is nothing or sky instead: {', '.join(metadata['lost'])}")
    if ignored := metadata["ignored"]:
        more = f" and {len(ignored) - 5} more" if len(ignored) > 5 else ""
        print(f"ignored in patches for DeHackEd: {'; '.join(ignored[:5])}{more}")
    if args.raw_output:
        print(f"embedded {len(data)} raw WAD bytes in chunks of {args.raw_chunk_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
