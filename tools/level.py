# SPDX-License-Identifier: GPL-2.0-or-later
"""Maps as the tables that the simulation reads.

The records and what is derived from them (line lists and block boxes of the
sectors, sound origins, which sector a subsector belongs to) follow p_setup.c,
the choice of things follows P_LoadThings and P_SpawnMapThing of p_mobj.c, and
the switch and scrolling effects follow p_switch.c and p_spec.c of the Doom
source as distributed with doomgeneric (Copyright (C) 1993-1996 id Software,
Inc.; Copyright (C) 2005-2014 Simon Howard).

One generated module can hold several maps.  Everything is numbered through
all of them, so that a line, a sector or a node is the same number wherever it
is mentioned.  Lines, sectors and blocks, which have changing state, start at
multiples of a power of two in each map: the low bits of their number are
their place in the state of the level that is being played.

The sides of the lines are numbered 2 * line for the right (front) side and
2 * line + 1 for the left one, not by their place in SIDEDEFS.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from tools import doom_info
from tools.wad import Wad, WadError, name_bytes, records

NONE = 0xFFFF
SUBSECTOR = 0x8000
FIXED = 1 << 16
MAX_RADIUS = 32
BLOCK = 128
ANG45 = 0x20000000
NOT_SINGLE_PLAYER = 16
AMBUSH = 8
# Doom II monsters: P_LoadThings stops reading at the first of them in Doom 1.
_DOOM_2_ONLY = {68, 64, 88, 89, 69, 67, 71, 65, 66, 84}
_TELEPORTS = {39, 97, 125, 126}
# Pairs of switch textures, in the order in which P_ChangeSwitchTexture tries
# them; the second table exists in the registered game only.
_SWITCHES = """BRCOM BRN1 BRN2 BRNGN BROWN COMM COMP DIRT EXIT GRAY GRAY1 METAL PIPE SLAD STARG STON1 STON2
STONE STRTN""".split()
_REGISTERED_SWITCHES = "BLUE CMT GARG GSTON HOT LION SATYR SKIN VINE WOOD".split()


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
    options: int  # bits 0 to 2: present in easy, medium, hard games; bit 3: deaf


def spawn_angle(raw: int) -> int:
    """ANG45 * (mthing->angle / 45), with C's truncating division."""
    angle = raw - 0x10000 if raw & 0x8000 else raw
    octants = abs(angle) // 45
    return ANG45 * (-octants if angle < 0 else octants) & 0xFFFFFFFF


