# SPDX-License-Identifier: GPL-2.0-or-later
"""The program for Windows (tools/play.py --windows): what tests/test_play.py asks of the one for this system, with Wine.

This takes WINDOWS_LDC, a directory with the LDC for Windows, and WINDOWS_SDL, one with SDL2.dll.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from tests import test_play
from tools import play

LDC, SDL = os.environ.get("WINDOWS_LDC"), os.environ.get("WINDOWS_SDL")
# Wine 9 does not start where TMPDIR is set.
SCRIPT = """#!/bin/sh
exec env -u TMPDIR WINEPREFIX="{directory}/wine" WINEDEBUG=-all WINEPATH="$(printf 'Z:%s' '{sdl}' | tr / '\\\\')" LC_ALL=C.UTF-8 wine "{program}" "$@"
"""


@unittest.skipUnless(LDC and SDL and shutil.which("wine"), "this takes Wine, WINDOWS_LDC and WINDOWS_SDL")
class WindowsTests(test_play.PlayTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        built = cls.start("--windows", str(Path(LDC).resolve()), "--output", str(cls.path / "play-windows"))
        program = Path((built.stdout.splitlines() or [""])[-1])
        if built.returncode or program.name != "doom.exe":
            raise AssertionError(built.stdout + built.stderr)
        cls.program = cls.with_wine(program.resolve())
        cls.serve("-p")  # not only as long as there is a program

    @classmethod
    def tearDownClass(cls):
        cls.serve("-k")
        super().tearDownClass()

    @classmethod
    def serve(cls, option: str) -> None:
        """What runs in the background for all programs in Wine, and has files in its directory."""
        (cls.path / "wine").mkdir(exist_ok=True)
        environment = {name: value for name, value in os.environ.items() if name != "TMPDIR"} | {"WINEPREFIX": str(cls.path / "wine")}
        server = shutil.which("wineserver", path=os.pathsep.join((os.environ.get("PATH", os.defpath), "/usr/lib/wine")))
        subprocess.run([server or "wineserver", option], env=environment, check=True)

    @classmethod
    def with_wine(cls, program: Path) -> Path:
        script = cls.path / f"{program.stem}-with-wine"
        script.write_text(SCRIPT.format(directory=cls.path, sdl=Path(SDL).resolve(), program=program))
        script.chmod(0o755)
        return script

    def part(self, name: str, source: Path, *options: str) -> Path:
        (self.path / play.CONFIGURATION).write_text(play.windows_configuration(Path(LDC)))
        return self.with_wine(super().part(f"{name}.exe", source, *play.options_of("-g", True), *options))

    @staticmethod
    def rows_of(data: str) -> list[str]:
        """What a terminal shows of a console: Wine tells it only what is new, wherever that is."""
        shown, row, column = {}, 0, 0
        for found in re.finditer(r"\x1b\[([0-9;?]*)([A-Za-z])|[\r\n]|([^\x1b])", data):
            numbers, sequence, character = found.groups()
            count = int((numbers or "").partition(";")[0] or 1) if sequence in ("A", "B", "C", "G", "H") else 0
            if character:
                shown[row, column] = character
                column += 1
            elif sequence == "H":
                row, column = count - 1, int(numbers.partition(";")[2] or 1) - 1
            elif sequence == "G":
                column = count - 1
            elif sequence in ("A", "B"):
                row += count if sequence == "B" else -count
            elif sequence == "C":
                column += count
            elif found[0] == "\r":
                column = 0
            elif found[0] == "\n":
                row += 1
        first, last = min(shown, default=(0,))[0], max(shown, default=(-1,))[0]
        return ["".join(shown.get((each, column), " ") for column in range(80)) for each in range(first, last + 1)]

    # These are not about the program, and a window that nobody sees cannot be closed.
    test_the_command_that_builds_and_starts_it = test_builds_are_kept = test_playing_between_computers = test_settings_stay = None
