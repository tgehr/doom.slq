# SPDX-License-Identifier: GPL-2.0-or-later
"""Artwork and texts in front of the view and between the levels, and the menus.

Names, places, texts and cheats follow st_stuff.c, hu_stuff.c, am_map.c, m_menu.c,
wi_stuff.c, f_finale.c, d_main.c, dstrings.c and d_englsh.h of the Doom source as
distributed with doomgeneric (Copyright (C) 1993-1996 id Software, Inc.;
Copyright (C) 2005-2014 Simon Howard).  The texts are those of the source; WADs
have none.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import re
from typing import Collection, Sequence

from tools import doom_info

# In the place of the number of an episode: Doom II, which has none, but 32 maps.
DOOM_2 = 0
LAST_MAP = 30  # of Doom II; the other two are secret ones


def every_level(commercial: bool) -> list[tuple[int, int]]:
    """Episode and number of all levels that Doom or Doom II can have, in the order in which they are counted."""
    return [(DOOM_2, number) for number in range(1, 33)] if commercial else [
        (episode, number) for episode in range(1, 5) for number in range(1, 10)
    ]


def level_of(episode: int, number: int) -> int:
    """Which of all levels of the game this is, from 1 on."""
    return number if episode == DOOM_2 else 9 * (episode - 1) + number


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
# What only games with several players show: the colours of the players, and their numbers.
SEVERAL_PLAYERS = [
    *(f"STFB{player}" for player in range(4)), *(f"STPB{player}" for player in range(4)),
    "WIOSTS", "WIFRGS", "WIKILRS", "WIVCTMS", "WIMSTT",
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
# The times to beat, in seconds; those of the fourth episode are those of Doom II from its
# second map on.
PAR_TIMES = {
    1: (30, 75, 120, 90, 165, 180, 180, 30, 165), 2: (90, 90, 90, 120, 90, 360, 240, 30, 170),
    3: (90, 45, 90, 150, 90, 90, 165, 30, 135), 4: (90, 120, 120, 90, 150, 120, 120, 270, 90),
    DOOM_2: (
        30, 90, 120, 120, 90, 150, 120, 120, 270, 90, 210, 150, 150, 150, 210, 150, 420, 150, 210, 150, 240, 150, 180, 150,
        150, 300, 330, 420, 300, 180, 120, 30,
    ),
}
# By the number of a map: where its exits lead, if that is not the next one.
AFTER_LEVEL = {1: {9: 4}, 2: {9: 6}, 3: {9: 7}, 4: {9: 3}, DOOM_2: {31: 16, 32: 16}}
SECRET_EXITS = {**{episode: {number: 9 for number in range(1, 10)} for episode in range(1, 5)}, DOOM_2: {15: 31, 31: 32}}


@dataclass(frozen=True)
class Ending:
    """A text after a level."""

    level: int
    flat: str  # what it is written on
    text: str


BORDER_FLATS = {**dict.fromkeys(range(1, 5), "FLOOR7_2"), DOOM_2: "GRNROCK"}
_LAST_PICTURES = {1: "HELP2", 2: "VICTORY2", 3: "PFUB2", 4: "ENDPIC", DOOM_2: "BOSSBACK"}


def last_picture(episode: int, retail: bool) -> str:
    """What follows the text at the end of an episode, or is behind the cast of Doom II."""
    return "CREDIT" if retail and episode == 1 else _LAST_PICTURES[episode]


def help_picture(commercial: bool, retail: bool) -> str:
    """The page of help that comes first."""
    return "HELP" if commercial else "HELP1" if retail else "HELP2"


def between_picture(episode: int) -> str:
    """What is behind the numbers between two levels."""
    return f"WIMAP{episode - 1}" if episode in PLACES else "INTERPIC"


def episode_pictures(episode: int) -> list[str]:
    """Pictures that only one episode shows: its map, level names, and its end."""
    if episode == DOOM_2:
        return [*(f"CWILV{level:02d}" for level in range(32)), between_picture(episode), last_picture(episode, False), help_picture(True, False)]
    found = [*(f"WILV{episode - 1}{level}" for level in range(9)), between_picture(episode)]
    for number, (_, _, pictures, _, _) in enumerate(ANIMATIONS.get(episode, ())):
        # The last one of the second episode is the fifth again.
        found += [f"WIA{episode - 1}{4 if (episode, number) == (2, 8) else number:02d}{picture:02d}" for picture in range(pictures)]
    if episode == 3:
        found += ["PFUB2", "PFUB1", *(f"END{stage}" for stage in range(7))]
    elif episode > 1:
        found.append(last_picture(episode, False))
    return found


def pictures(episodes: Sequence[int]) -> list[str]:
    """Every picture that a game with these episodes can show, once each."""
    return list(dict.fromkeys([
        *STATUS_BAR, *FONT, *AUTOMAP, *BORDER, *MENU, *PAGES, *BETWEEN_LEVELS,
        *(name for episode in episodes for name in episode_pictures(episode)), *SEVERAL_PLAYERS,
    ]))


# --- Texts.
# In the place of a character: also what the game puts there, such as the name of a saved
# game (NAMEHERE of src/pictures.slq), and what stands for that in a text.
SPACE, NAME = 255, 253
_NAME = "\0"

_LEVELS = """E1M1: Hangar|E1M2: Nuclear Plant|E1M3: Toxin Refinery|E1M4: Command Control|E1M5: Phobos Lab
E1M6: Central Processing|E1M7: Computer Station|E1M8: Phobos Anomaly|E1M9: Military Base
E2M1: Deimos Anomaly|E2M2: Containment Area|E2M3: Refinery|E2M4: Deimos Lab|E2M5: Command Center
E2M6: Halls of the Damned|E2M7: Spawning Vats|E2M8: Tower of Babel|E2M9: Fortress of Mystery
E3M1: Hell Keep|E3M2: Slough of Despair|E3M3: Pandemonium|E3M4: House of Pain|E3M5: Unholy Cathedral
E3M6: Mt. Erebus|E3M7: Limbo|E3M8: Dis|E3M9: Warrens
E4M1: Hell Beneath|E4M2: Perfect Hatred|E4M3: Sever The Wicked|E4M4: Unruly Evil|E4M5: They Will Repent
E4M6: Against Thee Wickedly|E4M7: And Hell Followed|E4M8: Unto The Cruel|E4M9: Fear"""
_DOOM_2_LEVELS = """entryway|underhalls|the gantlet|the focus|the waste tunnels|the crusher|dead simple|tricks and traps
the pit|refueling base|'o' of destruction!|the factory|downtown|the inmost dens|industrial zone|suburbs|tenements
the courtyard|the citadel|gotcha!|nirvana|the catacombs|barrels o' fun|the chasm|bloodfalls|the abandoned mines|monster condo
the spirit world|the living end|icon of sin|wolfenstein|grosse"""
# The two parts of Final Doom are Doom II with other maps, names and texts.
DOOM_2_LEVELS = {
    "doom2": _DOOM_2_LEVELS,
    "tnt": """system control|human bbq|power control|wormhole|hanger|open season|prison|metal|stronghold|redemption|storage facility
