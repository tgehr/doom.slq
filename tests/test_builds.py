# SPDX-License-Identifier: GPL-2.0-or-later
"""What is kept of builds, for how long, and what becomes of one that fails (tools/builds.py)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from tests.silq_runner import find_slq2d
from tools import builds

DAY = 24 * builds.HOUR


class BuildsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="silq-doom-")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "kept"
        variables = patch.dict(os.environ, {"DOOM_SLQ_CACHE": str(self.path)})
        variables.start()
        self.addCleanup(variables.stop)
        self.made = []

    def make(self, place: Path) -> None:
        self.made.append(place)
        (place / "result").write_text(f"number {len(self.made)}")

    def build(self, number: int, kind: str = "", **options) -> str:
        """What a build consists of."""
        return (builds.kept(f"{kind}{builds.digest(number)}", self.make, **options) / "result").read_text()

    def names(self) -> set[str]:
        return {place.name for place in self.path.iterdir()}

    def test_where(self):
        for variables, expected in (
            ({"DOOM_SLQ_CACHE": "/a", "XDG_CACHE_HOME": "/b", "HOME": "/c"}, "/a"),
            ({"DOOM_SLQ_CACHE": "", "XDG_CACHE_HOME": "/b", "HOME": "/c"}, "/b/doom.slq"),
            ({"DOOM_SLQ_CACHE": "", "XDG_CACHE_HOME": "", "HOME": "/c"}, "/c/.cache/doom.slq"),
        ):
            with patch.dict(os.environ, variables):
                self.assertEqual(builds.directory(), Path(expected))

    def test_digests(self):
        first, second = self.path.with_name("first"), self.path.with_name("second")
        first.write_text("abc")
        second.write_text("abc")
        self.assertEqual(builds.digest(first), builds.digest(second))
        self.assertNotEqual(builds.digest("ab", "c"), builds.digest("a", "bc"))
        self.assertRegex(builds.digest(first, 1), "^[0-9a-f]{40}$")

    def test_nothing_is_built_twice(self):
        self.assertEqual([self.build(1), self.build(2), self.build(1)], ["number 1", "number 2", "number 1"])
        self.assertEqual(self.build(1, again=True), "number 3")
        self.assertEqual(self.build(1), "number 3")
        self.assertEqual(self.names(), {builds.digest(1), builds.digest(2)})

    def test_a_build_that_fails_leaves_nothing(self):
        def fail(place: Path) -> None:
            self.make(place)
            raise RuntimeError("no")

        self.build(1)
        for number, again in ((2, False), (1, True)):
            with self.assertRaisesRegex(RuntimeError, "no"):
                builds.kept(builds.digest(number), fail, again)
        self.assertEqual(self.names(), {builds.digest(1)})
        self.assertEqual(self.build(1), "number 1")

    def test_another_process_was_faster(self):
        def meanwhile(place: Path) -> None:
            self.make(place)
            place.with_name(place.name.partition(".")[0]).mkdir()
            (place.with_name(place.name.partition(".")[0]) / "result").write_text("theirs")

        place = builds.kept(builds.digest(1), meanwhile)
        self.assertEqual((place / "result").read_text(), "theirs")
        self.assertEqual(self.names(), {builds.digest(1)})

    def used(self, number: int | str, days: float, kind: str = "", end: str = "") -> str:
        """Set how long ago a build has been used, and give its name."""
        name = f"{kind}{builds.digest(number)}{end}"
        (self.path / name).mkdir(parents=True, exist_ok=True)
        os.utime(self.path / name, (time.time() - days * DAY,) * 2)
        return name

    def test_only_so_many_builds_stay(self):
        for kind, other, count in (("", "assets-", builds.COUNT), ("circuit-", "steps-", builds.FEW)):
            with self.subTest(kind):
                self.made.clear()
                # In this order, the first one is used once more after the others.
                names = [self.used(number, 1 - number / 100, kind) for number in range(count)]
                others = [self.used(number, 1, other) for number in range(count)]
                builds.kept(names[0], self.make)
                self.build(count, kind)
                self.assertEqual(len(self.made), 1)
                names.append(f"{kind}{builds.digest(count)}")
                self.assertEqual(self.names(), set(names) - {names[1]} | set(others))
                shutil.rmtree(self.path)

    def test_nothing_stays_unused_for_long(self):
        old, new = builds.DAYS + 0.01, builds.DAYS - 0.01
        stay = [self.used(1, new), self.used(2, new, "assets-"), self.used(3, 0.5 / 24, end=".123")]
        for number, days, kind, end in ((4, old, "", ""), (5, old, "assets-", ""), (6, 1.5 / 24, "", ".123")):
            self.used(number, days, kind, end)
        (self.path / "mine").mkdir()
        os.utime(self.path / "mine", (0, 0))
        self.build(7)
        self.assertEqual(self.names(), {*stay, builds.digest(7), "mine"})

    def test_clearing(self):
        self.build(1)
        self.build(1, "assets-")
        for name in ("mine", "slq2d"):
            (self.path / name).mkdir()
            (self.path / name / "file").write_bytes(bytes(2 ** 20))
        self.assertEqual(builds.clear(), f"removed 1 MiB from {self.path}")
        self.assertEqual(self.names(), {"mine"})


class EvaluatedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.slq2d = find_slq2d()
        directory = tempfile.TemporaryDirectory(prefix="silq-doom-")
        cls.addClassCleanup(directory.cleanup)
        cls.path = Path(directory.name)
        variables = patch.dict(os.environ, {"DOOM_SLQ_CACHE": str(cls.path / "kept"), "SLQ2D_CACHE": ""})
        variables.start()
        cls.addClassCleanup(variables.stop)
        (cls.path / "some.slq").write_text("""
def item(const x:!int[32][],i:!ℕ){ return x[i]; }
def wait(){ i:=0:!int[32]; while i=0{ i=i div 2; } return i; }
""", encoding="utf-8")

    def evaluated(self, *expressions: str, **options) -> list[str]:
        return builds.evaluated(self.slq2d, expressions, ["some.slq"], self.path, **options)

    def test_values(self):
        for _ in range(2):
            self.assertEqual(self.evaluated("item([1,2,3]:!int[32][],1)", "1+2"), ["2", "3"])
        self.assertTrue((self.path / "kept" / "slq2d").is_dir())

    def test_what_fails(self):
        for expressions, message in (
            (["item([1,2,3]:!int[32][],7)", "1+2"], "1 of 2 values:\n.*out of bounds"),
            (["1+2", "nothing(1)"], "0 of 2 values:\n.*undefined identifier"),
        ):
            with self.subTest(expressions=expressions), self.assertRaisesRegex(RuntimeError, message):
                self.evaluated(*expressions)

    def test_a_program_that_does_not_end_is_stopped(self):
        self.evaluated("1+2")  # the runtime of slq2d is built with the first program
        with self.assertRaises(subprocess.TimeoutExpired):
            self.evaluated("wait()", timeout=10)
        running = subprocess.run(["ps", "-A", "-o", "args="], text=True, capture_output=True, check=True).stdout
        self.assertNotIn(str(self.path / "kept"), running)
