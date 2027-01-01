# SPDX-License-Identifier: GPL-2.0-or-later
"""Play the game as a circuit: every step runs the OpenQASM program of ``playStep`` in src/play.slq.

slq2d writes that function in Silq's intermediate representation (HQIR), ``hqir`` makes OpenQASM of it, and circuit/ runs this
on one basis state: nothing in a step is in superposition.  As interpreting it takes more than a second, what is used in
some steps of a rehearsal is compiled, and what comes up only later is interpreted, and compiled when the program starts again.
"""

from __future__ import annotations

import os
from pathlib import Path
import random
import subprocess
from typing import Sequence

from tools import builds

ROOT = Path(__file__).resolve().parents[1]
# The step as a program: what it is given is given back, as nothing else can be done with it in a circuit, and then come its results.
MAIN = """
def main(state:DoomState,music:Music,screens:Screens(WIDTH,HEIGHT),inputs:Inputs){
	(next,card,kept,frame,samples):=playStep(state,music,screens,inputs,0:!int[32]);
	return (state,music,screens,inputs,next,card,kept,frame,samples);
}
"""
# For the D modules that circuit/ writes, which are a library without D's own.  They are for what runs often, for what runs about once in a step, and
# for the rest, which is most of it, so to optimize all of that takes too long.  The second kind gets what helps most for the time that it takes.
LIBRARY_FLAGS = ["-c", "-release", "-boundscheck=off", "-betterC", "-relocation-model=pic", "-fvisibility=hidden"]
SLOW_PASSES = "instcombine,bdce,reassociate,ipsccp,called-value-propagation,globalopt,inline"
OFTEN_FLAGS, ONCE_FLAGS, SELDOM_FLAGS = (
    ["-O2", "-enable-cross-module-inlining"],
    ["-O1", "-d-version=Rare", f"-opt-disable={SLOW_PASSES}", "-fast-isel", "-disable-cgp"],
    ["-O0", "-d-version=Rare"],
)
FIRST, SECOND = 60, 2000  # steps of the rehearsal that are run as a circuit, at first and when most of it has been compiled
PARTS = min(os.cpu_count() or 1, 8)  # how many things are done at the same time; some of them need half a gigabyte
# Bits of an input word (src/player.slq), and numbers of keys that are typed.  LEAVE is for the rehearsal only: the level is over.
FORWARD, BACK, STEP_LEFT, STEP_RIGHT, TURN_LEFT, TURN_RIGHT, FIRE, USE, RUN, WEAPON, MENU, MAP, ON_MAP = (
    1 << bit for bit in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 13, 15)
)
TYPED, LEAVE = 54, 1 << 63
ENTER, BACKSPACE, F1, F11 = 13, 127, 187, 215


