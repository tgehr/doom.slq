# SPDX-License-Identifier: GPL-2.0-or-later
"""What happens if a step has too little room (src/bounds.slq)."""

from __future__ import annotations

import unittest

from tests.map_fixtures import courtyard, game_wad
from tests.scenarios import ESCAPE, FIRE, RIGHT, UP
from tests.screen_fixtures import screen_art, weapon_art
from tests.silq_runner import Project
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


class BoundsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wad = game_wad([courtyard(peopled=True)], pictures=screen_art(), weapons=weapon_art())
        cls.assets = emit_assets(Wad(wad, "courtyard.wad"), "E1M1")[0]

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


if __name__ == "__main__":
    unittest.main()
