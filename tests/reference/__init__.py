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
from typing import Sequence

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
# With tables in the order in which they are written, as compilers did it then: where the original reads
# beyond one of them, it finds the next.
FLAGS = "-O2 -g -w -fwrapv -fcommon -fno-toplevel-reorder -std=gnu11 -DNORMALUNIX -DLINUX -D_DEFAULT_SOURCE".split()
WRAPPED = ("HU_Start", "HU_Ticker", "ST_Drawer", "Z_Malloc", "Z_Free", "EV_BuildStairs", "EV_VerticalDoor", "P_SetupLevel", "R_RenderPlayerView", "I_SetPalette",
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
target reaction threshold lastlook sector next nextinsector tracer""".split(),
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
# What is different about these lists by the rules of Boom.
BOOM_HEADER = "gamestate gameaction episode map skill leveltime seed seeds message".split()
BOOM_THING = THING | {
    1: THING[1][:-1] + "friction movefactor lastenemy touched tracer".split(), 2: THING[2] + ["lit"],
    4: "sector type crush direction bottom top speed oldspeed tag newspecial newflat".split(), 5: THING[5] + ["old"],
    10: "sector type direction floor ceiling speed".split(), 11: "type dx dy height speedx speedy accelerates".split(),
    12: "friction movefactor sector".split(), 13: "type x y sector source".split(),
}
BOOM_KINDS = KINDS | {10: "elevator", 11: "scroller", 12: "friction", 13: "pusher"}
BOOM_SECTOR = SECTOR + "ceilingflat ceilingmover stairlock floorx floory ceilingx ceilingy".split()


def resized(size: tuple[int, int]) -> dict[str, list[tuple[str, str]]]:
    """What has to be changed in the original, by files, for a screen of another size.

    Its size is a constant, but the light goes by numbers that belong to 320 columns, and so does the
    size of the weapon, and rows are numbered in bytes.
    """
    width, height = size
    return {
        "i_video.h": [("SCREENWIDTH  320", f"SCREENWIDTH {width}"), ("SCREENHEIGHT 200", f"SCREENHEIGHT {height}")],
        "r_defs.h": [("byte\t\ttop[SCREENWIDTH]", "unsigned short top[SCREENWIDTH]"), ("byte\t\tbottom[SCREENWIDTH]", "unsigned short bottom[SCREENWIDTH]")]
        + [(f"byte\t\tpad{number}", f"unsigned short pad{number}") for number in range(1, 5)],
        "r_plane.c": [("->top[x] != 0xff)", "->top[x] != 0xffff)"), ("pl->maxx+1] = 0xff", "pl->maxx+1] = 0xffff"), ("pl->minx-1] = 0xff", "pl->minx-1] = 0xffff")],
        "r_main.c": [
            ("(SCREENWIDTH/2*FRACUNIT)", "(160*FRACUNIT)"), ("viewwidth/SCREENWIDTH", "viewwidth/320"), ("SCREENWIDTH/viewwidth", "320/viewwidth"),
            ("scaledviewwidth = setblocks*32", "scaledviewwidth = SCREENWIDTH*setblocks/10"),
            ("viewheight = (setblocks*168/10)&~7", "viewheight = (2*SCREENHEIGHT*((setblocks*168/10)&~7)+199)/400"),
        ],
        "r_segs.c": [(f"= {scale}>>LIGHTSCALESHIFT", f"= ((long long){scale}*320/SCREENWIDTH)>>LIGHTSCALESHIFT") for scale in ("spryscale", "rw_scale")],
        "r_things.c": [("= xscale>>(", "= ((long long)xscale*320/SCREENWIDTH)>>(")],
    }


# The same for levels that are too much for the original: a hundred times as much can be seen and crossed
# at once, and without an end to its lists, there is nothing that it writes beyond them.  Such levels also
# have lines that belong to no sector, where it takes the bytes at the beginning of the memory for one, and
# names that are not in the WAD, with which it ends.  What Crispy Doom does then is no texture, or sky.  And
# the numbers in their files can need all 16 bits, of which it takes the first one for a sign.
LIMITLESS = {
    "r_defs.h": [("MAXDRAWSEGS\t\t256", "MAXDRAWSEGS 25600")], "r_things.h": [("MAXVISSPRITES  \t128", "MAXVISSPRITES 12800")],
    "r_plane.c": [("MAXVISPLANES\t128", "MAXVISPLANES 12800"), ("MAXOPENINGS\tSCREENWIDTH*64", "MAXOPENINGS (SCREENWIDTH*6400)")],
    "p_setup.c": [("li->frontsector->linecount++", "if (li->frontsector) li->frontsector->linecount++")],
    "p_map.c": [("if (li->frontsector->ceilingpic", "if (li->frontsector && li->frontsector->ceilingpic")],
    "p_maputl.c": [("offset = *(blockmap+offset)", "offset = (unsigned short) *(blockmap+offset)")],
    "r_data.c": [
        ('I_Error ("R_FlatNumForName: %s not found",namet)', "return skyflatnum"),
        ('I_Error ("R_TextureNumForName: %s not found",\n\t\t name)', "return 0"),
    ],
    "r_bsp.c": [("MAXSEGS\t\t32", "MAXSEGS 3200")], "p_spec.c": [("MAX_ADJOINING_SECTORS     20", "MAX_ADJOINING_SECTORS 2000")],
    "p_local.h": [
        ("MAXINTERCEPTS_ORIGINAL 128", "MAXINTERCEPTS_ORIGINAL 12800"), ("MAXSPECIALCROSS \t\t20", "MAXSPECIALCROSS 2000"),
        ("MAXSPECIALCROSS_ORIGINAL\t8", "MAXSPECIALCROSS_ORIGINAL 2000"),
    ],
}
# What reads patches for DeHackEd is not part of doomgeneric, which has places for it in the rest.
# In its headers and what else it needs, the versions differ a little.
PATCHING = """deh_io deh_main deh_mapping deh_str deh_text doom/deh_ammo doom/deh_bexstr doom/deh_cheat doom/deh_doom doom/deh_frame doom/deh_misc
doom/deh_ptr doom/deh_sound doom/deh_thing doom/deh_weapon""".split()
PATCHED = {
    "doomfeatures.h": [("#undef FEATURE_DEHACKED", "#define FEATURE_DEHACKED")], "deh_io.c": [("lumpinfo[lumpnum]->name", "lumpinfo[lumpnum].name")],
}
PATCHING_FLAGS = ["-DPRINTF_ATTR(a,b)=", "-DPRINTF_ARG_ATTR(a)=", "-DM_fopen=fopen", "-DI_Malloc=malloc", "-Darrlen(a)=(sizeof(a)/sizeof(*(a)))"]
NO_GLOB = """typedef struct glob_s glob_t;
#define GLOB_FLAG_NOCASE 0
#define GLOB_FLAG_SORTED 0
#define I_StartMultiGlob(...) ((glob_t *) 0)
#define I_NextGlob(glob) ((char *) 0)
#define I_EndGlob(glob)
"""


def build(source: Path, directory: Path, size: tuple[int, int] | None = None, chocolate: Path | None = None, limits: bool = True) -> Path:
    """Compile the harness with the game logic of a doomgeneric checkout.

    With a size of the screen, it is about the view alone, as the original would draw it there.
    With a checkout of Chocolate Doom, it takes patches for DeHackEd.
    """
    code = source / "doomgeneric" if (source / "doomgeneric").is_dir() else source
    directory.mkdir(parents=True, exist_ok=True)
    flags, units = FLAGS, UNITS
    if size or chocolate or not limits:
        changed = resized(size) if size else {**(PATCHED if chocolate else {}), **({} if limits else LIMITLESS)}
        texts = {path.name: path.read_text(encoding="latin-1") for path in (*code.glob("*.c"), *code.glob("*.h"))}
        if chocolate:
            here = chocolate / "src"
            texts.update({path.name: path.read_text(encoding="latin-1") for path in here.glob("deh_*.h")}, **{"i_glob.h": NO_GLOB})
            texts.update({f"{Path(unit).name}.c": (here / f"{unit}.c").read_text(encoding="latin-1") for unit in PATCHING})
            flags, units = [*FLAGS, *PATCHING_FLAGS], [*UNITS, *(Path(unit).name for unit in PATCHING)]
        for name, text in texts.items():
            for old, new in changed.pop(name, ()):
                if text.count(old) != 1:
                    raise RuntimeError(f"{name} has {old!r} {text.count(old)} times")
                text = text.replace(old, new)
            copy = directory / name
            if not copy.exists() or copy.read_text(encoding="latin-1") != text:
                copy.write_text(text, encoding="latin-1")
        code, flags = directory, [*flags, "-DVIEW_ONLY"] if size else flags
    objects = []
    for unit in [*units, "reference"]:
        path = HERE / "reference.c" if unit == "reference" else code / f"{unit}.c"
        target = directory / f"{unit}.o"
        if not target.exists() or target.stat().st_mtime < max(path.stat().st_mtime, Path(__file__).stat().st_mtime):
            subprocess.run(["gcc", *flags, f"-I{code}", "-c", str(path), "-o", str(target)], check=True)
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


def merged(lists: Sequence[Sequence[str]]) -> list[int] | None:
    """The places of the lumps that are left when Chocolate Doom merges WADs with these into the first one, if CHOCOLATE_DOOM names its source."""
    source = os.environ.get("CHOCOLATE_DOOM")
    if not source or not shutil.which("gcc"):
        return None
    directory = Path(os.environ.get("DOOM_REFERENCE_BUILD") or tempfile.gettempdir()) / "silq-doom-merge"
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in MUSIC_HEADERS.items():
        (directory / name).write_text(text)
    program = directory / "merge"
    if not program.exists() or program.stat().st_mtime < (HERE / "merge.c").stat().st_mtime:
        here = Path(source) / "src"
        subprocess.run(["gcc", *MUSIC_FLAGS, "-DHAVE_DECL_STRNCASECMP", "-DHAVE_DECL_STRCASECMP", f"-I{directory}", f"-I{here}", "-o", str(program), str(HERE / "merge.c"), str(here / "w_merge.c")], check=True)
    with tempfile.TemporaryDirectory() as name:
        files = [Path(name) / str(number) for number in range(len(lists))]
        for file, names in zip(files, lists):
            file.write_text("".join(f"{each}\n" for each in names))
        return [int(line) for line in subprocess.run([program, *files], text=True, capture_output=True, check=True).stdout.split()]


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
        *(f"M {name} {text}\n" for (name, _), text in zip(doom_info.MESSAGES, metadata["messages"]) if name),
    ])


@dataclass
class Trace:
    digests: list[int]
    screens: list[int]  # digests of the screens; the first one is nothing
    states: dict[int, list[int]]  # by tic
    pictures: dict[int, bytes]  # screens by tic, one byte per pixel


def run(program: Path, wad: bytes, metadata: dict, marker: str, skill: int, commands: list, first=1, last=0, most=1 << 20,
        specials: dict[int, int] | None = None, net: tuple[int, ...] | None = None, keys: bool = False,
        size: tuple[int, int] = (320, 200), patch: bytes = b"", added: Sequence[bytes] = (), eyes: Sequence[tuple[int, int, int, int]] = (),
        demo: str = "") -> Trace:
    """Play commands in a level, or without a marker input words from the title on.

    ``net`` has the number of players of a network game, the one whose computer this is, and
    its rules (see reference.c).  There the commands of a tic, or with ``keys`` the input
    words, are a list with one for each player.  The pictures are those of the tics from
    first to last, of the size for which the program has been built.  A ``patch`` for DeHackEd
    needs a program that takes one, and ``added`` are WADs that come after the first one.  With
    ``eyes`` nothing is played, and the pictures, by their numbers, are views at the beginning from
    places in the level: x, y, how far above the usual height, all 16.16, and angle.  A ``demo`` of the
    WADs, which only boom.c can play, takes the place of the level and of what the commands are.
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
        environment = {"SCREENS": str(directory / "screens"), "SEVERAL": str(metadata["players"])}
        if (program.parent / "prboom-plus.wad").exists():  # that of boom.py
            environment["PREDEFINED"] = str(program.parent / "prboom-plus.wad")
        if eyes:
            environment.update(EYES=str(directory / "eyes"), DRAW="1")
            (directory / "eyes").write_text("".join("%d %d %d %d\n" % eye for eye in eyes))
        if demo:
            environment["DEMO"] = demo
        if net:
            environment["NET"] = " ".join(map(str, net))
        if keys:
            environment["KEYS"] = "1"
        more = [directory / f"added{place}.wad" for place in range(len(added))]
        for path, data in zip(more, added):
            path.write_bytes(data)
        environment["ADDED"] = "\n".join(map(str, more))
        if patch:
            environment["PATCH"] = str(directory / "patch.deh")
            (directory / "patch.deh").write_bytes(patch)
        ran = subprocess.run(
            [program, directory / "game.wad", directory / "numbering", str(episode), str(number), str(skill),
             directory / "commands", str(first), str(last), str(most)], text=True, capture_output=True,
            env={**os.environ, **environment},
        )
        if ran.returncode:
            raise RuntimeError(f"the reference failed with status {ran.returncode}: {ran.stderr[-2000:]}")
        drawn = (directory / "screens").read_bytes()
    trace = Trace([], [], {}, {})
    width, height = size
    if eyes:
        trace.pictures = {number: drawn[width * height * number:width * height * (number + 1)] for number in range(len(eyes))}
        return trace
    for line in ran.stdout.splitlines():
        tic, digest, screen, *values = map(int, line.split())
        trace.digests.append(digest)
        trace.screens.append(screen)
        if values:
            trace.states[tic] = values
    trace.pictures = {
        tic: drawn[width * height * place:width * height * (place + 1)] for place, tic in enumerate(tic for tic in trace.states if tic)
    }
    return trace


def numbers(command) -> list[int]:
    """All that is in a number, a tuple of numbers, or a list of those."""
    return [command] if isinstance(command, int) else [number for each in command for number in numbers(each)]


def explain(state: list[int], players: int = 1, boom: bool = False) -> dict[str, int]:
    """The numbers of one state, or of the beginning of one, under names.

    ``players`` is how many the generated module is for, and ``boom`` says whether that has the rules of Boom.
    """
    found: dict[str, int] = {}
    try:
        _explain(state, found, players, boom)
    except IndexError:
        pass
    return found


def _explain(state: list[int], found: dict[str, int], players: int, boom: bool) -> None:
    position = 0

    def take(names, prefix=""):
        nonlocal position
        for name in names:
            found[prefix + name] = state[position]
            position += 1

    take(BOOM_HEADER if boom else HEADER)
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
        name = BOOM_KINDS.get(kind, f"kind {kind}")
        if kind == 1:
            name = list(doom_info.TYPE_NUMBER)[state[position]]
        found[f"thing {number}"] = kind
        names = (BOOM_THING if boom else THING).get(kind, [])
        if kind == 1 and players > 1:
            names = [*names[:length - 2], "player"]
        take((names + [f"extra{k}" for k in range(length)])[:length - 1], f"thing {number} ({name}).")
    count = state[position]
    position += 1
    for number in range(count):
        take(BOOM_SECTOR if boom else SECTOR, f"sector {number}.")
    count = state[position]
    position += 1
    for number in range(count):
        take(("special", "switched", "x", "y")[:4 if boom else 2], f"line {number}.")
    count = state[position]
    position += 1
    for number in range(count):
        take(("place", "line", "part", "timer"), f"button {number}.")


def differences(wanted: list[int], got: list[int], ignore=lambda name: False, players: int = 1, boom: bool = False) -> list[str]:
    a, b = explain(wanted, players, boom), explain(got, players, boom)
    return [
        f"{name}: original {a.get(name)}, port {b.get(name)}"
        for name in dict.fromkeys([*a, *b]) if a.get(name) != b.get(name) and not ignore(name)
    ]


def music_program() -> Path | None:
    """The reference for the music, built if CHOCOLATE_DOOM names its source."""
    source = os.environ.get("CHOCOLATE_DOOM")
    if not source or not shutil.which("gcc"):
        return None
    return build_music(Path(source), Path(os.environ.get("DOOM_REFERENCE_BUILD") or tempfile.gettempdir()) / "silq-doom-music")


def program(size: tuple[int, int] | None = None, patching: bool = False, limits: bool = True) -> Path | None:
    """The reference, built if DOOMGENERIC names its source and it is not there yet.

    One that takes patches for DeHackEd needs CHOCOLATE_DOOM as well.  Without the limits, more can be
    seen and crossed at once.
    """
    source, chocolate = os.environ.get("DOOMGENERIC"), os.environ.get("CHOCOLATE_DOOM") if patching else None
    if not source or not shutil.which("gcc") or patching and not chocolate:
        return None
    name = "silq-doom-reference" + (f"-{size[0]}x{size[1]}" if size else "-deh" * patching + "-limitless" * (not limits))
    place = Path(os.environ.get("DOOM_REFERENCE_BUILD") or tempfile.gettempdir()) / name
    return build(Path(source), place, size, Path(chocolate) if chocolate else None, limits)


def picture_differences(wanted: bytes, got: bytes, width: int = 320) -> list[str]:
    """What differs between two screens."""
    places = [place for place, (a, b) in enumerate(zip(wanted, got, strict=True)) if a != b]
    if not places:
        return ["the screens agree, so the palettes do not"]
    rows, columns = [place // width for place in places], [place % width for place in places]
    return [
        f"{len(places)} pixels differ, in rows {min(rows)} to {max(rows)} and columns {min(columns)} to {max(columns)}",
        *(f"({place % width}, {place // width}): original {wanted[place]}, port {got[place]}" for place in places[:10]),
    ]
