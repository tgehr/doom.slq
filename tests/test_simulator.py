# SPDX-License-Identifier: GPL-2.0-or-later
"""The simulator that plays the game as a circuit (circuit/), on random programs, whose gates are also done one after the other
(random_circuits.py), and on some that do not keep what the names of their parameters promise.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Sequence
import unittest

from tests.random_circuits import Program
from tests.silq_runner import find_slq2d
from tools.circuits import Simulator
from tools.play import compiler_of

PROGRAMS, COMPILED = 40, 6  # how many random programs, and every how manieth of them is compiled
FLAGS = ["-O1", "-mcpu=native", "-disable-slp-vectorization"]


def simulator() -> Simulator:
    if sys.platform != "linux":
        raise unittest.SkipTest("the simulator is for Linux")
    return Simulator(compiler_of(find_slq2d()), FLAGS)


@unittest.skipUnless(sys.platform == "linux", "the simulator is for Linux")
class SimulatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.simulator = simulator()
        directory = tempfile.TemporaryDirectory(prefix="silq-doom-")
        cls.addClassCleanup(directory.cleanup)
        cls.place = Path(directory.name)

    def tool(self, *command: object) -> subprocess.CompletedProcess:
        return subprocess.run([self.simulator.tool, *map(str, command)], text=True, capture_output=True, timeout=600)

    def read(self, text: str, *options: str) -> Path:
        (self.place / "circuit.qasm").write_text(text, encoding="utf-8")
        read = self.tool("read", *options, self.place / "circuit.qasm", self.place / "program")
        self.assertEqual(read.returncode, 0, read.stderr)
        return self.place / "program"

    def run_all(self, program: Path, runs: Sequence[tuple[list[int], list[int]]], *options: object) -> None:
        """See that the program makes the second bits of the first ones, each time, and when it is run again."""
        for start, end in runs:
            for name, bits in (("start", start), ("end", end)):
                (self.place / name).write_text("".join(map(str, bits)), encoding="utf-8")
            ran = self.tool("run", program, f"--in={self.place / 'start'}", f"--want={self.place / 'end'}", "--steps=2", *options)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_random_programs(self):
        for seed in range(PROGRAMS):
            with self.subTest(seed):
                circuit = Program(seed)
                starts = [[1, 1, *circuit.start()[2:]], circuit.start(), circuit.start()]
                runs = [(start, circuit.run(start)) for start in starts]
                # Gate by gate, also where nothing should change, and then only what is of use.
                self.run_all(self.read(str(circuit), "--plain"), runs[:1], "--tries=100")
                program, counts = self.read(str(circuit)), self.place / "counted"
                counts.unlink(missing_ok=True)
                least = f"--least={0 if seed % 2 else 32}"  # so that half of them keep and put back what they would undo
                self.run_all(program, runs[:2], f"--counts={counts}", least)
                if seed % COMPILED:
                    compiled = self.tool("compile", program, self.place, counts)
                    self.assertEqual(compiled.returncode, 0, compiled.stderr)
                    self.run_all(program, runs, least)
                else:
                    self.simulator.compile(self.place, [counts], parts=1)
                    self.run_all(program, runs, least, f"--library={self.place / 'compiled.so'}")

    def test_places_that_are_used_again(self):
        """A gate undoes something that nobody looks at any more, but ``y`` has its results there then, and goes by what they have been."""
        program = self.read("""OPENQASM 3.0;
include "stdgates.inc";

def y(qubit c, qubit[2] a, qubit[2] f) {
  ccx c, a[0], f[0];
  ccx c, f[0], f[1];
}

def y_inv(qubit c, qubit[2] a, qubit[2] f) {
  ccx c, f[0], f[1];
  ccx c, a[0], f[0];
}

def x(qubit c, qubit[2] a, qubit[3] f) {
  ccx c, a[1], f[0];
  ccx c, f[0], f[2];
  ccx c, a[1], f[0];
  y(c, a[0:1], f[0:1]);
}

def x_inv(qubit c, qubit[2] a, qubit[3] f) {
  y_inv(c, a[0:1], f[0:1]);
  ccx c, a[1], f[0];
  ccx c, f[0], f[2];
  ccx c, a[1], f[0];
}

qubit[8] q;
x(q[0], q[1:2], q[3:5]);
cx q[4:5], q[6:7];
let onCopy = q[3] ++ q[6:7];
x_inv(q[0], q[1:2], onCopy);
""")
        runs = [([c, a, b], [c, a, b, 0, c & a, c & b, 0, 0]) for c in (1, 0) for a in (1, 0) for b in (1, 0)]
        counts = self.place / "counted"
        counts.unlink(missing_ok=True)
        self.run_all(program, runs, f"--counts={counts}", "--least=0")
        self.assertEqual(self.tool("compile", program, self.place, counts).returncode, 0)
        self.run_all(program, runs)

    def test_what_is_promised(self):
        """If a program does not keep to it, that is an error."""

        def program(body: str, calls: str) -> str:
            return f"""OPENQASM 3.0;
include "stdgates.inc";

def s(qubit c, qubit[2] a, qubit[2] f, qubit[1] t) {{
  {body}
}}

qubit[6] q;
{calls}
"""

        call = "s(q[0], q[1:2], q[3:4], q[5:5]);"
        fine = program("ccx c, a[0], t[0];\n  ccx c, t[0], f[1];\n  ccx c, a[0], t[0];", call)
        self.run_all(self.read(fine), [([1, 1, 0], [1, 1, 0, 0, 1, 0])])
        broken = {
            "qubits that are not |0⟩ in s": (program("ccx c, a[0], t[0];", call), []),
            "qubits that are not |0⟩ before s": (program("ccx c, t[0], f[1];", f"x q[5];\n{call}"), []),
            "results that are not |0⟩ before s": (program("ccx c, f[0], f[1];", f"x q[3];\n{call}"), []),
            "s does something where its control is |0⟩": (program("cx a[0], f[1];", call), ["--plain"]),
        }
        for error, (text, options) in broken.items():
            with self.subTest(error):
                start = self.place / "start"
                start.write_text("010" if options else "110", encoding="utf-8")
                ran = self.tool("run", self.read(text, *options), f"--in={start}")
                self.assertEqual((ran.returncode, ran.stderr), (1, f"circuit: {error}\n"))

    def test_what_cannot_be_read(self):
        head = 'OPENQASM 3.0;\ninclude "stdgates.inc";\n'
        for text, error in (
            ("qubit[2] q;\nh q[0];\n", "line 4: no way to run h on a basis state"),
            ("qubit[2] q;\ncx q[0], r[0];\n", "line 4: what is r?"),
            ("qubit[9] q;\nccx q[0:1], q[2:3], q[4:7];\n", "line 4: a gate on ranges of different lengths"),
            ("def s(qubit c, qubit[2] m) {\n  cx c, m[0:1];\n}\nqubit[9] q;\ns(q[0], q[1:3]);\n", "line 7: an argument of another size for s"),
            ("def s(qubit c, qubit[2] m) {\n  cx c, m[0:1];\n", "line 5: the end of the program in a block"),
        ):
            with self.subTest(error):
                (self.place / "circuit.qasm").write_text(head + text, encoding="utf-8")
                read = self.tool("read", self.place / "circuit.qasm", self.place / "program")
                self.assertEqual((read.returncode, read.stderr), (1, f"circuit: {error}\n"))


if __name__ == "__main__":
    unittest.main()
