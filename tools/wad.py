# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading the WAD container: its directory, a map's lumps, fixed-size records."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import struct
from typing import Iterable

MAP_LUMPS = (
    "THINGS", "LINEDEFS", "SIDEDEFS", "VERTEXES", "SEGS",
    "SSECTORS", "NODES", "SECTORS", "REJECT", "BLOCKMAP",
)


class WadError(ValueError):
    """Raised for malformed or unsupported WAD input."""


@dataclass(frozen=True)
class Lump:
    name: str
    offset: int
    size: int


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


def checked_slice(data: bytes, offset: int, size: int, label: str) -> bytes:
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise WadError(f"{label} lies outside its lump")
    return data[offset : offset + size]
