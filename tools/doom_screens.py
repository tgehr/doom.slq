# SPDX-License-Identifier: GPL-2.0-or-later
"""Artwork and texts in front of the view and between the levels, and the menus.

Names, places and texts follow st_stuff.c, hu_stuff.c, am_map.c, m_menu.c,
wi_stuff.c, f_finale.c, d_main.c, dstrings.c and d_englsh.h of the Doom source as
distributed with doomgeneric (Copyright (C) 1993-1996 id Software, Inc.;
Copyright (C) 2005-2014 Simon Howard).  The texts are those of the source; WADs
have none.
"""

from __future__ import annotations

from dataclasses import dataclass, replace


def _faces() -> list[str]:
    """The player's face: for five degrees of health what it can look like, then two more."""
    found = []
    for pain in range(5):
        found += [f"STFST{pain}{look}" for look in range(3)]
        found += [f"STFTR{pain}0", f"STFTL{pain}0", f"STFOUCH{pain}", f"STFEVL{pain}", f"STFKILL{pain}"]
    return found + ["STFGOD0", "STFDEAD0"]


# The font has the characters from "!" to "_".
FONT_FIRST, FONT_LAST = ord("!"), ord("_")
STATUS_BAR = [
    "STBAR", "STARMS", "STTMINUS", "STTPRCNT", *(f"STTNUM{digit}" for digit in range(10)),
    *(f"STYSNUM{digit}" for digit in range(10)), *(f"STGNUM{digit}" for digit in range(2, 8)),
    *(f"STKEYS{key}" for key in range(6)), *_faces(),
]
FONT = [f"STCFN{code:03d}" for code in range(FONT_FIRST, FONT_LAST + 1)]
AUTOMAP = [f"AMMNUM{digit}" for digit in range(10)]
# Around a view that does not fill its place.
BORDER = [f"BRDR_{side}" for side in ("TL", "T", "TR", "L", "R", "BL", "B", "BR")]
MENU = """M_DOOM M_NGAME M_OPTION M_LOADG M_SAVEG M_RDTHIS M_QUITG M_EPISOD M_EPI1 M_EPI2 M_EPI3 M_EPI4 M_NEWG M_SKILL
M_JKILL M_ROUGH M_HURT M_ULTRA M_NMARE M_OPTTTL M_ENDGAM M_MESSG M_DETAIL M_SCRNSZ M_MSENS M_SVOL M_GDHIGH M_GDLOW
M_MSGOFF M_MSGON M_SFXVOL M_MUSVOL M_LSLEFT M_LSCNTR M_LSRGHT M_THERML M_THERMM M_THERMR M_THERMO M_SKULL1 M_SKULL2
M_PAUSE""".split()
# Whole screens, whatever the episode.
PAGES = ["TITLEPIC", "CREDIT", "HELP1", "HELP2"]
BETWEEN_LEVELS = [
    "WIURH0", "WIURH1", "WISPLAT", "WIMINUS", *(f"WINUM{digit}" for digit in range(10)),
    "WIPCNT", "WIF", "WIENTER", "WIOSTK", "WISCRT2", "WIOSTI", "WICOLON", "WITIME", "WISUCKS", "WIPAR",
]

# The animated pictures of the intermission maps: for each episode when they
# move ("always", or the number of the next level when they belong to one), tics
# per picture, pictures, and the place.
ANIMATIONS = {
    1: [(-1, 11, 3, x, y) for x, y in (
        (224, 104), (184, 160), (112, 136), (72, 112), (88, 96), (64, 48), (192, 40), (136, 16), (80, 16), (64, 24),
    )],
    2: [*((level, 11, 1, 128, 136) for level in range(1, 8)), (8, 11, 3, 192, 144), (8, 11, 1, 128, 136)],
    3: [
        (-1, 11, 3, 104, 168), (-1, 11, 3, 40, 136), (-1, 11, 3, 160, 96), (-1, 11, 3, 104, 80), (-1, 11, 3, 120, 32),
        (-1, 8, 3, 40, 0),
    ],
}
# Where the levels are on those maps.
PLACES = {
    1: ((185, 164), (148, 143), (69, 122), (209, 102), (116, 89), (166, 55), (71, 56), (135, 29), (71, 24)),
    2: ((254, 25), (97, 50), (188, 64), (128, 78), (214, 92), (133, 130), (208, 136), (148, 140), (235, 158)),
    3: ((156, 168), (48, 154), (174, 95), (265, 75), (130, 48), (279, 23), (198, 48), (140, 25), (281, 136)),
}
# The times to beat, in seconds; those of the fourth episode are Doom II's.
PAR_TIMES = {
    1: (30, 75, 120, 90, 165, 180, 180, 30, 165), 2: (90, 90, 90, 120, 90, 360, 240, 30, 170),
    3: (90, 45, 90, 150, 90, 90, 165, 30, 135), 4: (90, 120, 120, 90, 150, 120, 120, 270, 90),
}
AFTER_SECRET_LEVEL = {1: 4, 2: 6, 3: 7, 4: 3}
# What the text at the end of an episode is written on, and what follows it.
ENDINGS = {1: ("FLOOR4_8", "HELP2"), 2: ("SFLR6_1", "VICTORY2"), 3: ("MFLR8_4", "PFUB2"), 4: ("MFLR8_3", "ENDPIC")}
BORDER_FLAT = "FLOOR7_2"


