# SPDX-License-Identifier: GPL-2.0-or-later
"""Evaluate Silq expressions for the tests, through slq2d.

A ``Project`` is a temporary directory laid out like this repository: the
sources of the port next to a generated asset module of the caller's choice.
``Project.evaluate`` builds one program for any number of expressions and
returns their values, so a test that needs many frames pays for one build.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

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
        self._count = 0
        if assets is not None:
            self.use(assets)

    def close(self) -> None:
        self._directory.cleanup()

    def use(self, assets: str) -> None:
        """Make ``assets`` the generated module that the sources import."""
        (self.path / "generated" / "doom1_assets.slq").write_text(assets, encoding="utf-8")

    def build(self, expressions: list[str], sources: str | list[str], timeout: int = 900) -> Path:
        """Compile a program that prints each expression on a line of its own."""
        self._count += 1
        binary = self.path / f"program{self._count}"
        runs = [f"--run={expressions[0]}", *(f"--and-run={each}" for each in expressions[1:])]
        built = subprocess.run(
            [self.slq2d, f"--exe={binary}", *runs, *([sources] if isinstance(sources, str) else sources)],
            cwd=self.path, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, check=False,
        )
        if built.returncode:
            raise AssertionError(f"slq2d exited with status {built.returncode}:\n{built.stdout[-4000:]}")
        return binary

    def evaluate(self, expressions: list[str], sources: str | list[str], timeout: int = 300) -> list:
        """The values of the expressions, evaluated where the source files are imported.

        A result of quantum type has to be measured by the expression: an
        unmeasured one is printed as a state, not as a value.
        """
        binary = self.build(expressions, sources)
        try:
            ran = subprocess.run(
                [str(binary)], cwd=self.path, text=True, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, timeout=timeout, check=False,
            )
        finally:
            binary.unlink()
        if ran.returncode:
            raise AssertionError(f"the program exited with status {ran.returncode}:\n{ran.stderr[-4000:]}")
        lines = ran.stdout.splitlines()
        if len(lines) != len(expressions):
            raise AssertionError(f"expected {len(expressions)} values, got {ran.stdout[-2000:]!r}")
        return [parse(line) for line in lines]
