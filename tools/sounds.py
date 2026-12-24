# SPDX-License-Identifier: GPL-2.0-or-later
"""The sounds of a WAD as tables of samples.

How a sound is stored, and which ones the original does not play, follows
i_sdlsound.c of the Doom source as distributed with doomgeneric (Copyright (C)
1993-1996 id Software, Inc.; Copyright (C) 2005-2014 Simon Howard).
"""

from __future__ import annotations

from dataclasses import dataclass
import struct

from tools import doom_info, doom_screens
from tools.tables import Table
from tools.wad import Wad

RATE = 11025  # samples a second: 315 a tic
# What can sound whatever there is in the maps: menus, the player, doors, switches.
_ALWAYS = """pistol sgcock pstart pstop doropn dorcls stnmov swtchn swtchx plpain dmpain popain slop itemup wpnup oof
telept posit1 posit3 sgtatk pldeth pdiehi noway barexp punch bdopn bdcls itmbk getpow""".split()
_BY_ACTION = {
    "FireShotgun": ("shotgn",), "BFGsound": ("bfg",), "Saw": ("sawful", "sawhit"), "FireShotgun2": ("dshtgn",), "OpenShotgun2": ("dbopn",),
    "CloseShotgun2": ("dbcls",), "LoadShotgun2": ("dbload",), "SPosAttack": ("shotgn",), "CPosAttack": ("shotgn",), "TroopAttack": ("claw",),
    "BruisAttack": ("claw",), "Hoof": ("hoof",), "Metal": ("metal",), "BabyMetal": ("bspwlk",), "VileStart": ("vilatk",),
    "StartFire": ("flamst",), "FireCrackle": ("flame",), "SkelWhoosh": ("skeswg",), "SkelFist": ("skepch",), "FatRaise": ("manatk",),
    "BrainAwake": ("bossit",), "BrainSpit": ("bospit",), "BrainPain": ("bospn",), "BrainScream": ("bosdth",), "SpawnSound": ("boscub",),
}
CHAINSAW = 7
# Monsters pick one of these by chance.
_VARIANTS = (("posit1", "posit2", "posit3"), ("bgsit1", "bgsit2"), ("podth1", "podth2", "podth3"), ("bgdth1", "bgdth2"))


@dataclass(frozen=True)
class Sound:
    name: str
    samples: bytes  # unsigned; empty if the WAD does not have it, or nothing that can be played


def audible(kinds: set[str], weapons: set[int], commercial: bool = False, cast: bool = False, several: bool = False) -> set[str]:
    """The sounds that can be heard where there are these types of objects and weapons, in Doom II, with its cast, or with several players."""
    actions = doom_info.actions_of(kinds, weapons)
    found = {*_ALWAYS, *(doom_screens.QUIT_SOUNDS_2 if commercial else doom_screens.QUIT_SOUNDS_1)}
    if several:
        found.add("radio" if commercial else "tink")  # somebody has written something
    if cast:
        kinds = kinds | {kind for _, kind in doom_screens.CAST}
        found.update(doom_screens.CAST_SOUNDS.values())
    if CHAINSAW in weapons:
        found |= {"sawup", "sawidl"}
    for action in actions:
        found.update(_BY_ACTION.get(action, ()))
    for name in kinds:
        kind = doom_info.TYPES[doom_info.TYPE_NUMBER[name]]
        found.update((kind.see_sound, kind.attack_sound, kind.pain_sound, kind.death_sound, kind.active_sound))
    for group in _VARIANTS:
        if found & {*group}:
            found.update(group)
    return found - {"None", "-"}


def decode(data: bytes) -> bytes:
    """The samples of a lump at the rate used here, or nothing where the original plays nothing."""
    if len(data) < 8:
        return b""
    kind, rate, length = struct.unpack_from("<HHI", data)
    if kind != 3 or rate == 0 or length > len(data) - 8 or length <= 48:
        return b""
    # DMX leaves out the first and the last 16 samples.
    samples = data[24:24 + length - 32]
    if rate == RATE:
        return samples
    found = bytearray()
    for number in range(len(samples) * RATE // rate):
        first, last = number * rate // RATE, (number + 1) * rate // RATE
        part = samples[first:max(last, first + 1)]
        found.append(sum(part) // len(part))
    return bytes(found)


def compile_sounds(wad: Wad, wanted: set[str]) -> list[Sound]:
    """Every sound of Doom in the original's order, those that are not wanted without samples."""
    lumps = {lump.name: lump for lump in wad.lumps}
    found = []
    for name in doom_info.SOUNDS:
        lump = lumps.get(f"DS{doom_info.said(name).upper()}") if name in wanted else None
        found.append(Sound(name, decode(wad.bytes(lump)) if lump else b""))
    return found


def sound_tables(sounds: list[Sound]) -> list[Table]:
    lengths = [len(sound.samples) for sound in sounds]
    samples = b"".join(sound.samples for sound in sounds) or bytes(8)
    samples += bytes(-len(samples) % 8)
    return [
        ("assetSoundPriority", "int[32]", list(doom_info.SOUND_PRIORITIES)),
        ("assetSoundFirst", "int[32]", [sum(lengths[:number]) for number in range(len(lengths))]),
        ("assetSoundLength", "int[32]", lengths),
        ("assetSoundPacked", "uint[64]", list(struct.unpack(f"<{len(samples) // 8}Q", samples))),
    ]
