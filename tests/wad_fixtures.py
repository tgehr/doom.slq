"""Small synthetic test WAD; no Doom assets are required by the unit tests."""

from __future__ import annotations

import colorsys
import struct
from pathlib import Path


def name(value: str) -> bytes:
    return value.encode("ascii").ljust(8, b"\0")


def make_patch(base: int = 96) -> bytes:
    """A 4x4 synthetic patch with sixteen distinct palette indices."""
    width = height = 4
    columns = []
    for x in range(width):
        pixels = bytes(base + x + y * width for y in range(height))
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


def make_sprite_patch(base: int, left_offset: int, top_offset: int) -> bytes:
    """A 4x4 artificial sprite with transparent posts and nonzero offsets."""
    columns = []
    for x in range(4):
        top, length = ((0, 2) if x == 0 else (1, 2) if x == 2 else (0, 4))
        pixels = bytes(base + x + 4 * y for y in range(top, top + length))
        columns.append(bytes((top, length, 0)) + pixels + bytes((0, 0xFF)))
    offsets = []
    position = 8 + 4 * 4
    for column in columns:
        offsets.append(position)
        position += len(column)
    return (
        struct.pack("<hhhh", 4, 4, left_offset, top_offset)
        + struct.pack("<4I", *offsets)
        + b"".join(columns)
    )


