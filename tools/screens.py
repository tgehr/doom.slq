# SPDX-License-Identifier: GPL-2.0-or-later
"""Tables for what there is around the levels: texts, menus, intermission, demos.

What they contain is in tools/doom_screens.py, except for the demos, which come
from the WAD.
"""

from __future__ import annotations

from dataclasses import dataclass

from tools import doom_info, doom_screens
from tools.level import NONE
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
        ("assetItemKey", i32, [item.key for item in every]),
        ("assetQuitSound", i32, [
            doom_info.SOUND_NUMBER[name] for name in (doom_screens.QUIT_SOUNDS_2 if commercial else doom_screens.QUIT_SOUNDS_1)
        ]),
    ]


def intermission_tables(episode: int, numbers: list[int], picture: dict[str, int]) -> list[Table]:
    """The way from level to level.  ``numbers`` are those of the embedded maps, in their order."""
    every = range(1, len(doom_screens.LEVEL_NAMES[episode]) + 1)
    after, secret = doom_screens.AFTER_LEVEL[episode], doom_screens.SECRET_EXITS[episode]
    endings = [ending.level for ending in doom_screens.ENDINGS[episode]]
    place = {number: index for index, number in enumerate(numbers)}
    pictures = doom_screens.episode_pictures(episode)
    first = 10  # after the names of the levels and the map
    starts = []
    for _, _, count, _, _ in doom_screens.ANIMATIONS.get(episode, ()):
        starts.append(picture[pictures[first]])
        first += count
    animations = [[*each, start] for each, start in zip(doom_screens.ANIMATIONS.get(episode, ()), starts)]
    spots = doom_screens.PLACES.get(episode, ((0, 0),) * 9)
    i32 = "int[32]"
    return [
        # By a map's number: its place among the embedded ones, or the first of
        # those; the numbers of the maps to which its exit and its secret exit lead, 0
        # where the original does not say; and which text comes after it, or -1.
        ("assetMapOfNumber", i32, [place.get(number, 0) for number in (0, *every)]),
        ("assetMapAfter", i32, [0, *(after.get(number, number + 1) for number in every)]),
        ("assetMapAfterSecret", i32, [0, *(secret.get(number, 0) for number in every)]),
        ("assetMapEnding", i32, [-1, *(endings.index(number) if number in endings else -1 for number in every)]),
        ("assetParTime", i32, [0, *doom_screens.PAR_TIMES[episode]]),
        ("assetSpotX", i32, [x for x, _ in spots]),
        ("assetSpotY", i32, [y for _, y in spots]),
        *(
            (f"assetMotion{name}", i32, [each[index] for each in animations] or [0])
            for index, name in enumerate(("Level", "Tics", "Pictures", "X", "Y", "First"))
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


@dataclass(frozen=True)
class Demo:
    map: int  # among the embedded maps, or -1 if it cannot be played
    skill: int  # 1 to 5
    commands: list[int]  # per tic: forward, side, turn and buttons, a byte each


def read_demo(data: bytes, episode: int, numbers: list[int]) -> Demo:
    """A demo of version 1.9 for one player, on one of the embedded maps."""
    if len(data) < 14 or data[0] != 109 or any(data[4:9]) or data[9] != 1 or any(data[10:13]):
        return Demo(-1, 0, [])
    if data[2] != episode or data[3] not in numbers:
        return Demo(-1, 0, [])
    commands = []
    position = 13
    while position + 4 <= len(data) and data[position] != 0x80:
        commands.append(int.from_bytes(data[position:position + 4], "little"))
        position += 4
    return Demo(numbers.index(data[3]), min(data[1], 4) + 1, commands)


def demo_tables(wad: Wad, episode: int, numbers: list[int]) -> tuple[list[Table], list[Demo]]:
    lumps = {lump.name: lump for lump in wad.lumps}
    demos = [
        read_demo(wad.bytes(lumps[name]) if name in lumps else b"", episode, numbers)
        for name in (f"DEMO{number}" for number in range(1, 5))
    ]
    i32 = "int[32]"
    return [
        ("assetDemoMap", i32, [demo.map for demo in demos]),
        ("assetDemoSkill", i32, [demo.skill for demo in demos]),
        ("assetDemoFirst", i32, starts([len(demo.commands) for demo in demos])),
        ("assetDemoTics", i32, [len(demo.commands) for demo in demos]),
        ("assetDemoCommands", "uint[32]", [command for demo in demos for command in demo.commands] or [0]),
    ], demos


def constants(episode: int) -> list[tuple[str, int]]:
    """The numbers of texts, menus and what their items do."""
    first = len(doom_info.MESSAGES)
    return [
        *((f"TEXT_{name}", first + number) for number, (name, _) in enumerate(doom_screens.texts(episode))),
        *((f"MENU_{menu.name}", number) for number, menu in enumerate(doom_screens.menus())),
        *((f"DO_{name.upper()}", number) for number, name in enumerate(doom_screens.ITEM_ACTIONS) if name),
    ]
