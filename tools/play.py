#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the game as a program with a window, and start it.

slq2d translates src/play.slq to D, and the D compiler that it uses itself builds
that together with play/.  What has not changed since the last time stays as it is.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Callable, Sequence

if __package__ in (None, ""):  # run as a script: only tools/ itself is on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import embed_wad

ROOT = Path(__file__).resolve().parents[1]
FLAGS = "-O3 -mcpu=native"  # those of slq2d
# The last line of what slq2d writes; the main function of the program is in play/main.d.
MAIN = re.compile(r"^int main\(string\[\] args\)\{ return slqMain\(.*\n", re.MULTILINE)


def digest(*parts: object) -> str:
    """One for everything that a build depends on: files by what is in them, the rest as text."""
    found = hashlib.sha256()
    for part in parts:
        data = part.read_bytes() if isinstance(part, Path) else str(part).encode()
        found.update(b"%d:" % len(data) + data)
    return found.hexdigest()


def compiler_of(slq2d: str) -> str:
    """The D compiler that slq2d calls: $DC, or the one that it has been built with."""
    config = Path(slq2d).resolve().parent / "config" / "slq2d_config.txt"
    return os.environ.get("DC") or (config.read_text().splitlines()[1] if config.exists() else "ldmd2")


def run(command: list, directory: Path) -> None:
    done = subprocess.run(command, cwd=directory, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        raise RuntimeError(f"{command[0]} failed:\n{done.stdout[-4000:]}")


def translate(project: Path, slq2d: str, width: int, height: int, samples: int) -> None:
    """Write slqmain.d: the functions of src/play.slq, for frames of a size and so many samples a tic."""
    source = project / "src" / "play.slq"
    text = source.read_text(encoding="utf-8")
    for name, value in (("WIDTH", width), ("HEIGHT", height), ("SAMPLES", samples)):
        text, count = re.subn(rf"^{name}:=\d+;", f"{name}:={value};", text, flags=re.MULTILINE)
        if count != 1:
            raise RuntimeError(f"there is no {name} in {source}")
    source.write_text(text, encoding="utf-8")
    roots = [f"--root={name}" for name in re.findall(r"^def (\w+)", text, re.MULTILINE)]
    run([slq2d, "--emit-d=slqmain.d", *roots, "src/play.slq"], project)
    code = project / "slqmain.d"
    code.write_text(MAIN.sub("", code.read_text(encoding="utf-8")), encoding="utf-8")
    # A saved game fits as long as the state has the same layout and the same maps.
    parts = [project / "generated" / "doom1_assets.slq", *(project / "src" / f"{name}.slq" for name in ("world", "state"))]
    (project / "identity").write_text(digest(*parts))


def build(project: Path, slq2d: str, width: int, height: int, samples: int, flags: str = FLAGS) -> Path:
    """The program for the sources and assets in a directory laid out like this repository."""
    translate(project, slq2d, width, height, samples)
    compile_game(project, slq2d, flags)
    return link(project, slq2d, flags)


def compile_game(project: Path, slq2d: str, flags: str) -> None:
    run([compiler_of(slq2d), *flags.split(), "-c", "-of=slqmain.o", "slqmain.d"], project)


def link(project: Path, slq2d: str, flags: str) -> Path:
    sources = sorted(map(str, (ROOT / "play").glob("*.d")))
    run([compiler_of(slq2d), *flags.split(), "-w", "-I.", "-J.", "-od=objects", "-of=doom", *sources, "slqmain.o"], project)
    return project / "doom"


def update(project: Path, slq2d: str, wad: Path, maps: list[str], size: tuple[int, int], rate: int, flags: str) -> Path:
    """The program for a WAD, with only those steps repeated for which something has changed."""
    project.mkdir(parents=True, exist_ok=True)
    memory = project / "built.json"
    built = json.loads(memory.read_text()) if memory.exists() else {}
    if not (project / "doom").exists():
        built.pop("program", None)

    def step(name: str, key: str, work: Callable[[], object]) -> None:
        if built.get(name) == key:
            return
        built.pop(name, None)  # so that it is done again if something goes wrong
        memory.write_text(json.dumps(built))
        work()
        built[name] = key
        memory.write_text(json.dumps(built))

    assets = project / "generated" / "doom1_assets.slq"

    def embed() -> None:
        if embed_wad.main([str(wad), *maps, "--output", str(assets)]):
            raise RuntimeError(f"cannot use {wad}")

    def compile_all() -> None:
        print("translating and compiling the game, which takes a minute or two", flush=True)
        shutil.rmtree(project / "src", ignore_errors=True)
        shutil.copytree(ROOT / "src", project / "src")
        translate(project, slq2d, *size, rate // 35)
        compile_game(project, slq2d, flags)

    step("assets", digest(maps, wad, *sorted((ROOT / "tools").glob("*.py"))), embed)
    code = digest(assets, size, rate, flags, compiler_of(slq2d), Path(slq2d), *sorted((ROOT / "src").glob("*.slq")))
    step("code", code, compile_all)
    step("program", digest(code, *sorted((ROOT / "play").glob("*.d"))), lambda: link(project, slq2d, flags))
    return project / "doom"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("wad", type=Path, help="a Doom WAD such as doom1.wad")
    parser.add_argument("options", nargs="*", help="options for the program, after --; --help lists them")
    parser.add_argument("--episode", type=int, default=1, help="the episode to embed (default: 1)")
    parser.add_argument("--map", help="only this map instead, which is quicker to build")
    parser.add_argument("--size", default="320x200", help="frame size in pixels (default: 320x200)")
    parser.add_argument("--rate", type=int, choices=(11025, 22050, 44100), default=44100, help="samples a second (default: 44100)")
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "play", help="where to build")
    parser.add_argument("--build-only", action="store_true", help="do not start the program")
    parser.add_argument("--slq2d", default=os.environ.get("SLQ2D") or str(ROOT / "slq2d/build/slq2d"))
    parser.add_argument("--dflags", default=FLAGS, help=f"options for the D compiler (default: {FLAGS})")
    args = parser.parse_args(argv)
    width, height = map(int, args.size.split("x"))
    slq2d = shutil.which(args.slq2d)
    try:
        if slq2d is None:
            raise RuntimeError(f"slq2d not found at {args.slq2d}; run `make slq2d` or set SLQ2D")
        maps = ["--map", args.map] if args.map else ["--episode", str(args.episode)]
        program = update(args.output, str(Path(slq2d).resolve()), args.wad, maps, (width, height), args.rate, args.dflags)
    except (OSError, RuntimeError) as error:
        print(f"play: {error}", file=sys.stderr)
        return 1
    if args.build_only:
        print(program)
        return 0
    sys.stdout.flush()
    os.execv(program, [str(program), *args.options])


if __name__ == "__main__":
    raise SystemExit(main())