def make_masked_patch(base: int = 160) -> bytes:
    """A 64x64 patch with opaque/transparent 16-pixel checkerboard blocks."""
    width = height = 64
    columns = []
    for x in range(width):
        column = bytearray()
        first_block = 0 if (x // 16) % 2 == 0 else 1
        for block in (first_block, first_block + 2):
            top = block * 16
            pixels = bytes(base + (x + 3 * y) % 64 for y in range(top, top + 16))
            column.extend(bytes((top, 16, 0)) + pixels + b"\0")
        column.append(0xFF)
        columns.append(bytes(column))
    header_size = 8 + width * 4
    offsets = []
    position = header_size
    for column in columns:
        offsets.append(position)
        position += len(column)
    return (
        struct.pack("<hhhh", width, height, 0, 0)
        + struct.pack(f"<{width}I", *offsets)
        + b"".join(columns)
    )


def make_sky_patch(base: int = 80) -> bytes:
    """A fully opaque 256x128 patch with Doom's standard sky dimensions."""
    width, height = 256, 128
    columns = []
    for x in range(width):
        pixels = bytes(base + (x + 3 * y) % 128 for y in range(height))
        columns.append(bytes((0, height, 0)) + pixels + bytes((0, 0xFF)))
    header_size = 8 + width * 4
    offsets = []
    position = header_size
    for column in columns:
        offsets.append(position)
        position += len(column)
    return (
        struct.pack("<hhhh", width, height, 0, 0)
        + struct.pack(f"<{width}I", *offsets)
        + b"".join(columns)
    )


def make_flats() -> tuple[bytes, bytes]:
    """Distinct synthetic 64x64 floor and ceiling palette-index patterns."""
    floor = bytes(32 + (3 * x + 5 * y) % 32 for y in range(64) for x in range(64))
    ceiling = bytes(64 + (7 * x + 11 * y) % 32 for y in range(64) for x in range(64))
    return floor, ceiling


def make_palette() -> bytes:
    """Saturated synthetic palette with brightness increasing by index band."""
    palette = bytearray()
    for index in range(256):
        hue = (index % 32) * 8 / 256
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


def make_wad(
    sky: bool = False, sprites: bool = False, hanging: bool = False,
    rotating: bool = False,
) -> bytes:
    patch_names = ["WALL0"]
    patches = [make_patch()]
    texture_names = ["TESTWALL"]
    if sky:
        patch_names.append("SKY0")
        patches.append(make_sky_patch())
        texture_names.append("SKY1")
    entries = []
    for patch_index, texture_name in enumerate(texture_names):
        width = 256 if texture_name == "SKY1" else 4
        height = 128 if texture_name == "SKY1" else 4
        entries.append(
            struct.pack("<8sihhih", name(texture_name), 0, width, height, 0, 1)
            + struct.pack("<hhhhh", 0, 0, patch_index, 1, 0)
        )
    offsets = []
    position = 4 + 4 * len(entries)
    for entry in entries:
        offsets.append(position)
        position += len(entry)
    pnames = struct.pack("<i", len(patch_names)) + b"".join(name(value) for value in patch_names)
    texture1 = struct.pack(f"<i{len(entries)}I", len(entries), *offsets) + b"".join(entries)
    floor, ceiling = make_flats()
    ceiling_name = "F_SKY1" if sky else "CEIL1_1"
    things = [(0, 0, 0, 1, 7)]
    if sprites:
        things.extend((
            (64, 17, 0, 2011, 7),      # near non-fullbright stimpack
            (80, 18, 0, 2013, 7),      # farther fullbright soulsphere
            (160, 17, 0, 2011, 7),     # behind the solid east wall
            (48, 48, 0, 3004, 7),      # rotating actor: deferred
            (32, 32, 0, 2013, 18),     # multiplayer-only: excluded
            (32, -32, 0, 2011, 1),     # easy-only: excluded on medium
        ))
        if hanging:
            things.append((160, -32, 0, 49, 7))  # GOR1: ceiling minus 68-unit height
    if rotating:
        things.extend((
            (64, 14, 44, 3004, 7),     # quantized to 0 degrees; back view from origin
            (-64, -14, 179, 3004, 7),  # quantized to 135 degrees; mirrored west view
        ))
    lumps: list[tuple[str, bytes]] = [
        ("E1M1", b""),
        ("THINGS", b"".join(struct.pack("<hhHHH", *thing) for thing in things)),
        ("VERTEXES", b"".join(struct.pack("<hh", *point) for point in ((-128, -128), (128, -128), (128, 128), (-128, 128)))),
        ("SIDEDEFS", struct.pack("<hh8s8s8sH", 0, 0, name("TESTWALL"), name("-"), name("TESTWALL"), 0)),
        ("LINEDEFS", b"".join(struct.pack("<HHHHHHH", index, (index + 1) % 4, 1, 0, 0, 0, 0xFFFF) for index in range(4))),
        ("SECTORS", struct.pack("<hh8s8sHHH", 0, 128, name("FLOOR0_1"), name(ceiling_name), 160, 0, 0)),
        *zip(patch_names, patches),
        ("FLOOR0_1", floor),
        ("CEIL1_1", ceiling),
    ]
    if sky:
        # Doom still requires a 64x64 marker flat; the renderer uses SKY1 instead.
        lumps.append(("F_SKY1", ceiling))
    if sprites or rotating:
        lumps.append(("S_START", b""))
        if sprites:
            lumps.extend((
                ("STIMA0", make_sprite_patch(160, 2, 43)),
                ("SOULA0", make_sprite_patch(192, 1, 41)),
            ))
            if hanging:
                lumps.append(("GOR1A0", make_sprite_patch(208, 1, 20)))
        if rotating:
            lumps.extend((
                ("POSSA1", make_sprite_patch(160, 2, 41)),
                ("POSSA2A8", make_sprite_patch(176, 2, 41)),
                ("POSSA3A7", make_sprite_patch(192, 2, 41)),
                ("POSSA4A6", make_sprite_patch(208, 2, 41)),
                ("POSSA5", make_sprite_patch(224, 2, 41)),
            ))
        lumps.append(("S_END", b""))
    lumps.extend((
        ("PNAMES", pnames),
        ("TEXTURE1", texture1),
        ("PLAYPAL", make_palette()),
        ("COLORMAP", bytes(max(0, index - level) for level in range(34) for index in range(256))),
    ))
    return build_wad(lumps)


def make_sky_wad() -> bytes:
    """The artificial one-room fixture with an F_SKY1 ceiling and SKY1 texture."""
    return make_wad(sky=True)


def make_sprite_wad() -> bytes:
    """Artificial room with visible, overlapping, and occluded static Things."""
    return make_wad(sprites=True)


def make_ceiling_sprite_wad() -> bytes:
    """Sprite fixture with an additional synthetic ceiling-spawned hanging Thing."""
    return make_wad(sprites=True, hanging=True)


def make_rotating_sprite_wad() -> bytes:
    """Two eight-way actors using five artificial patches and mirrored aliases."""
    return make_wad(rotating=True)


def make_portal_wad(masked: bool = False, lower_unpegged: bool = False, sky: bool = False, sprites: bool = False) -> bytes:
    """Two artificial rooms joined by a textured upper/lower portal step."""
    patch_names = ["WALL0", "WALL1", "WALL2", "WALL3"]
    patches = [make_patch(base) for base in (96, 112, 128, 144)]
    texture_names = ["TESTWALL", "TESTUP", "TESTLOW", "TESTBACK"]
    if masked:
        patch_names.append("MID0")
        patches.append(make_masked_patch())
        texture_names.append("TESTMID")
    if sky:
        patch_names.append("SKY0")
        patches.append(make_sky_patch())
        texture_names.append("SKY1")
    entries = []
    for patch_index, texture_name in enumerate(texture_names):
        width = 256 if texture_name == "SKY1" else 64 if texture_name == "TESTMID" else 4
        height = 128 if texture_name == "SKY1" else width
        entries.append(
            struct.pack("<8sihhih", name(texture_name), 0, width, height, 0, 1)
            + struct.pack("<hhhhh", 0, 0, patch_index, 1, 0)
        )
    offsets = []
    position = 4 + 4 * len(entries)
    for entry in entries:
        offsets.append(position)
        position += len(entry)
    pnames = struct.pack("<i", len(patch_names)) + b"".join(name(value) for value in patch_names)
    texture1 = struct.pack(f"<i{len(entries)}I", len(entries), *offsets) + b"".join(entries)
    floor, ceiling = make_flats()
    portal_middle = name("TESTMID") if masked else name("-")
    portal_flags = 4 if lower_unpegged else 0
    sidedefs = b"".join((
        struct.pack("<hh8s8s8sH", 0, 0, name("TESTWALL"), name("-"), name("TESTWALL"), 0),
        struct.pack("<hh8s8s8sH", 0, 0, name("TESTUP"), name("TESTLOW"), portal_middle, 0),
        struct.pack("<hh8s8s8sH", 0, 0, name("TESTBACK"), name("-"), name("TESTBACK"), 1),
        struct.pack("<hh8s8s8sH", 0, 0, name("TESTUP"), name("TESTLOW"), portal_middle, 1),
    ))
    vertices = ((-128, -128), (64, -128), (64, -64), (64, 64), (64, 128), (96, 128), (96, -128), (-128, 128))
    things = [(0, 0, 0, 1, 7)]
    if sprites:
        things.extend((
            (32, 9, 0, 2011, 7),       # front-room sprite
            (80, 18, 0, 2013, 7),      # visible only through the portal opening
            (112, 26, 0, 2011, 7),     # behind the farther solid wall
        ))
    lines = (
        (0, 1, 1, 0, 0, 0, 0xFFFF),
        (1, 2, 1, 0, 0, 0, 0xFFFF),
        (3, 2, portal_flags, 0, 0, 1, 3),
        (3, 4, 1, 0, 0, 0, 0xFFFF),
        (4, 7, 1, 0, 0, 0, 0xFFFF),
        (7, 0, 1, 0, 0, 0, 0xFFFF),
        (4, 5, 1, 0, 0, 2, 0xFFFF),
        (5, 6, 1, 0, 0, 2, 0xFFFF),
        (6, 1, 1, 0, 0, 2, 0xFFFF),
    )
    lumps = [
        ("E1M1", b""),
        ("THINGS", b"".join(struct.pack("<hhHHH", *thing) for thing in things)),
        ("VERTEXES", b"".join(struct.pack("<hh", *point) for point in vertices)),
        ("SIDEDEFS", sidedefs),
        ("LINEDEFS", b"".join(struct.pack("<HHHHHHH", *line) for line in lines)),
        ("SECTORS", b"".join((
            struct.pack("<hh8s8sHHH", 0, 128, name("FLOOR0_1"), name("F_SKY1" if sky else "CEIL1_1"), 160, 0, 0),
            struct.pack("<hh8s8sHHH", 16, 96, name("FLOOR0_1"), name("CEIL1_1"), 200, 0, 0),
        ))),
        *zip(patch_names, patches),
        ("FLOOR0_1", floor),
        ("CEIL1_1", ceiling),
        *([("F_SKY1", ceiling)] if sky else []),
        *([
            ("S_START", b""),
            ("STIMA0", make_sprite_patch(160, 2, 43)),
            ("SOULA0", make_sprite_patch(192, 1, 25)),
            ("S_END", b""),
        ] if sprites else []),
        ("PNAMES", pnames),
        ("TEXTURE1", texture1),
        ("PLAYPAL", make_palette()),
        ("COLORMAP", bytes(max(0, index - level) for level in range(34) for index in range(256))),
    ]
    return build_wad(lumps)


def make_masked_portal_wad(lower_unpegged: bool = False) -> bytes:
    """The same two-room map with an opaque/transparent TESTMID portal texture."""
    return make_portal_wad(masked=True, lower_unpegged=lower_unpegged)


def make_sky_portal_wad() -> bytes:
    """Two artificial rooms with an F_SKY1 ceiling in the front sector."""
    return make_portal_wad(sky=True)


def make_sprite_portal_wad() -> bytes:
    """Masked two-room fixture with static Things in front and back sectors."""
    return make_portal_wad(masked=True, sprites=True)


def make_animation_masked_patch(base: int) -> bytes:
    """A 4x4 artificial masked patch with two transparent quadrants."""
    columns = []
    for x in range(4):
        top = 0 if x < 2 else 2
        pixels = bytes(base + x + 4 * y for y in range(top, top + 2))
        columns.append(bytes((top, 2, 0)) + pixels + bytes((0, 0xFF)))
    offsets = []
    position = 8 + 4 * 4
    for column in columns:
        offsets.append(position)
        position += len(column)
    return (
        struct.pack("<hhhh", 4, 4, 0, 0)
        + struct.pack("<4I", *offsets)
        + b"".join(columns)
    )


def make_animated_wad(portal: bool = False) -> bytes:
    """Artificial solid/portal maps exercising original-index Doom animations."""
    texture_specs = (
        ("SLADRIP1", 16, False), ("SLADRIP2", 32, False),
        ("SLADRIP3", 48, False),
        ("BLODRIP1", 64, False), ("BLODRIP2", 80, False),
        ("BLODRIP3", 96, False), ("BLODRIP4", 112, False),
        ("FIREBLU1", 128, False), ("FIREBLU2", 144, False),
        ("WFALL1", 16, True), ("WFALL2", 32, True),
        ("WFALL3", 48, True), ("WFALL4", 64, True),
    )
    patch_names = [f"P{index:02d}" for index in range(len(texture_specs))]
    patches = [
        make_animation_masked_patch(base) if masked else make_patch(base)
        for _, base, masked in texture_specs
    ]

    def texture_lump(specs, patch_offset):
        entries = []
        for index, (texture_name, _, _) in enumerate(specs):
            entries.append(
                struct.pack("<8sihhih", name(texture_name), 0, 4, 4, 0, 1)
                + struct.pack("<hhhhh", 0, 0, patch_offset + index, 1, 0)
            )
        offsets = []
        position = 4 + 4 * len(entries)
        for entry in entries:
            offsets.append(position)
            position += len(entry)
        return struct.pack(f"<i{len(entries)}I", len(entries), *offsets) + b"".join(entries)

    # SLADRIP1/2 are in TEXTURE1 and SLADRIP3 starts TEXTURE2. Their absolute
    # indices remain 0/1/2, exactly as in Doom's combined texture directory.
    texture1 = texture_lump(texture_specs[:2], 0)
    texture2 = texture_lump(texture_specs[2:], 2)
    pnames = struct.pack("<i", len(patch_names)) + b"".join(name(value) for value in patch_names)

    if portal:
        vertices = ((-128, -128), (64, -128), (64, -64), (64, 64), (64, 128), (96, 128), (96, -128), (-128, 128))
        sidedefs = b"".join((
            struct.pack("<hh8s8s8sH", 0, 0, name("SLADRIP3"), name("-"), name("SLADRIP3"), 0),
            struct.pack("<hh8s8s8sH", 0, 0, name("BLODRIP2"), name("FIREBLU2"), name("WFALL3"), 0),
            struct.pack("<hh8s8s8sH", 0, 0, name("SLADRIP3"), name("-"), name("SLADRIP3"), 1),
            struct.pack("<hh8s8s8sH", 0, 0, name("BLODRIP2"), name("FIREBLU2"), name("WFALL3"), 1),
        ))
        lines = (
            (0, 1, 1, 0, 0, 0, 0xFFFF), (1, 2, 1, 0, 0, 0, 0xFFFF),
            (3, 2, 0, 0, 0, 1, 3), (3, 4, 1, 0, 0, 0, 0xFFFF),
            (4, 7, 1, 0, 0, 0, 0xFFFF), (7, 0, 1, 0, 0, 0, 0xFFFF),
            (4, 5, 1, 0, 0, 2, 0xFFFF), (5, 6, 1, 0, 0, 2, 0xFFFF),
            (6, 1, 1, 0, 0, 2, 0xFFFF),
        )
        sectors = b"".join((
            struct.pack("<hh8s8sHHH", 0, 128, name("NUKAGE3"), name("FWATER2"), 160, 0, 0),
            struct.pack("<hh8s8sHHH", 16, 96, name("NUKAGE3"), name("FWATER2"), 200, 0, 0),
        ))
    else:
        vertices = ((-128, -128), (128, -128), (128, 128), (-128, 128))
        sidedefs = struct.pack("<hh8s8s8sH", 0, 0, name("SLADRIP3"), name("-"), name("SLADRIP3"), 0)
        lines = tuple((index, (index + 1) % 4, 1, 0, 0, 0, 0xFFFF) for index in range(4))
        sectors = struct.pack("<hh8s8sHHH", 0, 128, name("NUKAGE3"), name("FWATER2"), 160, 0, 0)

    flat_specs = (
        ("NUKAGE1", 16), ("NUKAGE2", 32), ("NUKAGE3", 48),
        ("FWATER1", 64), ("FWATER2", 80), ("FWATER3", 96), ("FWATER4", 112),
    )
    flat_lumps = [("F_START", b"")]
    flat_lumps.extend(
        (flat_name, bytes(base + (x + 2 * y) % 16 for y in range(64) for x in range(64)))
        for flat_name, base in flat_specs
    )
    flat_lumps.append(("F_END", b""))
    lumps = [
        ("E1M1", b""),
        ("THINGS", struct.pack("<hhHHH", 0, 0, 0, 1, 7)),
        ("VERTEXES", b"".join(struct.pack("<hh", *point) for point in vertices)),
        ("SIDEDEFS", sidedefs),
        ("LINEDEFS", b"".join(struct.pack("<HHHHHHH", *line) for line in lines)),
        ("SECTORS", sectors),
        *zip(patch_names, patches),
        *flat_lumps,
        ("PNAMES", pnames),
        ("TEXTURE1", texture1),
        ("TEXTURE2", texture2),
        ("PLAYPAL", make_palette()),
        ("COLORMAP", bytes(max(0, index - level) for level in range(34) for index in range(256))),
    ]
    return build_wad(lumps)


def make_animated_portal_wad() -> bytes:
    """Two-room variant with animated upper, lower, and masked-middle textures."""
    return make_animated_wad(portal=True)


def write_fixture(path: Path) -> Path:
    path.write_bytes(make_wad())
    return path
