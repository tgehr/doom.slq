# SPDX-License-Identifier: GPL-2.0-or-later
"""Some functions as circuits: slq2d writes them in Silq's intermediate representation (HQIR), ``hqir`` makes OpenQASM of
that, and slq2d runs it, which has to give what the functions give directly.  So does the simulator in circuit/, which runs
the kind of OpenQASM that keeps loops and subroutines.

The variable HQIR names the program ``hqir``.  What a function is given is in qubits that get their values only afterwards, or
nothing would be left for the circuit to do.
"""

from __future__ import annotations

import os
import random
import re
import shutil
import subprocess
import unittest

from tests.map_fixtures import courtyard, game_wad
from tests.silq_runner import Project
from tests.test_simulator import simulator
from tools.embed_wad import Wad, emit_assets

INT, WORD, BYTE, BIT = "int[32]", "uint[64]", "uint[8]", "𝔹"
# The module of each function, what it is given, and what comes out: a number, or several.
FUNCTIONS = {
    "fixedMul": ("fixed", [INT] * 2, [INT]),
    "fixedDiv": ("fixed", [INT] * 2, [INT]),
    "distanceEstimate": ("fixed", [INT] * 2, [INT]),
    "beside": ("search", [INT] * 4, [BIT]),
    "highestBit": ("lists", [WORD], [INT]),
    "bitsIn": ("figures", [WORD], [INT]),
    "coveredWith": ("figures", [INT] * 4 + [BIT], [INT] * 2),
    "recolored": ("strips", [BYTE, INT], [BYTE]),
}
INPUTS = 12  # for each of them


def bits(kind: str) -> int:
    return 1 if kind == BIT else int(kind[kind.index("[") + 1 : -1])


def digits(value: int, kind: str) -> str:
    """The bits of a number, the lowest one first."""
    return format(value & (1 << bits(kind)) - 1, f"0{bits(kind)}b")[::-1]


def number(value: int, kind: str) -> int:
    """What the lowest bits of a number are for that type."""
    size = bits(kind)
    value &= (1 << size) - 1
    return value - (1 << size) if kind == INT and value >> size - 1 else value


def source(name: str, measures: bool = False) -> str:
    """The function on numbers that are given, and on qubits.  There it gives back what it was given and what comes out, or it measures what comes
    out, added to qubits, and what it was given.
    """
    module, kinds, results = FUNCTIONS[name]
    given, sums = [f"a{k}" for k in range(len(kinds))], [f"r{k}" for k in range(len(results) * measures)]
    adds = [f"{each}{'⊕' if kind == BIT else '+'}=found{f'[{k}]' if len(results) > 1 else ''};" for k, (each, kind) in enumerate(zip(sums, results))]
    parameters = [f"{each}:{kind}" for each, kind in zip(given + sums, kinds + results)]
    end = f"{' '.join(adds)} return measure(({','.join(sums + given)}));" if measures else f"return ({','.join(given)},found);"
    return f"""import generated.doom1_assets;
import src.{module};
def direct({",".join(f"const {each}" for each in parameters[: len(kinds)])}){{ return measure({name}({",".join(given)})); }}
def main({",".join(parameters)}){{ found:={name}({",".join(given)}); {end} }}
"""


