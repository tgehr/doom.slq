# SPDX-License-Identifier: GPL-2.0-or-later
"""How tables are written into the generated module.

Several numbers share an entry of a table where they are used together or follow
each other.  So there are fewer entries to select from, and fewer to compile: each
costs slq2d about a kilobyte of memory.
"""

from __future__ import annotations

from itertools import accumulate
import re
from typing import Iterable, Sequence

from tools.wad import WadError

Table = tuple[str, str, Sequence[int]]  # name, type of an entry, entries
WORD = 64


def starts(sizes: Iterable[int]) -> list[int]:
    """Where each of these parts of a table starts."""
    return [0, *accumulate(sizes)][:-1]


def bits_of(name: str, values: Sequence[int], silq_type: str) -> int:
    """The bits of a number.  Silq would take the low bits of one that does not fit, so that is an error."""
    kind, bits = re.fullmatch(r"(u?int)\[(\d+)\]", silq_type).groups()
    least = 0 if kind == "uint" else -(1 << int(bits) - 1)
    if values and not least <= min(values) <= max(values) < least + (1 << int(bits)):
        raise WadError(f"{name} has numbers from {min(values)} to {max(values)}, which do not fit {silq_type}")
    return int(bits)


def packed(name: str, *fields: tuple[str, Sequence[int]]) -> Table:
    """A table of records: (type, values) for each field, the first of them in the lowest bits."""
    words, place = [0] * len(fields[0][1]), 0
    for silq_type, values in fields:
        bits = bits_of(name, values, silq_type)
        words = [word | (value & (1 << bits) - 1) << place for word, value in zip(words, values, strict=True)]
        place += bits
    if place > WORD:
        raise ValueError(f"an entry of {name} would have {place} bits")
    return name, f"uint[{WORD}]", words


def packed_list(name: str, silq_type: str, values: Sequence[int]) -> Table:
    """A table in which as many numbers as fit share an entry, and the last one is filled with 0."""
    count = WORD // bits_of(name, values, silq_type)
    values = [*values, *[0] * (-len(values) % count)]
    return packed(name, *((silq_type, values[place::count]) for place in range(count)))


def silq_array(name: str, values: Sequence[int], silq_type: str) -> str:
    """Emit a global classical array, avoiding reconstruction at every lookup."""
    bits_of(name, values, silq_type)
    if not values:
        return f"{name}:=[]:!{silq_type}[];"
    lines = [f"{name}:=(["]
    for start in range(0, len(values), 16):
        chunk = ",".join(str(value) for value in values[start : start + 16])
        lines.append(f"\t{chunk},")
    lines.append(f"]:!{silq_type}[]);")
    return "\n".join(lines)


def scalars(values: Iterable[tuple[str, int]]) -> str:
    """Natural numbers as global constants, which can also be part of a type."""
    return "\n".join(f"{name}:={value};" for name, value in values)