crater|nukage processing|steel works|dead zone|deepest reaches|processing area|mill|shipping/respawning|central processing
administration center|habitat|lunar mining project|quarry|baron's den|ballistyx|mount pain|heck|river styx|last call
pharaoh|caribbean""",
    "plutonia": """congo|well of souls|aztec|caged|ghost town|baron's lair|caughtyard|realm|abattoire|onslaught|hunted|speed|the crypt
genesis|the twilight|the omen|compound|neurosphere|nme|the death domain|slayer|impossible mission|tombstone
the final frontier|the temple of darkness|bunker|anti-christ|the sewers|odyssey of noises|the gateway of hell|cyberden
go 2 it""",
}
PACKS = tuple(DOOM_2_LEVELS)
_NAMES = [line.split("|") for line in _LEVELS.splitlines()]


def level_names(commercial: bool, pack: str = "doom2") -> list[str]:
    """What the automap calls the levels, in the order in which they are counted."""
    if commercial:
        return [doom_info.said(f"level {number}: {name}") for number, name in enumerate("|".join(DOOM_2_LEVELS[pack].splitlines()).split("|"), 1)]
    return [doom_info.said(name) for names in _NAMES for name in names]



_LEAVE = "%s\n\n(press y to quit to dos.)"
_KEY, _YES = "\n\npress a key.", "\n\npress y or n."
# What a menu asks, or says that it cannot do.  In the place of %s is the name of a saved game.
_QUESTIONS = {
    "NIGHTMARE": "are you sure? this skill level\nisn't even remotely fair." + _YES,
    "SHAREWARE": "this is the shareware version of doom.\n\nyou need to order the entire trilogy." + _KEY,
    "ENDGAME": "are you sure you want to end the game?" + _YES, "NOGAME": "you can't save if you aren't playing!" + _KEY,
    "NETNEW": "you can't start a new game\nwhile in a network game." + _KEY, "NETLOAD": "you can't do load while in a net game!" + _KEY,
    "NETEND": "you can't end a netgame!" + _KEY, "QUICKSAVE": "quicksave over your game named\n\n'%s'?" + _YES,
    "QUICKLOAD": "do you want to quickload the game named\n\n'%s'?" + _YES, "NOQUICKSLOT": "you haven't picked a quicksave slot yet!" + _KEY,
    "NETQUICKLOAD": "you can't quickload during a netgame!" + _KEY,
}
_QUIT_1 = (
    "are you sure you want to\nquit this great game?", "please don't leave, there's more\ndemons to toast!",
    "let's beat it -- this is turning\ninto a bloodbath!", "i wouldn't leave if i were you.\ndos is much worse.",
    "you're trying to say you like dos\nbetter than me, right?", "don't leave yet -- there's a\ndemon around that corner!",
    "ya know, next time you come in here\ni'm gonna toast ya.", "go ahead and leave. see if i care.",
)
_QUIT_2 = (
    "are you sure you want to\nquit this great game?", "you want to quit?\nthen, thou hast lost an eighth!",
    "don't go now, there's a \ndimensional shambler waiting\nat the dos prompt!",
    "get outta here and go back\nto your boring programs.", "if i were your boss, i'd \n deathmatch ya in a minute!",
    "look, bud. you leave now\nand you forfeit your body count!", "just leave. when you come\nback, i'll be waiting with a bat.",
    "you're lucky i don't smack\nyou for thinking about leaving.",
)
# What is heard then, by turns.
QUIT_SOUNDS_1 = "pldeth dmpain popain slop telept posit1 posit3 sgtatk".split()
QUIT_SOUNDS_2 = "vilact getpow boscub slop skeswg kntdth bspact sgtatk".split()
# What players can write to each other with a single key, by the digit on it, and how they are called.
_MACROS = (
    "No", "I'm ready to kick butt!", "I'm OK.", "I'm not looking too good!", "Help!", "You suck!", "Next time, scumbag...", "Come here!",
    "I'll take care of it.", "Yes",
)
_PLAYERS = ("Green: ", "Indigo: ", "Brown: ", "Red: ")
_EMPTY = "empty slot"
_EPISODE_ENDS = {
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
# The texts: one at the end of an episode, and several on the way through Doom II.
ENDINGS = {
    1: (Ending(8, "FLOOR4_8", _EPISODE_ENDS[1]),), 2: (Ending(8, "SFLR6_1", _EPISODE_ENDS[2]),),
    3: (Ending(8, "MFLR8_4", _EPISODE_ENDS[3]),), 4: (Ending(8, "MFLR8_3", _EPISODE_ENDS[4]),),
    DOOM_2: (
        Ending(6, "SLIME16", """YOU HAVE ENTERED DEEPLY INTO THE INFESTED