@unittest.skipUnless(os.environ.get("HQIR"), "HQIR does not name hqir")
class CircuitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hqir = shutil.which(os.environ["HQIR"])
        cls.project = Project(emit_assets(Wad(game_wad([courtyard()]), "courtyard.wad"), "E1M1")[0])
        cls.addClassCleanup(cls.project.close)

    def run_in_project(self, *command: str) -> str:
        ran = subprocess.run(command, cwd=self.project.path, text=True, capture_output=True, timeout=600)
        self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-2000:])
        return ran.stdout

    def circuit(self, name: str, text: str, *options: str) -> str:
        (self.project.path / "src" / f"{name}Circuit.slq").write_text(text, encoding="utf-8")
        self.run_in_project(self.project.slq2d, f"src/{name}Circuit.slq", "--compile=main", f"--output={name}.hqir")
        return self.run_in_project(self.hqir, "--qasm", *options, f"{name}.hqir")

    def cases(self, name: str) -> list[tuple[list[int], list[int]]]:
        """Some numbers for a function, each time together with what comes out."""
        (self.project.path / "src" / f"{name}Direct.slq").write_text(source(name), encoding="utf-8")
        randomly, kinds = random.Random(name), FUNCTIONS[name][1]
        inputs = [[number(randomly.getrandbits(randomly.choice((bits(kind), bits(kind) // 2 + 1))), kind) for kind in kinds] for _ in range(INPUTS)]
        calls = [f"direct({','.join(f'({value}):{kind}' for value, kind in zip(each, kinds))})" for each in inputs]
        wanted = self.project.evaluate(calls, f"src/{name}Direct.slq")
        return [(each, [*direct] if isinstance(direct, (tuple, list)) else [direct]) for each, direct in zip(inputs, wanted, strict=True)]

    def test_functions(self):
        for name, (_, kinds, results) in FUNCTIONS.items():
            with self.subTest(name):
                cases = self.cases(name)
                circuit = self.circuit(name, source(name, measures=True), "-R0")
                qubits = re.search(r"^qubit\[\d+\] q;$", circuit, re.M)
                for each, wanted in cases:
                    # The first qubits are what main is given, and the bits what it measures, one number after the other, lowest bit first.
                    ones, start = [], 0
                    for value, kind in zip(each, kinds):
                        ones += [f"x q[{start + k}];" for k in range(bits(kind)) if value >> k & 1]
                        start += bits(kind)
                    (self.project.path / "circuit.qasm").write_text("\n".join([circuit[: qubits.end()], *ones, circuit[qubits.end() :]]), encoding="utf-8")
                    measured, found = re.findall("[01]", self.run_in_project(self.project.slq2d, "--bits", "circuit.qasm")), []
                    for kind in results + kinds:
                        own, measured = measured[: bits(kind)], measured[bits(kind) :]
                        found.append(number(int("".join(reversed(own)), 2), kind))
                    self.assertEqual(found, [*wanted, *each])

    def test_simulator(self):
        """All that the circuits do, then only what is of use, and the same compiled."""
        circuits, place = simulator(), self.project.path
        for name, (_, kinds, results) in FUNCTIONS.items():
            with self.subTest(name):
                cases = self.cases(name)
                (place / "circuit.qasm").write_text(self.circuit(name, source(name), "--experimental-loops"), encoding="utf-8")
                (place / "counted").unlink(missing_ok=True)
                self.run_in_project(circuits.tool, "read", "--plain", "circuit.qasm", "plain")
                self.run_in_project(circuits.tool, "read", "circuit.qasm", "program")
                for program, options in (("plain", ["--tries=9"]), ("program", ["--counts=counted"]), ("program", ["--library=./compiled.so"])):
                    if options[0].startswith("--library"):
                        circuits.compile(place, [place / "counted"], parts=1)
                    for each, wanted in cases:
                        for file, values in (("start", each), ("end", each + wanted)):
                            (place / file).write_text("".join(map(digits, values, kinds + results)), encoding="utf-8")
                        self.run_in_project(circuits.tool, "run", program, "--in=start", "--want=end", *options)


class StepTests(unittest.TestCase):
    """A whole step is one function on qubits, too, which ``make circuit`` begins with.  A circuit of it is too large for a test."""

    def test_step(self):
        project = Project(emit_assets(Wad(game_wad([courtyard()]), "courtyard.wad"), "E1M1")[0])
        self.addCleanup(project.close)
        ran = subprocess.run(
            [project.slq2d, "src/circuit.slq", "--compile=main", "--output=step.hqir"], cwd=project.path, text=True, capture_output=True, timeout=600
        )
        self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-2000:])
        main = re.search(r"^def silq_function\.main(.*)$", (project.path / "step.hqir").read_text(encoding="utf-8"), re.M)
        self.assertRegex(main[1], r"^ <- %state\.\d+, %input\.\d+$")


if __name__ == "__main__":
    unittest.main()
