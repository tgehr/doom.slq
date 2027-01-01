# SPDX-License-Identifier: GPL-2.0-or-later
"""The simulator in circuit/, which runs circuits that only compute on one basis state.  What they use is compiled, too."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
from typing import Sequence

from tools import builds

ROOT = Path(__file__).resolve().parents[1]
# For the D modules that circuit/ writes, which are a library without D's own.  They are for what runs often, for what runs about once in a step, and
# for the rest, which is most of it, so to optimize all of that takes too long.  The second kind gets what helps most for the time that it takes.
LIBRARY_FLAGS = ["-c", "-release", "-boundscheck=off", "-betterC", "-relocation-model=pic", "-fvisibility=hidden"]
SLOW_PASSES = "instcombine,bdce,reassociate,ipsccp,called-value-propagation,globalopt,inline"
OFTEN_FLAGS, ONCE_FLAGS, SELDOM_FLAGS = (
    ["-O2", "-enable-cross-module-inlining"],
    ["-O1", "-d-version=Rare", f"-opt-disable={SLOW_PASSES}", "-fast-isel", "-disable-cgp"],
    ["-O0", "-d-version=Rare"],
)
PARTS = min(os.cpu_count() or 1, 8)  # how many things are done at the same time; some of them need half a gigabyte


def run(command: Sequence, directory: Path | None = None, output: Path | None = None) -> None:
    """Run something, with what it prints in a file if there is one."""
    with (open(output, "wb") if output else open(os.devnull, "wb")) as file:
        done = subprocess.run([*map(str, command)], cwd=directory, stdout=file if output else subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode:
        said = ((done.stdout or b"") + done.stderr).decode(errors="replace")
        raise RuntimeError(f"{command[0]} failed:\n{said[-4000:]}")


def at_once(commands: Sequence[Sequence], directory: Path) -> None:
    """Run several things, up to PARTS at the same time."""
    left, running = list(commands), []
    try:
        while left or running:
            while left and len(running) < PARTS:
                running.append((left[0], subprocess.Popen([*map(str, left.pop(0))], cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)))
            command, process = running.pop(0)
            said = process.communicate()[0].decode(errors="replace")
            if process.returncode:
                raise RuntimeError(f"{command[0]} failed:\n{said[-4000:]}")
    finally:
        for _, process in running:
            process.kill()
            process.wait()


class Simulator:
    """circuit/ as a program, and how what it writes is compiled."""

    def __init__(self, compiler: str, flags: Sequence[str]):
        self.compiler, self.flags, sources = compiler, list(flags), sorted((ROOT / "circuit").glob("*.d"))

        def build(place: Path) -> None:
            run([compiler, *flags, "-w", "-release", f"-I{ROOT}", f"-od={place / 'objects'}", f"-of={place / 'circuit'}", *sources])

        self.tool = builds.kept(f"tool-{builds.digest(compiler, self.flags, *sources)}", build) / "circuit"

    def compile(self, place: Path, counts: Sequence[Path], rest: Sequence[Path] = (), parts: int = PARTS, quick: bool = False) -> None:
        """Make compiled.so of the program in a directory and what has been counted in some steps, which is then in ``counts`` there.

        For ``rest``, such a library was there already.  If it is to be ``quick``, only what runs often is optimized.
        """
        numbers = parts, 2 * parts, 2 * parts
        options = [f"--modules={','.join(map(str, numbers))}", *(f"--rest={file}" for file in rest)]
        run([self.tool, "compile", *options, place / "program", place, *counts])
        modules = [place / f"compiled{k}.d" for k in range(sum(numbers))]
        flags = [*(flag for flag in self.flags if not flag.startswith("-O")), *LIBRARY_FLAGS, f"-I{ROOT}"]
        kinds = (OFTEN_FLAGS, SELDOM_FLAGS if quick else ONCE_FLAGS, SELDOM_FLAGS)
        kinds = [each for each, number in zip(kinds, numbers) for _ in range(number)]
        commands = [[self.compiler, *flags, *more, module, f"-of={module}.o"] for more, module in zip(kinds, modules, strict=True)]
        at_once([*commands, [self.compiler, *flags, *OFTEN_FLAGS, ROOT / "circuit" / "qubits.d", f"-of={place / 'qubits.o'}"]], place)
        objects = [*(Path(f"{module}.o") for module in modules), place / "qubits.o"]
        run([self.compiler, "-betterC", "-shared", "-L-Bsymbolic", *objects, f"-of={place / 'new.so'}"])
        (place / "new.so").replace(place / "compiled.so")
        for file in [*modules, *objects]:
            file.unlink()
