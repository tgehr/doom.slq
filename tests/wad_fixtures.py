"""Small original test WAD; no Doom assets are required by the unit tests."""

from __future__ import annotations

import struct
from pathlib import Path


def name(value: str) -> bytes:
    return value.encode("ascii").ljust(8, b"\0")


def make_patch() -> bytes:
    """A 4x4 patch with visible original palette values 96 through 111."""
    width = height = 4
    columns = []
    for x in range(width):
        pixels = bytes(96 + x + y * width for y in range(height))
        columns.append(bytes((0, height, 0)) + pixels + bytes((0, 0xFF)))
    header_size = 8 + width * 4
    offsets = []
    position = header_size
    for column in columns:
        offsets.append(position)
        position += len(column)
    return (
        struct.pack("<hhhh", width, height, 0, 0)
        + struct.pack("<4I", *offsets)
        + b"".join(columns)
    )


def make_wad() -> bytes:
    patch = make_patch()
    pnames = struct.pack("<i", 1) + name("WALL0")
    texture = (
        struct.pack("<8sihhih", name("STARTAN"), 0, 4, 4, 0, 1)
        + struct.pack("<hhhhh", 0, 0, 0, 1, 0)
    )
    texture1 = struct.pack("<ii", 1, 8) + texture
    lumps: list[tuple[str, bytes]] = [
        ("E1M1", b""),
        ("THINGS", struct.pack("<hhHHH", 0, 0, 0, 1, 7)),
        ("VERTEXES", b"".join(struct.pack("<hh", *point) for point in ((-128, -128), (128, -128), (128, 128), (-128, 128)))),
        ("SIDEDEFS", struct.pack("<hh8s8s8sH", 0, 0, name("STARTAN"), name("-"), name("STARTAN"), 0)),
        ("LINEDEFS", b"".join(struct.pack("<HHHHHHH", index, (index + 1) % 4, 1, 0, 0, 0, 0xFFFF) for index in range(4))),
        ("SECTORS", struct.pack("<hh8s8sHHH", 0, 128, name("FLOOR0_1"), name("CEIL1_1"), 160, 0, 0)),
        ("WALL0", patch),
        ("PNAMES", pnames),
        ("TEXTURE1", texture1),
        ("PLAYPAL", bytes(value for index in range(256) for value in (index, index, index))),
        ("COLORMAP", bytes(max(0, index - level) for level in range(34) for index in range(256))),
    ]
    header_size = 12
    body = bytearray()
    directory = bytearray()
    for lump_name, data in lumps:
        offset = header_size + len(body)
        body.extend(data)
        directory.extend(struct.pack("<II8s", offset, len(data), name(lump_name)))
    header = struct.pack("<4sII", b"IWAD", len(lumps), header_size + len(body))
    return header + body + directory


def write_fixture(path: Path) -> Path:
    path.write_bytes(make_wad())
    return path
