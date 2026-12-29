# SPDX-License-Identifier: GPL-2.0-or-later
"""How large a step is (src/bounds.slq), what happens if that is too little, and tools/count.py, which says what it comes to."""

from __future__ import annotations

from pathlib import Path
import re
import tempfile
import unittest

from tests.map_fixtures import courtyard, game_wad
from tests.scenarios import ESCAPE, FIRE, RIGHT, UP
from tests.screen_fixtures import screen_art, weapon_art
from tests.silq_runner import ROOT, Project
from tools import count, silq_syntax
from tools.embed_wad import Wad, emit_assets

SCRIPT = [UP] * 4 + [FIRE] * 6 + [RIGHT] * 5 + [ESCAPE, 0, ESCAPE] + [UP] * 6
SOURCES = ["src/world.slq", "src/state.slq", "src/doom.slq", "src/replay.slq", "src/stepped.slq"]
# A tic by a caller who just takes one step after the other: how many there are, and the level then.
STEPPED = """import src.world;
import src.state;
import src.doom;
def stepped(const start:!DoomState,first:!uint[64],others:!uint[64]):!ℕ×!World{
	(state,count):=(measure(gameStep[24,15,true,true,true](start,first)[0]):!DoomState,1);
	for turn in 0..1000{
		if !isUnfinished(state){ return (count,state[0]); }
		state=measure(gameStep[24,15,true,true,true](state,others)[0]):!DoomState;
		count+=1;
	}
	return (count,state[0]);
}
"""
START = "initialDoomState()"


def example(text: str) -> count.Step:
    """What the function ``main`` of such a file comes to."""
    with tempfile.TemporaryDirectory(prefix="silq-doom-") as directory:
        (Path(directory) / "example.slq").write_text(text, encoding="utf-8")
        return count.Program("example", Path(directory) / "none", Path(directory)).count("main")


class BoundsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wad = Wad(game_wad([courtyard(peopled=True)], pictures=screen_art(), weapons=weapon_art()), "courtyard.wad")
        cls.assets = emit_assets(cls.wad, "E1M1")[0]

    def evaluated(self, expressions: dict[str, str], **bounds: int) -> dict[str, object]:
        project = Project(self.assets)
        try:
            project.bound(**bounds)
            (project.path / "src" / "stepped.slq").write_text(STEPPED, encoding="utf-8")
            return dict(zip(expressions, project.evaluate([f"measure({each})" for each in expressions.values()], SOURCES)))
        finally:
            project.close()

    def test_tics_go_on_in_the_next_step(self):
        step = f"gameStep[24,15,true,true,true]({START},{UP}:uint[64])"
        asked = {
            "session": f"session[24,15](measure({START}),[{','.join(map(str, SCRIPT))}]:!uint[64][])",
            "unfinished": f"isUnfinished({step}[0])", "frame": f"{step}[1]", "stepped": f"stepped(measure({START}),{UP}:!uint[64],{FIRE | RIGHT}:!uint[64])",
        }
        usual, small = self.evaluated(asked), self.evaluated(asked, ROUNDS=3, SEARCHES=1)
        self.assertEqual((usual["unfinished"], usual["stepped"][0]), (0, 1))
        self.assertGreater(len(set(usual["frame"])), 9)
        # Nothing but the first colour.
        self.assertEqual((small["unfinished"], len(set(small["frame"]))), (1, 1))
        # Whatever the input of the steps after the first one is, and whether they are taken like this or with ticOn.
        self.assertGreater(small["stepped"][0], 4)
        self.assertEqual(small["stepped"][1], usual["stepped"][1])
        self.assertEqual(small["session"], usual["session"])

    def test_a_view_says_whether_something_is_missing(self):
        cut = f"isCut(gameStep[24,15,true,true,true]({START},0:uint[64])[0],0)"
        self.assertEqual(self.evaluated({"cut": cut}), {"cut": 0})
        self.assertEqual(self.evaluated({"cut": cut}, WALKS=2), {"cut": 1})

    def counted(self, assets: str) -> count.Step:
        """Every branch and every round of a step, with a frame of the usual size."""
        with tempfile.TemporaryDirectory(prefix="silq-doom-") as directory:
            path = Path(directory) / "doom1_assets.slq"
            path.write_text(assets, encoding="utf-8")
            return count.Program("src.doom", path).count(count.STEP)

    def test_a_step_has_a_bounded_size(self):
        step = self.counted(self.assets)
        self.assertLess(step.total(), 550_000_000)
        self.assertGreater(step.total(), 100_000_000)
        self.assertGreater(step.entries(), step.total())
        self.assertLess(step.gates[step.first], 200_000_000_000)

    def test_searches_have_copies_of_what_they_need(self):
        text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "src").glob("*.slq"))
        numbers = {name: int(number) for name, number in re.findall(r"^(\w+):=(\d+);", text, re.MULTILINE)}
        numbers.update((name, numbers[other]) for name, other in re.findall(r"^(\w+):=([A-Z]\w+);", text, re.MULTILINE) if other in numbers)
        for whose in ("WHO", "ONE"):
            entries = {numbers[name] for name in re.findall(rf"od\[{whose}\+([A-Z]\w+)\]", text)}
            self.assertTrue(entries)
            self.assertLess(max(entries), numbers[f"{whose}KNOWN"])

    def test_no_step_looks_into_an_empty_table(self):
        """Or it could not be counted.  By the rules of Boom there are more tables, and most levels do not have something for all of them."""
        assets = emit_assets(self.wad, "E1M1", boom=True)[0]
        self.assertIn("assetCurrentKind:=[]:!", assets)
        self.assertGreater(self.counted(assets).total(), 550_000_000)


