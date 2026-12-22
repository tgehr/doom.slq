# SPDX-License-Identifier: GPL-2.0-or-later
"""The original game as a reference: build it, run it, and name what it prints.

``DOOMGENERIC`` names a checkout of https://github.com/ozkl/doomgeneric; the
results in tests/golden were made with commit e257a095.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tools import doom_info

HERE = Path(__file__).resolve().parent
COMMIT = "e257a095"
UNITS = """am_map doomdef doomstat dstrings d_event d_items d_iwad d_loop d_main d_mode d_net dummy f_finale f_wipe
g_game hu_lib hu_stuff info i_cdmus i_endoom i_joystick i_scale i_sound i_system i_timer memio m_argv m_bbox m_cheat
m_config m_controls m_fixed m_menu m_misc m_random p_ceilng p_doors p_enemy p_floor p_inter p_lights p_map p_maputl
p_mobj p_plats p_pspr p_saveg p_setup p_sight p_spec p_switch p_telept p_tick p_user r_bsp r_data r_draw r_main
r_plane r_segs r_sky r_things sha1 sounds statdump st_lib st_stuff tables v_video wi_stuff w_checksum w_file
w_main w_wad z_zone w_file_stdc i_input i_video doomgeneric""".split()
FLAGS = "-O2 -g -w -fwrapv -fcommon -std=gnu11 -DNORMALUNIX -DLINUX -D_DEFAULT_SOURCE".split()
WRAPPED = ("HU_Ticker", "ST_Drawer", "Z_Malloc", "EV_BuildStairs", "P_SetupLevel", "R_RenderPlayerView", "I_SetPalette",
           "I_FinishUpdate", "I_Quit", "NetUpdate", "I_GetSfxLumpNum", "I_StartSound", "I_StopSound", "I_SoundIsPlaying",
           "I_UpdateSoundParams")

HEADER = """gamestate gameaction episode map skill leveltime prndindex rndindex menuactive item question paused usergame
demoplayback automapactive showmessages detail blocks mouse soundvolume musicvolume song quit message samples""".split() + [
    f"channel{k}.{part}" for k in range(8) for part in ("sound", "volume", "side", "place")
]
PLAYER = (
    "life viewz viewheight deltaviewheight bob health armor armortype".split()
    + [f"power{k}" for k in range(6)] + [f"card{k}" for k in range(6)] + ["backpack", "ready", "pending"]
    + [f"owned{k}" for k in range(9)] + [f"{name}{k}" for k in range(4) for name in ("ammo", "maxammo")]
    + "attackdown usedown refire kills items secrets damage bonus attacker extralight colormap".split()
    + [f"{name}.{part}" for name in ("gun", "flash") for part in ("state", "tics", "x", "y")] + ["didsecret"]
)
THING = {
    1: """type x y z angle momx momy momz floorz ceilingz radius height state tics flags health movedir movecount
