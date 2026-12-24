# SPDX-License-Identifier: GPL-2.0-or-later
"""The original game as a reference: build it, run it, and name what it prints.

``DOOMGENERIC`` names a checkout of https://github.com/ozkl/doomgeneric; the
results in tests/golden were made with commit e257a095.  Its music is that of
https://github.com/chocolate-doom/chocolate-doom, commit 10cf6aa, of which
``CHOCOLATE_DOOM`` names a checkout.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tools import doom_info
from tools.doom_screens import DOOM_2
from tools.level import place_of

HERE = Path(__file__).resolve().parent
COMMIT = "e257a095"
UNITS = """am_map doomdef doomstat dstrings d_event d_items d_iwad d_loop d_main d_mode d_net dummy f_finale f_wipe
g_game hu_lib hu_stuff info i_cdmus i_endoom i_joystick i_scale i_sound i_system i_timer memio m_argv m_bbox m_cheat
m_config m_controls m_fixed m_menu m_misc m_random p_ceilng p_doors p_enemy p_floor p_inter p_lights p_map p_maputl
p_mobj p_plats p_pspr p_saveg p_setup p_sight p_spec p_switch p_telept p_tick p_user r_bsp r_data r_draw r_main
r_plane r_segs r_sky r_things sha1 sounds statdump st_lib st_stuff tables v_video wi_stuff w_checksum w_file
w_main w_wad z_zone w_file_stdc i_input i_video doomgeneric""".split()
FLAGS = "-O2 -g -w -fwrapv -fcommon -std=gnu11 -DNORMALUNIX -DLINUX -D_DEFAULT_SOURCE".split()
WRAPPED = ("HU_Start", "HU_Ticker", "ST_Drawer", "Z_Malloc", "EV_BuildStairs", "P_SetupLevel", "R_RenderPlayerView", "I_SetPalette",
           "I_FinishUpdate", "I_Quit", "NetUpdate", "I_GetSfxLumpNum", "I_StartSound", "I_StopSound", "I_SoundIsPlaying",
           "I_UpdateSoundParams", "I_RegisterSong", "I_PlaySong", "I_PauseSong", "I_ResumeSong", "cht_CheckCheat")

# What some of them keep to themselves: which keys are down, and what message there is.
PRIVATE = {"g_game": ("gamekeydown",), "hu_stuff": ("w_message", "message_counter")}

# In Doom II the episode is the number of the texture that is the sky.
HEADER = """gamestate gameaction episode map skill leveltime prndindex rndindex menuactive item typing quickslot chat question paused usergame
demoplayback automapactive showmessages detail blocks mouse soundvolume musicvolume gamma song musicpaused songpaused quit message samples""".split() + [
    f"channel{k}.{part}" for k in range(8) for part in ("sound", "volume", "side", "place")
]
PLAYER = (
    "life viewz viewheight deltaviewheight bob health armor armortype".split()
    + [f"power{k}" for k in range(6)] + [f"card{k}" for k in range(6)] + ["backpack", "ready", "pending"]
    + [f"owned{k}" for k in range(9)] + [f"{name}{k}" for k in range(4) for name in ("ammo", "maxammo")]
    + "attackdown usedown refire kills items secrets damage bonus attacker extralight colormap".split()
    + [f"{name}.{part}" for name in ("gun", "flash") for part in ("state", "tics", "x", "y")] + ["didsecret", "cheats"]
)
THING = {
    1: """type x y z angle momx momy momz floorz ceilingz radius height state tics flags health movedir movecount
target reaction threshold lastlook sector next tracer""".split(),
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
        if not target.exists() or target.stat().st_mtime < max(path.stat().st_mtime, Path(__file__).stat().st_mtime):
            subprocess.run(["gcc", *FLAGS, f"-I{code}", "-c", str(path), "-o", str(target)], check=True)
            if unit in PRIVATE:
                subprocess.run(["objcopy", *(f"--globalize-symbol={name}" for name in PRIVATE[unit]), str(target)], check=True)
        objects.append(str(target))
    program = directory / "reference"
    subprocess.run(["gcc", "-o", str(program), *objects, *(f"-Wl,--wrap={name}" for name in WRAPPED), "-lm"], check=True)
    return program


MUSIC_FLAGS = "-O2 -w -fwrapv -std=gnu11".split()
# What the headers of Chocolate Doom include, as far as the music needs it.
MUSIC_HEADERS = {
    "config.h": "", "SDL_endian.h": """#define SDL_LIL_ENDIAN 1234
#define SDL_BIG_ENDIAN 4321
#define SDL_BYTEORDER SDL_LIL_ENDIAN
#define SDL_SwapLE16(x) (x)
#define SDL_SwapLE32(x) (x)
#define SDL_SwapBE16(x) __builtin_bswap16(x)
#define SDL_SwapBE32(x) __builtin_bswap32(x)
""",
}


def build_music(source: Path, directory: Path) -> Path:
    """Compile the harness for the music with the driver and the chip of a checkout of Chocolate Doom."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in MUSIC_HEADERS.items():
        (directory / name).write_text(text)
    files = [HERE / "music.c", *(source / "src" / name for name in ("midifile.c", "mus2mid.c", "memio.c")), source / "opl" / "opl3.c"]
    program = directory / "music"
    subprocess.run(
        ["gcc", *MUSIC_FLAGS, f"-I{directory}", f"-I{source / 'src'}", f"-I{source / 'opl'}", "-o", str(program), *map(str, files)],
        check=True,
    )
    return program