STARPORT. BUT SOMETHING IS WRONG. THE
MONSTERS HAVE BROUGHT THEIR OWN REALITY
WITH THEM, AND THE STARPORT'S TECHNOLOGY
IS BEING SUBVERTED BY THEIR PRESENCE.

AHEAD, YOU SEE AN OUTPOST OF HELL, A
FORTIFIED ZONE. IF YOU CAN GET PAST IT,
YOU CAN PENETRATE INTO THE HAUNTED HEART
OF THE STARBASE AND FIND THE CONTROLLING
SWITCH WHICH HOLDS EARTH'S POPULATION
HOSTAGE."""),
        Ending(11, "RROCK14", """YOU HAVE WON! YOUR VICTORY HAS ENABLED
HUMANKIND TO EVACUATE EARTH AND ESCAPE
THE NIGHTMARE.  NOW YOU ARE THE ONLY
HUMAN LEFT ON THE FACE OF THE PLANET.
CANNIBAL MUTATIONS, CARNIVOROUS ALIENS,
AND EVIL SPIRITS ARE YOUR ONLY NEIGHBORS.
YOU SIT BACK AND WAIT FOR DEATH, CONTENT
THAT YOU HAVE SAVED YOUR SPECIES.

BUT THEN, EARTH CONTROL BEAMS DOWN A
MESSAGE FROM SPACE: "SENSORS HAVE LOCATED
THE SOURCE OF THE ALIEN INVASION. IF YOU
GO THERE, YOU MAY BE ABLE TO BLOCK THEIR
ENTRY.  THE ALIEN BASE IS IN THE HEART OF
YOUR OWN HOME CITY, NOT FAR FROM THE
STARPORT." SLOWLY AND PAINFULLY YOU GET
UP AND RETURN TO THE FRAY."""),
        Ending(20, "RROCK07", """YOU ARE AT THE CORRUPT HEART OF THE CITY,