target reaction threshold lastlook sector next""".split(),
    2: "sector type top speed direction wait countdown".split(),
    3: "sector type crush direction destination speed newspecial newflat".split(),
    4: "sector type crush direction bottom top speed tag".split(),
    5: "sector type crush status low high speed wait count tag".split(),
    6: "sector count maxlight minlight".split(), 7: "sector count maxlight minlight maxtime mintime".split(),
    8: "sector count maxlight minlight darktime brighttime".split(), 9: "sector maxlight minlight direction".split(),
    -4: "sector type direction".split(), -5: "sector type status".split(),
}
KINDS = {1: "object", 2: "door", 3: "floor", 4: "ceiling", 5: "platform", 6: "flicker", 7: "flash", 8: "strobe", 9: "glow",
         -4: "ceiling at rest", -5: "platform at rest"}
SECTOR = "floor ceiling light flat special mover soundtarget".split()


def build(source: Path, directory: Path) -> Path:
    """Compile the harness with the game logic of a doomgeneric checkout."""
    code = source / "doomgeneric" if (source / "doomgeneric").is_dir() else source
    directory.mkdir(parents=True, exist_ok=True)
    objects = []
    for unit in UNITS + ["reference"]:
        path = HERE / "reference.c" if unit == "reference" else code / f"{unit}.c"
        target = directory / f"{unit}.o"
        if not target.exists() or target.stat().st_mtime < path.stat().st_mtime:
            subprocess.run(["gcc", *FLAGS, f"-I{code}", "-c", str(path), "-o", str(target)], check=True)
        objects.append(str(target))
    program = directory / "reference"
    subprocess.run(["gcc", "-o", str(program), *objects, *(f"-Wl,--wrap={name}" for name in WRAPPED), "-lm"], check=True)
    return program


def numbering(metadata: dict) -> str:
    """Flats and textures in the order of the generated module, and the messages."""
    return "".join([
        *(f"F {name}\n" for name in metadata["flat_names"]), *(f"T {name}\n" for name in metadata["texture_names"]),
        *(f"M {name} {text}\n" for name, text in doom_info.MESSAGES if name),
    ])


@dataclass
class Trace:
    digests: list[int]
    screens: list[int]  # digests of the screens; the first one is nothing
    states: dict[int, list[int]]  # by tic
    pictures: dict[int, bytes]  # screens by tic, one byte per pixel


def run(program: Path, wad: bytes, metadata: dict, marker: str, skill: int, commands: list, first=1, last=0, most=1 << 20,
        specials: dict[int, int] | None = None) -> Trace:
    """Play commands in a level, or without a marker input words from the title on."""
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "game.wad").write_bytes(wad)
        (directory / "numbering").write_text(numbering(metadata))
        (directory / "commands").write_text(
            "".join("special %d %d\n" % change for change in (specials or {}).items())
            + "".join(("%d %d %d %d\n" if marker else "%d\n") % command for command in commands)
        )
        ran = subprocess.run(
            [program, directory / "game.wad", directory / "numbering", marker[1:2] or "0", marker[3:4] or "0", str(skill),
             directory / "commands", str(first), str(last), str(most)], text=True, capture_output=True,
            env={**os.environ, "SCREENS": str(directory / "screens")},
        )
        if ran.returncode:
            raise RuntimeError(f"the reference failed with status {ran.returncode}: {ran.stderr[-2000:]}")
        drawn = (directory / "screens").read_bytes()
    trace = Trace([], [], {}, {})
    for line in ran.stdout.splitlines():
        tic, digest, screen, *values = map(int, line.split())
        trace.digests.append(digest)
        trace.screens.append(screen)
        if values:
            trace.states[tic] = values
    seen = [tic for tic in trace.states if tic]
    trace.pictures = {tic: drawn[64000 * place:64000 * (place + 1)] for place, tic in enumerate(seen)}
    return trace


def explain(state: list[int]) -> dict[str, int]:
    """The numbers of one state, or of the beginning of one, under names."""
    found: dict[str, int] = {}
    try:
        _explain(state, found)
    except IndexError:
        pass
    return found


def _explain(state: list[int], found: dict[str, int]) -> None:
    position = 0

    def take(names, prefix=""):
        nonlocal position
        for name in names:
            found[prefix + name] = state[position]
            position += 1

    take(HEADER)
    count = state[position]
    position += 1
    found["sounds"] = count
    for number in range(count):
        found[f"sound {number}"] = doom_info.SOUNDS[state[position]] if 0 <= state[position] < len(doom_info.SOUNDS) else state[position]
        take(("id", "x", "y"), f"sound {number}.")
    if found["gamestate"] != 0:
        return
    take(PLAYER)
    count = state[position]
    found["things"] = count
    position += 1
    for number in range(1, count + 1):
        length, kind = state[position], state[position + 1]
        position += 2
        name = KINDS.get(kind, f"kind {kind}")
        if kind == 1:
            name = doom_info.TYPES[state[position]].name
        found[f"thing {number}"] = kind
        names = THING.get(kind, [])
        take((names + [f"extra{k}" for k in range(length)])[:length - 1], f"thing {number} ({name}).")
    count = state[position]
    position += 1
    for number in range(count):
        take(SECTOR, f"sector {number}.")
    count = state[position]
    position += 1
    for number in range(count):
        take(("special", "switched"), f"line {number}.")
    count = state[position]
    position += 1
    for number in range(count):
        take(("place", "line", "part", "timer"), f"button {number}.")


def differences(wanted: list[int], got: list[int], ignore=lambda name: False) -> list[str]:
    a, b = explain(wanted), explain(got)
    return [
        f"{name}: original {a.get(name)}, port {b.get(name)}"
        for name in dict.fromkeys([*a, *b]) if a.get(name) != b.get(name) and not ignore(name)
    ]


def program() -> Path | None:
    """The reference, built once per process if DOOMGENERIC names its source."""
    source = os.environ.get("DOOMGENERIC")
    if not source or not shutil.which("gcc"):
        return None
    return build(Path(source), Path(os.environ.get("DOOM_REFERENCE_BUILD") or tempfile.gettempdir()) / "silq-doom-reference")


def picture_differences(wanted: bytes, got: bytes) -> list[str]:
    """What differs between two screens of 320 by 200."""
    places = [place for place, (a, b) in enumerate(zip(wanted, got, strict=True)) if a != b]
    if not places:
        return ["the screens agree, so the palettes do not"]
    rows, columns = [place // 320 for place in places], [place % 320 for place in places]
    return [
        f"{len(places)} pixels differ, in rows {min(rows)} to {max(rows)} and columns {min(columns)} to {max(columns)}",
        *(f"({place % 320}, {place // 320}): original {wanted[place]}, port {got[place]}" for place in places[:10]),
    ]
