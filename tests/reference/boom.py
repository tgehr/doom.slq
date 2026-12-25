# SPDX-License-Identifier: GPL-2.0-or-later
"""The rules of Boom as a reference: PrBoom+, which can keep to what Boom 2.02 does, without a screen.

``PRBOOM_PLUS`` names the directory prboom2 of its source, version 2.6.66 of
https://github.com/coelckers/prboom-plus.  What it takes from SDL is only declared here.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
VERSION = "2.6.66"
UNITS = """am_map d_deh d_items d_main doomdef doomstat dstrings e6y f_finale f_finale2 f_wipe g_game g_overflow hu_lib hu_stuff hu_tracers
i_capture i_glob i_pcsound info lprintf m_argv m_bbox m_cheat m_io m_menu m_misc m_random md5 p_ceilng p_checksum p_doors p_enemy p_floor
p_genlin p_inter p_lights p_map p_maputl p_mobj p_plats p_pspr p_saveg p_setup p_sight p_spec p_switch p_telept p_tick p_user r_bsp r_data
r_demo r_draw r_filter r_fps r_main r_patch r_plane r_segs r_sky r_things s_advsound s_sound sc_man scanner sounds st_lib st_stuff statdump
tables umapinfo v_video version w_memcache w_wad wi_stuff z_bmalloc z_zone""".split()
FLAGS = "-O1 -g -w -fwrapv -fcommon -DHAVE_CONFIG_H -include strings.h".split()
# With tables in the order in which they are written, which matters where something is read beyond one of them.
MORE_FLAGS = {"tables": ["-fno-common", "-fno-toplevel-reorder"]}
PRIVATE = {"g_game": ("netdemo",)}
WRAPPED = ("S_StartSound", "P_SetupLevel", "HU_Ticker", "R_SetSpriteByIndex", "Z_Free")

CONFIG = f"""#define PACKAGE_NAME "PrBoom-Plus"
#define PACKAGE_TARNAME "prboom-plus"
#define PACKAGE_VERSION "{VERSION}"
#define PACKAGE_STRING "PrBoom-Plus {VERSION}"
#define WAD_DATA "prboom-plus.wad"
#define SIMPLECHECKS
#define DOOMWADDIR "/usr/share/games/doom"
#define PRBOOMDATADIR "/usr/share/prboom-plus"
#define stricmp strcasecmp
#define strnicmp strncasecmp
""" + "".join(f"#define HAVE_{name} 1\n" for name in "GETOPT SYS_WAIT_H UNISTD_H ASM_BYTEORDER_H DIRENT_H GETPWUID SYSCONF MMAP".split())
SDL = """#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t Uint8; typedef uint16_t Uint16; typedef uint32_t Uint32; typedef uint64_t Uint64; typedef int16_t Sint16; typedef int32_t Sint32;
typedef struct SDL_Window SDL_Window; typedef struct SDL_Renderer SDL_Renderer; typedef struct SDL_Texture SDL_Texture;
typedef struct SDL_Cursor SDL_Cursor; typedef struct SDL_Thread SDL_Thread; typedef struct SDL_mutex SDL_mutex; typedef int SDL_Keymod;
typedef struct { Uint8 Rloss, Gloss, Bloss, Rshift, Gshift, Bshift; } SDL_PixelFormat;
typedef struct SDL_Surface { int w, h, pitch; void *pixels; SDL_PixelFormat *format; } SDL_Surface;
typedef struct { int x, y, w, h; } SDL_Rect;
typedef unsigned int GLuint, GLenum, GLbitfield; typedef int GLint, GLsizei; typedef float GLfloat, GLclampf; typedef double GLdouble;
typedef unsigned char GLboolean, GLubyte; typedef signed char GLbyte; typedef short GLshort; typedef unsigned short GLushort; typedef char GLchar;
typedef void GLvoid;
static inline Uint32 SDL_GetTicks(void) { return 0; }
static inline SDL_Thread *SDL_CreateThread(int (*function)(void *), const char *name, void *data) { return 0; }
static inline void SDL_WaitThread(SDL_Thread *thread, int *status) {}
static inline SDL_mutex *SDL_CreateMutex(void) { return 0; }
static inline int SDL_LockMutex(SDL_mutex *mutex) { return 0; }
static inline int SDL_UnlockMutex(SDL_mutex *mutex) { return 0; }
"""
HEADERS = {"config.h": CONFIG, "SDL.h": SDL} | {
    f"SDL_{name}.h": '#include "SDL.h"\n' for name in "endian main mouse mutex opengl syswm thread timer version".split()
}


def _predefined(data: Path, directory: Path) -> None:
    """prboom-plus.wad: what Boom has of its own, put together as data/CMakeLists.txt says."""
    tool, wad = directory / "rdatawad", directory / "prboom-plus.wad"
    if wad.exists():
        return
    subprocess.run(["gcc", "-O1", "-w", "-DHAVE_CONFIG_H", f"-I{directory}", "-o", str(tool), *map(str, sorted(data.glob("rd_*.c")))], check=True)
    lists: dict[str, list[str]] = {}
    for name, body in re.findall(r"^set\((\w+)\s(.*?)\)", (data / "CMakeLists.txt").read_text(), re.DOTALL | re.MULTILINE):
        words = []
        for quoted, plain in re.findall(r'"([^"]*)"|(\S+)', body):
            other = re.fullmatch(r"\$\{(\w+)\}", plain)  # which can be the one from before
            words += lists.get(other[1], []) if other else [quoted or plain]
        lists[name] = words
    subprocess.run([str(tool), "-I", str(data), *lists["WAD_CMDLINE"], "-o", str(wad)], check=True, stdout=subprocess.DEVNULL)


def build(source: Path, directory: Path) -> Path:
    """Compile the harness with PrBoom+."""
    code = source / "src"
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in HEADERS.items():
        if not (directory / name).exists() or (directory / name).read_text() != text:
            (directory / name).write_text(text)
    _predefined(source / "data", directory)
    objects = []
    for unit in [*UNITS, "boom"]:
        path = HERE / "boom.c" if unit == "boom" else next(file for file in (code / f"{unit}.c", code / f"{unit}.cpp") if file.exists())
        target = directory / f"{unit}.o"
        if not target.exists() or target.stat().st_mtime < max(path.stat().st_mtime, Path(__file__).stat().st_mtime):
            compiler = ["gcc", "-std=gnu11"] if path.suffix == ".c" else ["g++"]
            subprocess.run([*compiler, *FLAGS, *MORE_FLAGS.get(unit, []), f"-I{directory}", f"-I{code}", "-c", str(path), "-o", str(target)], check=True)
            if unit in PRIVATE:
                subprocess.run(["objcopy", *(f"--globalize-symbol={name}" for name in PRIVATE[unit]), str(target)], check=True)
        objects.append(str(target))
    program = directory / "boom"
    subprocess.run(["g++", "-o", str(program), *objects, *(f"-Wl,--wrap={name}" for name in WRAPPED), "-lm"], check=True)
    return program


def program() -> Path | None:
    """The reference for the rules of Boom, built if PRBOOM_PLUS names its source and it is not there yet."""
    source = os.environ.get("PRBOOM_PLUS")
    if not source or not shutil.which("g++"):
        return None
    return build(Path(source), Path(os.environ.get("DOOM_REFERENCE_BUILD") or tempfile.gettempdir()) / "silq-doom-boom")
