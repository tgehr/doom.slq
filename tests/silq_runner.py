# SPDX-License-Identifier: GPL-2.0-or-later
"""Evaluate Silq expressions for the tests, through slq2d.

A ``Project`` is a temporary directory laid out like this repository: the
sources of the port next to a generated asset module of the caller's choice.
``Project.evaluate`` has slq2d make one program for any number of expressions,
so a test that needs many frames pays for one build, and for none if there is
that program already (see tools/builds.py).
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from tools import builds

ROOT = Path(__file__).resolve().parents[1]


def find_slq2d() -> str:
    """The slq2d executable (SLQ2D, else the submodule's build), or skip the test."""
    candidate = os.environ.get("SLQ2D") or str(ROOT / "slq2d" / "build" / "slq2d")
    # The Makefile passes a path relative to the project root.
    found = shutil.which(candidate) or shutil.which(str(ROOT / candidate))
    if found is None:
        raise unittest.SkipTest(f"slq2d not found at {candidate}; run `make slq2d` or set SLQ2D")
    return str(Path(found).resolve())


def parse(text: str):
    """A printed value; Silq writes tuples in parentheses and arrays in brackets."""
    if text.startswith("[") and "(" not in text:
        return json.loads(text)  # with little memory, which matters for lists of frames
    return ast.literal_eval(text)


class Project:
    def __init__(self, assets: str | None = None):
        self.slq2d = find_slq2d()
        self._directory = tempfile.TemporaryDirectory(prefix="silq-doom-")
        self.path = Path(self._directory.name)
        shutil.copytree(ROOT / "src", self.path / "src")
        (self.path / "generated").mkdir()
        if assets is not None:
            self.use(assets)

    def close(self) -> None:
        self._directory.cleanup()

    def use(self, assets: str) -> None:
        """Make ``assets`` the generated module that the sources import."""
        (self.path / "generated" / "doom1_assets.slq").write_text(assets, encoding="utf-8")

    def bound(self, **bounds: int) -> None:
        """Give constants of src/bounds.slq other values."""
        path = self.path / "src" / "bounds.slq"
        text = path.read_text(encoding="utf-8")
        for name, value in bounds.items():
            text, count = re.subn(rf"^{name}:=[^;]*;", f"{name}:={value};", text, flags=re.M)
            if count != 1:
                raise ValueError(f"there is no bound {name}")
        path.write_text(text, encoding="utf-8")

    def evaluate(self, expressions: list[str], sources: str | list[str], timeout: int = 1800) -> list:
        """The values of the expressions, evaluated where the source files are imported.

        A result of quantum type has to be measured by the expression: an
        unmeasured one is printed as a state, not as a value.
        """
        sources = [sources] if isinstance(sources, str) else sources
        return [parse(line) for line in builds.evaluated(self.slq2d, expressions, sources, self.path, timeout)]
