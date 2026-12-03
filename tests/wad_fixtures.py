"""Small original test WAD; no Doom assets are required by the unit tests."""

from __future__ import annotations

import struct
from pathlib import Path


def name(value: str) -> bytes:
    return value.encode("ascii").ljust(8, b"\0")


def make_wad() -> bytes:
    lumps: list[tuple[str, bytes]] = [
        ("E1M1", b""),
        ("THINGS", struct.pack("<hhHHH", 0, 0, 0, 1, 7)),
        ("VERTEXES", b"".join(struct.pack("<hh", *point) for point in ((-128, -128), (128, -128), (128, 128), (-128, 128)))),
        ("SIDEDEFS", struct.pack("<hh8s8s8sH", 0, 0, name("STARTAN"), name("-"), name("STARTAN"), 0)),
        ("LINEDEFS", b"".join(struct.pack("<HHHHHHH", index, (index + 1) % 4, 1, 0, 0, 0, 0xFFFF) for index in range(4))),
        ("SECTORS", struct.pack("<hh8s8sHHH", 0, 128, name("FLOOR0_1"), name("CEIL1_1"), 160, 0, 0)),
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
