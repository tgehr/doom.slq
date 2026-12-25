# SPDX-License-Identifier: GPL-2.0-or-later
"""Patches for DeHackEd: how they are read, what they change in the tables, and where the tools take them from.

What they do to the game is in the scenarios of tests/test_original.py.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import tempfile
import unittest
from pathlib import Path

from tests import patches
from tests.map_fixtures import courtyard, game_wad
from tests.wad_fixtures import build_wad
from tools import dehacked, doom_info, doom_screens, embed_wad
from tools.wad import Wad

SIGNATURE = "Patch File for DeHackEd v3.0\n\nDoom version = 19\nPatch format = 6\n\n"


def read(*texts: str | bytes, boom: bool = False) -> dehacked.Patch:
    patch = dehacked.Patch(names=doom_screens.macros())
    for number, text in enumerate(texts):
        dehacked.read(text if isinstance(text, bytes) else (SIGNATURE + text).encode("latin-1"), patch, f"file {number}", boom)
    return patch


def state(name: str) -> doom_info.State:
    return doom_info.STATES[doom_info.STATE_NUMBER[name]]


def kind(name: str) -> doom_info.ObjectType:
    return doom_info.TYPES[doom_info.TYPE_NUMBER[name]]


class ReaderTests(unittest.TestCase):
    def test_sections(self):
        patch = read(
            "Thing 2 (Trooper)\nHit points = 35\nBits = 4194310 and more\nID # = 3010\n\n"
            "FRAME 175 (comment)\nDuration = -1\nNext frame= 180\n   Codep Frame = 7\n\n"
            "Pointer 12 (Frame 175)\nCodep Frame = 186\n\nWeapon 1 (Pistol)\nAmmo type = 5\nShooting frame = 22\n\n"
            "Ammo 0 (Bullets)\nMax ammo = 999\nPer ammo = 7\n\nSound 3\nOffset = 12\nValue = 99\n\n"
            "Misc 0\nInitial Health = 1\nMonsters Infight = 221\nBFG Cells/Shot = 10\n\nCheat 0\nGod mode = iddqx\xffrest\n",
        )
        self.assertEqual(dict(patch.things), {1: {"health": 35, "flags": 4194310, "ednum": 3010}})
        self.assertEqual(dict(patch.frames), {175: {"tics": -1, "next": 180}})
        self.assertEqual(patch.pointers, {175: 186})
        self.assertEqual(dict(patch.weapons), {1: {"ammo": 5, "attack": 22}})
        self.assertEqual(dict(patch.ammo), {0: {"clip": 7, "most": 999}})
        self.assertEqual(dict(patch.sounds), {3: {"priority": 99}})
        self.assertEqual(patch.misc, {"initial health": 1, "monsters infight": 1, "bfg cells/shot": 10})
        self.assertEqual((patch.cheats, patch.ignored), ({"GOD": "iddqx"}, []))

    def test_texts(self):
        # The lengths count a line's end as one character, however the file writes it.
        patch = read("Text 6 4\nPISTOLshot\n\nText 3 7\na\nbc = d\n e\n\nThing 1 (Player)\nMass = 9\n")
        self.assertEqual(patch.strings, {"PISTOL": "shot", "a\nb": "c = d\n "})
        self.assertEqual(dict(patch.things), {0: {"mass": 9}})  # what is left of the last line before that belongs to nothing
        same = (SIGNATURE + "Text 6 4\nPISTOLshot\n\nText 3 7\na\nbc = d\n e\n").replace("\n", "\r\n").encode()
        self.assertEqual(read(same).strings, patch.strings)

    def test_sections_of_bex(self):
        patch = read(
            "[STRINGS]\nGOTARMOR = Some \\\n   armor.\\nTake it.\n# nothing\nSTSTR_MUS = Another song\n\n"
            "[CODEPTR]\nFRAME 175 = Look\nFrame 176 = NULL\n\n[PARS]\npar 1 5 30\npar 7 61\n",
        )
        self.assertEqual(patch.strings, {"Picked up the armor.": "Some armor.\nTake it.", "Music Change": "Another song"})
        self.assertEqual(patch.pointers, {175: "Look", 176: "NULL"})
        self.assertEqual(patch.pars, {(1, 5): 30, (0, 7): 61})
        names = read("Thing 3\nBits = SOLID+SHOOTABLE | COUNTKILL\n\nThing 4\nBits = TRANSLATION\n")
        self.assertEqual([each["flags"] for each in names.things.values()], [2 | 4 | 0x400000, 1 << 26])

    def test_how_boom_reads(self):
        text = (
            "Thing 2\nHit points = 0x23\nMass  = 010\nBits = 0x44\nSpeed= 7\n\nThing 139\nReaction time = 5\n\nFrame 966\nDuration = 9\n\n"
            "[STRINGS]\ngotarmor = Some \\\n   armor.\\nTake it.\n\nSTSTR_MUS = C:\\music\n\n[CODEPTR]\nFRAME 967 = Look\nFrame 175 = Look\n\n"
            "Cheat 0\nGod mode = iddqdxyz\n"
        )
        patch = read(text, boom=True)
        # Numbers can have other bases.  One character before the equals sign does not count, whatever it is.
        self.assertEqual(dict(patch.things), {1: {"health": 35, "flags": 0x44}, 138: {"reaction": 5}})
        self.assertEqual(patch.ignored, ["file 0, line 8: Mass  is not known", "file 0, line 10: Spee is not known"])
        # There are more frames and things, and no weapon is hit.  The new sections go on after empty lines, until another one comes.
        self.assertEqual((dict(patch.frames), dict(patch.weapons), patch.pointers), ({966: {"tics": 9}}, {}, {967: "Look", 175: "Look"}))
        self.assertEqual(patch.strings, {"Picked up the armor.": "Some armor.\nTake it.", "Music Change": "C:\\music"})
        with doom_info.changed(patch, True):
            self.assertEqual(dict(doom_screens.cheats(False))["GOD"], "iddqdxyz")
        # After a line that starts with a blank, a section is over.  What has no value does not count, and comments can be anywhere.
        patch = read(
            "Thing 2\n Hit points = 1\nMass = 1\n\nThing 3\nMass =\nHit points = 2\n\n Thing 4\nMass = 1\n\n"
            "[SPRITES]\ntroo = POSS\nPOSS = SPO\n\n[SOUNDS]\nPistol = shotgunfire\n\n[MUSIC]\nE1M1 = victor\n\n[HELPER]\ntype = 3\n\n"
            "[STRINGS]\nGOTARMOR = One \\\n# two\n three\n\n[PARS]\npar 4 1 30\npar 3 1 30\npar 5 60\n",
            boom=True,
        )
        self.assertEqual(dict(patch.things), {1: {"health": 1}, 2: {"health": 2}})
        self.assertEqual(patch.strings, {"TROO": "POSS", "pistol": "shotgu", "e1m1": "victor", "Picked up the armor.": "One three"})
        self.assertEqual(patch.pars, {(3, 1): 30, (0, 5): 60})
        usual = read(text)
        self.assertEqual(dict(usual.things), {1: {"health": 0, "mass": 10, "flags": 0, "speed": 7}})
        self.assertEqual((dict(usual.weapons), usual.pointers, usual.strings), ({0: {"ammo": 9}}, {175: "Look"}, {}))
        # What says how much health somebody can have is only for medikits there, and other things give up to twice as much.
        for boom, wanted in ((False, (100, 150)), (True, (150, 300))):
            with doom_info.changed(read("Misc 0\nMax Health = 150\n", boom=boom), boom):
                self.assertEqual((doom_info.MISC["body health"], doom_info.MISC["max health"]), wanted)

    def test_the_last_one_counts(self):
        by_name, by_text = "[STRINGS]\nGOTARMOR = Tin\n\n", "Text 20 5\nPicked up the armor.Brass\n"
        self.assertEqual([read(by_name, by_text).strings, read(by_text, by_name).strings], [{"Picked up the armor.": each} for each in ("Brass", "Tin")])
        self.assertEqual(read(by_name + by_text).strings, read(by_text).strings)

    def test_what_means_nothing(self):
        for text in (b"Something else\nThing 1\nMass = 9\n", b"Things 3\n", b"\n# [STRINGS]\n", b""):
            self.assertEqual(read(text).ignored, [f"file 0, line {min(1, len(text))}: this is not a patch of DeHackEd 2.3 or 3.0"])
        self.assertEqual(read(b"\n# Boom does not ask for more.\n[STRINGS]\nGOTARMOR = Tin\n").strings, {"Picked up the armor.": "Tin"})
        self.assertEqual(dict(read(b"thing 1\nMass = 9\n").things), {0: {"mass": 9}})
        patch = read("Thing 999\nMass = 9\n\nThing 1 (Player)\nColour = 9\nMass = 8\n\nWeapon x\n\nSprite 7\nOffset = 1\n\nMisc 0\nUnknown = 3\n")
        self.assertEqual(dict(patch.things), {0: {"mass": 8}})
        self.assertEqual([note.partition(": ")[2] for note in patch.ignored], [
            "there is no such thing", "Colour is not known", "there is no such weapon", "Unknown = 3 is not known",
        ])

    def test_the_last_file_counts(self):
        patch = read("Thing 1\nMass = 9\nSpeed = 3\n", "Thing 1\nMass = 10\n")
        self.assertEqual(dict(patch.things), {0: {"mass": 10, "speed": 3}})


class TableTests(unittest.TestCase):
    def test_tables_are_changed_for_a_while(self):
        before = {name: getattr(doom_info, name) for name in "STATES TYPES WEAPONS AMMO SOUND_PRIORITIES TYPE_OF_THING MISC CHEATS PARS".split()}
        number = doom_info.STATE_NUMBER
        patch = read(
            f"Thing {doom_info.TYPE_NUMBER['TROOP'] + 1}\nID # = 9990\nDeath frame = {number['BEXP']}\nPain sound = {doom_info.SOUND_NUMBER['oof']}\n\n"
            f"Frame {number['TROO_ATK3']}\nSprite number = {doom_info.SPRITE_NUMBER['BAL1']}\nSprite subnumber = 32770\nNext frame = {number['TROO_ATK1']}\n\n"
            f"Pointer 1 (Frame {number['TROO_ATK3']})\nCodep Frame = {number['CYBER_ATK2']}\n\nPointer 2 (Frame {number['TROO_ATK1']})\nCodep Frame = 0\n\n"
            "[CODEPTR]\nFRAME 1 = Punch\n\nAmmo 2\nPer ammo = 3\n\nWeapon 0\nDeselect frame = 5\n",
        )
        with self.assertRaises(ZeroDivisionError), doom_info.changed(patch):
            troop, attack = kind("TROOP"), state("TROO_ATK3")
            self.assertEqual((troop.death, troop.pain_sound, doom_info.TYPE_OF_THING[9990]), ("BEXP", "oof", doom_info.TYPE_NUMBER["TROOP"]))
            self.assertNotIn(3001, doom_info.TYPE_OF_THING)
            self.assertEqual((attack.sprite, attack.frame, attack.bright, attack.next, attack.action), ("BAL1", "C", True, "TROO_ATK1", "CyberAttack"))
            self.assertEqual((state("TROO_ATK1").action, doom_info.STATES[1].action), ("", "Punch"))
            self.assertEqual((doom_info.AMMO[2][0], doom_info.WEAPONS[0].up), (3, doom_info.STATES[5].name))
            # Whatever comes with these actions and states does so for an imp.
            self.assertLessEqual({"ROCKET", "PUFF"}, doom_info.companions({"TROOP", "PUFF"}, set()))
            self.assertIn("Explode", doom_info.actions_of({"TROOP"}, set()))
            raise ZeroDivisionError
        self.assertEqual({name: getattr(doom_info, name) for name in before}, before)

    def test_how_far_actions_go(self):
        def constants(*texts: str, commercial: bool = False, weapons: tuple[int, ...] = (0, 1), boom: bool = False) -> dict[str, int]:
            with doom_info.changed(read(*texts), boom):
                actions = doom_info.actions_of({"POSSESSED", "BARREL"}, {*weapons})
                return dict(doom_info.depths(actions, {*weapons}, commercial, boom))

        number = doom_info.STATE_NUMBER
        usual = {"assetDepth": 1, "assetLoud": 1, "assetEveryAction": 0, "assetStateRound": 0, "assetStateChain": 8, "assetGunChain": 12, "assetFlashDepth": 0}
        self.assertEqual(constants(), usual)
        self.assertEqual(constants(commercial=True), {**usual, "assetDepth": 22, "assetLoud": 22, "assetEveryAction": 1})
        # Numbers and texts do not matter.  Barrels that explode at once do, a zombie that spits lost souls, and a flash that fires.
        self.assertEqual(constants("Thing 2\nHit points = 9\nSpeed = 99\n\nText 3 3\noofpow\n"), usual)
        chain = {**usual, "assetDepth": doom_info.NESTED}
        self.assertEqual(constants(f"Pointer 1 (Frame {number['BEXP']})\nCodep Frame = {number['BEXP4']}\n"), chain)
        self.assertEqual(
            constants(f"Pointer 1 (Frame {number['POSS_ATK2']})\nCodep Frame = {number['PAIN_ATK4']}\n"),
            {**usual, "assetDepth": 22, "assetLoud": 22, "assetEveryAction": 1},
        )
        self.assertEqual(
            constants(f"Pointer 1 (Frame {number['LIGHTDONE']})\nCodep Frame = {number['PISTOL2']}\n"), {**usual, "assetFlashDepth": doom_info.NESTED},
        )
        # Three states that take no time, one after the other.
        self.assertEqual(
            constants(*(f"Frame {number[name]}\nDuration = 0\n" for name in ("POSS_DIE1", "POSS_DIE2", "POSS_DIE3"))),
            {**usual, "assetStateChain": 16, "assetGunChain": 24},
        )
        # And without an end, or none that is known: somebody who aims goes on to chase, and a weapon fires until it is empty.
        for changes, wanted in (
            (f"Frame {number['POSS_DIE1']}\nDuration = 0\nNext frame = {number['POSS_DIE1']}\n", (doom_info.ENDLESS, doom_info.ENDLESS)),
            (f"Pointer 1 (Frame {number['POSS_ATK1']})\nCodep Frame = {number['POSS_RUN1']}\n", (doom_info.ENDLESS, 12)),
            (f"Pointer 1 (Frame {number['PISTOL1']})\nCodep Frame = {number['PISTOL4']}\n", (8, doom_info.ENDLESS)),
        ):
            found = constants(changes)
            self.assertEqual((found["assetStateChain"], found["assetGunChain"]), wanted)
            # Boom notices the first of these, when it comes to a state for the second time.
            self.assertEqual(constants(changes, boom=True)["assetStateRound"], int(wanted == (doom_info.ENDLESS, doom_info.ENDLESS)))
        with doom_info.changed(read(f"Frame {number['POSS_DIE3']}\nNext frame = {number['POSS_DIE2']}\n", boom=True), True):
            self.assertEqual([doom_info.orbits()[number[name]] for name in ("NULL", "PLAY", "POSS_DIE1", "POSS_DIE2", "POSS_RUN1")], [1, 2, 3, 2, 8])

    def test_names_of_the_source(self):
        """The names that BEX has for the texts are those of the original's source."""
        source = os.environ.get("DOOMGENERIC")
        if not source:
            self.skipTest("set DOOMGENERIC to a checkout of doomgeneric to compare the names of texts with its source")
        header = (Path(source) / "doomgeneric" / "d_englsh.h").read_text(encoding="latin-1").replace("\\\n", "")
        found = {}
        for name, words in re.findall(r"^#define\s+(\w+)\s+(.*)$", header, re.MULTILINE):
            words = re.sub(r"\bPRESSKEY\b|\bPRESSYN\b|\bDOSY\b", lambda each: found.get(each[0], '""'), words)
            found[name] = words
        texts = {name: "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', words)).encode().decode("unicode_escape") for name, words in found.items()}
        ours = doom_screens.macros()
        shared = ours.keys() & texts.keys()
        self.assertGreater(len(shared), 200)
        self.assertEqual({name: ours[name] for name in shared}, {name: texts[name] for name in shared})

    def test_texts_and_names(self):
        patch = embed_wad.patch_of(
            Wad(build_wad([("PLAYPAL", b"")]), "none"),
            [((SIGNATURE + "Text 8 5\nSTFST%d%dFACE%\n\nText 4 4\nSHOTGUNS\n\n[STRINGS]\nGOTARMOR = Mail.\n").encode(), "file")],
        )
        original = dict(doom_info.MESSAGES)["GOTARMOR"]
        with doom_info.changed(patch):
            self.assertEqual((doom_info.said("SHOT"), doom_info.said(original), doom_info.said("PISG")), ("GUNS", "Mail.", "PISG"))
            self.assertIn("Mail.", doom_info.message_texts())

    def test_cheats_do_not_get_longer(self):
        def typed(line: str) -> dict[str, str]:
            with doom_info.changed(read(line)):
                return dict(doom_screens.cheats(False))

        self.assertEqual(typed("Cheat 0\nGod mode = iddqdxyz\n")["GOD"], "iddqd")
        self.assertEqual(typed("# *allow-long-cheats*\nCheat 0\nGod mode = iddqdxyz\n")["GOD"], "iddqdxyz")
        self.assertEqual(typed("Cheat 0\nLevel Warp = go\n")["CLEV"], "\xff" * 6)


class ToolTests(unittest.TestCase):
    def embedded(self, directory: Path, *options: str) -> tuple[str, str]:
        with contextlib.redirect_stdout(io.StringIO()) as printed, contextlib.redirect_stderr(printed):
            self.assertEqual(embed_wad.main([*options, "--output", str(directory / "assets.slq")]), 0, printed.getvalue())
        return (directory / "assets.slq").read_text(encoding="utf-8"), printed.getvalue()

    def test_where_patches_come_from(self):
        def health(value: int) -> bytes:
            return f"{SIGNATURE}Misc 0\nInitial Health = {value}\nSpeed = 1\n".encode()

        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            game, free, more, file, other = (directory / each for each in ("game.wad", "free.wad", "more.wad", "one.deh", "two.deh"))
            game.write_bytes(game_wad([courtyard()], extra={"DEHACKED": health(1)}))
            free.write_bytes(game_wad([courtyard()], ["E1M1"], True, extra={"DEHACKED": health(2), "FREEDOOM": b""}))
            more.write_bytes(b"PWAD" + build_wad([("DEHACKED", health(3))])[4:])
            file.write_bytes(health(4))
            other.write_bytes(health(5))
            for options, wanted in (
                # That of a game counts only for Freedoom, as in Chocolate Doom, and that of what is added to it always.
                ([game], 100), ([free], 2), ([free, more], 3), ([free, "--deh", file], 4), ([free, "--deh", file, "--deh", other], 5),
                ([free, more, "--deh", file], 3), ([free, more, "--nodeh"], 100), ([free, more, "--nodeh", "--deh", file], 4),
                # In Boom it always counts, and files come last.
                ([game, "--rules", "boom"], 1), ([free, more, "--rules", "boom"], 3), ([free, more, "--deh", file, "--rules", "boom"], 4),
            ):
                with self.subTest(options=[option.name if isinstance(option, Path) else option for option in options]):
                    source, printed = self.embedded(directory, *map(str, options))
                    self.assertIn(f"INITIALHEALTH:={wanted}:!int[32];", source)
                    self.assertEqual("Speed = 1 is not known" in printed, wanted != 100)

    def test_random_patches_are_read_completely(self):
        for seed in range(4):
            self.assertEqual(read(patches.shuffled(seed)).ignored, [])


if __name__ == "__main__":
    unittest.main()
