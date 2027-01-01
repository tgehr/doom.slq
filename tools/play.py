#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the game as a program with a window, and start it.

slq2d makes an object file of src/play.slq, and the D compiler that it uses itself
builds play/ and links the two.  Builds are kept (see tools/builds.py), and build/play
is a link to the one that has been asked for last.  A program for Windows can be built
here as well, but is not started.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from typing import Sequence

if __package__ in (None, ""):  # run as a script: only tools/ itself is on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import builds, circuits, doom_screens, embed_wad

ROOT = Path(__file__).resolve().parents[1]
ASSETS = "doom1_assets.slq"
FLAGS = "-O3 -mcpu=native"  # options for the D compiler, those of slq2d
# Windows: options for another computer, which can be an old one, room for the stack, of which there
# is as much on Linux, and a file in the build that is there only then.
WINDOWS_FLAGS, STACK, CONFIGURATION = "-O3 -mcpu=x86-64-v2", 8 << 20, "windows.conf"


def options_of(flags: str | None, windows: bool) -> list[str]:
    """All options for the D compiler, after the one that slq2d puts in front of them for what it builds itself.

    That one keeps LLVM 21 to 23 from making wrong code on x86, where signed numbers that are
    taken out of the tables could become -1: https://github.com/llvm/llvm-project/issues/241253
    """
    x86 = windows or platform.machine().lower() in ("x86_64", "amd64")
    given = (flags or (WINDOWS_FLAGS if windows else FLAGS)).split()
    target = [f"-conf={CONFIGURATION}", "-mtriple=x86_64-pc-windows-msvc", f"-L/STACK:{STACK}"]
    return [*(["-disable-slp-vectorization"] if x86 else []), *given, *(target if windows else [])]


def windows_configuration(ldc: Path) -> str:
    """Tells the D compiler of this system to take D's library from another one, the LDC for Windows that is in a directory."""
    if not (ldc / "lib" / "druntime-ldc.lib").exists():
        raise RuntimeError(f"there is no LDC for Windows in {ldc}")
    place = ldc.resolve().as_posix()
    lists = {"switches": "-defaultlib=phobos2-ldc,druntime-ldc", "post-switches": f"-I{place}/import", "lib-dirs": f"{place}/lib"}
    return '"default":\n{\n' + "".join(f'    {name} = [ "{each}" ];\n' for name, each in lists.items()) + "};\n"


def program_of(project: Path) -> Path:
    return project / ("doom.exe" if (project / CONFIGURATION).exists() else "doom")


def compiler_of(slq2d: str) -> str:
    """The D compiler that slq2d calls: $DC, or the one that it has been built with."""
    config = Path(slq2d).resolve().parent / "config" / "slq2d_config.txt"
    return os.environ.get("DC") or (config.read_text().splitlines()[1] if config.exists() else "ldmd2")


def identity_of(compiler: str, flags: list[str]) -> str:
    """What tells it from one that was there before, and for what is built for this processor what that is."""
    found = Path(shutil.which(compiler) or compiler)
    parts = [str(found), *flags]
    if found.exists():
        parts += [str(found.stat().st_size), str(found.stat().st_mtime_ns)]
    if any("=native" in flag for flag in flags):
        described = Path("/proc/cpuinfo")
        lines = described.read_text().splitlines() if described.exists() else []
        parts += sorted({line for line in lines if line.startswith(("model name", "flags", "Features", "CPU part"))})
        parts.append(platform.processor())
    return "\n".join(parts)