SURROUNDED BY THE CORPSES OF YOUR ENEMIES.
YOU SEE NO WAY TO DESTROY THE CREATURES'
ENTRYWAY ON THIS SIDE, SO YOU CLENCH YOUR
TEETH AND PLUNGE THROUGH IT.

THERE MUST BE A WAY TO CLOSE IT ON THE
OTHER SIDE. WHAT DO YOU CARE IF YOU'VE
GOT TO GO THROUGH HELL TO GET TO IT?"""),
        Ending(LAST_MAP, "RROCK17", """THE HORRENDOUS VISAGE OF THE BIGGEST
DEMON YOU'VE EVER SEEN CRUMBLES BEFORE
YOU, AFTER YOU PUMP YOUR ROCKETS INTO
HIS EXPOSED BRAIN. THE MONSTER SHRIVELS
UP AND DIES, ITS THRASHING LIMBS
DEVASTATING UNTOLD MILES OF HELL'S
SURFACE.

YOU'VE DONE IT. THE INVASION IS OVER.
EARTH IS SAVED. HELL IS A WRECK. YOU
WONDER WHERE BAD FOLKS WILL GO WHEN THEY
DIE, NOW. WIPING THE SWEAT FROM YOUR
FOREHEAD YOU BEGIN THE LONG TREK BACK
HOME. REBUILDING EARTH OUGHT TO BE A
LOT MORE FUN THAN RUINING IT WAS.
"""),
        # These two only after a secret exit.
        Ending(15, "RROCK13", """CONGRATULATIONS, YOU'VE FOUND THE SECRET
LEVEL! LOOKS LIKE IT'S BEEN BUILT BY
HUMANS, RATHER THAN DEMONS. YOU WONDER
WHO THE INMATES OF THIS CORNER OF HELL
WILL BE."""),
        Ending(31, "RROCK19", """CONGRATULATIONS, YOU'VE FOUND THE
SUPER SECRET LEVEL!  YOU'D BETTER
BLAZE THROUGH THIS ONE!
"""),
    ),
}
# Those of Final Doom, which are written in the same places, in the same order.
_OTHER_TEXTS = {
    "tnt": (
        """You've fought your way out of the infested
experimental labs.   It seems that UAC has
once again gulped it down.  With their
high turnover, it must be hard for poor
old UAC to buy corporate health insurance
nowadays..

Ahead lies the military complex, now
swarming with diseased horrors hot to get
their teeth into you. With luck, the
complex still has some warlike ordnance
laying around.""",
        """You hear the grinding of heavy machinery
ahead.  You sure hope they're not stamping
out new hellspawn, but you're ready to
ream out a whole herd if you have to.
They might be planning a blood feast, but
you feel about as mean as two thousand
maniacs packed into one mad killer.

