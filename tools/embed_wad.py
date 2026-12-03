#!/usr/bin/env python3
"""Compile Doom WAD data into deterministic, typed Silq source.

The default asset mode is the path used by the Silq game-step kernel. Optional
raw mode additionally embeds every original WAD byte in separately generated
chunks. No third-party Python packages are required.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

ANGLE_BITS = 10
ANGLE_COUNT = 1 << ANGLE_BITS
FIXED_ONE = 1 << 16
MAP_LUMPS = (
    "THINGS", "LINEDEFS", "SIDEDEFS", "VERTEXES", "SEGS",
    "SSECTORS", "NODES", "SECTORS", "REJECT", "BLOCKMAP",
)
MAP_MARKER = re.compile(r"E[0-9]M[0-9]")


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


def stable_color(name: str, low: int, span: int) -> int:
    value = 2166136261  # FNV-1a: stable across hosts and Python versions.
    for byte in name.encode("ascii", "replace"):
        value = ((value ^ byte) * 16777619) & 0xFFFFFFFF
    return low + value % span


def silq_array(name: str, values: Sequence[int], silq_type: str) -> str:
    lines = [f"def {name}():!{silq_type}[] {{"]
    if not values:
        lines.append(f"\treturn []:!{silq_type}[];")
    else:
        lines.append("\treturn ([")
        for start in range(0, len(values), 16):
            chunk = ",".join(str(value) for value in values[start : start + 16])
            lines.append(f"\t\t{chunk},")
        lines.append(f"\t]:!{silq_type}[]);")
    lines.append("}")
    return "\n".join(lines)


def scalar(name: str, value: int, silq_type: str = "!ℕ") -> str:
    literal = str(value) if silq_type == "!ℕ" else f"({value}:{silq_type})"
    return f"def {name}():{silq_type} ⇒ {literal};"


def trig_table(name: str, function) -> str:
    values = [round(function(2 * math.pi * index / ANGLE_COUNT) * FIXED_ONE) for index in range(ANGLE_COUNT)]
    return silq_array(name, values, "int[32]")


def emit_assets(wad: Wad, marker: str) -> tuple[str, dict]:
    lumps = wad.map(marker)
    things_data = wad.bytes(lumps["THINGS"])
    linedefs_data = wad.bytes(lumps["LINEDEFS"])
    sidedefs_data = wad.bytes(lumps["SIDEDEFS"])
    vertexes_data = wad.bytes(lumps["VERTEXES"])
    sectors_data = wad.bytes(lumps["SECTORS"])

    things = list(records(things_data, f"{marker}/THINGS", 10, "<hhHHH"))
    linedefs = list(records(linedefs_data, f"{marker}/LINEDEFS", 14, "<HHHHHHH"))
    sidedefs_raw = list(records(sidedefs_data, f"{marker}/SIDEDEFS", 30, "<hh8s8s8sH"))
    vertexes = list(records(vertexes_data, f"{marker}/VERTEXES", 4, "<hh"))
    sectors_raw = list(records(sectors_data, f"{marker}/SECTORS", 26, "<hh8s8sHHH"))
    palette = wad.bytes(wad.first("PLAYPAL"))
    if len(palette) < 768:
        raise WadError("PLAYPAL does not contain a complete first palette")
    colormap = wad.bytes(wad.first("COLORMAP"))
    if not colormap or len(colormap) % 256:
        raise WadError("COLORMAP is empty or has a partial 256-byte map")

    starts = [thing for thing in things if thing[3] == 1]
    if not starts:
        raise WadError(f"{marker} has no player-one start")
    player_x, player_y, player_angle, _, _ = starts[0]

    sidedefs = []
    for xoff, yoff, upper, lower, middle, sector in sidedefs_raw:
        if sector >= len(sectors_raw):
            raise WadError(f"{marker}/SIDEDEFS references invalid sector {sector}")
        sidedefs.append((name_bytes(upper), name_bytes(lower), name_bytes(middle), sector))

    walls = []
    skipped_two_sided = 0
    for v1, v2, flags, special, tag, right, left in linedefs:
        if left != 0xFFFF:
            skipped_two_sided += 1
            continue
        if right == 0xFFFF:
            continue
        if v1 >= len(vertexes) or v2 >= len(vertexes) or right >= len(sidedefs):
            raise WadError(f"{marker}/LINEDEFS contains an invalid vertex or sidedef reference")
        x1, y1 = vertexes[v1]
        x2, y2 = vertexes[v2]
        middle = sidedefs[right][2]
        sector = sidedefs[right][3]
        walls.append((x1, y1, x2, y2, stable_color(middle or "WALL", 32, 160), sector))

    if not walls:
        raise WadError(f"{marker} has no renderable one-sided linedefs")

    floors, ceilings, floor_heights, ceiling_heights, lights = [], [], [], [], []
    for floor_height, ceiling_height, floor_name, ceiling_name, light, special, tag in sectors_raw:
        floor_heights.append(floor_height)
        ceiling_heights.append(ceiling_height)
        floors.append(stable_color(name_bytes(floor_name), 16, 96))
        ceilings.append(stable_color(name_bytes(ceiling_name), 16, 96))
        lights.append(light)

    angle = (player_angle * ANGLE_COUNT) // 360
    header = f"""// Generated by tools/embed_wad.py; do not edit.
