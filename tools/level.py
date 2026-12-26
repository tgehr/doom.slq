# SPDX-License-Identifier: GPL-2.0-or-later
"""Maps as the tables that the simulation reads.

The records and what is derived from them (line lists and block boxes of the
sectors, sound origins, which sector a subsector belongs to) follow p_setup.c,
the choice of things follows P_LoadThings and P_SpawnMapThing of p_mobj.c, the
switch and scrolling effects follow p_switch.c and p_spec.c, and the skies
G_InitNew of g_game.c of the Doom source as distributed with doomgeneric
(Copyright (C) 1993-1996 id Software, Inc.; Copyright (C) 2005-2014 Simon Howard).
How Boom reads a map follows the same files of PrBoom+ 2.6.66 (see tools/boom.py).

One generated module can hold several maps.  Everything is numbered through
all of them, so that a line, a sector or a node is the same number wherever it
is mentioned.  There is changing state for the lines and the sectors of the level
that is being played: as many records as the next power of two after the most that
a map has, and the low bits of a number say which one is its own.

The sides of the lines are numbered 2 * line for the right (front) side and
2 * line + 1 for the left one, not by their place in SIDEDEFS.

What each entry of these tables consists of is in src/tables.slq.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import math
import re
import struct
from typing import Sequence

from tools import boom as boom_levels, doom_info, doom_screens
from tools.tables import Table, packed, packed_list, starts
from tools.wad import Wad, WadError, checked_slice, name_bytes, records

NONE = 0xFFFF
SUBSECTOR = 0x8000
FIXED = 1 << 16
MAX_RADIUS = 32
BLOCK = 128
ANG45 = 0x20000000
AMBUSH = 8
ONLY_NETGAMES = 16
NOT_IN_DEATHMATCHES, NOT_COOPERATIVE = 32, 64  # only in Boom
MOST_PLAYERS = 4
# Marks of starts: those of the players have their numbers, and the others are for deathmatches.
DEATHMATCH_START = 11
MOST_DEATHMATCH_STARTS = 10
RETURNING_ITEMS = 128  # at a time, in a deathmatch (ITEMQUESIZE)
# Doom II monsters: P_LoadThings stops reading at the first of them in Doom 1.
_DOOM_2_ONLY = {68, 64, 88, 89, 69, 67, 71, 65, 66, 84}
# These drop their weapon, or ammunition for it (P_KillMobj).
_LEAVE_SOMETHING = {"POSSESSED", "SHOTGUY", "CHAINGUY", "WOLFSS"}
# What a line has that means nothing to the original gets this number, which does not either.
UNKNOWN_SPECIAL = 78
SCROLLING = 48
DONUT = 9
TWOSIDED = 4  # a flag of a line
# Pairs of switch textures, in the order in which P_ChangeSwitchTexture tries
# them; the shareware game has only the first table, and only Doom II the third.
_SWITCHES = """BRCOM BRN1 BRN2 BRNGN BROWN COMM COMP DIRT EXIT GRAY GRAY1 METAL PIPE SLAD STARG STON1 STON2
STONE STRTN""".split()
_REGISTERED_SWITCHES = "BLUE CMT GARG GSTON HOT LION SATYR SKIN VINE WOOD".split()
_DOOM_2_SWITCHES = "PANEL ROCK MET2 WDMET BRIK MOD1 ZIM STON6 TEK MARB SKULL".split()
MARKER = re.compile(r"E[0-9]M[0-9]|MAP[0-9]{2}")


@dataclass(frozen=True)
class Line:
    v1: int
    v2: int
    flags: int
    special: int
    tag: int
    sides: tuple[int, int]  # as stored: indices into SIDEDEFS, or NONE


@dataclass(frozen=True)
class SideDef:
    x_offset: int
    y_offset: int
    upper: str
    lower: str
    middle: str
    sector: int


@dataclass(frozen=True)
class SectorDef:
    floor: int
    ceiling: int
    floor_flat: str
    ceiling_flat: str
    light: int
    special: int
    tag: int


@dataclass(frozen=True)
class Spawn:
    x: int
    y: int
    angle: int
    kind: int  # position in doom_info.TYPES
    # Bits 0 to 2: present in easy, medium, hard games; bit 3: deaf; bit 4: only in network
    # games; bits 5 and 6: not in a deathmatch, or a cooperative network game.  Of the start of a
    # player, bits 4 and 5 say whose it is.
    options: int


def place_of(marker: str) -> tuple[int, int]:
    """Episode and number of a map; in Doom II, whose maps are MAP01 to MAP32, there is DOOM_2 in the place of an episode."""
    return doom_screens.DOOM_2 if marker.startswith("MAP") else int(marker[1]), int(marker[3:])


def marker_of(episode: int, number: int) -> str:
    """What a map is called, in one of the episodes or in Doom II."""
    return f"MAP{number:02d}" if episode == doom_screens.DOOM_2 else f"E{episode}M{number}"


def pack_of(wad: Wad) -> str:
    """Which of the games with the 32 levels of Doom II this is.

    The parts of Final Doom have walls that Doom II has not.  Freedoom has them, too, but says who it is.
    """
    if "FREEDOOM" in wad.game:
        return "doom2"
    return "tnt" if "REDTNT2" in wad.game else "plutonia" if "CAMO1" in wad.game else "doom2"


def spawn_angle(raw: int) -> int:
    """ANG45 * (mthing->angle / 45), with C's truncating division."""
    angle = raw - 0x10000 if raw & 0x8000 else raw
    octants = abs(angle) // 45
    return ANG45 * (-octants if angle < 0 else octants) & 0xFFFFFFFF


def read_texture_order(wad: Wad) -> list[str]:
    """Return original absolute indices in TEXTURE1-then-TEXTURE2 order."""
    texture_lumps = [wad.lump("TEXTURE1")]
    try:
        texture_lumps.append(wad.lump("TEXTURE2"))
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