def episode_pictures(episode: int) -> list[str]:
    """Pictures that only one episode shows: its map, level names, and its end."""
    found = [f"WILV{episode - 1}{level}" for level in range(9)]
    found.append(f"WIMAP{episode - 1}" if episode < 4 else "INTERPIC")
    for number, (_, _, pictures, _, _) in enumerate(ANIMATIONS.get(episode, ())):
        # The last one of the second episode is the fifth again.
        found += [f"WIA{episode - 1}{4 if (episode, number) == (2, 8) else number:02d}{picture:02d}" for picture in range(pictures)]
    if episode == 3:
        found += ["PFUB2", "PFUB1", *(f"END{stage}" for stage in range(7))]
    elif episode > 1:
        found.append(ENDINGS[episode][1])
    return found


def pictures(episode: int) -> list[str]:
    """Every picture that a game with this episode can show, once each."""
    return list(dict.fromkeys([
        *STATUS_BAR, *FONT, *AUTOMAP, *BORDER, *MENU, *PAGES, *BETWEEN_LEVELS, *episode_pictures(episode),
    ]))


# --- Texts.
SPACE, NEWLINE = 255, 254

_LEVELS = """E1M1: Hangar|E1M2: Nuclear Plant|E1M3: Toxin Refinery|E1M4: Command Control|E1M5: Phobos Lab
E1M6: Central Processing|E1M7: Computer Station|E1M8: Phobos Anomaly|E1M9: Military Base
E2M1: Deimos Anomaly|E2M2: Containment Area|E2M3: Refinery|E2M4: Deimos Lab|E2M5: Command Center
E2M6: Halls of the Damned|E2M7: Spawning Vats|E2M8: Tower of Babel|E2M9: Fortress of Mystery
E3M1: Hell Keep|E3M2: Slough of Despair|E3M3: Pandemonium|E3M4: House of Pain|E3M5: Unholy Cathedral
E3M6: Mt. Erebus|E3M7: Limbo|E3M8: Dis|E3M9: Warrens
E4M1: Hell Beneath|E4M2: Perfect Hatred|E4M3: Sever The Wicked|E4M4: Unruly Evil|E4M5: They Will Repent
E4M6: Against Thee Wickedly|E4M7: And Hell Followed|E4M8: Unto The Cruel|E4M9: Fear"""
LEVEL_NAMES = {name[:4]: name for line in _LEVELS.splitlines() for name in line.split("|")}

_LEAVE = "\n\n(press y to quit to dos.)"
_KEY, _YES = "\n\npress a key.", "\n\npress y or n."
_QUIT = (
    "are you sure you want to\nquit this great game?", "please don't leave, there's more\ndemons to toast!",
    "let's beat it -- this is turning\ninto a bloodbath!", "i wouldn't leave if i were you.\ndos is much worse.",
    "you're trying to say you like dos\nbetter than me, right?", "don't leave yet -- there's a\ndemon around that corner!",
    "ya know, next time you come in here\ni'm gonna toast ya.", "go ahead and leave. see if i care.",
)
ENDING_TEXTS = {
    1: """Once you beat the big badasses and
clean out the moon base you're supposed
to win, aren't you? Aren't you? Where's
your fat reward and ticket home? What
the hell is this? It's not supposed to
end this way!

It stinks like rotten meat, but looks
like the lost Deimos base.  Looks like
you're stuck on The Shores of Hell.
The only way out is through.

To continue the DOOM experience, play
The Shores of Hell and its amazing
sequel, Inferno!
""",
    2: """You've done it! The hideous cyber-
demon lord that ruled the lost Deimos
moon base has been slain and you
are triumphant! But ... where are
you? You clamber to the edge of the
moon and look down to see the awful
truth.

Deimos floats above Hell itself!
You've never heard of anyone escaping
from Hell, but you'll make the bastards
sorry they ever heard of you! Quickly,
you rappel down to  the surface of
Hell.

Now, it's on to the final chapter of
DOOM! -- Inferno.""",
    3: """The loathsome spiderdemon that
masterminded the invasion of the moon
bases and caused so much death has had
its ass kicked for all time.

A hidden doorway opens and you enter.
You've proven too tough for Hell to
contain, and now Hell at last plays
fair -- for you emerge from the door
to see the green fields of Earth!
Home at last.

You wonder what's been happening on
Earth while you were battling evil
unleashed. It's good that no Hell-
spawn could have come through that
door with you ...""",
    4: """the spider mastermind must have sent forth
its legions of hellspawn before your
final confrontation with that terrible
beast from hell.  but you stepped forward
and brought forth eternal damnation and
suffering upon the horde as a true hero
would in the face of something so evil.

besides, someone was gonna pay for what
happened to daisy, your pet rabbit.

but now, you see spread before you more
potential pain and gibbitude as a nation
of demons run amok among our cities.

next stop, hell on earth!""",
}