You don't plan to go down easy.""",
        """The vista opening ahead looks real damn
familiar. Smells familiar, too -- like
fried excrement. You didn't like this
place before, and you sure as hell ain't
planning to like it now. The more you
brood on it, the madder you get.
Hefting your gun, an evil grin trickles
onto your face. Time to take some names.""",
        """Suddenly, all is silent, from one horizon
to the other. The agonizing echo of Hell
fades away, the nightmare sky turns to
blue, the heaps of monster corpses start\x20
to evaporate along with the evil stench\x20
that filled the air. Jeeze, maybe you've
done it. Have you really won?

Something rumbles in the distance.
A blue light begins to glow inside the
ruined skull of the demon-spitter.""",
        """What now? Looks totally different. Kind
of like King Tut's condo. Well,
whatever's here can't be any worse
than usual. Can it?  Or maybe it's best
to let sleeping gods lie..""",
        """Time for a vacation. You've burst the
bowels of hell and by golly you're ready
for a break. You mutter to yourself,
Maybe someone else can kick Hell's ass
next time around. Ahead lies a quiet town,
with peaceful flowing water, quaint
buildings, and presumably no Hellspawn.

As you step off the transport, you hear
the stomp of a cyberdemon's iron shoe.""",
    ),
    "plutonia": (
        """You gloat over the steaming carcass of the
Guardian.  With its death, you've wrested
the Accelerator from the stinking claws
of Hell.  You relax and glance around the
room.  Damn!  There was supposed to be at
least one working prototype, but you can't
see it. The demons must have taken it.

You must find the prototype, or all your
struggles will have been wasted. Keep
moving, keep fighting, keep killing.
Oh yes, keep living, too.""",
        """Even the deadly Arch-Vile labyrinth could
not stop you, and you've gotten to the
prototype Accelerator which is soon
efficiently and permanently deactivated.

You're good at that kind of thing.""",
        """You've bashed and battered your way into
the heart of the devil-hive.  Time for a
Search-and-Destroy mission, aimed at the
Gatekeeper, whose foul offspring is
cascading to Earth.  Yeah, he's bad. But
you know who's worse!

Grinning evilly, you check your gear, and
get ready to give the bastard a little Hell
of your own making!""",
        """The Gatekeeper's evil face is splattered
all over the place.  As its tattered corpse
collapses, an inverted Gate forms and
sucks down the shards of the last
prototype Accelerator, not to mention the
few remaining demons.  You're done. Hell
has gone back to pounding bad dead folks\x20
instead of good live ones.  Remember to
tell your grandkids to put a rocket
launcher in your coffin. If you go to Hell
when you die, you'll need it for some
final cleaning-up ...""",
        """You've found the second-hardest level we
got. Hope you have a saved game a level or
two previous.  If not, be prepared to die
aplenty. For master marines only.""",
        """Betcha wondered just what WAS the hardest
level we had ready for ya?  Now you know.
No one gets out alive.""",
    ),
}
# At the end of Doom II all monsters are shown, and last the player.
CAST = (
    ("ZOMBIEMAN", "POSSESSED"), ("SHOTGUN GUY", "SHOTGUY"), ("HEAVY WEAPON DUDE", "CHAINGUY"), ("IMP", "TROOP"),
    ("DEMON", "SERGEANT"), ("LOST SOUL", "SKULL"), ("CACODEMON", "HEAD"), ("HELL KNIGHT", "KNIGHT"),
    ("BARON OF HELL", "BRUISER"), ("ARACHNOTRON", "BABY"), ("PAIN ELEMENTAL", "PAIN"), ("REVENANT", "UNDEAD"),
    ("MANCUBUS", "FATSO"), ("ARCH-VILE", "VILE"), ("THE SPIDER MASTERMIND", "SPIDER"), ("THE CYBERDEMON", "CYBORG"),
    ("OUR HERO", "PLAYER"),
)
# The sounds of their attacks, by the state that they start with.
CAST_SOUNDS = {
    "PLAY_ATK1": "dshtgn", "POSS_ATK2": "pistol", "SPOS_ATK2": "shotgn", "VILE_ATK2": "vilatk", "SKEL_FIST2": "skeswg",
    "SKEL_FIST4": "skepch", "SKEL_MISS2": "skeatk", "FATT_ATK8": "firsht", "FATT_ATK5": "firsht", "FATT_ATK2": "firsht",
    "CPOS_ATK2": "shotgn", "CPOS_ATK3": "shotgn", "CPOS_ATK4": "shotgn", "TROO_ATK3": "claw", "SARG_ATK2": "sgtatk",
    "BOSS_ATK2": "firsht", "BOS2_ATK2": "firsht", "HEAD_ATK2": "firsht", "SKULL_ATK2": "sklatk", "SPID_ATK2": "shotgn",
    "SPID_ATK3": "shotgn", "BSPI_ATK2": "plasma", "CYBER_ATK2": "rlaunc", "CYBER_ATK4": "rlaunc", "CYBER_ATK6": "rlaunc",
    "PAIN_ATK3": "sklatk",
}


