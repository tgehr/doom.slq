# SPDX-License-Identifier: GPL-2.0-or-later
"""Record what the original game does in the scenarios: python3 -m tests.record

DOOMGENERIC has to name a checkout of doomgeneric for that, and CHOCOLATE_DOOM one
of Chocolate Doom for the music; without one of them, that part stays as it is.
With DOOM1_WAD, the demos and songs of the shareware WAD are recorded too.  What
follows from the rules of Boom needs PRBOOM_PLUS, which names the directory prboom2
of the source of PrBoom+, and slq2d: views are the port's own, as they are when they
look like those of PrBoom+ (see tests/test_boom.py).
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import zlib

from tests import boom_levels, reference, scenarios, tunes
from tests.reference import boom
from tests.test_boom import views_of
from tests.test_original import DEMOS, read_demo
from tools.embed_wad import Wad, emit_assets


def record_music(program: Path) -> None:
    wads = {"music": tunes.own_wad()}
    if os.environ.get("DOOM1_WAD"):
        wads["demos-music"] = Wad(Path(os.environ["DOOM1_WAD"]).read_bytes(), "doom1.wad")
    for file, wad in wads.items():
        chosen = tunes.tunes(sorted(tunes.playable(wad)))
        tunes.write_golden(file, {name: tunes.original(program, wad, tune) for name, tune in chosen.items()})
        print(f"recorded the music in {file}.txt")


def record_game(program: Path) -> None:
    for wad_name in scenarios.SCENES:
        player = scenarios.program(wad_name)
        if player is None:
            print(f"without CHOCOLATE_DOOM, nothing can play the {wad_name} WAD")
            continue
        wad, markers = scenarios.scenario_wad(wad_name)
        metadata = emit_assets(Wad(wad, wad_name), markers, **scenarios.options_of(wad_name))[1]
        scenarios.write_golden(wad_name, {
            name: scenarios.original(player, scenario, wad, metadata)
            for name, scenario in scenarios.SCENARIOS.items() if scenario.wad == wad_name
        })
        print(f"recorded the scenarios of the {wad_name} WAD")
    if os.environ.get("DOOM1_WAD"):
        wad = Wad(Path(os.environ["DOOM1_WAD"]).read_bytes(), "doom1.wad")
        metadata = emit_assets(wad, list(DEMOS.values()))[1]
        entries = {}
        for name, marker in DEMOS.items():
            skill, commands = read_demo(wad, name)
            entries[name] = reference.run(program, wad.data, metadata, marker, skill, commands)
        scenarios.write_golden("demos", entries)
        print("recorded the demos")


def record_views() -> None:
    wad, markers = scenarios.scenario_wad("views")
    metadata = emit_assets(Wad(wad, "views"), markers)[1]
    entries = {name: scenarios.original_view(each, wad, metadata) for name, each in scenarios.VIEWS.items()}
    scenarios.write_golden("sizes", entries)
    print("recorded views of other sizes")
    wad, markers, eyes = scenarios.anywhere()
    metadata = emit_assets(Wad(wad, "anywhere"), markers)[1]
    pictures = {f"anywhere-{marker}": reference.run(reference.program(), wad, metadata, marker, 3, [], eyes=places).pictures for marker, places in zip(markers, eyes)}
    scenarios.write_digests("anywhere", {name: (len(each), list(map(zlib.crc32, each.values()))) for name, each in pictures.items()})
    print("recorded views from anywhere")


def record_boom(program: Path) -> None:
    found = {}
    for group in boom_levels.GROUPS:
        there, games = boom_levels.group(group)
        metadata = there.assets()[1]
        for name, (level, game) in games.items():
            digests = there.played(program, metadata, level, game).digests
            found[name] = len(digests), scenarios.sampled_states(digests)
        print(f"recorded the games of the {group} levels")
    for group in ("boom", "boom2"):
        for name, (*_, views) in views_of(group).items():
            found[name] = len(views), list(map(zlib.crc32, views))
    scenarios.write_digests("boom", found)
    print("recorded views by the rules of Boom")


def main() -> int:
    game, music, prboom = reference.program(), reference.music_program(), boom.program()
    if game is None and music is None and prboom is None:
        print("set DOOMGENERIC, CHOCOLATE_DOOM or PRBOOM_PLUS to the source of doomgeneric, Chocolate Doom or PrBoom+", file=sys.stderr)
        return 2
    if game is not None:
        record_game(game)
        record_views()
    if music is not None:
        record_music(music)
    if prboom is not None:
        record_boom(prboom)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