def rehearsal(maps: Sequence[str]) -> str:
    """Input words that go through what there is in a game with these maps, in the notation of --replay."""
    doom2 = maps[0].startswith("MAP")
    runs: list[tuple[int, int]] = []

    def hold(word: int, tics: int = 1) -> None:
        runs.append((word, tics))

    def press(*words: int, wait: int = 2) -> None:
        for word in words:
            hold(word)
            hold(0, wait)

    def see(*words: int, tics: int = 12) -> None:
        """Press something, and have a look at what comes."""
        press(*words)
        hold(0, tics)

    def key(number: int | str) -> int:
        return (number if isinstance(number, int) else ord(number)) << TYPED

    def write(text: str, tics: int = 12) -> None:
        for letter in text:
            hold(key(letter))
        hold(0, tics)

    def enter_level(name: str) -> None:
        write("idclev" + "".join(filter(str.isdigit, name)), 60)
        write("idkfa")

    def walk(seed: int) -> None:
        chance = random.Random(seed)
        for _ in range(8):
            hold(chance.choice((FORWARD, FORWARD | RUN, FORWARD | RUN, FORWARD | STEP_LEFT, BACK | STEP_RIGHT)), chance.randint(5, 30))
            hold(chance.choice((FORWARD, 0)) | chance.choice((TURN_LEFT, TURN_RIGHT)), chance.randint(3, 15))
            press(*chance.choices((FIRE, USE), k=3))
        hold(32 << 16 | 3 << 32, 12)  # the mouse, to the right and a bit ahead

    enter, back = key(ENTER), key(BACKSPACE)
    hold(0, 480 if doom2 else 260)  # the title, and the start of the first demo
    # The menus, over the demo: messages off and on, low and high detail, small and large views, the other sliders, ...
    see(MENU)
    see(key("o"), enter)
    press(BACK, enter, enter)
    see(BACK, enter)
    press(enter)
    see(BACK, *[TURN_LEFT] * 3)
    see(*[TURN_RIGHT] * 5)
    see(BACK, TURN_RIGHT, TURN_LEFT)
    see(BACK, enter, TURN_RIGHT, BACK, TURN_LEFT)
    press(back, back)
    # ... saved games, the pages of help, and questions.
    see(key("l"), enter)
    press(back)
    see(key("s"), enter)
    press(enter, MENU)
    see(key("r"), enter)
    see(enter)
    press(enter)
    see(key("q"), enter)
    press(key("n"))
    see(key(F1 + 6))
    press(key("n"))
    see(key(F1))
    press(MENU)
    # A new game.
    press(MENU, key("n"), enter, *([] if doom2 else [enter]))
    see(enter, tics=60)
    walk(0)
    # It is saved under a name.
    see(key(F1 + 1), enter)
    write("first")
    press(enter, wait=6)
    # The automap: with a grid and a mark, from near and far, not following the player, and with all that there is.
    see(MAP)
    hold(FORWARD | TURN_LEFT, 20)
    see(ON_MAP | WEAPON * 2, ON_MAP | WEAPON * 3)
    hold(ON_MAP | WEAPON * 5, 20)
    hold(ON_MAP | WEAPON * 6, 40)
    press(ON_MAP | WEAPON * 1)
    hold(FORWARD | TURN_RIGHT, 20)
    see(ON_MAP | WEAPON * 7)
    press(ON_MAP | WEAPON * 7, ON_MAP | WEAPON * 1)
    write("iddt")
    write("iddt")
    press(MAP)
    # Small views and large ones, and gamma correction.
    see(*[key("-")] * 4)
    see(*[key("-")] * 4)
    see(*[key("=")] * 9)
    press(key("-"), *[key(F11)] * 5)
    # Cheats, weapons and powers.
    write("iddqd")
    write("idmypos")
    write("idmus" + ("03" if doom2 else "13"))
    write("idkfa")
    for weapon in (1, 3, 4, 5, 6, 7, 2):
        hold(WEAPON * weapon, 2)
        hold(0, 35)
        hold(FIRE | TURN_LEFT, 30)
    for power in "vsiral":
        write("idbehold" + power)
        hold(FORWARD | TURN_LEFT | FIRE, 15)
    write("idclip" if doom2 else "idspispopd")
    hold(FORWARD, 60)
    # Some levels, with one weapon after the other.
    for number, name in enumerate(maps[:: max(len(maps) // 9, 1)]):
        enter_level(name)
        hold(WEAPON * (number % 7 + 1), 2)
        walk(number + 1)
    # To die of one's own rockets, and to begin again.
    enter_level(maps[0])
    hold(WEAPON * 5, 2)
    hold(FORWARD | RUN, 60)
    hold(FIRE | FORWARD, 200)
    hold(0, 60)
    see(USE, tics=60)
    # The saved game, and what comes after a level, ...
    see(key(F1 + 2), enter, tics=40)
    hold(LEAVE)
    hold(0, 250)
    see(USE, USE, USE, tics=60)
    # ... and after those with a text or a picture.
    for name in [name for name in maps if name.endswith("M8") or name in ("MAP06", "MAP11", "MAP20", "MAP30")]:
        enter_level(name)
        hold(LEAVE)
        hold(0, 250)
        see(USE, USE, USE, tics=250)
        see(USE, USE, USE, tics=250)
    return ",".join(f"{word}*{tics}" for word, tics in runs)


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


class Circuit:
    """The circuit of the step of a build, and what is made of it."""

    def __init__(self, project: Path, program: Path, meaning: str, slq2d: str, hqir: str, simulator: Simulator, maps: Sequence[str]):
        """``program`` is the one that takes its steps from a circuit, and ``meaning`` a hash of the sources of the step."""
        self.project, self.program, self.meaning, self.simulator, self.maps = project, program, meaning, simulator, maps
        self.slq2d, self.hqir = Path(slq2d), Path(hqir)

    def translated(self) -> Path:
        """A directory with the circuit, step.qasm."""

        def translate(place: Path) -> None:
            source = (self.project / "src" / "play.slq").read_text(encoding="utf-8") + MAIN
            (self.project / "generated" / "step.slq").write_text(source, encoding="utf-8")
            print("writing the step as HQIR", flush=True)
            run([self.slq2d, "generated/step.slq", "--compile=main", f"--output={place / 'step.hqir'}"], self.project)
            print("writing it as OpenQASM, which takes some minutes", flush=True)
            run([self.hqir, "--qasm", "--experimental-loops", place / "step.hqir"], output=place / "step.qasm")
            (place / "step.hqir").unlink()

        return builds.kept(f"circuit-{builds.digest(self.meaning, self.hqir, self.slq2d, MAIN)}", translate)

    def compiled(self) -> Path:
        """A directory with the same as a program for the simulator, and with what is compiled of it."""
        circuit, script, simulator = self.translated(), rehearsal(self.maps), self.simulator
        tics = sum(int(part.partition("*")[2]) for part in script.split(","))

        def try_out(place: Path, samples: int) -> list[Path]:
            """Run so many steps of the rehearsal as a circuit, and give the files with what has been counted."""
            counts = [place / f"counts{part}" for part in range(PARTS)]
            at_once([
                [self.program, f"--circuit={place}", f"--counts={file}", f"--share={tics // samples}/{part}/{PARTS}", f"--replay={place / 'rehearsal'}"]
                for part, file in enumerate(counts)
            ], self.project)
            return counts

        def rehearse(place: Path) -> None:
            print("reading the circuit", flush=True)
            run([simulator.tool, "read", circuit / "step.qasm", place / "program"])
            (place / "rehearsal").write_text(script, encoding="utf-8")
            print(f"trying out {FIRST} steps", flush=True)
            counts = try_out(place, FIRST)
            print("compiling most of it", flush=True)
            simulator.compile(place, counts, quick=True)
            print(f"trying out {SECOND} steps", flush=True)
            self.recompile(place, try_out(place, SECOND))

        parts = [circuit.name, simulator.tool, simulator.compiler, simulator.flags, script, Path(__file__)]
        place = builds.kept(f"steps-{builds.digest(*parts)}", rehearse)
        if (place / "news").exists():
            print("the last game had something new", flush=True)
            self.recompile(place, [place / "news"])
        return place

    def recompile(self, place: Path, rest: list[Path]) -> None:
        print("compiling all that is used, which takes a minute or two", flush=True)
        self.simulator.compile(place, [place / "counts"], rest)
        for file in rest:
            file.unlink()