def endings(episodes: Sequence[int], pack: str = "doom2") -> list[Ending]:
    """The texts after levels of these episodes."""
    found = [ending for episode in episodes for ending in ENDINGS[episode]]
    if pack in _OTHER_TEXTS:
        found = [replace(ending, text=text) for ending, text in zip(ENDINGS[DOOM_2], _OTHER_TEXTS[pack], strict=True)]
    return [replace(ending, flat=doom_info.said(ending.flat), text=doom_info.said(ending.text)) for ending in found]


def texts(episodes: Collection[int], pack: str = "doom2") -> list[tuple[str, str]]:
    """Name and text of everything that is written on the screen, except the messages of tools/doom_info.py."""
    commercial = DOOM_2 in episodes
    return [
        *((f"LEVEL{number}", name) for number, name in enumerate(level_names(commercial, pack), 1)),
        *((name, filled(text, _NAME)) for name, text in _QUESTIONS.items()),
        # The original has no such text: it has all episodes, or is shareware.
        ("NOTHERE", "this episode is not built in." + _KEY),
        ("EMPTY", doom_info.said(_EMPTY)),
        ("POSITION", f"ang=0x{_NAME};x,y=(0x{_NAME},0x{_NAME})"),
        *((f"MACRO{digit}", doom_info.said(text)) for digit, text in enumerate(_MACROS)),
        *((f"PLAYER{number}", doom_info.said(name)) for number, name in enumerate(_PLAYERS)),
        *((f"QUIT{number}", filled(_LEAVE, doom_info.said(text))) for number, text in enumerate(_QUIT_2 if commercial else _QUIT_1)),
        *((f"ENDING{number}", ending.text) for number, ending in enumerate(endings(episodes, pack))),
        *((f"CAST{number}", doom_info.said(name)) for number, (name, _) in enumerate(CAST)),
    ]


def filled(form: str, *values: str | int) -> str:
    """What sprintf makes of a format and these values.

    A patch can have another format, if what it wants to be filled in is among that.
    """
    wanted, there = (re.findall(r"%[-+ #0-9.]*([a-zA-Z])", each.replace("%%", "")) for each in (doom_info.said(form), form))
    same = {"i": "d", "x": "d", "X": "d", "u": "d", "c": "d"}
    if [same.get(kind, kind) for kind in wanted] == [same.get(kind, kind) for kind in there][:len(wanted)]:
        form = doom_info.said(form)
    return form % values[:len(re.findall(r"%[-+ #0-9.]*[a-zA-Z]", form.replace("%%", "")))]


# The names of pictures that have a number in them, as the original writes them.
_NUMBERED = """AMMNUM%d STCFN%.3d STTNUM%d STYSNUM%d STKEYS%d STGNUM%d STFB%d STPB%d STFST%d%d STFTR%d0 STFTL%d0 STFOUCH%d STFEVL%d
STFKILL%d CWILV%2.2d WILV%d%d WIA%d%.2d%.2d WINUM%d WIBP%d WIMAP%d END%i""".split()


