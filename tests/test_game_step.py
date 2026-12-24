# SPDX-License-Identifier: GPL-2.0-or-later
"""gameStep as a function: input, output, purity, replays, and what the menus ask of its caller."""

from __future__ import annotations

from typing import NamedTuple
import unittest

from tests.map_fixtures import courtyard, game_wad, together
from tests.scenarios import DOWN, ENTER, ESCAPE, FIRE, GONE, LEFT, OPEN, RIGHT, RUN, TURN_LEFT, UP, options, press, typing
from tests.screen_fixtures import screen_art, weapon_art
from tests.silq_runner import Project
from tests.sound_fixtures import songs, sounds
from tests.wad_fixtures import brightness, make_palette, shown_colors
from tools.embed_wad import Wad, emit_assets

FIXED = 65536
WIDTH, HEIGHT = 24, 15
START, TITLE = "initialDoomState()", "titleDoomState()"
STRAFING = 1 << 16  # where commandOf has the strafe key
COMMANDS = [
    (key, held, 0, 0, 0) for held in (0, 4, 5, 30)
    for key in (*(1 << bit for bit in range(9)), *(n << 9 for n in range(1, 8)), 0, 257, 3, 12, 48, 294, 4095, STRAFING | 16, STRAFING | 296)
] + [
    (key, 0, buttons, right, ahead) for key in (0, 1, 258, 8, 16, STRAFING, STRAFING | 260, STRAFING | 32)
    for buttons, right, ahead in ((0, 1, 0), (0, -7, 3), (0, 24, -60), (0, -4096, 45873), (1, 0, 0), (2, 9, -9), (4, 5, 6), (7, -3, 1))
]


class Step(NamedTuple):
    """What session of src/replay.slq says about one step."""

    request: int
    melt: int  # how far the screen has melted
    x: int
    y: int
    angle: int
    tic: int
    level: int  # digests: of the level, of all of the state, of the frame
    state: int
    frame: int
    sounds: int


def step(audio: str = "true", color: str = "true") -> str:
    return f"gameStep[{WIDTH},{HEIGHT},{audio},true,{color}]({START},1:uint[64])"


def words(script: list[int]) -> str:
    return f"[{','.join(map(str, script))}]:!uint[64][]"


def track(start: str, script: list[int]) -> str:
    return f"soundsFrom[315,false](measure({start}),{words(script)})"


def replay(script: list[int]) -> str:
    return f"runReplay[{WIDTH},{HEIGHT},true,true,true]({words(script)})"


def session(start: str, script: list[int]) -> str:
    return f"session[{WIDTH},{HEIGHT}](measure({start}),{words(script)})"