def run(command: list, directory: Path) -> None:
    done = subprocess.run(command, cwd=directory, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        raise RuntimeError(f"{command[0]} failed:\n{done.stdout[-4000:]}")


def meaning_of(*sources: Path) -> str:
    """A hash of Silq files without comments, one of which says where the WAD was."""
    lines = ((line.partition("//")[0].rstrip() for line in source.read_text(encoding="utf-8").splitlines()) for source in sources)
    return builds.digest(*("\n".join(filter(None, each)) for each in lines))


def state_of(project: Path) -> str:
    """A hash of what a saved game means: the maps, and what is where in the state.

    Builds for which it is the same can go on from each other's saved games, whatever
    else is different.
    """
    return meaning_of(project / "generated" / ASSETS, *(project / "src" / f"{name}.slq" for name in ("world", "state", "jobs")))


def rules_of(project: Path) -> str:
    """A hash of the game but for the size of the frames and the rate of the samples.

    Builds for which it is the same can play together, since they go through the same states.
    """
    sources = [file for file in sorted((project / "src").glob("*.slq")) if file.name not in ("play.slq", "replay.slq", "trace.slq")]
    return meaning_of(project / "generated" / ASSETS, *sources)


def shared(file: Path, copy: Path) -> None:
    """One file in two places, where there can be such a thing."""
    try:
        os.link(file, copy)
    except OSError:
        shutil.copy2(file, copy)


def compile_game(project: Path, slq2d: str, width: int, height: int, samples: int, flags: list[str], how: Sequence[str] = ()) -> None:
    """Make slqmain.o of the functions of src/play.slq, for frames of a size and so many samples a tic, and slqmain.di, which declares them.

    ``flags`` are for the D compiler, and ``how`` has options for slq2d.  That compiles a large program in parts, on several
    processors, and has the linker of this system put them together, which cannot do that for Windows.
    """
    source = project / "src" / "play.slq"
    text = source.read_text(encoding="utf-8")
    for name, value in (("WIDTH", width), ("HEIGHT", height), ("SAMPLES", samples)):
        text, count = re.subn(rf"^{name}:=\d+;", f"{name}:={value};", text, flags=re.MULTILINE)
        if count != 1:
            raise RuntimeError(f"there is no {name} in {source}")
    source.write_text(text, encoding="utf-8")
    roots = [f"--root={name}" for name in re.findall(r"^def (\w+)", text, re.MULTILINE)]
    if (project / CONFIGURATION).exists():
        run([slq2d, *how, "--emit-d=slqmain.d", *roots, "src/play.slq"], project)
        run([compiler_of(slq2d), *flags, "-c", "-H", "-Hf=slqmain.di", "-of=slqmain.o", "slqmain.d"], project)
        (project / "slqmain.d").unlink()
    else:
        run([slq2d, *how, f"--dflags={' '.join(flags)}", "--object=slqmain.o", *roots, "src/play.slq"], project)
    (project / "identity").write_text(state_of(project))
    (project / "rules").write_text(rules_of(project))


def link(project: Path, slq2d: str, flags: list[str], circuit: bool = False) -> Path:
    """Add the rest of the program, unless it is there and has not changed.  Another one takes its steps from a circuit."""
    sources = sorted((ROOT / "play").glob("*.d"))
    version, built, program = builds.digest(*sources), project / "version", program_of(project)
    if circuit:
        sources += [ROOT / "circuit" / f"{name}.d" for name in ("program", "qubits", "interpreter")]
        version, built, program = builds.digest(*sources), project / "circuit-version", project / "doom-circuit"
        flags = [*flags, "-d-version=Circuit", f"-I{ROOT}"]
    if not built.exists() or built.read_text() != version:
        new = program.with_stem("new")
        run([compiler_of(slq2d), *flags, "-w", "-I.", "-J.", "-od=objects", f"-of={new.name}", *sources, "slqmain.o"], project)
        shutil.rmtree(project / "objects")
        new.replace(program)
        built.write_text(version)
    return program


def update(
    output: Path, slq2d: str, wads: list[Path], more: dict[str, list[Path]], options: list[str], size: tuple[int, int], rate: int, flags: str | None,
    again: bool = False, windows: Path | None = None, how: Sequence[str] = (), hqir: str | None = None,
) -> list[str]:
    """The program for a WAD and what is added to it, as part of a build that ``output`` links to; only what is not there yet is built.

    ``more`` has the files for further options of tools/embed_wad.py, and ``how`` options for slq2d.  With the directory
    of an LDC for ``windows``, it is a program for that.  With ``hqir``, which makes OpenQASM, it runs the circuit of each step, and has
    an option that says where that is.
    """
    flags, configuration = options_of(flags, windows is not None), windows_configuration(windows) if windows else ""

    def embed(place: Path) -> None:
        files = [f"{option}={file}" for option, files in more.items() for file in files]
        if embed_wad.main([*map(str, wads), *options, *files, "--output", str(place / ASSETS)]):
            raise RuntimeError(f"cannot use {' with '.join(map(str, wads))}")

    def build(place: Path) -> None:
        print("translating and compiling the game, which takes a minute or two", flush=True)
        shutil.copytree(ROOT / "src", place / "src")
        (place / "generated").mkdir()
        for file in generated.iterdir():
            shared(file, place / "generated" / file.name)
        if windows:
            (place / CONFIGURATION).write_text(configuration, encoding="utf-8")
        compile_game(place, slq2d, *size, rate // 35, flags, how)
        link(place, slq2d, flags)

    if output.exists() and not output.is_symlink():
        raise RuntimeError(f"{output} is in the way of the link to the build; please remove it")
    this = Path(__file__)
    generator = [file for file in sorted(this.parent.glob("*.py")) if file.name not in ("play.py", "preview.py", "builds.py", "circuits.py", "count.py")]
    counts = [len(files) for files in (wads, *more.values())]
    assets = builds.digest(options, counts, *wads, *(file for files in more.values() for file in files), *generator)
    generated = builds.kept(f"assets-{assets}", embed, again)
    code = [size, rate, *how, identity_of(compiler_of(slq2d), flags), configuration, Path(slq2d), this, *sorted((ROOT / "src").glob("*.slq"))]
    project = builds.kept(builds.digest(assets, *code), build, again)
    link(project, slq2d, flags)  # another version of play/ does not make another build
    output.parent.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    output.symlink_to(project)
    if hqir is None:
        return [str(program_of(output))]
    maps = json.loads((project / "generated" / ASSETS).with_suffix(".json").read_text(encoding="utf-8"))["maps"]
    program = link(project, slq2d, flags, circuit=True)
    meaning = meaning_of(project / "generated" / ASSETS, *sorted((project / "src").glob("*.slq")))
    simulator = circuits.Simulator(compiler_of(slq2d), flags)
    circuit = circuits.Circuit(project, program, meaning, slq2d, hqir, simulator, [each["name"] for each in maps])
    return [str(program), f"--circuit={circuit.compiled()}"]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="What follows after -- are options for the program; -- --help lists them.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("wads", type=Path, nargs="*", metavar="wad", help="the WAD of a game, such as doom1.wad, then those that add to it")
    parser.add_argument("--episode", default="all", help="only this episode instead of all, which is quicker to build")
    parser.add_argument("--map", help="only this map")
    parser.add_argument("--players", type=int, choices=range(1, 5), help="how many can play together (default: 4, or 1 with --circuit)")
    parser.add_argument("--pack", choices=doom_screens.PACKS, help="take a game with the maps of Doom II for this one")
    parser.add_argument("--merge", type=Path, action="append", default=[], metavar="FILE", help="a WAD with new sprites or flats; there can be several")
    parser.add_argument("--deh", type=Path, action="append", default=[], metavar="FILE", help="a patch for DeHackEd; there can be several")
    parser.add_argument("--nodeh", action="store_true", help="ignore the patches that are in the WADs")
    parser.add_argument("--things", type=int, default=0, metavar="N", help="room for N more things, monsters and all, than a level usually needs")
    parser.add_argument("--view-room", type=int, metavar="N", help="lists for each view that are N times as long as they have to be as a rule (default: 2, or 1 with --circuit, and with --no-limits or the rules of Boom, where they are longer anyway)")
    parser.add_argument("--no-limits", action="store_true", help="for levels in which more can be seen and crossed at once than the original has room for")
    parser.add_argument("--rules", choices=embed_wad.RULES, default="doom", help="what levels can have: all that is new in Boom, or only what is in the original (default: doom)")
    parser.add_argument("--size", help="frame size in pixels (default: 320x200, or 160x100 with --circuit)")
    parser.add_argument("--rate", type=int, choices=(11025, 22050, 44100), default=44100, help="samples a second (default: 44100)")
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "play", help="what becomes a link to the build (default: build/play)")
    parser.add_argument("--build-only", action="store_true", help="do not start the program")
    parser.add_argument("--no-cache", action="store_true", help="build it even if it has been built before")
    parser.add_argument("--clear-cache", action="store_true", help=f"remove all builds first, from {builds.directory()}; without a WAD, that is all")
    parser.add_argument("--slq2d", default=os.environ.get("SLQ2D") or str(ROOT / "slq2d/build/slq2d"))
    parser.add_argument(
        "--skip-dead-branches", action="store_true",
        help="let slq2d leave out what is only there for branches that the state does not take, which is faster, but not what a circuit does",
    )
    parser.add_argument(
        "--circuit", metavar="HQIR", help="run each step from its OpenQASM, which the program HQIR makes; this is for one player, and the first time it takes a quarter of an hour",
    )
    parser.add_argument("--dflags", help=f"options for the D compiler (default: {FLAGS}, or {WINDOWS_FLAGS} with --windows)")
    parser.add_argument(
        "--windows", type=Path, metavar="LDC", help="build doom.exe for Windows, with the libraries of the LDC for Windows that is unpacked in this directory",
    )
    # Not left to argparse: in Python 3.12.3 and older versions it calls a -- after the
    # options an error, whatever follows.
    argv = list(sys.argv[1:] if argv is None else argv)
    own = argv[:argv.index("--")] if "--" in argv else argv
    args = parser.parse_args(own)
    if args.clear_cache:
        print(f"play: {builds.clear()}", file=sys.stderr)
        if not args.wads:
            return 0
    if not args.wads:
        parser.error("which WAD?")
    players, size = args.players or (1 if args.circuit else 4), args.size or ("160x100" if args.circuit else "320x200")
    width, height = map(int, size.split("x"))
    slq2d = shutil.which(args.slq2d)
    try:
        if slq2d is None:
            raise RuntimeError(f"slq2d not found at {args.slq2d}; run `make slq2d` or set SLQ2D")
        options = [*(["--map", args.map] if args.map else ["--episode", args.episode]), "--players", str(players)]
        options += [*(["--pack", args.pack] if args.pack else []), *(["--nodeh"] if args.nodeh else [])]
        options += [*(["--things", str(args.things)] if args.things else []), *(["--no-limits"] if args.no_limits else [])]
        options += ["--rules", args.rules] if args.rules != "doom" else []
        options += ["--view-room", str(args.view_room or (1 if args.no_limits or args.rules == "boom" or args.circuit else 2))]
        files = {"--merge": args.merge, "--deh": args.deh}
        hqir = shutil.which(args.circuit) if args.circuit else None
        if args.circuit and hqir is None:
            raise RuntimeError(f"hqir not found at {args.circuit}")
        if args.circuit and (players > 1 or args.windows):
            raise RuntimeError("a circuit is for one player, and not for Windows")
        program = update(
            args.output, str(Path(slq2d).resolve()), args.wads, files, options, (width, height), args.rate, args.dflags, args.no_cache, args.windows,
            ["--skip-dead-branches"] if args.skip_dead_branches else [], str(Path(hqir).resolve()) if hqir else None,
        )
    except (OSError, RuntimeError) as error:
        print(f"play: {error}", file=sys.stderr)
        return 1
    if args.build_only or args.windows:
        print(*program)
        return 0
    sys.stdout.flush()
    os.execv(program[0], [*program, *argv[len(own) + 1:]])


if __name__ == "__main__":
    raise SystemExit(main())