def lump_of(picture: str) -> str:
    """Where a picture comes from; a patch can take another lump."""
    if picture.startswith("BRDR"):
        return doom_info.said(picture.lower()).upper()
    for form in _NUMBERED:
        if doom_info.said(form) != form:
            found = re.fullmatch(re.sub(r"%(?:\d?\.(\d))?[di]", lambda size: rf"(\d{{{size[1] or 1}}})", form), picture)
            if found:
                return filled(form, *map(int, found.groups())).upper()
    return doom_info.said(picture).upper()


def macros() -> dict[str, str]:
    """The names of the source for its texts, which patches in the format BEX use."""
    messages = dict(doom_info.MESSAGES)
    automap, status = "FOLLOWON FOLLOWOFF GRIDON GRIDOFF MARKSCLEARED".split(), "MUS NOMUS DQDON DQDOFF KFAADDED FAADDED NCON NCOFF BEHOLD BEHOLDX CHOPPERS CLEV".split()
    plain = {name: text for name, text in messages.items() if name.startswith(("GOT", "PD_", "MSGO", "DETAIL", "GAMMA", "GGS"))}
    return {
        **plain, **{f"AMSTR_{name}": messages[name] for name in automap}, "AMSTR_MARKEDSPOT": "Marked Spot",
        **{f"STSTR_{name}": messages[name] for name in status}, "HUSTR_MSGU": messages["MSGU"],
        **{f"HUSTR_TALKTOSELF{number + 1}": messages[f"TALKTOSELF{number}"] for number in range(5)},
        **{f"HUSTR_PLR{name.strip(': ').upper()}": name for name in _PLAYERS}, "QUITMSG": _QUIT_1[0], "EMPTYSTRING": _EMPTY,
        **{f"HUSTR_CHATMACRO{digit}": text for digit, text in enumerate(_MACROS)},
        **{name: _QUESTIONS[key] for name, key in (
            ("NIGHTMARE", "NIGHTMARE"), ("SWSTRING", "SHAREWARE"), ("ENDGAME", "ENDGAME"), ("SAVEDEAD", "NOGAME"), ("NEWGAME", "NETNEW"),
            ("LOADNET", "NETLOAD"), ("NETEND", "NETEND"), ("QSPROMPT", "QUICKSAVE"), ("QLPROMPT", "QUICKLOAD"), ("QSAVESPOT", "NOQUICKSLOT"),
            ("QLOADNET", "NETQUICKLOAD"),
        )},
        **{f"HUSTR_{name.partition(':')[0]}": name for names in _NAMES for name in names},
        **{
            f"{letter}HUSTR_{number}": f"level {number}: {name}" for letter, pack in (("", "doom2"), ("T", "tnt"), ("P", "plutonia"))
            for number, name in enumerate("|".join(DOOM_2_LEVELS[pack].splitlines()).split("|"), 1)
        },
        **{f"E{episode}TEXT": text for episode, text in _EPISODE_ENDS.items()}, **{f"C{number}TEXT": each.text for number, each in enumerate(ENDINGS[DOOM_2], 1)},
        **{f"{letter}{number}TEXT": text for letter, pack in (("T", "tnt"), ("P", "plutonia")) for number, text in enumerate(_OTHER_TEXTS[pack], 1)},
        **{f"CC_{name}": text for name, (text, _) in zip("ZOMBIE SHOTGUN HEAVY IMP DEMON LOST CACO HELL BARON ARACH PAIN REVEN MANCU ARCH SPIDER CYBER HERO".split(), CAST)},
        **{f"BGFLATE{episode}": ENDINGS[episode][0].flat for episode in range(1, 5)}, **{f"BGFLAT{each.level:02d}": each.flat for each in ENDINGS[DOOM_2]},
        "BGCASTCALL": "BOSSBACK",
    }


def encoded(line: str) -> list[int]:
    """A line as places in the font; everything that the font lacks is a space."""
    return [
        NAME if character == _NAME else ord(character) - FONT_FIRST if FONT_FIRST <= ord(character) <= FONT_LAST else SPACE
        for character in line.upper()
    ]