// Source: {wad.source}
// SHA-256: {wad.sha256}
// Map: {marker}; original WAD bytes: {len(wad.data)}
// This module contains typed assets, not executable host I/O.
"""
    parts = [
        header,
        scalar("assetWadSize", len(wad.data)),
        scalar("assetWallCount", len(walls)),
        scalar("assetSectorCount", len(sectors_raw)),
        scalar("assetColormapCount", len(colormap) // 256),
        scalar("assetPlayerX", player_x, "!int[32]"),
        scalar("assetPlayerY", player_y, "!int[32]"),
        scalar("assetPlayerAngle", angle),
        scalar("assetAngleBits", ANGLE_BITS),
        scalar("assetAngleCount", ANGLE_COUNT),
        scalar("assetFixedOne", FIXED_ONE),
    ]
    for index, name in enumerate(("X1", "Y1", "X2", "Y2", "Color", "Sector")):
        silq_type = "int[32]" if index < 4 else ("uint[8]" if index == 4 else "uint[16]")
        parts.append(silq_array(f"assetWall{name}", [wall[index] for wall in walls], silq_type))
    for name, values, silq_type in (
        ("FloorColor", floors, "uint[8]"),
        ("CeilingColor", ceilings, "uint[8]"),
        ("FloorHeight", floor_heights, "int[32]"),
        ("CeilingHeight", ceiling_heights, "int[32]"),
        ("Light", lights, "uint[16]"),
    ):
        parts.append(silq_array(f"assetSector{name}", values, silq_type))
    # The renderer visits walls with a classical loop counter. Flattening the
    # sector attributes here keeps all hot-loop reads direct and explicit.
    for name, values, silq_type in (
        ("FloorColor", floors, "uint[8]"),
        ("CeilingColor", ceilings, "uint[8]"),
        ("Light", lights, "uint[16]"),
    ):
        parts.append(silq_array(f"assetWall{name}", [values[wall[5]] for wall in walls], silq_type))
    parts.extend((
        silq_array("assetPalette0", list(palette[:768]), "uint[8]"),
        silq_array("assetColormap", list(colormap), "uint[8]"),
        trig_table("assetSin", math.sin),
        trig_table("assetCos", math.cos),
    ))
    metadata = {
        "format": 1,
        "source": wad.source,
        "sha256": wad.sha256,
        "wad_size": len(wad.data),
        "map": marker,
        "player_start": {"x": player_x, "y": player_y, "doom_angle": player_angle, "angle_units": angle},
        "vertices": len(vertexes),
        "linedefs": len(linedefs),
        "one_sided_walls": len(walls),
        "two_sided_linedefs_deferred": skipped_two_sided,
        "sectors": len(sectors_raw),
        "things": len(things),
        "palette_bytes": 768,
        "colormaps": len(colormap) // 256,
        "angle_bits": ANGLE_BITS,
        "fixed_one": FIXED_ONE,
        "scope": "Original map geometry and color data; gameplay/rendering remain a partial vertical slice.",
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
        scalar("rawWadSize", len(wad.data)),
        scalar("rawWadChunkSize", chunk_size),
        scalar("rawWadChunkCount", len(chunks)),
    ]
    for index, chunk in enumerate(chunks):
        parts.append(silq_array(f"rawWadChunk{index}", list(chunk), "uint[8]"))
    dispatch = ["def rawWadChunk(index:!ℕ):!uint[8][] {"]
    for index in range(len(chunks)):
        dispatch.append(f"\tif index={index} {{ return rawWadChunk{index}(); }}")
    dispatch.extend(("\tassert(false);", "\treturn [];"))
    dispatch.append("}")
    parts.append("\n".join(dispatch))
    parts.append("""def rawWadByte(index:!ℕ):!uint[8] {
	assert(index<rawWadSize());
	return rawWadChunk(index div rawWadChunkSize())[index%rawWadChunkSize()];
}""")
    return "\n\n".join(parts) + "\n"


def write_if_changed(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wad", type=Path, help="input doom1.wad (or another Doom-format IWAD/PWAD)")
    parser.add_argument("--output", type=Path, default=Path("generated/doom1_assets.slq"))
    parser.add_argument("--map", default="E1M1", help="map marker (default: E1M1)")
    parser.add_argument("--raw-output", type=Path, help="also emit the complete WAD as chunked Silq bytes")
    parser.add_argument("--raw-chunk-size", type=int, default=256)
    args = parser.parse_args(argv)
    if not MAP_MARKER.fullmatch(args.map.upper()):
        parser.error("--map must look like E1M1")
    try:
        data = args.wad.read_bytes()
        wad = Wad(data, str(args.wad))
        source, metadata = emit_assets(wad, args.map.upper())
        write_if_changed(args.output, source)
        manifest = args.output.with_suffix(".json")
        write_if_changed(manifest, json.dumps(metadata, indent=2, sort_keys=True) + "\n")
        if args.raw_output:
            write_if_changed(args.raw_output, emit_raw(wad, args.raw_chunk_size))
    except (OSError, UnicodeError, struct.error, WadError) as error:
        print(f"embed_wad: {error}", file=sys.stderr)
        return 2
    print(
        f"embedded {args.map.upper()}: {metadata['one_sided_walls']} solid walls, "
        f"{metadata['sectors']} sectors, SHA-256 {metadata['sha256']}"
    )
    if args.raw_output:
        print(f"embedded {len(data)} raw WAD bytes in chunks of {args.raw_chunk_size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