def texts(episode: int) -> list[tuple[str, str]]:
    """Name and text of everything that is written on the screen, except the messages of tools/doom_info.py."""
    return [
        *((f"LEVEL{number}", LEVEL_NAMES[f"E{episode}M{number}"]) for number in range(1, 10)),
        ("NIGHTMARE", "are you sure? this skill level\nisn't even remotely fair." + _YES),
        ("SHAREWARE", "this is the shareware version of doom.\n\nyou need to order the entire trilogy." + _KEY),
        # The original has no such text: it has all episodes, or is shareware.
        ("NOTHERE", "this episode is not built in." + _KEY),
        ("ENDGAME", "are you sure you want to end the game?" + _YES),
        ("NOGAME", "you can't save if you aren't playing!" + _KEY),
        ("EMPTY", "empty slot"),
        *((f"QUIT{number}", text + _LEAVE) for number, text in enumerate(_QUIT)),
        ("ENDING", ENDING_TEXTS[episode]),
    ]


def encoded(line: str) -> list[int]:
    """A line as places in the font; everything that the font lacks is a space."""
    return [
        ord(character) - FONT_FIRST if FONT_FIRST <= ord(character) <= FONT_LAST else SPACE for character in line.upper()
    ]


# --- Menus.
@dataclass(frozen=True)
class Item:
    picture: str = ""  # nothing is drawn for ""
    action: str = ""  # what happens when it is chosen
    slider: bool = False  # left and right change something
    key: int = -1  # the number key that goes there, or 0 for one that the pause key goes to


@dataclass(frozen=True)
class Menu:
    name: str
    x: int
    y: int
    items: tuple[Item, ...]
    previous: str = ""
    start: int = 0  # the item that is chosen first


_MENUS = (
    Menu("MAIN", 97, 64, (
        Item("M_NGAME", "newgame"), Item("M_OPTION", "options"), Item("M_LOADG", "loadgame"), Item("M_SAVEG", "savegame"),
        Item("M_RDTHIS", "readthis"), Item("M_QUITG", "quit"),
    )),
    Menu("EPISODES", 48, 63, tuple(Item(f"M_EPI{number}", "episode") for number in range(1, 5)), "MAIN"),
    Menu("SKILLS", 48, 63, tuple(
        Item(picture, "skill") for picture in ("M_JKILL", "M_ROUGH", "M_HURT", "M_ULTRA", "M_NMARE")
    ), "EPISODES", 2),
    Menu("OPTIONS", 60, 37, (
        Item("M_ENDGAM", "endgame"), Item("M_MESSG", "messages"), Item("M_DETAIL", "detail"),
        Item("M_SCRNSZ", "size", True), Item(key=0), Item("M_MSENS", "mouse", True), Item(key=0), Item("M_SVOL", "sound"),
    ), "MAIN"),
    Menu("READ1", 280, 185, (Item("", "read2", key=0),), "MAIN"),
    Menu("READ2", 330, 175, (Item("", "readdone", key=0),), "READ1"),
    Menu("SOUND", 80, 64, (
        Item("M_SFXVOL", "soundvolume", True), Item(key=0), Item("M_MUSVOL", "musicvolume", True), Item(key=0),
    ), "OPTIONS"),
    Menu("LOAD", 80, 54, tuple(Item("", "load", key=slot) for slot in range(1, 7)), "MAIN"),
    Menu("SAVE", 80, 54, tuple(Item("", "save", key=slot) for slot in range(1, 7)), "MAIN"),
)
ITEM_ACTIONS = ("", *dict.fromkeys(item.action for menu in _MENUS for item in menu.items if item.action))


def menus(ultimate: bool) -> tuple[Menu, ...]:
    """The menus, which are not quite the same in The Ultimate Doom: it has a fourth episode and one page of help."""
    if ultimate:
        return tuple(replace(menu, x=330, y=175) if menu.name == "READ1" else menu for menu in _MENUS)
    return tuple(replace(menu, items=tuple(item for item in menu.items if item.picture != "M_EPI4")) for menu in _MENUS)
