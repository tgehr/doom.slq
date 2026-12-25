# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading the WAD container: its directory, a map's lumps, fixed-size records.  And WADs that add to another one.

How one is merged into another one follows w_merge.c of Chocolate Doom (Copyright (C) 2005-2014
Simon Howard), and what Boom does instead w_wad.c of PrBoom+ 2.6.66 (Copyright (C) 1999 by id
Software, Chi Hoang, Lee Killough, Jim Flynn, Rand Phares, Ty Halderman; Copyright (C) 2001-2006
by Jess Haas, Nicolas Kalkhof, Colin Phipps, Florian Schulze).
"""

from __future__ import annotations

import copy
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


def _section(lumps: Sequence[Lump], *prefixes: str) -> range | None:
    """The places between the markers with one of these letters, if there are any."""
    def first(word: str) -> int:
        return next((place for prefix in prefixes for place, lump in enumerate(lumps) if lump.name == f"{prefix}_{word}"), -1)

    start, end = first("START"), first("END")
    return range(start + 1, end) if 0 <= start < end else None


def merged(game: Sequence[Lump], more: Sequence[Lump]) -> list[Lump]:
    """The directory of a WAD after another one has been merged into it, as Chocolate Doom's option -merge does it.

    The sprites and the flats of the other one come to the end of those that are there, and
    take the place of the ones that are the same.  Sprites are if nothing is left that they show.
    """
    flats, sprites = ([more[place] for place in _section(more, kind, 2 * kind) or ()] for kind in "FS")
    if _section(game, "F") is None or _section(game, "S") is None:
        raise WadError("the WAD of the game has no markers around its sprites or its flats")
    names = {lump.name for lump in flats}
    # Which lump shows a frame from an angle, or all of them for 0: the last one that says so.
    views: dict[str, tuple[str, int]] = {}

    def shown(name: str) -> list[str] | None:
        """What a lump of that name shows, by sprite, frame and angle, or nothing if this is not the name of a sprite."""
        pairs = [name[place:place + 2] for place in range(4, len(name), 2)]
        if not pairs or not all(len(pair) == 2 and pair[1].isdigit() for pair in pairs):
            return None
        return [name[:4] + pair[0] + angle for pair in pairs for angle in ("12345678" if pair[1] == "0" else pair[1])]

    here = [("game", place, game[place]) for place in _section(game, "S") or ()]
    there = [("more", place, lump) for place, lump in enumerate(sprites)]
    for whose, place, lump in (*here, *there):
        views.update(dict.fromkeys(shown(lump.name) or (), (whose, place)))

    def needed(whose: str, place: int, lump: Lump) -> bool:
        seen = shown(lump.name)
        return seen is None or any(views[view] == (whose, place) for view in seen)

    result, inside = [], ""
    for place, lump in enumerate(game):
        if inside and lump.name == f"{inside}_END":
            result += flats if inside == "F" else [each for whose, number, each in there if needed(whose, number, each)]
            inside = ""
        elif inside == "F" and lump.name in names or inside == "S" and not needed("game", place, lump):
            continue
        elif not inside and lump.name in ("F_START", "S_START"):
            inside = lump.name[0]
        result.append(lump)
    for lump in more:
        if inside:
            inside = "" if lump.name in (f"{inside}_END", 2 * inside + "_END") else inside
        elif lump.name in ("F_START", "FF_START", "S_START", "SS_START"):
            inside = lump.name[0]
        else:
            result.append(lump)
    return result


class Wad:
    """The WAD of a game, and what others add to it, as with the original's option -file.

    All lumps are in one directory then, and of those with the same name the last one
    counts (W_CheckNumForName), so the others can also replace what the game has.  But
    which game it is depends on what is in its own WAD.  Some can be merged into it before that.
    """

    def __init__(self, data: bytes, source: str, added: Sequence[tuple[bytes, str]] = (), merging: Sequence[tuple[bytes, str]] = ()):
        files = [(data, source), *merging, *added]
        self.data = b"".join(data for data, _ in files)
        self.source = " with ".join(source for _, source in files)
        self.sha256 = hashlib.sha256(self.data).hexdigest()
        lumps, start = [], 0
        for number, (data, source) in enumerate(files):
            try:
                each = [Lump(lump.name, start + lump.offset if lump.size else 0, lump.size) for lump in _directory(data)]
            except WadError as error:
                raise WadError(f"{source}: {error}" if len(files) > 1 else str(error)) from None
            if not number:
                self.game, self._end = frozenset(lump.name for lump in each), len(data)
            lumps = merged(lumps, each) if 0 < number <= len(merging) else [*lumps, *each]
            start += len(data)
        self.lumps = tuple(lumps)
        self.spaces: dict[str, range] = {}

    def for_boom(self) -> Wad:
        """The same in the order that it has in Boom (W_CoalesceMarkedResource).

        What is between markers for sprites, flats or colour maps in any of the files comes together at the
        end, with each kind in a space of its own: other lumps can have the same names.
        """
        rest, sections = list(self.lumps), {}
        for kind in "SFC":
            others, marked, inside = [], [], False
            for lump in rest:
                if lump.name in (f"{kind}_START", f"{kind}{kind}_START"):
                    inside = True
                elif lump.name in (f"{kind}_END", f"{kind}{kind}_END"):
                    inside = False
                elif not inside:
                    others.append(lump)
                elif kind != "S" or lump.size > 8:
                    marked.append(lump)
            rest, sections[kind] = others, marked
        found = copy.copy(self)
        found.spaces = {"": range(len(rest))}
        for kind, marked in sections.items():
            rest.append(Lump(f"{kind}_START", 0, 0))
            found.spaces[kind] = range(len(rest), len(rest) + len(marked))
            rest += [*marked, Lump(f"{kind}_END", 0, 0)]
        found.lumps = tuple(rest)
        return found

    def is_own(self, lump: Lump) -> bool:
        """Whether something with a content is from the WAD of the game."""
        return lump.offset < self._end

    def bytes(self, lump: Lump) -> bytes:
        return self.data[lump.offset : lump.offset + lump.size]

    def place(self, name: str, *spaces: str) -> int | None:
        """Where in the directory the lump is that counts under a name, if there is one.

        In Boom it matters in which space, or in which ones after each other: S for sprites, F for flats and C for
        colour maps; without one it is that of all else.
        """
        for space in spaces or ("",):
            for index in reversed(self.spaces.get(space, range(len(self.lumps)))):
                if self.lumps[index].name == name:
                    return index
        return None

    def lump(self, name: str, *spaces: str) -> Lump:
        index = self.place(name, *spaces)
        if index is None:
            raise WadError(f"required lump {name} is missing")
        return self.lumps[index]

    def between(self, start: str, end: str) -> list[str]:
        """The names of the lumps between two markers, or nothing if there are no such markers."""
        if self.spaces:
            return [self.lumps[index].name for index in self.spaces[start[0]]]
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
