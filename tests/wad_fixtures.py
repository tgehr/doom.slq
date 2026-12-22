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


def read_tables(source: str) -> dict[str, int | list[int]]:
    """Everything a generated module defines, by name."""
    found: dict[str, int | list[int]] = {
        match[1]: int(match[2]) for match in re.finditer(r"^def (\w+)\(\):!ℕ ⇒ (\d+);", source, re.M)
    }
    for match in re.finditer(r"^(\w+):=\(?\[([^\]]*)\]:![\w\[\]]+\[\]\)?;", source, re.M):
        found[match[1]] = [int(value) for value in re.findall(r"-?\d+", match[2])]
    for match in re.finditer(r"^(\w+):=(-?\d+):!int\[32\];", source, re.M):
        found[match[1]] = int(match[2])
    return found