# --- What cheats are typed as.  Two characters follow each of the first two.
def cheats(commercial: bool) -> list[tuple[str, str]]:
    """What is typed for each of them.  Unless a patch says so, no cheat can get longer than it has been."""
    found = []
    for name, text in _cheats(commercial):
        wanted = doom_info.CHEATS.get({"NOCLIP": f"NOCLIP{1 + commercial}"}.get(name, name), text)
        wanted = wanted[1:] if wanted.startswith("*") and wanted != text else wanted[:len(text)]
        # One with a number behind it never works if it is shorter than it has been.
        found.append((name, wanted if len(wanted) >= len(text) or name not in ("MUS", "CLEV") else "\xff" * len(text)))
    return found


def _cheats(commercial: bool) -> list[tuple[str, str]]:
    return [
        ("MUS", "idmus"), ("CLEV", "idclev"), ("GOD", "iddqd"), ("FA", "idfa"), ("KFA", "idkfa"),
        ("NOCLIP", "idclip" if commercial else "idspispopd"),
        *((f"POWER{number}", f"idbehold{letter}") for number, letter in enumerate("vsiral")),
        ("BEHOLD", "idbehold"), ("CHOPPERS", "idchoppers"), ("MYPOS", "idmypos"), ("AMAP", "iddt"),
    ]


# --- Menus.
@dataclass(frozen=True)
class Item:
    picture: str = ""  # nothing is drawn for ""
    action: str = ""  # what happens when it is chosen
    key: str = ""  # the character that goes there; without one, the pause key does
    slider: bool = False  # left and right change something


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
        Item("M_NGAME", "newgame", "n"), Item("M_OPTION", "options", "o"), Item("M_LOADG", "loadgame", "l"),
        Item("M_SAVEG", "savegame", "s"), Item("M_RDTHIS", "readthis", "r"), Item("M_QUITG", "quit", "q"),
    )),
    Menu("EPISODES", 48, 63, tuple(Item(f"M_EPI{number}", "episode", key) for number, key in enumerate("ktit", 1)), "MAIN"),
    Menu("SKILLS", 48, 63, tuple(
        Item(picture, "skill", key) for picture, key in zip(("M_JKILL", "M_ROUGH", "M_HURT", "M_ULTRA", "M_NMARE"), "ihhun")
    ), "EPISODES", 2),
    Menu("OPTIONS", 60, 37, (
        Item("M_ENDGAM", "endgame", "e"), Item("M_MESSG", "messages", "m"), Item("M_DETAIL", "detail", "g"),
        Item("M_SCRNSZ", "size", "s", True), Item(), Item("M_MSENS", "mouse", "m", True), Item(), Item("M_SVOL", "sound", "s"),
    ), "MAIN"),
    Menu("READ1", 280, 185, (Item("", "read2"),), "MAIN"),
    Menu("READ2", 330, 175, (Item("", "readdone"),), "READ1"),
    Menu("SOUND", 80, 64, (
        Item("M_SFXVOL", "soundvolume", "s", True), Item(), Item("M_MUSVOL", "musicvolume", "m", True), Item(),
    ), "OPTIONS"),
    Menu("LOAD", 80, 54, tuple(Item("", "load", key) for key in "123456"), "MAIN"),
    Menu("SAVE", 80, 54, tuple(Item("", "save", key) for key in "123456"), "MAIN"),
)
# The last two only come from function keys.
ITEM_ACTIONS = ("", *dict.fromkeys(item.action for menu in _MENUS for item in menu.items if item.action), "quicksave", "quickload")


def menus(ultimate: bool = False, commercial: bool = False) -> tuple[Menu, ...]:
    """The menus, which are not the same in all versions of the game.

    The Ultimate Doom has a fourth episode and one page of help.  Doom II has no episodes, and a
    page of help only for the function key.
    """
    without = {"M_EPI4"}
    changes: dict[str, dict] = {}
    if ultimate:
        without, changes = set(), {"READ1": {"x": 330, "y": 175}}
    if commercial:
        without = {"M_EPI4", "M_RDTHIS"}
        changes = {"MAIN": {"y": 72}, "SKILLS": {"previous": "MAIN"}, "READ1": {"x": 330, "y": 165}}
    return tuple(
        replace(menu, items=tuple(item for item in menu.items if item.picture not in without), **changes.get(menu.name, {}))
        for menu in _MENUS
    )
