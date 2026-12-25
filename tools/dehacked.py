# SPDX-License-Identifier: GPL-2.0-or-later
"""Patches for DeHackEd, a program that changes tables, numbers and texts in that of the original.

How such a file is read, and what its names stand for, follows deh_main.c, deh_io.c,
deh_text.c and the files deh_*.c for Doom of Chocolate Doom (Copyright (C) 2005-2014
Simon Howard).  As there, a section [STRINGS] in the format BEX, which comes from Boom,
says by their names what texts are to be.  From Boom there are also sections [CODEPTR]
and [PARS], and names for the bits of a thing.

``read`` collects what one or more files change, and tools/doom_info.py has the tables
with that.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import re
from typing import Callable

SIGNATURES = ("Patch File for DeHackEd v2.3", "Patch File for DeHackEd v3.0")

# The names of the fields, and what they are called in tools/doom_info.py; "" is for those that
# do not matter to the game, or that no other program than DeHackEd itself knows.
FRAME = {
    "sprite number": "sprite", "sprite subnumber": "frame", "duration": "tics", "next frame": "next", "unknown 1": "misc1", "unknown 2": "misc2",
    "codep frame": "",
}
THING = {
    "id #": "ednum", "initial frame": "spawn", "hit points": "health", "first moving frame": "see", "alert sound": "see_sound",
    "reaction time": "reaction", "attack sound": "attack_sound", "injury frame": "pain", "pain chance": "pain_chance", "pain sound": "pain_sound",
    "close attack frame": "melee", "far attack frame": "missile", "death frame": "death", "exploding frame": "gib", "death sound": "death_sound",
    "speed": "speed", "width": "radius", "height": "height", "mass": "mass", "missile damage": "damage", "action sound": "active_sound",
    "bits": "flags", "respawn frame": "raised",
}
WEAPON = {
    "ammo type": "ammo", "deselect frame": "up", "select frame": "down", "bobbing frame": "ready", "shooting frame": "attack", "firing frame": "flash",
}
SOUND = {"value": "priority", **dict.fromkeys(("offset", "zero/one", "zero 1", "zero 2", "zero 3", "zero 4", "neg. one 1", "neg. one 2"), "")}
AMMO = {"per ammo": "clip", "max ammo": "most"}
# The last frame is one more than DeHackEd has room for, so what it writes there hits the first weapon.
OVERFLOW = {"duration": "ammo", "codep frame": "up", "next frame": "down", "unknown 1": "ready", "unknown 2": "attack"}
LAST_FRAME = 966

MISC = {
    "initial health": 100, "initial bullets": 50, "max health": 200, "max armor": 200, "green armor class": 1, "blue armor class": 2,
    "max soulsphere": 200, "soulsphere health": 100, "megasphere health": 200, "god mode health": 100, "idfa armor": 200, "idfa armor class": 2,
    "idkfa armor": 200, "idkfa armor class": 2, "bfg cells/shot": 40, "monsters infight": 0,
}
CHEATS = {
    "change music": "MUS", "chainsaw": "CHOPPERS", "god mode": "GOD", "ammo & keys": "KFA", "ammo": "FA", "no clipping 1": "NOCLIP1",
    "no clipping 2": "NOCLIP2", "invincibility": "POWER0", "berserk": "POWER1", "invisibility": "POWER2", "radiation suit": "POWER3",
    "auto-map": "POWER4", "lite-amp goggles": "POWER5", "behold menu": "BEHOLD", "level warp": "CLEV", "player position": "MYPOS", "map cheat": "AMAP",
}
BITS = {
    name: 1 << bit for bit, name in enumerate(
        """special solid shootable nosector noblockmap ambush justhit justattacked spawnceiling nogravity dropoff pickup noclip slide float teleport
        missile dropped shadow noblood corpse infloat countkill countitem skullfly notdmatch translation1 translation2 unused2 unused3 friend translucent""".split()
    )
} | {"translation": 1 << 26, "unused1": 1 << 27, "unused4": 1 << 31}  # which is what Boom makes of these


@dataclass
class Patch:
    """What there is to be changed: by the number of a frame, a thing and so on, its fields by their names here."""

    frames: dict[int, dict[str, int]] = field(default_factory=lambda: defaultdict(dict))
    pointers: dict[int, int | str] = field(default_factory=dict)  # frames, and those whose actions they get, or its name
    things: dict[int, dict[str, int]] = field(default_factory=lambda: defaultdict(dict))
    weapons: dict[int, dict[str, int]] = field(default_factory=lambda: defaultdict(dict))
    ammo: dict[int, dict[str, int]] = field(default_factory=lambda: defaultdict(dict))
    sounds: dict[int, dict[str, int]] = field(default_factory=lambda: defaultdict(dict))
    misc: dict[str, int] = field(default_factory=dict)
    strings: dict[str, str] = field(default_factory=dict)  # by what the original has
    names: dict[str, str] = field(default_factory=dict)  # what the original has, by the names of BEX
    cheats: dict[str, str] = field(default_factory=dict)
    pars: dict[tuple[int, int], int] = field(default_factory=dict)  # seconds, by episode (0 in Doom II) and map
    ignored: list[str] = field(default_factory=list)  # what means nothing here


def wrapped(number: int) -> int:
    """What is left of a number in 32 bits."""
    return (number + (1 << 31) & 0xFFFFFFFF) - (1 << 31)


def _number(text: str) -> int:
    """As atoi does it: whatever follows the digits does not matter, and without any it is 0."""
    found = re.match(r"\s*([-+]?\d+)", text)
    return wrapped(int(found[1])) if found else 0


def _bits(text: str) -> int:
    """A number, or names with something between them."""
    if re.match(r"\s*[-+]?\d", text):
        return _number(text)
    return wrapped(sum({BITS.get(name, 0) for name in re.findall(r"[a-z]\w*", text.lower())}))


class _Text:
    """The characters of a file, in which a line ends with LF or CR LF."""

    def __init__(self, data: bytes) -> None:
        self.text = data.decode("latin-1").replace("\r\n", "\n")
        self.place = 0
        self.number = 0

    def take(self, count: int) -> str:
        found = self.text[self.place:self.place + count]
        self.place += count
        self.number += found.count("\n")
        return found

    def line(self, extended: bool = False) -> str | None:
        """The next one, or in the section [STRINGS] as many as belong together, or nothing at the end."""
        if self.place >= len(self.text):
            return None
        end = self.text.find("\n", self.place)
        found = self.take((len(self.text) if end < 0 else end + 1) - self.place)
        if not extended:
            return found.rstrip("\n").replace("\0", "")
        while found.endswith("\\\n"):
            found = found[:-2] + self.line_start()
        return re.sub(r"\\(.)", lambda found: "\n" if found[1] == "n" else found[1], found.rstrip("\n")).replace("\0", "")

    def line_start(self) -> str:
        """The next line without the blanks before it."""
        end = self.text.find("\n", self.place)
        return self.take((len(self.text) if end < 0 else end + 1) - self.place).lstrip(" \t\r\v\f")


def _assignment(line: str) -> tuple[str, str] | None:
    name, equals, value = line.partition("=")
    return (name.strip(), value.strip()) if equals else None


def read(data: bytes, patch: Patch, source: str) -> None:
    """Add what a file changes to ``patch``; ``source`` is where it comes from, for the notes about what is ignored."""
    from tools import doom_info  # which needs this module, too

    text = _Text(data)
    actions = {name.lower() for name in doom_info.ACTIONS if name} | {"null"}
    long_cheats = False  # a comment can say so; as a rule they cannot be longer than those that they replace

    def note(what: str) -> None:
        patch.ignored.append(f"{source}, line {text.number}: {what}")

    def fields(kind: str, names: dict[str, str], into: dict[int, dict[str, int]], count: int, first: int = 0) -> Callable:
        """A section that starts with a number and says what the fields of one entry are."""
        def start(line: str) -> Callable[[str], None] | None:
            found = re.match(rf"{kind}\s+([-+]?\d+)", line, re.IGNORECASE)
            number = int(found[1]) - first if found else -1
            if not 0 <= number < count:
                note(f"there is no such {kind.lower()}")
                return None

            def each(line: str) -> None:
                name, value = _assignment(line) or ("", "")
                if kind == "Frame" and number == LAST_FRAME:
                    if name.lower() in OVERFLOW:
                        patch.weapons[0][OVERFLOW[name.lower()]] = _number(value)
                    return
                if name.lower() not in names:
                    note(f"{name or line} is not known")
                elif names[name.lower()]:
                    into[number][names[name.lower()]] = (_bits if name.lower() == "bits" else _number)(value)
            return each
        return start

    def pointer(line: str) -> Callable[[str], None] | None:
        found = re.match(r"Pointer\s+[-+]?\d+\s*\(\s*\S+\s+([-+]?\d+)", line, re.IGNORECASE)
        number = int(found[1]) if found else -1
        if not 0 <= number <= LAST_FRAME:
            note("there is no such frame")
            return None

        def each(line: str) -> None:
            name, value = _assignment(line) or ("", "")
            if name.lower() != "codep frame" or not 0 <= _number(value) <= LAST_FRAME:
                note(f"{line} is not known")
            else:
                patch.pointers[number] = _number(value)
        return each

    def misc(line: str) -> None:
        name, value = _assignment(line) or ("", "")
        number = _number(value)
        if name.lower() == "monsters infight":
            number = {202: 0, 221: 1}.get(number, -1)
        if name.lower() not in MISC or number < 0 and name.lower() == "monsters infight":
            note(f"{line} is not known")
        else:
            patch.misc[name.lower()] = number

    def cheat(line: str) -> None:
        name, value = _assignment(line) or ("", "")
        if name.lower() not in CHEATS:
            note(f"{name or line} is not known")
        else:
            patch.cheats[CHEATS[name.lower()]] = ("*" if long_cheats else "") + value.partition("\xff")[0]

    def words(line: str) -> Callable[[str], None]:
        found = re.match(r"Text\s+(\d+)\s+(\d+)", line, re.IGNORECASE)
        if found:
            original = text.take(int(found[1]))
            patch.strings[original] = text.take(int(found[2]))
        return lambda line: None

    def named(line: str) -> None:
        name, value = _assignment(line) or ("", "")
        if name in patch.names:  # those of other programs do not matter
            patch.strings[patch.names[name]] = value

    def action(line: str) -> None:
        found = re.match(r"FRAME\s+(\d+)\s*=\s*(\w+)", line.strip(), re.IGNORECASE)
        if found and int(found[1]) <= LAST_FRAME and found[2].lower().removeprefix("a_") in actions:
            patch.pointers[int(found[1])] = found[2]
        else:
            note(f"{line} is not known")

    def par(line: str) -> None:
        found = [int(word) for word in re.findall(r"\d+", line)]
        if len(found) in (2, 3):
            patch.pars[(0, *found[:-1])[-2:]] = found[-1]

    sections: dict[str, Callable[[str], Callable[[str], None] | None]] = {
        "thing": fields("Thing", THING, patch.things, 137, 1), "frame": fields("Frame", FRAME, patch.frames, LAST_FRAME + 1),
        "weapon": fields("Weapon", WEAPON, patch.weapons, 9), "ammo": fields("Ammo", AMMO, patch.ammo, 4),
        "sound": fields("Sound", SOUND, patch.sounds, 109), "pointer": pointer, "text": words,
        "misc": lambda line: misc, "cheat": lambda line: cheat, "[strings]": lambda line: named, "[codeptr]": lambda line: action, "[pars]": lambda line: par,
    }
    if text.line() not in SIGNATURES:
        # Boom does not ask for that line, and some patches for it start with a section.
        lines = (line.strip() for line in text.text.split("\n"))
        begins = re.match(r"\[\w+\]|[a-z]+(?=\s+\d)", next((line for line in lines if line and line[0] != "#"), ""), re.IGNORECASE)
        if not begins or begins[0].lower() not in sections:
            note("this is not a patch of DeHackEd 2.3 or 3.0")
            return
        text = _Text(data)
    inside, name = None, ""
    while (line := text.line(name == "[strings]")) is not None:
        line = line.lstrip()
        if line.startswith("#"):
            long_cheats = long_cheats or "*allow-long-cheats*" in line
        elif not line:
            inside, name = None, ""
        elif name:
            if inside:
                inside(line)
        elif line.split()[0].lower() in sections:
            name = line.split()[0].lower()
            inside = sections[name](line)
