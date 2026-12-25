# SPDX-License-Identifier: GPL-2.0-or-later
"""Tables for what there is around the levels: texts, menus, intermission, demos.

What they contain is in tools/doom_screens.py, except for the demos, which come
from the WAD.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from tools import doom_info, doom_screens, music
from tools.tables import Table, starts
from tools.wad import Wad


def text_tables(texts: list[str]) -> list[Table]:
    """The lines of all texts one after the other, in places of the font."""
    lines = [[doom_screens.encoded(line) for line in text.split("\n")] for text in texts]
    every = [line for each in lines for line in each]
    return [
        ("assetText", "uint[8]", [code for line in every for code in line]),
        ("assetLineFirst", "int[32]", starts([len(line) for line in every])),
        ("assetLineLength", "int[32]", [len(line) for line in every]),
        ("assetTextLine", "int[32]", starts([len(each) for each in lines])),
        ("assetTextLines", "int[32]", [len(each) for each in lines]),
    ]


def menu_tables(picture: dict[str, int], menus: tuple[doom_screens.Menu, ...], commercial: bool) -> list[Table]:
    every = [item for menu in menus for item in menu.items]
    names = [menu.name for menu in menus]
    i32 = "int[32]"
    return [
        ("assetMenuFirst", i32, starts([len(menu.items) for menu in menus])),
        ("assetMenuItems", i32, [len(menu.items) for menu in menus]),
        ("assetMenuPrevious", i32, [names.index(menu.previous) if menu.previous else -1 for menu in menus]),
        ("assetMenuX", i32, [menu.x for menu in menus]),
        ("assetMenuY", i32, [menu.y for menu in menus]),
        ("assetMenuStart", i32, [menu.start for menu in menus]),
        ("assetItemPicture", i32, [picture[item.picture] if item.picture else -1 for item in every]),
        ("assetItemAction", i32, [doom_screens.ITEM_ACTIONS.index(item.action) for item in every]),
        ("assetItemSlider", i32, [int(item.slider) for item in every]),
        ("assetItemKey", i32, [ord(item.key) if item.key else 0 for item in every]),
        ("assetQuitSound", i32, [
            doom_info.SOUND_NUMBER[name] for name in (doom_screens.QUIT_SOUNDS_2 if commercial else doom_screens.QUIT_SOUNDS_1)
        ]),
    ]


def cheat_tables(commercial: bool) -> list[Table]:
    every = [text for _, text in doom_screens.cheats(commercial)]
    return [
        ("assetCheatText", "uint[8]", [ord(character) for text in every for character in text]),
        ("assetCheatFirst", "int[32]", starts([len(text) for text in every])),
        ("assetCheatLength", "int[32]", [len(text) for text in every]),
    ]


def way_tables(places: Sequence[tuple[int, int]], picture: dict[str, int], retail: bool) -> list[Table]:
    """The way from level to level.  ``places`` are episode and number of the embedded maps, in their order."""
    embedded = sorted({episode for episode, _ in places})
    commercial = doom_screens.DOOM_2 in embedded
    every = doom_screens.every_level(commercial)
    endings = [(episode, ending.level) for episode in embedded for ending in doom_screens.ENDINGS[episode]]

    def map_of(place: tuple[int, int]) -> int:
        """The number of a map, or if it is not there, of the first one of its episode, or of all."""
        others = [number for number, other in enumerate(places) if other[0] == place[0]]
        return places.index(place) if place in places else (others or [0])[0]

    def by_level(values: Sequence[int], nothing: int = 0) -> list[int]:
        """Levels are counted from 1 on."""
        return [nothing, *values]

    def by_episode(value, nothing: int = 0) -> list[int]:
        """For the episodes from 1 to 4, and for Doom II in front of them."""
        return [value(episode) if episode in embedded else nothing for episode in range(5)]

    motions = []
    for episode in embedded:
        names = iter(doom_screens.episode_pictures(episode)[10:])  # after the names of the levels and the map
        for after, tics, count, x, y in doom_screens.ANIMATIONS.get(episode, ()):
            first = [picture[next(names)] for _ in range(count)][0]
            motions.append((episode, 0 if after < 0 else doom_screens.level_of(episode, after + 1), tics, count, x, y, first))
    spots = [doom_screens.PLACES[episode][number - 1] if episode in doom_screens.PLACES else (0, 0) for episode, number in every]
    i32 = "int[32]"
    return [
        # The embedded map for a level; the levels to which its exit and its secret exit
        # lead, 0 where the original does not say; and which text comes after it, or -1.
        ("assetLevelMap", i32, by_level([map_of(place) for place in every])),
        ("assetLevelAfter", i32, by_level([
            doom_screens.level_of(episode, doom_screens.AFTER_LEVEL[episode].get(number, number + 1)) for episode, number in every
        ])),
        ("assetLevelAfterSecret", i32, by_level([
            doom_screens.level_of(episode, secret) if (secret := doom_screens.SECRET_EXITS[episode].get(number)) else 0
            for episode, number in every
        ])),
        ("assetLevelEnding", i32, by_level([endings.index(place) if place in endings else -1 for place in every], -1)),
        ("assetLevelSong", i32, by_level(music.level_songs(commercial))),
        ("assetLevelPar", i32, by_level([doom_info.PARS.get(place, doom_screens.PAR_TIMES[place[0]][place[1] - 1]) for place in every])),
        # The picture with its name, and where it is on the map between the levels.
        ("assetLevelPicture", i32, by_level([
            picture[doom_screens.episode_pictures(episode)[number - 1]] if episode in embedded else 0 for episode, number in every
        ])),
        ("assetLevelX", i32, by_level([x for x, _ in spots])),
        ("assetLevelY", i32, by_level([y for _, y in spots])),
        # The map that an episode starts with, or -1 if it is not there; what is behind the
        # numbers between its levels, and which pictures move on it; and what comes after
        # the text at the end, or is behind the cast of Doom II.
        ("assetEpisodeMap", i32, by_episode(lambda episode: map_of((episode, 1)), -1)),
        ("assetEpisodePicture", i32, by_episode(lambda episode: picture[doom_screens.between_picture(episode)])),
        ("assetEpisodeMotions", i32, by_episode(lambda episode: len(doom_screens.ANIMATIONS.get(episode, ())))),
        ("assetEpisodeMotionFirst", i32, by_episode(lambda episode: sum(motion[0] < episode for motion in motions))),
        ("assetEpisodeEnding", i32, by_episode(lambda episode: picture[doom_screens.last_picture(episode, retail)])),
        # Those that move: the level that has to be next, or 0 if any can be; tics for each
        # picture, how many there are, where, and the first one.
        *(
            (f"assetMotion{name}", i32, [motion[index] for motion in motions] or [0])
            for index, name in enumerate(("Level", "Tics", "Pictures", "X", "Y", "First"), 1)
        ),
    ]


def cast_tables() -> list[Table]:
    """Who is shown at the end of Doom II, and the sounds of their attacks."""
    i32 = "int[32]"
    return [
        ("assetCastType", i32, [doom_info.TYPE_NUMBER[kind] for _, kind in doom_screens.CAST]),
        ("assetCastState", i32, [doom_info.STATE_NUMBER[state] for state in doom_screens.CAST_SOUNDS]),
        ("assetCastSound", i32, [doom_info.SOUND_NUMBER[sound] for sound in doom_screens.CAST_SOUNDS.values()]),
    ]


BOOM_DEMO = b"\xca\x1dBoom\xe6\0"  # version 202, a signature, and not in the way of the original


@dataclass(frozen=True)
class Demo:
    map: int  # among the embedded maps, or -1 if it cannot be played
    skill: int  # 1 to 5
    commands: list[int]  # of each player for every tic: forward, side, turn and buttons, a byte each
    # A bit for each player, then the number of the one through whose eyes one looks, from bit 6
    # on the kind of deathmatch, and from bit 8 on the options as src/world.slq has them.
    who: int = 1
    # In Boom, what its random numbers follow from, and whether they depend on the time and on what they are for.
    seed: int = 0
    insured: bool = False

    def players(self) -> int:
        return (self.who & 15).bit_count()


def read_demo(data: bytes, places: Sequence[tuple[int, int]], players: int = 1, boom: bool = False) -> Demo:
    """A demo of version 1.9, or by the rules of ``boom`` one of Boom 2.02, for at most so many players, on one of the embedded maps.

    With the rules of the other one it would soon show something else.
    """
    none = Demo(-1, 0, [])
    seed, insured = 0, False
    if boom:
        if len(data) < 110 or data[:8] != BOOM_DEMO:
            return none
        skill, episode, number, against, console = data[8:13]
        remember, friction, recoil, pushers, _, _, *rules, insured = data[13:23]
        if not (remember and friction and pushers) or recoil:
            return none  # options that are not there
        seed = int.from_bytes(data[23:27], "big", signed=True)
        here, position = data[77:109], 109
    else:
        if len(data) < 14 or data[0] != 109:
            return none
        skill, episode, number, against, *rules, console = data[1:9]
        here, position = data[9:13], 13
    present = [player for player, there in enumerate(here) if there]
    if 0 not in present or present[-1] >= players or console not in present or against > 2 or against and len(present) == 1:
        return none
    # Demos of Doom II call it the first episode.
    place = (doom_screens.DOOM_2 if episode == 1 and (doom_screens.DOOM_2, number) in places else episode, number)
    if place not in places:
        return none
    commands = []
    while position + 4 <= len(data) and data[position] != 0x80:
        commands.append(int.from_bytes(data[position:position + 4], "little"))
        position += 4
    del commands[len(commands) // len(present) * len(present):]
    options = sum(bool(value) << number for number, value in enumerate(rules))  # respawn, fast, no monsters
    who = sum(1 << player for player in present) | console << 4 | against << 6 | options << 8
    return Demo(places.index(place), min(skill, 4) + 1, commands, who, seed, bool(insured))


def demo_tables(wad: Wad, places: Sequence[tuple[int, int]], players: int = 1, boom: bool = False) -> tuple[list[Table], list[Demo]]:
    lumps = {lump.name: lump for lump in wad.lumps}
    demos = [
        read_demo(wad.bytes(lumps[name]) if name in lumps else b"", places, players, boom)
        for name in (doom_info.said(f"demo{number}").upper() for number in range(1, 5))
    ]
    i32 = "int[32]"
    return [
        ("assetDemoMap", i32, [demo.map for demo in demos]),
        ("assetDemoSkill", i32, [demo.skill for demo in demos]),
        ("assetDemoPlayers", i32, [demo.who for demo in demos]),
        ("assetDemoSeed", i32, [demo.seed for demo in demos]),
        ("assetDemoInsured", i32, [int(demo.insured) for demo in demos]),
        ("assetDemoFirst", i32, starts([len(demo.commands) for demo in demos])),
        ("assetDemoLength", i32, [len(demo.commands) for demo in demos]),
        ("assetDemoCommands", "uint[32]", [command for demo in demos for command in demo.commands] or [0]),
    ], demos


def constants(episodes: Sequence[int]) -> list[tuple[str, int]]:
    """The numbers of texts, menus and what their items do, and of the cheats."""
    first = len(doom_info.MESSAGES)
    return [
        *((f"TEXT_{name}", first + number) for number, (name, _) in enumerate(doom_screens.texts(episodes))),
        *((f"MENU_{menu.name}", number) for number, menu in enumerate(doom_screens.menus())),
        *((f"DO_{name.upper()}", number) for number, name in enumerate(doom_screens.ITEM_ACTIONS) if name),
        *((f"CHEAT_{name}", number) for number, (name, _) in enumerate(doom_screens.cheats(False))),
    ]
