# SPDX-License-Identifier: GPL-2.0-or-later
"""Building blocks of the synthetic test WADs, and a reader for generated modules.

No Doom data is involved.
"""

from __future__ import annotations

import colorsys
import re
import struct


def name(value: str) -> bytes:
    return value.encode("ascii").ljust(8, b"\0")


def make_palette(number: int = 0) -> bytes:
    """Saturated synthetic palette with brightness increasing by index band; every number has other hues."""
    palette = bytearray()
    for index in range(256):
        hue = ((index % 32) * 8 + number * 18) / 256 % 1
        saturation = 0 if index == 0 else 0.65
        value = 0.30 + 0.65 * (index // 32) / 7
        palette.extend(round(channel * 255) for channel in colorsys.hsv_to_rgb(hue, saturation, value))
    return bytes(palette)


def build_wad(lumps: list[tuple[str, bytes]]) -> bytes:
    header_size = 12
    body = bytearray()
    directory = bytearray()
    for lump_name, data in lumps:
        offset = header_size + len(body)
        body.extend(data)
        directory.extend(struct.pack("<II8s", offset, len(data), name(lump_name)))
    header = struct.pack("<4sII", b"IWAD", len(lumps), header_size + len(body))
    return header + body + directory


# What an entry of the tables with several numbers in it consists of, from the lowest
# bits on: how many bits, fewer than 0 for numbers with a sign, and what to call them.
PARTS = {
    "assetLinePlace": ((-16, "lineX"), (-16, "lineY"), (-16, "lineDX"), (-16, "lineDY")),
    "assetLineKind": ((16, "lineFlags"), (-16, "lineSpecial"), (-16, "lineTag"), (16, "lineExit")),
    "assetLineOffsets": ((-16, "rightX"), (-16, "rightY"), (-16, "leftX"), (-16, "leftY")),
    "assetSide": ((16, "sideSector"), (16, "sideUpper"), (16, "sideLower"), (16, "sideMiddle")),
    "assetSectorPlace": ((-16, "sectorFloor"), (-16, "sectorCeiling"), (16, "sectorFloorFlat"), (16, "sectorCeilingFlat")),
    "assetSectorKind": ((-16, "sectorLight"), (-16, "sectorSpecial"), (-16, "sectorTag"), (16, "sectorLineCount")),
    "assetSectorCentre": ((-32, "sectorCentreX"), (-32, "sectorCentreY")),
    "assetSectorBlocks": ((-16, "sectorLeft"), (-16, "sectorRight"), (-16, "sectorBottom"), (-16, "sectorTop")),
    "assetNodePlace": ((-16, "nodeX"), (-16, "nodeY"), (-16, "nodeDX"), (-16, "nodeDY")),
    "assetNodeChildren": ((-32, "nodeRight"), (-32, "nodeLeft")),
    "assetNodeBox": ((-16, "boxTop"), (-16, "boxBottom"), (-16, "boxLeft"), (-16, "boxRight")),
    "assetSubsector": ((16, "subsectorSector"), (16, "subsectorSegCount"), (32, "subsectorSegs")),
    "assetSegPlace": ((-16, "segX1"), (-16, "segY1"), (-16, "segX2"), (-16, "segY2")),
    "assetSegSide": ((16, "segAngle"), (16, "segOffset"), (32, "segSide")),
    "assetBlock": ((32, "blockLines"), (32, "blockLineCount")),
    "assetListedLines": ((32, "listedLines"), (32, "listedLines")),
    "assetSpawn": ((-16, "spawnX"), (-16, "spawnY"), (16, "spawnType"), (8, "spawnOptions"), (8, "spawnOctant")),
    "assetTextureColumns": ((32, "textureColumns"), (32, "textureColumns")),
    "assetSpriteColumns": ((32, "spriteColumns"), (32, "spriteColumns")),
    "assetSongEvents": ((-32, "songEvents"), (-32, "songEvents")),
    "assetPalettes": ((8, "palettes"),) * 3,
}


def shown_colors(palette: bytes, gamma: float = 1) -> list[tuple[int, int, int]]:
    """The colours of a palette as they get to the screen: corrected, and with the six bits that a VGA card has."""
    levels = [round(255 * ((step + 1) / 256) ** gamma) & ~3 for step in range(256)]
    return [tuple(levels[value] for value in palette[place:place + 3]) for place in range(0, len(palette), 3)]


def brightness(color: tuple[int, int, int]) -> int:
    """Of a colour, by Rec. 601."""
    return (299 * color[0] + 587 * color[1] + 114 * color[2] + 500) // 1000


def read_tables(source: str) -> dict[str, int | list[int]]:
    """Everything a generated module defines, by name, and the parts of its entries."""
    found: dict[str, int | list[int]] = {
        match[1]: int(match[2]) for match in re.finditer(r"^(\w+):=(\d+);", source, re.M)
    }
    for match in re.finditer(r"^(\w+):=\(?\[([^\]]*)\]:![\w\[\]]+\[\]\)?;", source, re.M):
        found[match[1]] = [int(value) for value in re.findall(r"-?\d+", match[2])]
    for match in re.finditer(r"^(\w+):=(-?\d+):!int\[32\];", source, re.M):
        found[match[1]] = int(match[2])
    for table, parts in PARTS.items():
        for entry in found.get(table, ()):
            for bits, part in parts:
                value = entry & (1 << abs(bits)) - 1
                found.setdefault(part, []).append(value - (1 << -bits) if bits < 0 and value >> -bits - 1 else value)
                entry >>= abs(bits)
    return found