class Level:
    """A map, for games of up to so many players.

    The original ends when a wall or a floor has a name that is not in the WAD.  Without its limits
    there is no texture there, or sky, as in Crispy Doom, and ``lost`` has these names.
    """

    def __init__(self, wad: Wad, marker: str, players: int = 1, limits: bool = True, boom: bool = False):
        self.marker = marker
        self.players = players
        self.boom = boom  # whether it is played by the rules of Boom
        self.episode, self.number = place_of(marker)
        self.commercial = self.episode == doom_screens.DOOM_2  # as the original calls it
        lumps = wad.map(marker)

        def read(name: str, size: int, fmt: str) -> list[tuple]:
            if name not in lumps:
                raise WadError(f"{marker} is missing: {name}")
            return list(records(wad.bytes(lumps[name]), f"{marker}/{name}", size, fmt))

        self.retail = not self.commercial and "E4M1" in wad.game
        self.shareware = not self.commercial and not self.retail and "E3M1" not in wad.game
        # The secret maps of Doom II have been left out in Germany.
        self.secrets = not self.commercial or wad.place("MAP31") is not None
        self.vertices = read("VERTEXES", 4, "<hh")
        self.lost: set[str] = set()

        def flat(raw: bytes) -> str:
            name = name_bytes(raw)
            if limits or wad.place(name, "F") is not None:
                return name
            self.lost.add(name)
            return doom_info.said("F_SKY1")

        self.sectors = [
            SectorDef(floor, ceiling, flat(low), flat(high), light, special, tag)
            for floor, ceiling, low, high, light, special, tag in read("SECTORS", 26, "<hh8s8shhh")
        ]
        textures = read_texture_order(wad)
        there = set(textures)
        self.switches = boom_levels.switches(wad) if boom else None
        if self.switches is not None:
            self.switches = [each for each in self.switches if {*each[:2]} <= there]

        def texture(raw: bytes) -> str:
            """A hyphen stands for no texture, whatever follows it, and so does number 0, which the first texture has."""
            name = name_bytes(raw)
            if name.startswith("-") or name in textures[:1]:
                return "-"
            if limits or name in there:
                return name
            self.lost.add(name)
            return "-"

        self.lines = [
            Line(v1, v2, flags, special if boom or 0 <= special < len(doom_info.LINE_SPECIALS) else UNKNOWN_SPECIAL, tag, (right, left))
            for v1, v2, flags, special, tag, right, left in read("LINEDEFS", 14, "<HHHHhHH" if boom else "<HHHhhHH")
        ]
        if boom:
            # A line without a side in front gets the first one of the map, and one without the other side is not two-sided.
            self.lines = [
                replace(line, sides=(line.sides[0] if line.sides[0] != NONE else 0, line.sides[1]), flags=line.flags & ~(TWOSIDED * (line.sides[1] == NONE)))
                for line in self.lines
            ]
        names = boom_levels.Names(wad, self.lines) if boom else None
        self.sides = []
        for x, y, *pictures, sector in read("SIDEDEFS", 30, "<hh8s8s8sH"):
            if names is not None:
                pictures = names.textures(len(self.sides), sector, *pictures)
            self.sides.append(SideDef(x, y, *map(texture, pictures), sector))
        self._check(marker)
        self.segs = read("SEGS", 12, "<HHHHHH")
        self.subsectors = read("SSECTORS", 4, "<HH")
        self.nodes = read("NODES", 28, "<hhhhhhhhhhhhHH")
        if not self.segs or not self.subsectors:
            raise WadError(f"{marker} has no nodes; run a node builder on it")
        self._check_nodes()
        self._read_blockmap(wad.bytes(lumps["BLOCKMAP"]) if "BLOCKMAP" in lumps else b"")
        self.spawns = self._choose_things(read("THINGS", 10, "<hhHhH"))
        self._group_lines()
        self.currents = boom_levels.currents(self) if boom else []
        self.surfaces, self.floor_lights, self.ceiling_lights = (boom_levels.taken_from(self, special) if boom else {} for special in (242, 213, 261))
        self.skies = boom_levels.skies(self) if boom else {}
        self.color_maps = names.maps if boom else {}
        self.filters = boom_levels.filters(self, names) if boom else {}
        self.reject = self._read_reject(wad.bytes(lumps["REJECT"]) if "REJECT" in lumps else b"")

    def _check(self, marker: str) -> None:
        for line in self.lines:
            if line.v1 >= len(self.vertices) or line.v2 >= len(self.vertices):
                raise WadError(f"{marker}/LINEDEFS contains an invalid vertex reference")
            if line.sides == (NONE, NONE) and not line.special:
                continue  # one that is only in the way, and belongs to no sector
            if line.sides[0] >= len(self.sides) or (line.sides[1] != NONE and line.sides[1] >= len(self.sides)):
                raise WadError(f"{marker}/LINEDEFS contains an invalid sidedef reference")
            for side in (self.sides[number] for number in line.sides if number != NONE):
                if side.sector >= len(self.sectors):
                    raise WadError(f"{marker}/SIDEDEFS references invalid sector {side.sector}")

    def _check_nodes(self) -> None:
        for v1, v2, _, line, which, _ in self.segs:
            if max(v1, v2) >= len(self.vertices):
                raise WadError(f"{self.marker}/SEGS references a vertex that is not there")
            if line >= len(self.lines) or which > 1 or self.lines[line].sides[which] == NONE:
                raise WadError(f"{self.marker}/SEGS references a side that is not there")
        for count, first in self.subsectors:
            if first >= len(self.segs) or first + count > len(self.segs):
                raise WadError(f"{self.marker}/SSECTORS references segs that are not there")
        seen, ahead = set(), [len(self.nodes) - 1] if self.nodes else []
        while ahead:
            number = ahead.pop()
            if number in seen or number >= len(self.nodes):
                raise WadError(f"{self.marker}/NODES does not have a tree")
            seen.add(number)
            for child in self.nodes[number][12:]:
                if not child & SUBSECTOR:
                    ahead.append(child)
                elif child & ~SUBSECTOR >= len(self.subsectors):
                    raise WadError(f"{self.marker}/NODES references a subsector that is not there")

    def side(self, line: int, which: int) -> SideDef | None:
        number = self.lines[line].sides[which]
        return None if number == NONE else self.sides[number]

    def shares_sides(self) -> bool:
        """Whether an entry of SIDEDEFS belongs to several lines, which some tools do to save space."""
        used = [number for line in self.lines for number in line.sides if number != NONE]
        return len(set(used)) < len(used)

    def reach(self, line: int) -> tuple[int, int]:
        """How far a line goes in both directions, 16.16."""
        (x1, y1), (x2, y2) = (self.vertices[vertex] for vertex in (self.lines[line].v1, self.lines[line].v2))
        return x2 - x1 << 16, y2 - y1 << 16

    def side_sector(self, line: int, which: int) -> int:
        side = self.side(line, which)
        return NONE if side is None else side.sector

    def _read_blockmap(self, data: bytes) -> None:
        if self.boom and (len(data) < 8 or len(data) >= 2 << 16):
            self.block_x, self.block_y, self.block_width, self.block_height, self.block_lists = boom_levels.blockmap(self)
            return
        if len(data) < 8 or len(data) % 2:
            raise WadError(f"{self.marker} has no usable BLOCKMAP")
        words = struct.unpack(f"<{len(data) // 2}H", data)
        self.block_x, self.block_y = struct.unpack_from("<hh", data)
        self.block_width, self.block_height = words[2], words[3]
        self.block_lists = []
        for block in range(self.block_width * self.block_height):
            found = []
            try:
                # Every list starts with a 0, which the original takes for a line, too.
                position = words[4 + block] + self.boom
                while words[position] != NONE:
                    found.append(words[position])
                    position += 1
            except IndexError:
                raise WadError(f"{self.marker}/BLOCKMAP has lists that do not end") from None
            if any(line >= len(self.lines) for line in found):
                raise WadError(f"{self.marker}/BLOCKMAP references an invalid linedef")
            self.block_lists.append(found)

    def _read_reject(self, data: bytes) -> bytes:
        """If this table is too short, the original reads what comes after it in the memory (PadRejectArray).

        That is the head of the next block, which has the lines around all sectors: its size, whose it is and for how long.
        In Boom there is nothing.
        """
        lines = sum(map(len, self.sector_lines)) + sum(line.sides[0] == NONE for line in self.lines)
        head = struct.pack("<4I", (4 * lines + 3 & ~3) + 24, 0, 50, 0x1D4A11)
        size = (len(self.sectors) ** 2 + 7) // 8
        return data if len(data) >= size else (data + (b"" if self.boom else head)).ljust(size, b"\0")

    def _choose_things(self, things: list[tuple]) -> list[Spawn]:
        """What P_LoadThings puts into games of some skill, in order, and where players start.

        The original remembers the last start of each player, for those who start again.
        It does not survive that there is none; here such a player starts where the first one does,
        and the first one at a place for deathmatches, if the level is only for those.
        """
        chosen = []
        starts: dict[int, Spawn] = {}
        arenas = []
        for x, y, angle, number, options in things:
            if number in _DOOM_2_ONLY and not self.commercial:
                if self.boom:
                    continue
                break
            if 1 <= number <= MOST_PLAYERS:
                starts[number] = Spawn(x, y, spawn_angle(angle), doom_info.TYPE_NUMBER["PLAYER"], 7 | number - 1 << 4)
                if number <= self.players:
                    chosen.append(starts[number])
                continue
            if number == DEATHMATCH_START:
                arenas.append(Spawn(x, y, spawn_angle(angle), doom_info.TYPE_NUMBER["PLAYER"], 0))
                continue
            if number <= 0 or options & ONLY_NETGAMES and self.players == 1 or not options & 7:
                continue
            if number not in doom_info.TYPE_OF_THING:
                if self.boom:
                    continue
                raise WadError(f"{self.marker}/THINGS contains the unknown type {number} at ({x}, {y})")
            kept = 7 | AMBUSH | ONLY_NETGAMES | self.boom * (NOT_IN_DEATHMATCHES | NOT_COOPERATIVE)
            chosen.append(Spawn(x, y, spawn_angle(angle), doom_info.TYPE_OF_THING[number], options & kept))
        if 1 not in starts:
            if not arenas:
                raise WadError(f"{self.marker} has no player-one start")
            starts[1] = replace(arenas[0], options=7)
            chosen.append(starts[1])
        for number in range(2, MOST_PLAYERS + 1):
            if number not in starts:
                starts[number] = replace(starts[1], options=7 | number - 1 << 4)
                if number <= self.players:
                    chosen.append(starts[number])
        self.starts = [starts[number] for number in range(1, MOST_PLAYERS + 1)]
        # The original refuses a deathmatch where there are fewer than four places to start.
        self.arenas = (arenas if len(arenas) >= MOST_PLAYERS else arenas + self.starts)[:None if self.boom else MOST_DEATHMATCH_STARTS]
        return chosen

    def _group_lines(self) -> None:
        """P_GroupLines: the lines around each sector, its blocks, its centre."""
        around: list[list[int]] = [[] for _ in self.sectors]
        for index in range(len(self.lines)):
            front, back = self.side_sector(index, 0), self.side_sector(index, 1)
            if front != NONE:
                around[front].append(index)
            if back not in (NONE, front):
                around[back].append(index)
        self.sector_lines = around
        self.block_boxes = []
        self.sound_origins = []
        for lines in around:
            points = [self.vertices[v] for line in lines for v in (self.lines[line].v1, self.lines[line].v2)]
            if not points:
                self.block_boxes.append((0, -1, 0, -1))
                # That of nothing, whose least number is the highest, and in Boom each is halved by itself.
                self.sound_origins.append((-self.boom, -self.boom))
                continue
            left, right = min(x for x, _ in points), max(x for x, _ in points)
            bottom, top = min(y for _, y in points), max(y for _, y in points)
            self.block_boxes.append((
                max((left - self.block_x - MAX_RADIUS) // BLOCK, 0),
                min((right - self.block_x + MAX_RADIUS) // BLOCK, self.block_width - 1),
                max((bottom - self.block_y - MAX_RADIUS) // BLOCK, 0),
                min((top - self.block_y + MAX_RADIUS) // BLOCK, self.block_height - 1),
            ))
            # The original adds both ends first, for which they can be too far away.
            self.sound_origins.append(tuple(
                a * FIXED // 2 + b * FIXED // 2 if self.boom else (((a + b) * FIXED + (1 << 31)) % (1 << 32) - (1 << 31)) // 2
                for a, b in ((left, right), (bottom, top))
            ))

    def exits(self) -> list[int]:
        """The line that each one can lead to silently, counted from 1, or 0: the first other one with its tag and two sides (EV_SilentLineTeleport)."""
        if not self.boom:
            return [0] * len(self.lines)
        tagged: dict[int, list[int]] = {}
        for number, line in enumerate(self.lines):
            if line.sides[1] != NONE:
                tagged.setdefault(line.tag, []).append(number)
        return [next((other + 1 for other in tagged.get(line.tag, ()) if other != number), 0) for number, line in enumerate(self.lines)]

    def sector_at(self, x: int, y: int) -> int:
        """R_PointInSubsector: the sector of a point."""
        def half(number: int) -> int:
            """What is left of a product or a distance, 16.16, in 32 bits."""
            return (number + (1 << 31) & 0xFFFFFFFF) - (1 << 31)

        child = len(self.nodes) - 1 if self.nodes else SUBSECTOR
        while not child & SUBSECTOR:
            nx, ny, ndx, ndy = self.nodes[child][:4]
            dx, dy = half((x - nx) * FIXED), half((y - ny) * FIXED)
            if ndx == 0:
                left = ndy > 0 if x <= nx else ndy < 0
            elif ndy == 0:
                left = ndx < 0 if y <= ny else ndx > 0
            elif ((ndy < 0) != (ndx < 0)) != ((dx < 0) != (dy < 0)):
                left = (ndy < 0) != (dx < 0)
            else:
                left = half(dy * ndx >> 16) >= half(ndy * dx >> 16)
            child = self.nodes[child][12 + left]
        return self.side_sector(*self.segs[self.subsectors[child & ~SUBSECTOR][1]][3:5])

    def has_donut_at_wall(self) -> bool:
        """Whether some donut has no floor outside, for which the original then takes flat number 22 (DonutOverrun)."""
        tags = {line.tag for line in self.lines if line.special == DONUT}
        for pillar, lines in enumerate(self.sector_lines):
            if self.sectors[pillar].tag in tags and lines and self.lines[lines[0]].flags & TWOSIDED:
                front, back = self.side_sector(lines[0], 0), self.side_sector(lines[0], 1)
                ring = back if front == pillar else front
                behind = (self.side_sector(line, 1) for line in self.sector_lines[ring]) if ring != NONE else ()
                if next((sector for sector in behind if sector != pillar), pillar) == NONE:
                    return True
        return False

    def node_depth(self) -> int:
        """Most nodes on a path from the root to a subsector."""
        def depth(child: int) -> int:
            if child & SUBSECTOR or not self.nodes:
                return 0
            return 1 + max(depth(self.nodes[child][12]), depth(self.nodes[child][13]))
        return depth(len(self.nodes) - 1)

    def bounds(self) -> list[int]:
        """AM_findMinMaxBoundaries: least and greatest x and y of the vertices, in 16.16."""
        found = []
        for axis in (0, 1):
            least, greatest = 0x7FFFFFFF, -0x7FFFFFFF
            for vertex in self.vertices:
                # A vertex that is less than all before it does not count for the maximum.
                if vertex[axis] * FIXED < least:
                    least = vertex[axis] * FIXED
                elif vertex[axis] * FIXED > greatest:
                    greatest = vertex[axis] * FIXED
            found += [least, greatest]
        return found

    def switch_names(self) -> list[tuple[str, str]]:
        if self.switches is not None:
            game = 1 if self.shareware else 3 if self.commercial else 2
            return [(off, on) for off, on, first in self.switches if first <= game]
        names = _SWITCHES if self.shareware else _SWITCHES + _REGISTERED_SWITCHES
        return [tuple(doom_info.said(f"SW{face}{name}") for face in (1, 2)) for name in (names + _DOOM_2_SWITCHES if self.commercial else names)]

    def sky(self) -> str:
        """The texture behind the sky of a game that starts with this map."""
        number = (1 if self.number < 12 else 2 if self.number < 21 else 3) if self.commercial else self.episode
        return doom_info.said(f"SKY{number}")

    def texture_names(self) -> set[str]:
        """Textures on the sides of the map, with the other face of every switch."""
        used = {
            name for line in range(len(self.lines)) for which in (0, 1)
            if (side := self.side(line, which)) is not None
            for name in (side.upper, side.lower, side.middle)
        } - {"-"}
        return self._with_switches(used)

    def gratings(self) -> set[str]:
        """Textures in the middle of lines with two sides, or that say so."""
        return self._with_switches({
            side.middle for line, each in enumerate(self.lines) if each.flags & TWOSIDED
            for side in (self.side(line, 0), self.side(line, 1)) if side is not None
        } - {"-"})

    def _with_switches(self, used: set[str]) -> set[str]:
        for pair in self.switch_names():
            if used & set(pair):
                used |= set(pair)
        return used

    def weapons(self) -> set[int]:
        """Weapons of this version of the game, and whatever else lies around in the level."""
        weapon = doom_info.PICKUP_CLASSES.index("weapon")
        around = {pickup.what for spawn in self.spawns for pickup in [doom_info.pickup_of(doom_info.TYPES[spawn.kind])] if pickup.kind == weapon}
        missing = {5, 6, 8} if self.shareware else set() if self.commercial else {8}
        return around | set(range(9)) - missing

    def object_types(self) -> set[str]:
        """Every type of object that can be in this level at some time."""
        # The fog of teleports also comes when monsters come back on the highest skill level.
        names = {doom_info.TYPES[spawn.kind].name for spawn in self.spawns} | {"PUFF", "BLOOD", "TFOG"}
        if self.players > 1:
            names.add("IFOG")  # an item comes back
        return doom_info.companions(names, self.weapons())

    def actions(self) -> set[str]:
        """Every action that something in this level can have."""
        return doom_info.actions_of(self.object_types(), self.weapons())

    def cast(self) -> set[str]:
        """Who is shown at the end of Doom II, if that comes after this map."""
        return {kind for _, kind in doom_screens.CAST} if self.commercial and self.number == doom_screens.LAST_MAP else set()

    def states(self) -> set[str]:
        """Every state that can be on screen in this level or after it.

        A player's own body only counts if somebody else can be there, or a second start
        puts one there.
        """
        states: set[str] = set()
        for weapon in self.weapons():
            states |= doom_info.weapon_states(doom_info.WEAPONS[weapon])
        bodies = sum(spawn.kind == 0 for spawn in self.spawns)
        for name in (self.object_types() if bodies > 1 else self.object_types() - {"PLAYER"}) | self.cast():
            states |= doom_info.object_states(doom_info.TYPES[doom_info.TYPE_NUMBER[name]])
        return states

    def thing_limit(self) -> int:
        """Slots for things: what the map starts with, and room for what comes later.

        A sector has at most one light effect and hardly ever more than one
        mover.  Some monsters leave something behind when they die, and there can be two
        shots of each that shoots, or what comes of them.  All else, such as the shots of players,
        fog and blood, shares the fixed part.  Pain elementals stop at 21 lost souls, but
        the brain at the end of Doom II goes on putting monsters into its level, and a
        patch can make anything shoot anything.
        """
        def room(spawn: Spawn) -> int:
            kind = doom_info.TYPES[spawn.kind]
            return 1 + (kind.name in _LEAVE_SOMETHING) + 2 * (kind.missile != "NULL")

        busy = sum(sector.special != 0 or sector.tag != 0 for sector in self.sectors)
        moving = len(self.currents)
        most = max(sum(room(spawn) for spawn in self.spawns if spawn.options & bit) for bit in (1, 2, 4))
        actions = self.actions()
        more = 256 if {"BrainSpit", "SpawnSound", "SpawnFly"} & actions else 32 if {"PainAttack", "PainDie"} & actions else 0
        if self.players > 1:
            more += 96  # 32 bodies of those who have started again, and more shots
        if not doom_info.acts_as_ever():
            more += 256  # who knows
        return (most + 2 * busy + moving + 128 + more + 31) // 32 * 32

    def scroll_places(self) -> dict[tuple[int, int], int]:
        """Numbers from 1 on for the sides, floors and ceilings that are moved (tools/boom.py), by kind and number."""
        moved = dict.fromkeys((each.kind, each.target) for each in self.currents if each.kind <= boom_levels.CEILING)
        return {place: number for number, place in enumerate(moved, 1)}

    def touch_limit(self) -> int:
        """How many sectors something can touch at once: as many as there are around the lines of three by three blocks."""
        wide, high = self.block_width, self.block_height
        near = [
            {sector for line in lines for which in (0, 1) if (sector := self.side_sector(line, which)) != NONE} for lines in self.block_lists
        ]
        return 1 + max((
            len(set().union(*(near[y * wide + x] for y in range(top, min(top + 3, high)) for x in range(left, min(left + 3, wide)))))
            for top in range(high) for left in range(wide)
        ), default=0)

    def sound_limit(self) -> int:
        """How many sounds there is room for that start in one tic.

        Most of them come from monsters who wake up together, but they only look around every ten tics.
        """
        monsters = max(sum(bool(spawn.options & bit and doom_info.TYPES[spawn.kind].flags & doom_info.FLAGS["COUNTKILL"]) for spawn in self.spawns) for bit in (1, 2, 4))
        return (64 if doom_info.acts_as_ever() else 512) + monsters // 4


def frames(levels: list[Level]) -> list[tuple[str, str]]:
    """(sprite, frame) of every state that can be on screen in one of the levels."""
    names = {name for level in levels for name in level.states()}
    entries = [doom_info.STATES[doom_info.STATE_NUMBER[name]] for name in names - {"TNT1"}]
    return sorted({(state.sprite, state.frame) for state in entries})


def bounds_of_lists(levels: list[Level], limits: bool) -> list[tuple[str, int]]:
    """How much can be seen and crossed at once: as much as in the original, or as much as is in the levels.

    That has room for 256 parts of walls, 128 things, 128 floors and ceilings and 189 lines and things
    that a shot can cross.  Of floors and ceilings there can be twice as many here.  Without
    these limits, parts of walls are more than there are segs, since what is before them can cut them, and
    floors are more than there are sectors, since R_CheckPlane makes others like them.
    """
    walls, planes, things, openings, crossed, on_path = 256, 254, 128, 130, 24, 189
    if not limits:
        def close(level: Level) -> int:
            """Most lines with a special in three by three blocks, more than the largest thing can touch."""
            wide, high = level.block_width, level.block_height
            special = [{line for line in lines if level.lines[line].special} for lines in level.block_lists]
            return max((
                len(set().union(*(special[y * wide + x] for y in range(top, min(top + 3, high)) for x in range(left, min(left + 3, wide)))))
                for top in range(high) for left in range(wide)
            ), default=0)

        segs, sectors = max(len(level.segs) for level in levels), max(len(level.sectors) for level in levels)
        walls, planes = min(max(walls, 4 * segs), 4096), min(max(planes, 4 * sectors), 2046)
        things = min(max(things, *(level.thing_limit() for level in levels)), 4096)
        openings = 514
        crossed = max(crossed, *map(close, levels))
        on_path = 1024
    return [
        ("assetOverruns", int(limits)), ("assetWallLimit", walls), ("assetPlaneLimit", planes), ("assetMarkBits", 8 if planes < 255 else 16),
        ("assetSpriteLimit", things), ("assetOpenings", openings), ("assetCrossLimit", crossed), ("assetPathLimit", on_path),
    ]


def _power_of_two(least: int, count: int) -> int:
    while least < count:
        least *= 2
    return least


def level_scalars(levels: list[Level], room: int = 0, limits: bool = True) -> list[tuple[str, int]]:
    lines, sectors = max(len(level.lines) for level in levels), max(len(level.sectors) for level in levels)
    return [
        ("assetMapCount", len(levels)),
        ("assetPlayers", levels[0].players),
        ("assetSeveral", int(levels[0].players > 1)),
        ("assetBoom", int(levels[0].boom)),
        ("assetSpecialCount", len(doom_info.BOOM_LINE_SPECIALS if levels[0].boom else doom_info.LINE_SPECIALS)),
        # By the rules of Boom, every thing has a list of the sectors that it touches: how many that can be, and room for these lists.
        ("assetTouchLimit", max(level.touch_limit() for level in levels) if levels[0].boom else 1),
        ("assetTouchRoom", 3 * (max(level.thing_limit() for level in levels) + room)),
        # What scrolls there: walls, floors and ceilings, from 1 on.
        ("assetScrollPlaces", 1 + max(len(level.scroll_places()) for level in levels)),
        ("assetCurrentLimit", max(1, *(len(level.currents) for level in levels))),
        # Whether anything has other colours than its picture (MF_TRANSLATION).
        ("assetClothes", int(levels[0].players > 1 or any(kind.flags >> 26 & 3 for kind in doom_info.TYPES))),
        ("assetItemPlaces", RETURNING_ITEMS if levels[0].players > 1 else 0),
        ("assetShareware", int(levels[0].shareware)),
        ("assetRetail", int(levels[0].retail)),
        ("assetSharedSides", int(any(level.shares_sides() for level in levels))),
        ("assetCommercial", int(levels[0].commercial)),
        ("assetHasSecretMaps", int(levels[0].secrets)),
        # The most that a map has, and the records in the state, a power of two.
        ("assetLineLimit", lines),
        ("assetLinePlaces", _power_of_two(16, lines)),
        ("assetSectorLimit", sectors),
        ("assetSectorPlaces", _power_of_two(64, sectors)),
        ("assetBlockLimit", max(len(level.block_lists) for level in levels)),
        ("assetSpawnLimit", max(len(level.spawns) for level in levels)),
        ("assetThingLimit", max(level.thing_limit() for level in levels) + room),
        ("assetEventLimit", max(level.sound_limit() for level in levels)),
        *bounds_of_lists(levels, limits),
        # Loop bounds.
        ("assetNodeDepth", max(level.node_depth() for level in levels)),
        ("assetNodeLimit", max(len(level.nodes) + len(level.subsectors) for level in levels)),
        # Down through a node, and up again past the other side of it.
        ("assetWalkLimit", max(2 * len(level.nodes) + len(level.subsectors) for level in levels) + 1),
        ("assetSubsectorSegsMax", max(count for level in levels for count, _ in level.subsectors)),
        ("assetSectorLinesMax", max(len(lines) for level in levels for lines in level.sector_lines)),
        ("assetBlockLinesMax", max(len(lines) for level in levels for lines in level.block_lists)),
    ]


def level_tables(
    levels: list[Level], textures: dict[str, int], flats: dict[str, int], color_maps: Sequence[str] = ("COLORMAP",), filters: Sequence[str] = ("",)
) -> list[Table]:
    """The tables of the maps; textures, flats, and what else is given are numbered by the caller."""
    columns: dict[str, list[int]] = {}

    def add(**values: Sequence[int]) -> None:
        for name, each in values.items():
            columns.setdefault(name, []).extend(each)

    def count(name: str) -> int:
        return len(columns.get(name, ()))

    def listed(lists: list[list[int]]) -> list[int]:
        """Put these lines into the table of lists, and say where each list starts."""
        first = count("listed")
        add(listed=[line for each in lists for line in each])
        return [first + start for start in starts(map(len, lists))]

    def texture(side: SideDef | None, part: str) -> int:
        return NONE if side is None else textures.get(getattr(side, part), NONE)

    def wrapped(distance: int) -> int:
        """What is left of it in the original, which subtracts numbers of 16.16 bits."""
        return (distance + (1 << 15) & 0xFFFF) - (1 << 15)

    for level in levels:
        lines, sectors, nodes = level.lines, level.sectors, level.nodes
        line_base, sector_base = count("line_x"), count("sector_floor")
        node_base, subsector_base, seg_base = count("node_x"), count("subsector_sector"), count("seg_side")
        ends = [(level.vertices[line.v1], level.vertices[line.v2]) for line in lines]
        sides = [[level.side(line, which) for line in range(len(lines))] for which in (0, 1)]

        def child(value: int) -> int:
            """Nodes from 0 on, and subsectors from -1 down."""
            return -1 - subsector_base - (value & ~SUBSECTOR) if value & SUBSECTOR else node_base + value

        add(
            map_episode=[level.episode], map_number=[level.number], map_level=[doom_screens.level_of(level.episode, level.number)],
            map_root=[child(len(nodes) - 1 if nodes else SUBSECTOR)],
            map_line_first=[line_base], map_lines=[len(lines)], map_sector_first=[sector_base], map_sectors=[len(sectors)],
            map_block_first=[count("block_lines")], map_block_x=[level.block_x * FIXED], map_block_y=[level.block_y * FIXED],
            map_block_width=[level.block_width], map_block_height=[level.block_height],
            map_spawn_first=[count("spawn_x")], map_spawns=[len(level.spawns)], map_reject_first=[count("reject")],
            map_start_first=[count("spawn_x") + len(level.spawns)], map_arenas=[len(level.arenas)],
            map_sky=[textures.get(level.sky(), NONE)],
            map_current_first=[count("current_kind")], map_currents=[len(level.currents)],
            **{f"map_{name}": [value] for name, value in zip(("min_x", "max_x", "min_y", "max_y"), level.bounds())},
        )
        add(
            line_x=[a[0] for a, _ in ends], line_y=[a[1] for a, _ in ends],
            line_dx=[wrapped(b[0] - a[0]) for a, b in ends], line_dy=[wrapped(b[1] - a[1]) for a, b in ends],
            line_filter=[1 + filters.index(level.filters[number]) if number in level.filters else 0 for number in range(len(lines))],
            line_flags=[line.flags for line in lines], line_special=[line.special for line in lines], line_tag=[line.tag for line in lines],
            line_exit=level.exits(),
            offset_x0=[0 if side is None else side.x_offset for side in sides[0]],
            offset_y0=[0 if side is None else side.y_offset for side in sides[0]],
            offset_x1=[0 if side is None else side.x_offset for side in sides[1]],
            offset_y1=[0 if side is None else side.y_offset for side in sides[1]],
        )
        halves = [side for pair in zip(*sides) for side in pair]
        numbers = [number for line in lines for number in line.sides]
        fronts = {number: line for line, number in reversed(list(enumerate(numbers[::2]))) if number != NONE}
        movers = Counter(line.sides[0] for line in lines if line.special == SCROLLING)
        places = level.scroll_places()
        add(
            side_keeper=[line_base + fronts[number] if number in fronts else -1 for number in numbers],
            side_scrollers=[movers[number] for number in numbers],
            side_scroll=[places.get((boom_levels.SIDE, number), 0) for number in numbers],
            side_sector=[NONE if side is None else sector_base + side.sector for side in halves],
            side_upper=[texture(side, "upper") for side in halves],
            side_lower=[texture(side, "lower") for side in halves],
            side_middle=[texture(side, "middle") for side in halves],
        )
        around = [[line_base + line for line in each] for each in level.sector_lines]
        add(
            sector_floor=[sector.floor for sector in sectors], sector_ceiling=[sector.ceiling for sector in sectors],
            sector_floor_flat=[flats[sector.floor_flat] for sector in sectors],
            sector_ceiling_flat=[flats[sector.ceiling_flat] for sector in sectors],
            sector_light=[sector.light for sector in sectors], sector_special=[sector.special for sector in sectors],
            sector_tag=[sector.tag for sector in sectors],
            **{f"sector_{name}_scroll": [places.get((kind, number), 0) for number in range(len(sectors))] for name, kind in (("floor", boom_levels.FLOOR), ("ceiling", boom_levels.CEILING))},
            **{
                f"sector_{name}": [base + others[number] if number in others else NONE for number in range(len(sectors))]
                for name, base, others in (
                    ("height", sector_base, level.surfaces), ("floor_light", sector_base, level.floor_lights),
                    ("ceiling_light", sector_base, level.ceiling_lights), ("sky", line_base, level.skies),
                )
            },
            **{
                f"sector_map_{part}": [color_maps.index(level.color_maps[number][place]) if number in level.color_maps else 0 for number in range(len(sectors))]
                for place, part in enumerate(("below", "between", "above"))
            },
            sector_line_first=listed(around), sector_lines=[len(each) for each in around],
            sector_centre_x=[x for x, _ in level.sound_origins], sector_centre_y=[y for _, y in level.sound_origins],
            **{f"sector_{name}": [box[place] for box in level.block_boxes] for place, name in enumerate(("left", "right", "bottom", "top"))},
        )
        # One bit for each looking sector and each that it could see.
        bits = int.from_bytes(level.reject, "little") & (1 << len(sectors) ** 2) - 1
        add(reject=[bits >> place & (1 << 64) - 1 for place in range(0, len(sectors) ** 2, 64)])

        add(
            node_x=[node[0] for node in nodes], node_y=[node[1] for node in nodes],
            node_dx=[node[2] for node in nodes], node_dy=[node[3] for node in nodes],
            node_right=[child(node[12]) for node in nodes], node_left=[child(node[13]) for node in nodes],
            # A box for each side: the right one, then the left one.
            **{
                f"box_{name}": [box[place] for node in nodes for box in (node[4:8], node[8:12])]
                for place, name in enumerate(("top", "bottom", "left", "right"))
            },
        )
        add(
            seg_x1=[level.vertices[seg[0]][0] for seg in level.segs], seg_y1=[level.vertices[seg[0]][1] for seg in level.segs],
            seg_x2=[level.vertices[seg[1]][0] for seg in level.segs], seg_y2=[level.vertices[seg[1]][1] for seg in level.segs],
            seg_angle=[seg[2] for seg in level.segs], seg_offset=[seg[5] for seg in level.segs],
            seg_side=[2 * (line_base + seg[3]) + seg[4] for seg in level.segs],
        )
        add(
            subsector_sector=[sector_base + level.side_sector(*level.segs[first][3:5]) for _, first in level.subsectors],
            subsector_segs=[count for count, _ in level.subsectors], subsector_first=[seg_base + first for _, first in level.subsectors],
        )
        add(
            block_lines=[len(each) for each in level.block_lists],
            block_first=listed([[line_base + line for line in each] for each in level.block_lists]),
        )
        add(
            current_kind=[each.kind for each in level.currents], current_dx=[each.dx for each in level.currents], current_dy=[each.dy for each in level.currents],
            current_target=[places.get((each.kind, each.target), sector_base + each.target) for each in level.currents],
            current_control=[-1 if each.control < 0 else sector_base + each.control for each in level.currents],
            current_accelerates=[int(each.accelerates) for each in level.currents],
        )
        # Then come the places where somebody can start again: first those of the players.
        spawns = [*level.spawns, *(level.starts + level.arenas if level.players > 1 else [])]
        add(
            spawn_x=[spawn.x for spawn in spawns], spawn_y=[spawn.y for spawn in spawns],
            spawn_type=[spawn.kind for spawn in spawns], spawn_options=[spawn.options for spawn in spawns],
            spawn_octant=[spawn.angle // ANG45 for spawn in spawns], spawn_sector=[sector_base + level.sector_at(spawn.x, spawn.y) for spawn in spawns],
        )

    def records(name: str, *fields: tuple[str, str]) -> Table:
        return packed(name, *((silq_type, columns[column]) for silq_type, column in fields))

    # The two faces of every switch, and which switch is tried first.
    order = [NONE] * len(textures)
    other = list(range(len(textures)))
    for place, (off, on) in enumerate(levels[0].switch_names()):
        if off in textures and on in textures:
            for number, name, opposite in ((2 * place, off, on), (2 * place + 1, on, off)):
                if order[textures[name]] == NONE:  # the first one counts, if there are several
                    order[textures[name]], other[textures[name]] = number, textures[opposite]
    i16, u16, i32, u32 = "int[16]", "uint[16]", "int[32]", "uint[32]"
    shared = any(level.shares_sides() for level in levels)
    return [
        *(
            ("asset" + "".join(map(str.capitalize, name.split("_"))), i32, values)
            for name, values in columns.items() if name.startswith("map_")
        ),
        records("assetLinePlace", (i16, "line_x"), (i16, "line_y"), (i16, "line_dx"), (i16, "line_dy")),
        records("assetLineKind", (u16, "line_flags"), (u16, "line_special"), (i16, "line_tag"), (u16, "line_exit")),
        records("assetLineOffsets", (i16, "offset_x0"), (i16, "offset_y0"), (i16, "offset_x1"), (i16, "offset_y1")),
        records("assetSide", (u16, "side_sector"), (u16, "side_upper"), (u16, "side_lower"), (u16, "side_middle")),
        ("assetSideKeeper", i32, columns["side_keeper"] if shared else []),
        ("assetSideScrollers", "uint[8]", columns["side_scrollers"] if shared else []),
        *(
            (f"asset{name}Scroll", u16, columns[column] if levels[0].boom else [])
            for name, column in (("Side", "side_scroll"), ("Floor", "sector_floor_scroll"), ("Ceiling", "sector_ceiling_scroll"))
        ),
        *((name, kind, columns[column] if levels[0].boom else []) for name, kind, column in (
            ("assetHeightSector", u16, "sector_height"), ("assetFloorLight", u16, "sector_floor_light"), ("assetCeilingLight", u16, "sector_ceiling_light"),
            ("assetSectorSky", u16, "sector_sky"), ("assetMapBelow", "uint[8]", "sector_map_below"), ("assetMapBetween", "uint[8]", "sector_map_between"),
            ("assetMapAbove", "uint[8]", "sector_map_above"), ("assetLineFilter", "uint[8]", "line_filter"),
        )),
        *((f"assetCurrent{name.capitalize()}", i32, columns[f"current_{name}"]) for name in ("kind", "dx", "dy", "target", "control", "accelerates")),
        records(
            "assetSectorPlace", (i16, "sector_floor"), (i16, "sector_ceiling"), (u16, "sector_floor_flat"), (u16, "sector_ceiling_flat"),
        ),
        records("assetSectorKind", (i16, "sector_light"), (i16, "sector_special"), (i16, "sector_tag"), (u16, "sector_lines")),
        ("assetSectorLines", u32, columns["sector_line_first"]),
        records("assetSectorCentre", (i32, "sector_centre_x"), (i32, "sector_centre_y")),
        records("assetSectorBlocks", (i16, "sector_left"), (i16, "sector_right"), (i16, "sector_bottom"), (i16, "sector_top")),
        ("assetReject", "uint[64]", columns["reject"]),
        records("assetNodePlace", (i16, "node_x"), (i16, "node_y"), (i16, "node_dx"), (i16, "node_dy")),
        records("assetNodeChildren", (i32, "node_right"), (i32, "node_left")),
        records("assetNodeBox", (i16, "box_top"), (i16, "box_bottom"), (i16, "box_left"), (i16, "box_right")),
        records("assetSubsector", (u16, "subsector_sector"), (u16, "subsector_segs"), (u32, "subsector_first")),
        records("assetSegPlace", (i16, "seg_x1"), (i16, "seg_y1"), (i16, "seg_x2"), (i16, "seg_y2")),
        records("assetSegSide", (u16, "seg_angle"), (u16, "seg_offset"), (u32, "seg_side")),
        records("assetBlock", (u32, "block_first"), (u32, "block_lines")),
        packed_list("assetListedLines", u32, columns["listed"]),
        records("assetSpawn", (i16, "spawn_x"), (i16, "spawn_y"), (u16, "spawn_type"), ("uint[8]", "spawn_options"), ("uint[8]", "spawn_octant")),
        ("assetSpawnSector", u16, columns["spawn_sector"]),
        ("assetSwitchOrder", i32, order),
        ("assetSwitchOther", u16, other),
    ]


def info_tables(embedded: list[tuple[str, str]], boom: bool = False) -> list[Table]:
    """Doom's own tables; a state whose sprite is not embedded has frame NONE."""
    number = {frame: index for index, frame in enumerate(embedded)}
    states, types = doom_info.STATES, doom_info.TYPES
    state = doom_info.STATE_NUMBER
    sound = doom_info.SOUND_NUMBER
    i32 = "int[32]"
    tables = [
        ("assetStateFrame", "uint[16]", [number.get((each.sprite, each.frame), NONE) for each in states]),
        ("assetStateBright", "uint[8]", [int(each.bright) for each in states]),
        ("assetStateTics", i32, [each.tics for each in states]),
        ("assetStateAction", i32, [doom_info.ACTION_NUMBER[each.action] for each in states]),
        ("assetStateNext", i32, [state[each.next] for each in states]),
        ("assetStateOrbit", i32, doom_info.orbits() if boom else []),
        ("assetStateMisc1", i32, [each.misc[0] for each in states]),
        ("assetStateMisc2", i32, [each.misc[1] for each in states]),
        ("assetStateSprite", "uint[8]", [doom_info.SPRITE_NUMBER[each.sprite] for each in states]),
        ("assetAmmoClip", i32, [clip for clip, _ in doom_info.AMMO]), ("assetAmmoMost", i32, [most for _, most in doom_info.AMMO]),
    ]
    for name, attribute in (
        ("Health", "health"), ("Reaction", "reaction"), ("PainChance", "pain_chance"), ("Speed", "speed"),
        ("Radius", "radius"), ("Height", "height"), ("Mass", "mass"), ("Damage", "damage"), ("Flags", "flags"),
    ):
        tables.append((f"assetType{name}", i32, [getattr(kind, attribute) for kind in types]))
    for name, attribute in (
        ("Spawn", "spawn"), ("See", "see"), ("Pain", "pain"), ("Melee", "melee"), ("Missile", "missile"),
        ("Death", "death"), ("Gib", "gib"), ("Raise", "raised"),
    ):
        tables.append((f"assetType{name}State", i32, [state[getattr(kind, attribute)] for kind in types]))
    for name in ("see", "attack", "pain", "death", "active"):
        tables.append((
            f"assetType{name.capitalize()}Sound", i32, [sound[getattr(kind, f"{name}_sound")] for kind in types]
        ))
    weapons = doom_info.WEAPONS
    tables.append(("assetWeaponAmmo", i32, [weapon.ammo for weapon in weapons]))
    for name in ("up", "down", "ready", "attack", "flash"):
        tables.append((f"assetWeapon{name.capitalize()}", i32, [state[getattr(each, name)] for each in weapons]))
    tables.append(("assetRandom", i32, list(doom_info.RANDOM)))
    specials = doom_info.BOOM_LINE_SPECIALS if boom else doom_info.LINE_SPECIALS
    for name in ("trigger", "again", "effect", "kind", "amount", "key", "monsters"):
        tables.append((
            f"assetSpecial{name.capitalize()}", i32, [int(getattr(each, name)) for each in specials]
        ))
    tables.append(("assetSpecialUntagged", i32, [int(number in doom_info.UNTAGGED) for number in range(len(specials))]))
    for name in ("kind", "what", "amount", "message"):
        tables.append((f"assetPickup{name.capitalize()}", i32, [getattr(each, name) for each in doom_info.PICKUPS]))
    return tables


def info_constants() -> list[tuple[str, int]]:
    """The numbers of states, types, sounds, actions and flags under their names."""
    return [
        *((f"S_{name}", number) for name, number in doom_info.STATE_NUMBER.items()),
        *((f"MT_{name}", number) for name, number in doom_info.TYPE_NUMBER.items()),
        *((f"SFX_{name.upper()}", number) for number, name in enumerate(doom_info.SOUNDS)),
        *((f"A_{name.upper()}", number) for number, name in enumerate(doom_info.ACTIONS) if name),
        *((f"MF_{name}", value) for name, value in doom_info.FLAGS.items()),
        *((f"TRIGGER_{name.upper()}", number) for number, name in enumerate(doom_info.TRIGGERS) if name),
        *((f"EFFECT_{name.upper()}", number) for number, name in enumerate(doom_info.EFFECTS) if name),
        *((f"{effect.upper()}_{name.upper()}", number) for effect, names in doom_info.EFFECT_KINDS.items() for number, name in enumerate(names)),
        *((f"PICKUP_{name.upper()}", number) for number, name in enumerate(doom_info.PICKUP_CLASSES) if name),
        *((f"MSG_{name}", number) for number, (name, _) in enumerate(doom_info.MESSAGES) if name),
        *((re.sub(r"\W", "", name).upper(), value) for name, value in doom_info.MISC.items()),
    ]


GAMMAS = (1, 0.875, 0.75, 0.625, 0.5)


def gamma_table() -> list[int]:
    """gammatable[][] of tables.c: how bright each of 256 steps is with each kind of gamma correction, of which the first is none."""
    return [round(255 * ((step + 1) / 256) ** gamma) for gamma in GAMMAS for step in range(256)]


def _single(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def fine_tangent() -> list[int]:
    """finetangent[] of tables.c: half a circle in steps of 1/8192, 16.16, printed in the same way as the next one."""
    return [int(_single(65536 * math.tan(_single((step - 2048 + 0.5) * 3.141592657 * 2 / 8192)))) for step in range(4096)]


def fine_sine() -> list[int]:
    """finesine[] of tables.c: 5 quarters of a circle in steps of 1/8192, 16.16.

    The original was printed from a program that kept the angle in single
    precision; this repeats it to the last bit.
    """
    return [int(65536 * math.sin(_single((step + 0.5) * 3.141592657 * 2 / 8192))) for step in range(10240)]
