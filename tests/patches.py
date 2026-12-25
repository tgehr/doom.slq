# SPDX-License-Identifier: GPL-2.0-or-later
"""Patches for DeHackEd that change things at random, in every way that they can, for tests/scenarios.py.

What the original has no answer to is left out: things to be picked up that look like
something else, weapons whose flash fires them again, and somebody who goes after a target
whenever he has none.  Other changes can still lead it astray, so not every seed is of use.
"""

from __future__ import annotations

from collections.abc import Iterable
import random

from tools import doom_info, doom_screens

HEADER = ("Patch File for DeHackEd v3.0", "", "# Made by tests/patches.py", "", "Doom version = 19", "Patch format = 6", "")
SOUNDS = ("Alert sound", "Attack sound", "Pain sound", "Death sound", "Action sound")
FRAMES = ("First moving frame", "Injury frame", "Close attack frame", "Far attack frame", "Death frame", "Exploding frame", "Respawn frame")
# Shadow, float, gravity, blood, what drops off ledges, who counts, and other colours.
BITS = (0x40000, 0x4000, 0x200, 0x80000, 0x400, 0x400000, 0x4000000, 0x8000000)
CHASES = {"Chase", "VileChase", "Hoof", "Metal", "BabyMetal"}
# What looks for something on the map of the brain at the end of Doom II or needs a sound that most others do not have.
SPECIAL = {"SkullAttack", "BrainScream", "BrainDie", "BrainSpit", "SpawnFly", "SpawnSound", "BrainAwake", "BrainPain", "BrainExplode", "KeenDie", "BossDeath"}
POSES = ("PLAY", "PLAY_RUN1", "PLAY_RUN2", "PLAY_ATK1", "PLAY_ATK2", "PLAY_PAIN", "PLAY_DIE1", "PLAY_XDIE1", "PUFF3", "BLOOD2", "BLOOD3", "GIBS")
# What somebody can do without a target.
SIMPLE = {"Pain", "XScream", "Explode", "PainAttack", "TroopAttack", "PosAttack", "PlayerScream", "FaceTarget", "BruisAttack", "HeadAttack", "Fall", "Hoof"}
CHEATS = {
    "Change music": "idmuz", "God mode": "iddqx", "Ammo & Keys": "idkfx", "Ammo": "idf", "No Clipping 1": "idspi", "No Clipping 2": "idclap",
    "Level Warp": "idclew", "Chainsaw": "idchain", "Map cheat": "iddd", "Behold menu": "idbeheld", "Player Position": "idmyqos", "Berserk": "idbeholt",
}
# Lumps and the like under other names, each as long as Doom allows it to be.
RENAMED = {"demo1": "demo2", "pistol": "shotgn", "e1m1": "e1m2", "SGN2": "SHOT", "FLOOR7_2": "FLOOR4_8", "posit1": "posit2", "CREDIT": "HELP1"}


def _section(title: str, fields: Iterable[tuple[str, object]]) -> list[str]:
    fields = [f"{name} = {value}" for name, value in fields]
    return [title, *fields, ""] if fields else []


def turned(bits: dict[str, str]) -> bytes:
    """A patch that only turns one bit each of some types of things."""
    out = [*HEADER]
    for name, bit in bits.items():
        number = doom_info.TYPE_NUMBER[name]
        out += _section(f"Thing {number + 1} ({name.title()})", [("Bits", doom_info.TYPES[number].flags ^ doom_info.FLAGS[bit])])
    return "\n".join(out).encode("latin-1")