class CountTests(unittest.TestCase):
    def test_all_sources_are_understood(self):
        for path in sorted((ROOT / "src").glob("*.slq")):
            with self.subTest(path.name):
                self.assertGreater(len(silq_syntax.read(path)), 1)

    def test_what_a_circuit_has(self):
        """Loops run to their ends, and both branches count, unless what decides is classical."""
        loop = "def main(const x:int[32])lifted:int[32]{{ for i in 0..{}{{ if x=0{{ return x+1; }} }} return x; }}"
        one, ten = (example(loop.format(rounds)).total() for rounds in (1, 10))
        round_ = (ten - one) // 9
        self.assertEqual((ten - one) % 9, 0)
        self.assertEqual(round_, 5)  # the round, the comparison, the condition, the sum and the return
        self.assertEqual(example(loop.format(1000)).total(), one + 999 * round_)
        # Whether the number of the round is used makes no difference.
        counting = loop.replace("x+1", "x+i")
        self.assertEqual(example(counting.format(1000)).total(), one + 999 * round_)
        classical = "def main(const x:int[32])lifted:int[32]{{ if {}{{ return x+x+x; }} return x; }}"
        self.assertLess(example(classical.format("1=2")).total(), example(classical.format("1=1")).total())
        self.assertGreater(example(classical.format("x=2")).total(), example(classical.format("1=1")).total())

    def test_what_comes_out_and_what_is_there_once(self):
        text = "def twice(const x:int[32],n:!ℕ)lifted:int[32]{{ return x+x; }}\ndef main(const x:int[32])lifted:int[32]^2{{ return (twice(x,1)+twice(x,1),twice(x,{})); }}"
        same, other = (example(text.format(number)) for number in (1, 2))
        self.assertEqual((same.once()[0], other.once()[0], same.total()), (2, 3, other.total()))
        self.assertEqual(same.total() - same.once()[1], 2 * (other.once()[1] - same.once()[1]))
        self.assertEqual(same.qubits(), 64)
        self.assertEqual(example("def main(const x:int[32])lifted:!ℕ×𝔹{ return (7:!ℕ,x=1); }").qubits(), 1)

    def test_conditions(self):
        """If something classical is in a condition on qubits, that is on qubits, too, and both of its branches are there."""
        text = "def main(const x:int[32],const a:int[32]^8)lifted:int[32]{{ {} return 0:int[32]; }}"
        apart, together = (dict(example(text.format(body)).looks) for body in ("if 1=2{ if x=2{ return a[x]; } }", "if 1=2&&x=2{ return a[x]; }"))
        self.assertEqual((apart, together), ({}, {8: 1}))
        self.assertEqual(dict(example(text.format("if 1=2&&3=4{ return a[x]; }")).looks), {})

    def test_empty_tables(self):
        """Whether a table has entries is classical, so a look into one that has none fails, also behind a condition on qubits that never holds."""
        text = "TABLE:=[]:!int[32][];\ndef looked(const x:int[32])lifted:int[32]{{ {} return dup(x); }}\ndef main(const x:int[32])lifted:int[32]{{ return looked(x); }}"
        for body in ("return TABLE[x];", "if x=2{ return TABLE[x]; }", "if 1=2&&x=2{ return TABLE[x]; }", "if x=2{ return x; } return TABLE[x];"):
            with self.subTest(body), self.assertRaisesRegex(LookupError, "^looked looks into TABLE, which has no entries$"):
                example(text.format(body))
        for body in ("if 1=2{ return TABLE[x]; }", "if 1=2{ if x=2{ return TABLE[x]; } }", "if 1=1{ return x; } return TABLE[x];"):
            with self.subTest(body):
                self.assertEqual(dict(example(text.format(body)).looks), {})

    def test_functions_that_call_themselves(self):
        walk = """def walk[depth:!ℕ](const x:uint[8])lifted:uint[8]{{
            if {} {{ return 0:uint[8]; }}
            return walk[depth sub 1](x-1)+walk[depth sub 1](x div 2);
        }}
        def main(const x:uint[8])lifted:uint[8]{{ return walk[{}](x); }}"""
        three, four, five = (example(walk.format("depth=0", depth)).total() for depth in (3, 4, 5))
        self.assertEqual(five - four, 2 * (four - three))
        with self.assertRaisesRegex(ValueError, "0 sub 1"):
            example(walk.format("x=0", 3))
        with self.assertRaisesRegex(RecursionError, "walk calls itself"):
            example("def walk(const x:uint[8])lifted:uint[8]{ if x=0{ return x; } return walk(x-1); }\ndef main(const x:uint[8])lifted:uint[8]{ return walk(x); }")

    def test_arrays(self):
        """An array is looked through where the place depends on the state, and only there."""
        step = example("""TABLE:=([1,2,3,4,5]:!int[32][]);
        def main(const x:int[32]^40,const i:int[32])lifted:int[32]^40{
            y:=dup(x);
            for k in 0..3{ y[k]=TABLE[i]; }
            y[i]=y[7];
            return y;
        }""")
        self.assertEqual(dict(step.looks), {5: 3, 40: 1})
        self.assertEqual(step.entries(), 55)

    def test_records(self):
        """Of an array of records whose size is a power of two, only the same place in each of them matters."""
        text = """def main(const x:int[32]^320,const i:int[32],const j:int[32])lifted:int[32]{{
            r:={}*(if j=0 then i else j);
            return x[r]+x[r+{}];
        }}"""
        for record, place, looks in ((32, "5", {10: 2}), (32, "2*j", {10: 1, 160: 1}), (32, "j", {10: 1, 320: 1}), (40, "5", {40: 2}), (5, "2", {320: 2})):
            with self.subTest(record=record, place=place):
                self.assertEqual(dict(example(text.format(record, place)).looks), looks)

    def test_gates(self):
        """As many with two controls as there are bits for a sum, a comparison or a choice, and entries, times their bits if they depend on the state."""
        text = """TABLE:=([1,2,3,4,5]:!int[32][]);
        def main(const x:int[32],const y:int[32],const a:uint[8]^320)lifted:int[32]{{ {} }}"""
        whole = "s:=0:int[32]; for k in 0..32{{ s+=a[{}] as int[32]; }} return s;"
        for body, kinds in (
            ("return x+y;", {"sums": 32}), ("return x*y;", {"products": 512}), ("return 8*x;", {}), ("return 5*x;", {"products": 32}), ("return x div 8;", {}),
            ("return x&15;", {}), ("return if x<y then x else y;", {"sums": 32, "choices": 32}), ("s:=dup(x); if x=0{ s=y; } return s;", {"sums": 32, "choices": 32}),
            ("return TABLE[x];", {"tables": 5}), ("return a[x] as int[32];", {"arrays": 320 * 8}), ("return a[32*x+5] as int[32];", {"sums": 32, "arrays": 10 * 8}),
            # A whole record takes as much as one look at an unknown place, also if its places are put together from numbers of rounds.
            (whole.format("32*x+k"), {"sums": 64 * 32, "arrays": 320 * 8}), (whole.format("8*(4*x+k div 8)+k%8"), {"sums": 96 * 32, "arrays": 320 * 8}),
        ):
            with self.subTest(body):
                step = example(text.format(body))
                self.assertEqual({kind: gates for kind, gates in step.kinds.items() if gates}, kinds)
                self.assertEqual(step.gates[step.first], sum(kinds.values()))


if __name__ == "__main__":
    unittest.main()