def play(program: Path, instruments: bytes, songs: dict[int, bytes], once: set[int], samples: int,
         changes: list[tuple[int, int, int, int]]) -> list[int]:
    """Digests of so many samples for each tic; ``changes`` has tics, song, volume (0 to 15) and pause, one after the other."""
    commands, tic, song, volume, pause = [], 0, 0, -1, 0
    files = list(songs)
    for tics, *wanted in changes:
        if wanted[1] != volume:
            commands.append(f"{tic} volume {8 * wanted[1]}")
        if wanted[0] != song:
            commands.append(f"{tic} {'once' if wanted[0] in once else 'song'} {files.index(wanted[0])}")
            pause = 0
        if wanted[2] != pause:
            commands.append(f"{tic} pause {wanted[2]}")
        song, volume, pause = wanted
        tic += tics
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "genmidi").write_bytes(instruments)
        (directory / "commands").write_text("\n".join([*commands, f"{tic} end 0", ""]))
        for number, data in songs.items():
            (directory / str(number)).write_bytes(data)
        ran = subprocess.run(
            [program, directory / "genmidi", str(samples), directory / "commands", *(directory / str(number) for number in files)],
            text=True, capture_output=True, env={**os.environ, "TEMPORARY": name}, check=True,
        )
    return [int(line) for line in ran.stdout.split()]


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
        specials: dict[int, int] | None = None, view: int = 0, net: tuple[int, ...] | None = None, keys: bool = False) -> Trace:
    """Play commands in a level, or without a marker input words from the title on.

    ``net`` has the number of players of a network game, the one whose computer this is, and
    its rules (see reference.c).  There the commands of a tic, or with ``keys`` the input
    words, are a list with one for each player.  The pictures are those of the tics from
    first to last, with a pattern in place of the view, or, with the view, those after
    every ``view`` tics.
    """
    # To the original, Doom II is a first episode.  Episode 0 stands for the title.
    episode, number = place_of(marker) if marker else (0, 0)
    if marker and episode == DOOM_2:
        episode = 1
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "game.wad").write_bytes(wad)
        (directory / "numbering").write_text(numbering(metadata))
        (directory / "commands").write_text(
            "".join("special %d %d\n" % change for change in (specials or {}).items())
            + "".join(" ".join(map(str, numbers(command))) + "\n" for command in commands)
        )
        environment = {"SCREENS": str(directory / "screens"), "VIEW": str(view), "SEVERAL": str(metadata["players"])}
        if net:
            environment["NET"] = " ".join(map(str, net))
        if keys:
            environment["KEYS"] = "1"
        ran = subprocess.run(
            [program, directory / "game.wad", directory / "numbering", str(episode), str(number), str(skill),
             directory / "commands", str(first), str(last), str(most)], text=True, capture_output=True,
            env={**os.environ, **environment},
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
    seen = range(view, len(trace.digests), view) if view else [tic for tic in trace.states if tic]
    trace.pictures = {tic: drawn[64000 * place:64000 * (place + 1)] for place, tic in enumerate(seen)}
    return trace


def numbers(command) -> list[int]:
    """All that is in a number, a tuple of numbers, or a list of those."""
    return [command] if isinstance(command, int) else [number for each in command for number in numbers(each)]


def explain(state: list[int], players: int = 1) -> dict[str, int]:
    """The numbers of one state, or of the beginning of one, under names.

    ``players`` is how many the generated module is for.
    """
    found: dict[str, int] = {}
    try:
        _explain(state, found, players)
    except IndexError:
        pass
    return found


def _explain(state: list[int], found: dict[str, int], players: int) -> None:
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
    if players == 1:
        take(PLAYER)
    else:
        # There are at least as many things as bodies, so the next number cannot be the one of another player.
        last = 0
        while last < state[position] <= 4 and state[position + 1] in (0, 1, 2):
            last = state[position]
            position += 1
            take([*PLAYER, *(f"frags{other}" for other in range(4))], f"player {last}.")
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
        if kind == 1 and players > 1:
            names = [*names[:length - 2], "player"]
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


def differences(wanted: list[int], got: list[int], ignore=lambda name: False, players: int = 1) -> list[str]:
    a, b = explain(wanted, players), explain(got, players)
    return [
        f"{name}: original {a.get(name)}, port {b.get(name)}"
        for name in dict.fromkeys([*a, *b]) if a.get(name) != b.get(name) and not ignore(name)
    ]


def unlike(wanted: bytes, got: bytes, palette: bytes, width: int = 320, height: int = 168) -> float:
    """The share of the pixels of two views that have nothing like them near their place in the other one.

    Every renderer takes the pixels of a texture at places of its own, so they are
    often one off; what is missing, moved or painted wrongly has no such neighbour.
    """
    colours = [palette[3 * index:3 * index + 3] for index in range(256)]
    like = [bytes(sum((a - b) ** 2 for a, b in zip(one, other)) <= 48 ** 2 for other in colours) for one in colours]
    count = 0
    for row in range(height):
        rows = range(max(row - 1, 0), min(row + 2, height))
        for column in range(width):
            place = 320 * row + column
            a, b = wanted[place], got[place]
            if like[a][b]:
                continue
            near = [320 * y + x for y in rows for x in range(max(column - 1, 0), min(column + 2, width))]
            count += not (any(like[a][got[each]] for each in near) and any(like[b][wanted[each]] for each in near))
    return count / (width * height)


def music_program() -> Path | None:
    """The reference for the music, built once per process if CHOCOLATE_DOOM names its source."""
    source = os.environ.get("CHOCOLATE_DOOM")
    if not source or not shutil.which("gcc"):
        return None
    return build_music(Path(source), Path(os.environ.get("DOOM_REFERENCE_BUILD") or tempfile.gettempdir()) / "silq-doom-music")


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