def shuffled(seed: int, rate: float = 0.06, names: dict[str, str] | None = None) -> bytes:
    """A patch that changes all kinds of things; ``rate`` is for actions and for what follows a state."""
    r = random.Random(seed)
    types, states, number = doom_info.TYPES, doom_info.STATES, doom_info.STATE_NUMBER
    guns = sorted({number[name] for weapon in doom_info.WEAPONS for name in doom_info.weapon_states(weapon)})
    flashes = {number[name] for weapon in doom_info.WEAPONS if weapon.flash != "NULL" for name in doom_info.flash_states(weapon)}
    lying = {number[name] for kind in types if kind.flags & doom_info.FLAGS["SPECIAL"] for name in doom_info.object_states(kind)}
    idle = {number[name] for name in doom_info.reachable_states({kind.spawn for kind in types})}
    others = [place for place, state in enumerate(states[:-1]) if place and place not in guns and place not in lying and not state.name.startswith("PLAY")]
    out = [*HEADER]
    for place, kind in enumerate(types):
        moves = kind.name != "PLAYER"
        numbers = {
            "Hit points": (0.3, lambda: r.choice((10, 20, 50, 100, 400))), "Reaction time": (0.2, lambda: r.randint(0, 20)),
            "Pain chance": (0.3, lambda: r.randint(0, 256)), "Mass": (0.2, lambda: r.choice((30, 100, 200, 1000))),
            # Those of missiles are in other units.
            "Speed": (0.3, lambda: kind.speed * r.choice((1, 2, 3)) // 2 if kind.speed > 100 else r.randint(1, 25)),
            "Width": (0.2 * moves, lambda: r.choice((8, 11, 16, 20, 24, 30)) << 16), "Height": (0.2 * moves, lambda: r.choice((8, 16, 40, 56, 64)) << 16),
            "Missile damage": (0.4 * bool(kind.damage), lambda: r.randint(1, 40)), "Bits": (0.2, lambda: kind.flags ^ r.choice(BITS)),
            **{name: (0.1, lambda: r.randint(1, 108)) for name in SOUNDS},
            **{name: (rate / 2 * moves, lambda: r.choice(others)) for name in FRAMES},
        }
        out += _section(f"Thing {place + 1} ({kind.name.title()})", [(name, value()) for name, (chance, value) in numbers.items() if r.random() < chance])
    acting = [place for place in others if states[place].action and states[place].action not in SPECIAL]
    for place in others:
        state = states[place]
        frames = [each.frame for each in states if each.sprite == state.sprite]
        numbers = {
            "Duration": (0.2 * (state.tics > 0), lambda: r.randint(1, 15)), "Next frame": (rate / 2 * (state.next != "NULL"), lambda: r.choice(others)),
            "Sprite subnumber": (0.1, lambda: ord(r.choice(frames)) - ord("A") | r.choice((0, 32768))),
        }
        changed = {name: value() for name, (chance, value) in numbers.items() if r.random() < chance}
        if state.tics > 0 and r.random() < rate / 3:
            changed["Duration"] = 0
        out += _section(f"Frame {place}", changed.items())
        if r.random() < rate:
            chosen = r.choice([other for other in acting if place not in idle or states[other].action not in CHASES] + [1])
            out += _section(f"Pointer {place} (Frame {place})", [("Codep Frame", chosen)])
    poses = [place for place in acting if states[place].action in SIMPLE]
    for name in POSES:
        if r.random() < 5 * rate:
            out += _section(f"Pointer {number[name]} (Frame {number[name]})", [("Codep Frame", r.choice(poses))])
    firing = [place for place in guns if states[place].action not in ("", "Raise", "Lower", "WeaponReady")]
    for place in guns:
        state = states[place]
        fields = [("Duration", r.randint(1, 12))] if state.tics > 0 and r.random() < 0.2 else []
        if state.misc != (0, 0) or r.random() < 0.05:
            fields += [("Unknown 1", r.randint(-20, 20)), ("Unknown 2", r.randint(20, 60))]
        out += _section(f"Frame {place}", fields)
        first = place in flashes and any(state.name == weapon.flash for weapon in doom_info.WEAPONS)
        if state.action not in ("Lower", "Raise", "WeaponReady") and not first and r.random() < 2 * rate:
            out += _section(f"Pointer {place} (Frame {place})", [("Codep Frame", r.choice(firing))])
    for place in range(9):
        out += _section(f"Weapon {place} (Any)", [("Ammo type", r.choice((0, 1, 2, 3, 5)))] if r.random() < 0.4 else [])
    for place in range(4):
        out += _section(f"Ammo {place} (Any)", [("Max ammo", r.randint(10, 400)), ("Per ammo", r.randint(1, 30))])
    for place in range(1, 109):
        out += _section(f"Sound {place}", [("Offset", 0), ("Value", r.randint(1, 127))] if r.random() < 0.3 else [])
    out += _section("Misc 0", [
        *((name, r.randint(1, 300)) for name in (
            "Initial Health", "Initial Bullets", "Max Health", "Max Armor", "Max Soulsphere", "Soulsphere Health", "Megasphere Health",
            "God Mode Health", "IDFA Armor", "IDKFA Armor",
        )),
        *((name, r.randint(1, 3)) for name in ("Green Armor Class", "Blue Armor Class", "IDFA Armor Class", "IDKFA Armor Class")),
        ("BFG Cells/Shot", r.randint(1, 60)), ("Monsters Infight", r.choice((202, 221))),
    ])
    out += _section("Cheat 0", CHEATS.items())
    boom = {text for name, text in doom_info.MESSAGES if name in doom_info.ONLY_IN_BOOM}
    messages = {text for _, text in doom_info.MESSAGES if len(text) > 4 and not text.startswith(("Marked", "Player"))}
    texts = sorted((messages | {*doom_screens.macros().values()}) - boom)
    changed = {**RENAMED, **(names or {})}
    for text in texts:
        if len(text) > 4 and "%" not in text and "_" not in text and not text.isupper() and r.random() < 0.5:
            changed[text] = "".join(r.choice("abcdefgxyzQRST") if letter.isalpha() and r.random() < 0.4 else letter for letter in text)
    for text, other in changed.items():
        out += [f"Text {len(text)} {len(other)}", text + other, ""]
    return "\n".join(out).encode("latin-1")
