# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading the WAD container: its directory, a map's lumps, fixed-size records.  And WADs that add to another one."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import struct
from typing import Iterable, Sequence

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


def _directory(data: bytes) -> list[Lump]:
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
        if size and (offset > len(data) or size > len(data) - offset):
            raise WadError(f"lump {index} lies outside the file")
        lumps.append(Lump(name_bytes(raw_name), offset if size else 0, size))
    return lumps


class Wad:
    """The WAD of a game, and what others add to it, as with the original's option -file.

    All lumps are in one directory then, and of those with the same name the last one
    counts (W_CheckNumForName), so the others can also replace what the game has.  But
    which game it is depends on what is in its own WAD, whose lumps are the first ones.
    """

    def __init__(self, data: bytes, source: str, added: Sequence[tuple[bytes, str]] = ()):
        files = [(data, source), *added]
        self.data = b"".join(data for data, _ in files)
        self.source = " with ".join(source for _, source in files)
        self.sha256 = hashlib.sha256(self.data).hexdigest()
        lumps, start = [], 0
        for data, source in files:
            try:
                lumps += [Lump(lump.name, start + lump.offset, lump.size) for lump in _directory(data)]
            except WadError as error:
                raise WadError(f"{source}: {error}" if added else str(error)) from None
            if not start:
                self.game, self.own = frozenset(lump.name for lump in lumps), len(lumps)
            start += len(data)
        self.lumps = tuple(lumps)

    def bytes(self, lump: Lump) -> bytes:
        return self.data[lump.offset : lump.offset + lump.size]

    def place(self, name: str) -> int | None:
        """Where in the directory the lump is that counts under a name, if there is one."""
        return next((index for index in range(len(self.lumps) - 1, -1, -1) if self.lumps[index].name == name), None)

    def lump(self, name: str) -> Lump:
        index = self.place(name)
        if index is None:
            raise WadError(f"required lump {name} is missing")
        return self.lumps[index]

    def between(self, start: str, end: str) -> list[str]:
        """The names of the lumps between two markers, or nothing if there are no such markers."""
        first, last = self.place(start), self.place(end)
        if first is None and last is None:
            return []
        if first is None or last is None or last < first:
            raise WadError(f"there have to be ordered {start}/{end} markers")
        return [lump.name for lump in self.lumps[first + 1 : last]]

    def map(self, marker: str) -> dict[str, Lump]:
        index = self.place(marker)
        if index is None:
            raise WadError(f"map marker {marker} is missing")
        found: dict[str, Lump] = {}
        for candidate in self.lumps[index + 1 : index + 1 + len(MAP_LUMPS)]:
            if candidate.name in MAP_LUMPS:
                found[candidate.name] = candidate
        missing = {"THINGS", "LINEDEFS", "SIDEDEFS", "VERTEXES", "SECTORS"} - found.keys()
        if missing:
            raise WadError(f"{marker} is missing: {', '.join(sorted(missing))}")
        return found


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