NEW_GAME = [0] * 5 + press(ESCAPE, FIRE, FIRE, FIRE)[:-1]
# The menu remembers what has been chosen last: saving is the fourth item, loading the third.
# A game is saved when the tic with its name is over.
SAVE = press(ESCAPE, DOWN, DOWN, DOWN, FIRE, DOWN) + [FIRE] + typing("a", ENTER) + [0]
PLAY = [UP | RUN] * 9 + [TURN_LEFT] * 5 + [FIRE] * 3 + [LEFT] * 12 + [0] * 4
LOAD = press(ESCAPE, UP, FIRE, DOWN) + [FIRE]
MELTING = [0] * 41  # as long as it takes the screen to melt after that
CHOOSE = press(ESCAPE, DOWN, DOWN, FIRE, FIRE)
MIXED = [1, 17, 33, 5, 65, 129, 0, 257]
OPTIONS = options(0, 1, 4, 9, 0, 13, 2)[0]
# Everything that the tests ask for, so that one program has to be built.
ASKED = {
    "step": f"measure({step()})", "again": f"measure({step()})", "gray": f"measure({step(color='false')})",
    "silent": f"measure({step(audio='false')})", "start": f"measure({START})",
    "commands": f"[{','.join(f'measure(commandOf({key}:int[32],{held}:int[32],({buttons}:int[32],({right}):int[32],({ahead}):int[32])))' for key, held, buttons, right, ahead in COMMANDS)}]",
    "ahead": replay([1] * 5), "turned": replay([16] * 7 + [32]), "wall": replay([2 | 256] * 60),
    "mixed": replay(MIXED), "mixed again": replay(MIXED),
    "first frame": f"digestBytes(measure({step()}[1]))",
    "new game": session(TITLE, NEW_GAME + [LEFT] * 80),
    "end of a game": session(START, press(ESCAPE, DOWN, FIRE, FIRE) + [FIRE] + [0] * 80),
    "saved and loaded": session(START, [UP] * 6 + SAVE + PLAY + LOAD + MELTING + PLAY),
    "nothing to load": session(TITLE, CHOOSE),
    "offered": session(f"offering({TITLE},asSaved({START},3:int[32]),0:int[32])", CHOOSE),
    "without a name": session(f"offering({TITLE},{START},0:int[32])", CHOOSE),
    "sounding step": f"measure(soundStep[{WIDTH},{HEIGHT},1260,true,true]({START},{ESCAPE}:uint[64]))",
    "same step": f"measure(gameStep[{WIDTH},{HEIGHT},true,true,true]({START},{ESCAPE}:uint[64]))",
    "musical step": f"measure(musicStep[{WIDTH},{HEIGHT},315,true,true]({START},newMusic(),{ESCAPE}:uint[64]))",
    "music alone": "measure(musicPlayed[315](newMusic(),initialDoomState()[1][0]))",
    "menu sounds": track(START, [0, ESCAPE, 0, 0, DOWN] + [0] * 30),
    "melting sounds": track(START, press(ESCAPE, DOWN, FIRE, FIRE) + [FIRE] + [0] * 30),
    "options": [f"measure(optionsAt({state},0))" for state in (TITLE, f"playKeys({TITLE},single({OPTIONS}:uint[64]))", f"playKeys({TITLE},single({1 << 62 | 0x1FFFFF}:uint[64]))")],
    "weapons": [f"measure(nextWeaponKey({state},0,{next}))" for state in (START, f"furnished({START})") for next in ("true", "false")],
    "names": [f"measure(typedLength({state},0))" for state in (TITLE, f"asTyping({START})")],
    "quit": session(TITLE, [0] + press(ESCAPE, UP, FIRE, OPEN, ESCAPE, FIRE, FIRE) + [0] * 5),
}


class GameStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wad = game_wad([courtyard(peopled=True)], pictures=screen_art(), weapons=weapon_art(), extra={**sounds(), **songs()})
        project = Project(emit_assets(Wad(wad, "courtyard.wad"), "E1M1")[0])
        try:
            values = project.evaluate(
                [each if isinstance(each, str) else f"({','.join(each)})" for each in ASKED.values()], ["src/world.slq", "src/player.slq", "src/music.slq", "src/game.slq", "src/doom.slq", "src/replay.slq", "src/trace.slq"]
            )
        finally:
            project.close()
        cls.got = dict(zip(ASKED, values))

    def steps(self, name: str) -> list[Step]:
        return [Step(*each) for each in self.got[name]]

    def test_a_step_is_a_pure_function(self):
        first, again, gray, silent, still = (self.got[name] for name in ("step", "again", "gray", "silent", "start"))
        self.assertEqual(first, again)
        state, frame, sounds = first
        self.assertEqual((state[0][0][0], sounds, silent[2]), (1, [0] * 16, [0] * 16))
        self.assertEqual((still[0][0][0], len(frame)), (0, WIDTH * HEIGHT * 3))
        # Neither colour nor sound changes the game or the picture.
        self.assertEqual((gray[0], silent[0], silent[1]), (state, state, frame))
        self.assertLessEqual({tuple(frame[3 * index:3 * index + 3]) for index in range(WIDTH * HEIGHT)}, {*shown_colors(make_palette())})
        self.assertEqual(gray[1], [brightness(tuple(frame[3 * index:3 * index + 3])) for index in range(WIDTH * HEIGHT)])

    def test_input_words_become_commands(self):
        def command(key: int, held: int, down: int, mouse_right: int, mouse_ahead: int) -> tuple:
            """G_BuildTiccmd for the arrow, strafe, fire, use, speed and weapon keys, and the mouse."""
            forward, back, left, right, turn_left, turn_right, fire, use, run = (key >> bit & 1 for bit in range(9))
            fire, strafing, walking = fire | down & 1, key & STRAFING or down & 2, down >> 2
            turning = turn_left or turn_right
            held = held + 1 if turning else 0
            turn = 320 if held < 6 else (640, 1280)[run]
            buttons = fire | use << 1 | (4 | (key >> 9 & 7) - 1 << 3 if key >> 9 & 7 else 0)
            ahead, aside = (25, 50)[run] * (forward - back + walking) + mouse_ahead, (24, 40)[run] * (right - left)
            if strafing:
                aside, angle = aside + (24, 40)[run] * (turn_right - turn_left) + 2 * mouse_right, 0
            else:
                angle = turn * (turn_left - turn_right) - 8 * mouse_right
            return (*(max(-50, min(50, way)) for way in (ahead, aside)), angle, buttons), held

        for case, value in zip(COMMANDS, self.got["commands"], strict=True):
            self.assertEqual((tuple(value[0]), value[1]), command(*case), case)

    def test_walking_and_looking(self):
        (x, y, z, angle, health, tic, _), frames, sounds = self.got["ahead"]
        self.assertEqual((angle, health, tic, len(frames), len(sounds)), (0, 100, 5, 5, 5))
        self.assertGreater(x, -100 * FIXED)
        # Left is towards larger angles; the first five tics of a turn are slow, until all turn keys are released.
        self.assertEqual(self.got["turned"][0][3], (5 * 320 + 2 * 640 - 640) * FIXED)
        self.assertGreater(self.got["wall"][0][0], (-353 + 15) * FIXED)

    def test_replays_repeat(self):
        one = self.got["mixed"]
        self.assertEqual(one, self.got["mixed again"])
        self.assertGreater(len(set(one[1])), 4)
        self.assertEqual(one[1][0], self.got["first frame"])

    def melting(self, steps: list[Step], start: int) -> int:
        """Check the melt that starts with one step, and return the first step after it."""
        end = start
        while steps[end].melt:
            end += 1
        self.assertEqual([each.melt for each in steps[start:end]], list(range(1, end - start + 1)))
        self.assertGreater(end - start, 25)
        # Neither the level nor the time goes on, but the picture changes.
        self.assertEqual({(each.level, each.tic) for each in steps[start:end]}, {(steps[start - 1].level, steps[start - 1].tic)})
        self.assertGreater(len({each.frame for each in steps[start:end]}), 20)
        self.assertEqual({each.sounds for each in steps[start + 1:end + 1]}, {0})
        self.assertEqual({each.melt for each in steps[:start] + steps[end:]}, {0})
        return end

    def test_time_stands_still_while_the_screen_melts(self):
        steps = self.steps("new game")
        # The last frame of the melt already shows the first tic of the level,
        # which had no keys but fire: that has been pressed before.
        end = self.melting(steps, len(NEW_GAME) - 1)
        self.assertEqual([each.tic for each in steps[end:end + 5]], [1, 2, 3, 4, 5])
        self.assertEqual(len({each.y for each in steps[end:end + 5]}), 5)
        # The sound of the last choice comes with the first frame.
        steps = self.steps("end of a game")
        self.assertGreater(steps[8].sounds, 0)
        end = self.melting(steps, 8)
        self.assertEqual({each.sounds for each in steps[end:]}, {0})

    def test_sounds_are_mixed(self):
        # The step is the same with samples as with numbers.
        state, frame, samples = self.got["sounding step"]
        self.assertEqual([state, frame], [*self.got["same step"][:2]])
        # Four times as many samples a second are the same ones four times.
        self.assertEqual(len(samples), 2520)
        first = self.got["menu sounds"][1]
        self.assertEqual(samples, [first[2 * (place // 8) + place % 2] for place in range(2520)])

        def heard(*played: tuple[str, int]) -> list[list[int]]:
            """A track of sounds from nowhere at the usual volume, each from its tic on; one ends another."""
            tics = [[0] * 630 for _ in range(35)]
            for (name, first), end in zip(played, [*(first for _, first in played[1:]), len(tics)]):
                data = sounds()[f"DS{name.upper()}"][24:-16]
                for place, value in enumerate(data[:315 * (end - first)]):
                    tic, sample = first + place // 315, place % 315
                    tics[tic][2 * sample] = (value - 128) * (126 * 64 // 127)
                    tics[tic][2 * sample + 1] = (value - 128) * (128 * 64 // 127)
            return tics

        self.assertEqual(self.got["menu sounds"], heard(("swtchn", 1), ("pstop", 4)))
        # They go on while the screen melts, although the step is done again for every frame.
        track = self.got["melting sounds"]
        self.assertEqual(self.steps("end of a game")[8:39][-1].melt, 31)
        wanted = heard(("swtchx", 0))[:31]
        self.assertGreater(sum(map(any, wanted)), 2)
        self.assertEqual(track[8:39], wanted)

    def test_music_is_added(self):
        state, card, frame, samples = self.got["musical step"]
        self.assertEqual([state, frame], [*self.got["same step"][:2]])
        there, music = self.got["music alone"]
        self.assertEqual(card, there)
        self.assertGreater(len(set(music)), 50)
        sound = self.got["menu sounds"][1]
        self.assertEqual(samples, [max(-32768, min(32767, sound[place] + music[place // 2])) for place in range(630)])

    def test_games_are_saved_and_loaded_by_the_caller(self):
        steps = self.steps("saved and loaded")
        saved = 6 + len(SAVE) - 1
        loading = saved + len(PLAY) + len(LOAD)
        # While the screen melts, the game is wanted for every frame.
        melting = [index for index, each in enumerate(steps) if each.melt]
        loaded = loading + len(MELTING)
        self.assertEqual(melting, [*range(loading, loaded)])
        self.assertEqual({index: each.request for index, each in enumerate(steps) if each.request}, {saved: 17, **{index: 33 for index in range(loading, loaded + 1)}})
        for part in ("x", "y", "angle", "tic"):
            self.assertEqual(getattr(steps[loaded], part), getattr(steps[saved], part), part)
        for number in range(1, PLAY.index(LEFT)):  # it goes on in the same way, until a monster is not where it has been
            for part in ("x", "y", "angle"):
                self.assertEqual(getattr(steps[saved + number], part), getattr(steps[loaded + number], part), (number, part))
        self.assertNotEqual(steps[saved].x, steps[saved + len(PLAY)].x)
        # A slot without a game cannot be chosen, unless the caller has one from before.
        for name in ("nothing to load", "without a name"):
            self.assertEqual({each.request for each in self.steps(name)}, {0})
        self.assertEqual([(each.request, each.melt) for each in self.steps("offered") if each.request], [(32, 1), (32, 2)])

    def test_what_else_a_caller_can_ask(self):
        # The options as a word that sets them, which are the usual ones, and never beyond what there is.
        self.assertEqual(self.got["options"], [options()[0], OPTIONS, options(1, 1, 11, 9, 15, 15, 4)[0]])
        # Fist and pistol, then also a shotgun.
        self.assertEqual(self.got["weapons"], [1, 1, 3, 1])
        self.assertEqual(self.got["names"], [-1, 1])

    def test_quitting_is_up_to_the_caller(self):
        # Use says no; then the menu opens at the same item, and fire says yes.
        self.assertEqual([each.request for each in self.steps("quit")], [0] * 13 + [1])


class NetworkStep(NamedTuple):
    """What netSession of src/replay.slq says about one step."""

    request: int
    keys: int
    common: int  # digests: of what all computers have in common, of the state, of the frame, of the samples
    state: int
    frame: int
    samples: int


class NetworkTests(unittest.TestCase):
    """The step of a game with several players, at more than one seat, and one in which only one plays."""

    PLAYER, MENU, QUESTION = 0, 2, 3  # what keys are for
    WAY = press(ESCAPE, UP, FIRE, FIRE)[:-1]  # to the end of the program
    SAVE = press(ESCAPE, DOWN, DOWN, DOWN, FIRE, DOWN) + [FIRE] + typing("a", ENTER) + [0]

    @classmethod
    def setUpClass(cls):
        scene = together(courtyard(peopled=True), [(-60, -80, 45, 2), (0, 60, 180, 3)])
        wad = Wad(game_wad([scene], pictures=screen_art(), weapons=weapon_art(), extra={**sounds(), **songs()}), "together.wad")
        first = [UP | RUN] * 9 + [TURN_LEFT] * 5 + [FIRE] * 3 + [LEFT] * 12 + cls.SAVE + [0] * 20
        second = [RIGHT] * 6 + [FIRE] * 4 + cls.WAY + [GONE] * 60
        third = [0] * 20 + [UP] * 40
        cls.length = len(first)
        cls.words = [first, *(each[:cls.length] + each[-1:] * (cls.length - len(each)) for each in (second, third)), [0] * cls.length]
        flat = words([word for each in zip(*cls.words) for word in each])
        cls.got = {}
        for players in (1, 4):
            asked = {"alone": replay(MIXED)}
            if players == 4:
                asked |= {seat: f"netSession[{WIDTH},{HEIGHT},315](measure(netDoomState(0:int[32],3:int[32],3:int[32],TOGETHER)),{flat},{seat})" for seat in range(3)}
            project = Project(emit_assets(wad, "E1M1", players=players)[0])
            try:
                values = project.evaluate(list(asked.values()), ["src/doom.slq", "src/replay.slq"])
            finally:
                project.close()
            cls.got[players] = dict(zip(asked, values))

    def steps(self, seat: int) -> list[NetworkStep]:
        return [NetworkStep(*each) for each in self.got[4][seat]]

    def test_whoever_plays_alone_does_not_notice(self):
        one, several = self.got[1]["alone"], self.got[4]["alone"]
        self.assertEqual((one[0][:6], *one[1:]), (several[0][:6], *several[1:]))

    def test_all_computers_have_the_same_state(self):
        seats = [self.steps(seat) for seat in range(3)]
        self.assertEqual({len(steps) for steps in seats}, {self.length})
        for each in zip(*seats):
            self.assertEqual(len({step.common for step in each}), 1)
        self.assertEqual(len({step.common for step in seats[0]}), self.length)
        # What each of them has seen is his own, and so are his frame and what he hears.
        self.assertEqual([len({step.state for step in each}) for each in zip(*seats)][-1], 3)
        self.assertEqual({len({step.frame for step in each}) for each in zip(*seats)}, {3})
        self.assertGreater(sum(len({step.samples for step in each}) > 1 for each in zip(*seats)), 20)

    def test_the_menu_belongs_to_one_of_them(self):
        first, second, third = (self.steps(seat) for seat in range(3))
        self.assertEqual({step.keys for step in third}, {self.PLAYER})
        opened = 10
        self.assertEqual([step.keys for step in second[opened - 1:opened + 7]], [self.PLAYER] + [self.MENU] * 4 + [self.QUESTION] * 2 + [self.PLAYER])
        # Only who has chosen it is asked to end the program, but a game is saved by all, a tic later.
        self.assertEqual([index for index, step in enumerate(second) if step.request == 1], [opened + 6])
        chosen = self.words[0].index(ESCAPE) + len(self.SAVE) - 2
        saved = [{index: step.request for index, step in enumerate(steps) if step.request > 1} for steps in (first, second, third)]
        self.assertEqual(saved, [{chosen + 1: 17}] * 3)


if __name__ == "__main__":
    unittest.main()
