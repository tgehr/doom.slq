# SPDX-License-Identifier: GPL-2.0-or-later
"""Where builds are kept, so that nothing is built twice.

That is in $DOOM_SLQ_CACHE, else in $XDG_CACHE_HOME/doom.slq, else in
~/.cache/doom.slq.  Each build is a directory there whose name is a hash of
everything that it was made from, so one that is found is always what the files
say now.  slq2d keeps the programs that it runs in the same way.  Those of the
tests and previews are in a directory in here, so that they do not push out what
it keeps for others.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import time
from typing import Callable, Sequence

FLAGS = "-O3 -mcpu=native"  # options for the D compiler, those of slq2d
COUNT, DAYS = 10, 30  # how many builds of a kind stay, and for how long after they were used last
HOUR = 3600
# A kind if it is not a program, the hash, and while it is built the number of the process.
NAME = re.compile(r"(?P<kind>[a-z]+-)?[0-9a-f]{40}(?P<unfinished>\.\d+)?")


def directory() -> Path:
    """A variable that is empty counts as not set."""
    if place := os.environ.get("DOOM_SLQ_CACHE"):
        return Path(place).absolute()
    if place := os.environ.get("XDG_CACHE_HOME"):
        return Path(place).absolute() / "doom.slq"
    return Path.home() / ".cache" / "doom.slq"


def digest(*parts: object) -> str:
    """One for everything that a build depends on: files by what is in them, the rest as text."""
    found = hashlib.sha256()
    for part in parts:
        data = part.read_bytes() if isinstance(part, Path) else str(part).encode()
        found.update(b"%d:" % len(data) + data)
    return found.hexdigest()[:40]


def safe(flags: str) -> str:
    """Options for the D compiler, after one that keeps LLVM from making wrong code.

    On x86 it may put two vectors together with an "or" although one of them has bits
    of a sign in a place that is not supposed to matter.  The vectorizer that is turned
    off leaves such vectors when signed numbers are taken out of a word, as they are
    out of the tables.  That goes for LDC 1.42 and 1.43, that is, LLVM 21 and 22; see
    https://github.com/llvm/llvm-project/issues/241253.
    """
    x86 = platform.machine().lower() in ("x86_64", "amd64")
    return f"-disable-slp-vectorization {flags}" if x86 else flags


def kept(name: str, make: Callable[[Path], None], again: bool = False) -> Path:
    """The build of that name.  If there is none, or it is to be made again, ``make`` fills a new directory."""
    place = directory() / name
    if again or not place.is_dir():
        make_room(name)
        unfinished = place.with_name(f"{name}.{os.getpid()}")
        shutil.rmtree(unfinished, ignore_errors=True)
        unfinished.mkdir(parents=True)
        try:
            make(unfinished)
            if again:
                shutil.rmtree(place, ignore_errors=True)
            try:
                unfinished.rename(place)
            except OSError:  # somebody else has been faster
                if not place.is_dir():
                    raise
        finally:
            shutil.rmtree(unfinished, ignore_errors=True)
    os.utime(place)
    return place


def make_room(name: str) -> None:
    """For a build of that name: remove what has not been used for the longest time, and what was never finished."""
    kind, now, count = NAME.fullmatch(name)["kind"], time.time(), 1
    for used, place, match in sorted(_entries(), key=lambda entry: -entry[0]):
        if match["unfinished"]:
            gone = now - used > HOUR
        else:
            count += match["kind"] == kind
            gone = now - used > DAYS * 24 * HOUR or match["kind"] == kind and count > COUNT
        if gone:
            shutil.rmtree(place, ignore_errors=True)


def clear() -> str:
    """Remove every build, also those of slq2d in here, and say what has gone."""
    size = 0
    places = [place for _, place, _ in _entries()]
    if (directory() / "slq2d").is_dir():
        places.append(directory() / "slq2d")
    for place in places:
        size += sum(file.stat().st_size for file in place.rglob("*") if file.is_file() and not file.is_symlink())
        shutil.rmtree(place, ignore_errors=True)
    return f"removed {size / 2 ** 20:.0f} MiB from {directory()}"


def evaluated(slq2d: str, expressions: Sequence[str], sources: Sequence[str], project: Path, timeout: float | None = None) -> list[str]:
    """What slq2d prints for each expression, where the source files are imported.

    It makes one program of them, and unless it has been told where to keep that,
    it does so in here.
    """
    runs = [f"--run={expressions[0]}", *(f"--and-run={each}" for each in expressions[1:])]
    process = subprocess.Popen(
        [slq2d, f"--dflags={safe(FLAGS)}", *runs, *sources], cwd=project, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
        env={**os.environ, "SLQ2D_CACHE": os.environ.get("SLQ2D_CACHE") or str(directory() / "slq2d")},
    )
    try:
        printed, complaints = process.communicate(timeout=timeout)
    except BaseException:  # the program that slq2d has started has to stop, too
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise
    # An expression that fails does not show in the exit status, but it prints no value.
    lines = printed.splitlines()
    if process.returncode or len(lines) != len(expressions):
        raise RuntimeError(
            f"slq2d ended with status {process.returncode} and {len(lines)} of {len(expressions)} values:\n{complaints[-4000:]}"
        )
    return lines


def _entries() -> list[tuple[float, Path, re.Match]]:
    """When each was used last, where it is, and its name.  Nothing else in the directory is ever touched."""
    found = []
    if directory().is_dir():
        for place in directory().iterdir():
            match = NAME.fullmatch(place.name)
            if match and place.is_dir() and not place.is_symlink():
                found.append((place.stat().st_mtime, place, match))
    return found