class Level:
    def __init__(self, wad: Wad, marker: str):
        self.marker = marker
        lumps = wad.map(marker)

        def read(name: str, size: int, fmt: str) -> list[tuple]:
            if name not in lumps:
                raise WadError(f"{marker} is missing: {name}")
            return list(records(wad.bytes(lumps[name]), f"{marker}/{name}", size, fmt))

        maps = {lump.name for lump in wad.lumps}
        self.retail = "E4M1" in maps
        self.shareware = not self.retail and "E3M1" not in maps
        self.vertices = read("VERTEXES", 4, "<hh")
        self.sectors = [
            SectorDef(floor, ceiling, name_bytes(low), name_bytes(high), light, special, tag)
            for floor, ceiling, low, high, light, special, tag in read("SECTORS", 26, "<hh8s8shhh")
        ]
        self.sides = [
            SideDef(x, y, name_bytes(upper), name_bytes(lower), name_bytes(middle), sector)
            for x, y, upper, lower, middle, sector in read("SIDEDEFS", 30, "<hh8s8s8sH")
        ]
        self.lines = [
            Line(v1, v2, flags, special, tag, (right, left))
            for v1, v2, flags, special, tag, right, left in read("LINEDEFS", 14, "<HHHhhHH")
        ]
        self._check(marker)
        self.segs = read("SEGS", 12, "<HHHHHH")
        self.subsectors = read("SSECTORS", 4, "<HH")
        self.nodes = read("NODES", 28, "<hhhhhhhhhhhhHH")
        if not self.segs or not self.subsectors:
            raise WadError(f"{marker} has no nodes; run a node builder on it")
        self._read_blockmap(wad.bytes(lumps["BLOCKMAP"]) if "BLOCKMAP" in lumps else b"")
        reject = wad.bytes(lumps["REJECT"]) if "REJECT" in lumps else b""
        self.reject = reject.ljust((len(self.sectors) ** 2 + 7) // 8, b"\0")
        self.spawns = self._choose_things(read("THINGS", 10, "<hhHhH"))
        self._group_lines()

    def _check(self, marker: str) -> None:
        for side in self.sides:
            if side.sector >= len(self.sectors):
                raise WadError(f"{marker}/SIDEDEFS references invalid sector {side.sector}")
        for line in self.lines:
            if line.v1 >= len(self.vertices) or line.v2 >= len(self.vertices):
                raise WadError(f"{marker}/LINEDEFS contains an invalid vertex reference")
            if line.sides[0] >= len(self.sides) or (line.sides[1] != NONE and line.sides[1] >= len(self.sides)):
                raise WadError(f"{marker}/LINEDEFS contains an invalid sidedef reference")

    def side(self, line: int, which: int) -> SideDef | None:
        number = self.lines[line].sides[which]
        return None if number == NONE else self.sides[number]

    def side_sector(self, line: int, which: int) -> int:
        side = self.side(line, which)
        return NONE if side is None else side.sector

    def _read_blockmap(self, data: bytes) -> None:
        if len(data) < 8 or len(data) % 2:
            raise WadError(f"{self.marker} has no usable BLOCKMAP")
        words = struct.unpack(f"<{len(data) // 2}H", data)
        self.block_x, self.block_y = struct.unpack_from("<hh", data)
        self.block_width, self.block_height = words[2], words[3]
        self.block_lists = []
        for block in range(self.block_width * self.block_height):
            position = words[4 + block]
            found = []
            while words[position] != NONE:
                found.append(words[position])
                position += 1
            if any(line >= len(self.lines) for line in found):
                raise WadError(f"{self.marker}/BLOCKMAP references an invalid linedef")
            self.block_lists.append(found)

    def _choose_things(self, things: list[tuple]) -> list[Spawn]:
        """What P_LoadThings puts into single-player games of some skill, in order."""
        chosen = []
        for x, y, angle, number, options in things:
            if number in _DOOM_2_ONLY:
                break
            if number == 1:
                chosen.append(Spawn(x, y, spawn_angle(angle), doom_info.TYPE_NUMBER["PLAYER"], 7))
                continue
            if number <= 4 or number == 11 or options & NOT_SINGLE_PLAYER or not options & 7:
                continue
            if number not in doom_info.TYPE_OF_THING:
                raise WadError(f"{self.marker}/THINGS contains the unknown type {number} at ({x}, {y})")
            chosen.append(Spawn(x, y, spawn_angle(angle), doom_info.TYPE_OF_THING[number], options & (7 | AMBUSH)))
        if not any(spawn.kind == 0 for spawn in chosen):
            raise WadError(f"{self.marker} has no player-one start")
        return chosen

    def _group_lines(self) -> None:
        """P_GroupLines: the lines around each sector, its blocks, its centre."""
        around: list[list[int]] = [[] for _ in self.sectors]
        for index in range(len(self.lines)):
            front, back = self.side_sector(index, 0), self.side_sector(index, 1)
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
                self.sound_origins.append((0, 0))
                continue
            left, right = min(x for x, _ in points), max(x for x, _ in points)
            bottom, top = min(y for _, y in points), max(y for _, y in points)
            self.block_boxes.append((
                max((left - self.block_x - MAX_RADIUS) // BLOCK, 0),
                min((right - self.block_x + MAX_RADIUS) // BLOCK, self.block_width - 1),
                max((bottom - self.block_y - MAX_RADIUS) // BLOCK, 0),
                min((top - self.block_y + MAX_RADIUS) // BLOCK, self.block_height - 1),
            ))
            self.sound_origins.append(((left + right) * FIXED // 2, (bottom + top) * FIXED // 2))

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
        names = _SWITCHES if self.shareware else _SWITCHES + _REGISTERED_SWITCHES
        return [(f"SW1{name}", f"SW2{name}") for name in names]

    def texture_names(self) -> set[str]:
        """Textures on the sides of the map, with the other face of every switch."""
        used = {
            name for line in range(len(self.lines)) for which in (0, 1)
            if (side := self.side(line, which)) is not None
            for name in (side.upper, side.lower, side.middle)
        } - {"-"}
        for pair in self.switch_names():
            if used & set(pair):
                used |= set(pair)
        return used

    def weapons(self) -> set[int]:
        """Weapons of this version of the game, and whatever else lies around in the level."""
        weapon = doom_info.PICKUP_CLASSES.index("weapon")
        around = {pickup.what for spawn in self.spawns for pickup in [doom_info.PICKUPS[spawn.kind]] if pickup.kind == weapon}
        return around | ({0, 1, 2, 3, 4, 7} if self.shareware else {0, 1, 2, 3, 4, 5, 6, 7})

    def object_types(self) -> set[str]:
        """Every type of object that can be in this level at some time."""
        names = {doom_info.TYPES[spawn.kind].name for spawn in self.spawns} | {"PUFF", "BLOOD"}
        if any(line.special in _TELEPORTS for line in self.lines):
            names.add("TFOG")
        return doom_info.companions(names, self.weapons())

    def states(self) -> set[str]:
        """Every state that can be on screen in this level.

        The player's own body only counts if a second start puts one there.
        """
        states: set[str] = set()
        for weapon in self.weapons():
            states |= doom_info.weapon_states(doom_info.WEAPONS[weapon])
        bodies = sum(spawn.kind == 0 for spawn in self.spawns)
        for name in self.object_types():
            if name != "PLAYER" or bodies > 1:
                states |= doom_info.object_states(doom_info.TYPES[doom_info.TYPE_NUMBER[name]])
        return states

    def thing_limit(self) -> int:
        """Slots for things: what the map starts with, and room for what comes later.

        A sector has at most one light effect and hardly ever more than one
        mover; shots, puffs and dropped items share the fixed part.
        """
        busy = sum(sector.special != 0 or sector.tag != 0 for sector in self.sectors)
        most = max(sum(bool(spawn.options & bit) for spawn in self.spawns) for bit in (1, 2, 4))
        return (most + 2 * busy + 128 + 31) // 32 * 32


def frames(levels: list[Level]) -> list[tuple[str, str]]:
    """(sprite, frame) of every state that can be on screen in one of the levels."""
    names = {name for level in levels for name in level.states()}
    entries = [doom_info.STATES[doom_info.STATE_NUMBER[name]] for name in names]
    return sorted({(state.sprite, state.frame) for state in entries})


def _stride(counts: list[int], least: int) -> int:
    size = least
    while size < max(counts):
        size *= 2
    return size


def level_scalars(levels: list[Level]) -> list[tuple[str, int]]:
    return [
        ("assetMapCount", len(levels)),
        ("assetEpisode", int(levels[0].marker[1])),
        ("assetShareware", int(levels[0].shareware)),
        ("assetRetail", int(levels[0].retail)),
        # Places per map, a power of two, and the most that a map uses of them.
        ("assetLineStride", _stride([len(level.lines) for level in levels], 16)),
        ("assetLineLimit", max(len(level.lines) for level in levels)),
        ("assetSectorStride", _stride([len(level.sectors) for level in levels], 64)),
        ("assetSectorLimit", max(len(level.sectors) for level in levels)),
        ("assetBlockStride", _stride([len(level.block_lists) for level in levels], 32)),
        ("assetSpawnLimit", max(len(level.spawns) for level in levels)),
        ("assetThingLimit", max(level.thing_limit() for level in levels)),
        # Loop bounds.
        ("assetNodeDepth", max(level.node_depth() for level in levels)),
        ("assetNodeLimit", max(len(level.nodes) + len(level.subsectors) for level in levels)),
        ("assetSubsectorSegsMax", max(count for level in levels for count, _ in level.subsectors)),
        ("assetSectorLinesMax", max(len(lines) for level in levels for lines in level.sector_lines)),
        ("assetBlockLinesMax", max(len(lines) for level in levels for lines in level.block_lists)),
    ]


class _Table:
    """A table that grows map by map."""

    def __init__(self, kind: str):
        self.kind = kind
        self.values: list[int] = []

    def pad(self, size: int, value: int = 0) -> None:
        self.values.extend([value] * (size - len(self.values)))


def level_tables(
    levels: list[Level], textures: dict[str, int], flats: dict[str, int],
) -> list[tuple[str, str, list[int]]]:
    """(name, element type, values); textures and flats are numbered by the caller."""
    sizes = dict(level_scalars(levels))
    line_stride, sector_stride, block_stride = (sizes[f"asset{name}Stride"] for name in ("Line", "Sector", "Block"))
    tables: dict[str, _Table] = {}

    def add(name: str, kind: str, values: list[int], stride: int = 0) -> None:
        """Append one map's values; those of maps before it are padded to the stride."""
        table = tables.setdefault(name, _Table(kind))
        table.pad(stride * number)
        table.values.extend(values)

    def length(name: str) -> int:
        return len(tables[name].values) if name in tables else 0

    def texture(side: SideDef | None, part: str) -> int:
        return NONE if side is None else textures.get(getattr(side, part), NONE)

    i32, u16, u8 = "int[32]", "uint[16]", "uint[8]"
    for number, level in enumerate(levels):
        vertices, lines, sectors = level.vertices, level.lines, level.sectors
        line_base, sector_base, block_base = line_stride * number, sector_stride * number, block_stride * number
        node_base, subsector_base, seg_base = length("assetNodeX"), length("assetSubsectorSector"), length("assetSegLine")
        ends = [(vertices[line.v1], vertices[line.v2]) for line in lines]
        halves = [level.side(line, which) for line in range(len(lines)) for which in (0, 1)]

        def child(value: int) -> int:
            if value & SUBSECTOR:
                return SUBSECTOR + subsector_base + (value & ~SUBSECTOR)
            return node_base + value

        for name, value in (
            ("Number", int(level.marker[3])),
            ("Root", child(len(level.nodes) - 1) if level.nodes else SUBSECTOR + subsector_base),
            ("Lines", len(lines)), ("Sectors", len(sectors)),
            ("BlockX", level.block_x * FIXED), ("BlockY", level.block_y * FIXED),
            ("BlockWidth", level.block_width), ("BlockHeight", level.block_height),
            ("SpawnFirst", length("assetSpawnX")), ("Spawns", len(level.spawns)),
            ("Sky", textures.get(f"SKY{level.marker[1]}", NONE)),
            *zip(("MinX", "MaxX", "MinY", "MaxY"), level.bounds()),
        ):
            add(f"assetMap{name}", i32, [value])

        for name, kind, values in (
            ("X", i32, [a[0] * FIXED for a, _ in ends]),
            ("Y", i32, [a[1] * FIXED for a, _ in ends]),
            ("DX", i32, [(b[0] - a[0]) * FIXED for a, b in ends]),
            ("DY", i32, [(b[1] - a[1]) * FIXED for a, b in ends]),
            ("Flags", i32, [line.flags for line in lines]),
            ("Special", i32, [line.special for line in lines]),
            ("Tag", i32, [line.tag for line in lines]),
            # Doom darkens walls that run east-west and brightens north-south ones.
            ("Contrast", u8, [0 if a[1] == b[1] else 2 if a[0] == b[0] else 1 for a, b in ends]),
        ):
            add(f"assetLine{name}", kind, values, line_stride)
        for name, kind, values in (
            ("Sector", i32, [NONE if side is None else sector_base + side.sector for side in halves]),
            ("Upper", u16, [texture(side, "upper") for side in halves]),
            ("Lower", u16, [texture(side, "lower") for side in halves]),
            ("Middle", u16, [texture(side, "middle") for side in halves]),
            ("XOffset", i32, [0 if side is None else side.x_offset for side in halves]),
            ("YOffset", i32, [0 if side is None else side.y_offset for side in halves]),
        ):
            add(f"assetSide{name}", kind, values, 2 * line_stride)

        around = [[line_base + line for line in each] for each in level.sector_lines]
        first = length("assetSectorLines")
        add("assetSectorLines", i32, [line for each in around for line in each])
        for name, kind, values in (
            ("Floor", i32, [sector.floor * FIXED for sector in sectors]),
            ("Ceiling", i32, [sector.ceiling * FIXED for sector in sectors]),
            ("FloorFlat", u16, [flats[sector.floor_flat] for sector in sectors]),
            ("CeilingFlat", u16, [flats[sector.ceiling_flat] for sector in sectors]),
            ("Light", i32, [sector.light for sector in sectors]),
            ("Special", i32, [sector.special for sector in sectors]),
            ("Tag", i32, [sector.tag for sector in sectors]),
            ("LineFirst", i32, [first + sum(map(len, around[:index])) for index in range(len(sectors))]),
            ("LineCount", i32, [len(each) for each in around]),
            ("CentreX", i32, [x for x, _ in level.sound_origins]),
            ("CentreY", i32, [y for _, y in level.sound_origins]),
        ):
            add(f"assetSector{name}", kind, values, sector_stride)
        add("assetSectorBlocks", i32, [value for box in level.block_boxes for value in box], 4 * sector_stride)
        # One row of bits per looking sector, as wide as the stride.
        rows = []
        for looker in range(len(sectors)):
            row = 0
            for target in range(len(sectors)):
                bit = looker * len(sectors) + target
                row |= (level.reject[bit >> 3] >> (bit & 7) & 1) << target
            rows.extend(row >> shift & (1 << 64) - 1 for shift in range(0, sector_stride, 64))
        add("assetReject", "uint[64]", rows, sector_stride * sector_stride // 64)

        for name, values in (
            ("X", [node[0] * FIXED for node in level.nodes]),
            ("Y", [node[1] * FIXED for node in level.nodes]),
            ("DX", [node[2] * FIXED for node in level.nodes]),
            ("DY", [node[3] * FIXED for node in level.nodes]),
            ("Child", [child(value) for node in level.nodes for value in node[12:14]]),
        ):
            add(f"assetNode{name}", i32, values)
        segs_of = [level.segs[start] for _, start in level.subsectors]
        add("assetSubsectorSector", i32, [sector_base + level.side_sector(seg[3], seg[4]) for seg in segs_of])
        add("assetSubsectorFirst", i32, [seg_base + start for _, start in level.subsectors])
        add("assetSubsectorSegs", i32, [count for count, _ in level.subsectors])
        add("assetSegLine", i32, [line_base + seg[3] for seg in level.segs])

        first = length("assetBlockLines")
        add("assetBlockLines", i32, [line_base + line for each in level.block_lists for line in each])
        starts = []
        for each in level.block_lists:
            starts.append(first)
            first += len(each)
        add("assetBlockFirst", i32, starts, block_stride)
        add("assetBlockCount", i32, [len(each) for each in level.block_lists], block_stride)

        for name, values in (
            ("X", [spawn.x * FIXED for spawn in level.spawns]),
            ("Y", [spawn.y * FIXED for spawn in level.spawns]),
            ("Angle", [spawn.angle - (1 << 32) * (spawn.angle >> 31) for spawn in level.spawns]),
            ("Type", [spawn.kind for spawn in level.spawns]),
            ("Options", [spawn.options for spawn in level.spawns]),
        ):
            add(f"assetSpawn{name}", i32, values)

    # The two faces of every switch, and which switch is tried first.
    order = [NONE] * len(textures)
    other = list(range(len(textures)))
    for place, (off, on) in enumerate(levels[0].switch_names()):
        if off in textures and on in textures:
            order[textures[off]], order[textures[on]] = 2 * place, 2 * place + 1
            other[textures[off]], other[textures[on]] = textures[on], textures[off]
    return [
        *((name, table.kind, table.values) for name, table in tables.items()),
        ("assetSwitchOrder", i32, order),
        ("assetSwitchOther", u16, other),
    ]


def info_tables(embedded: list[tuple[str, str]]) -> list[tuple[str, str, list[int]]]:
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
        ("assetStateMisc1", i32, [each.misc[0] for each in states]),
        ("assetStateMisc2", i32, [each.misc[1] for each in states]),
    ]
    for name, attribute in (
        ("Health", "health"), ("Reaction", "reaction"), ("PainChance", "pain_chance"), ("Speed", "speed"),
        ("Radius", "radius"), ("Height", "height"), ("Mass", "mass"), ("Damage", "damage"), ("Flags", "flags"),
    ):
        tables.append((f"assetType{name}", i32, [getattr(kind, attribute) for kind in types]))
    for name, attribute in (
        ("Spawn", "spawn"), ("See", "see"), ("Pain", "pain"), ("Melee", "melee"), ("Missile", "missile"),
        ("Death", "death"), ("Gib", "gib"),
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
    for name in ("trigger", "again", "effect", "kind", "amount", "key", "monsters"):
        tables.append((
            f"assetSpecial{name.capitalize()}", i32, [int(getattr(each, name)) for each in doom_info.LINE_SPECIALS]
        ))
    for name in ("kind", "what", "amount", "message"):
        tables.append((f"assetPickup{name.capitalize()}", i32, [getattr(each, name) for each in doom_info.PICKUPS]))
    return tables


def info_constants() -> list[tuple[str, int]]:
    """The numbers of states, types, sounds, actions and flags under their names."""
    return [
        *((f"S_{each.name}", number) for number, each in enumerate(doom_info.STATES)),
        *((f"MT_{each.name}", number) for number, each in enumerate(doom_info.TYPES)),
        *((f"SFX_{name.upper()}", number) for number, name in enumerate(doom_info.SOUNDS)),
        *((f"A_{name.upper()}", number) for number, name in enumerate(doom_info.ACTIONS) if name),
        *((f"MF_{name}", value) for name, value in doom_info.FLAGS.items()),
        *((f"TRIGGER_{name.upper()}", number) for number, name in enumerate(doom_info.TRIGGERS) if name),
        *((f"EFFECT_{name.upper()}", number) for number, name in enumerate(doom_info.EFFECTS) if name),
        *((f"{effect.upper()}_{name.upper()}", number) for effect, names in doom_info.EFFECT_KINDS.items() for number, name in enumerate(names)),
        *((f"PICKUP_{name.upper()}", number) for number, name in enumerate(doom_info.PICKUP_CLASSES) if name),
        *((f"MSG_{name}", number) for number, (name, _) in enumerate(doom_info.MESSAGES) if name),
    ]


def fine_sine() -> list[int]:
    """finesine[] of tables.c: 5 quarters of a circle in steps of 1/8192, 16.16.

    The original was printed from a program that kept the angle in single
    precision; this repeats it to the last bit.
    """
    single = lambda value: struct.unpack("<f", struct.pack("<f", value))[0]
    return [int(65536 * math.sin(single((step + 0.5) * 3.141592657 * 2 / 8192))) for step in range(10240)]
