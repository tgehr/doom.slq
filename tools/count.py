#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""How large a step of the game is if nothing is left out: every branch, and every round of every loop.

What depends on the state of the game is in qubits.  In a circuit such a condition decides whether something has an
effect, but not whether it is there: both branches are, a loop runs to its end although a return has been reached, and a
function that calls itself does so until something classical stops it.  A condition that has something classical in it, and
something that depends on the state, is in qubits, too.  slq2d runs only what is needed for one state, so it does not show
what that comes to.

This goes through the source as such a circuit would and counts operations: operators, places in arrays, assignments, calls,
rounds and returns.  For an array that is indexed with a number from the state, all entries matter that this can lead to, so these
are counted on their own.  Where a place is known up to a multiple of a power of two, as in 32 * thing + 5, that is only every so
many of them.

From the widths of numbers it also estimates how many of its gates have two controls (Toffoli gates), as simple circuits for all of that
would have them, before anything has been uncomputed: as many as there are bits for a sum, a comparison or a choice, half the square of
that for a product, one for each entry of a constant table, and for those of an array from the state one for each of their bits.

A circuit can also have each function once, and call it wherever it is needed.  Two calls are one of the same function if
what they give it that is classical is the same.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable
from pathlib import Path
import re
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import silq_syntax

ROOT = Path(__file__).resolve().parents[1]
ASSETS = "generated.doom1_assets"
TABLE = re.compile(r"^(\w+):=\[(.*)\]:!\w+\[\d+\]\[\];$", re.M)
STEP = "gameStep[320,200,false,true,true]"


class Qubits:
    """A value that depends on the state: an array with so many entries, or something else if there is no number.

    What it leaves over when it is divided by ``unit``, a power of two, is always ``rest``, or a number that nobody has asked for.
    It, or an entry, has so many bits.
    """

    __slots__ = ("length", "unit", "rest", "bits")

    def __init__(self, length: int | None = None, unit: int = 1, rest: int | None = 0, bits: int = 32):
        self.length, self.unit, self.rest, self.bits = length, unit, rest, bits


ONE = Qubits()
BIT = Qubits(bits=1)
RECORD = 4096  # the largest unit that is told from others; no record or block of a list has more entries
KNOWN = 1 << 64  # the unit of a number that does not depend on the state


class Table:
    """A long array of the generated module, which is only taken apart if somebody asks for what is in it."""

    def __init__(self, name: str, text: str):
        self.name, self.text, self.length = name, text, text.count(",") + 1 if text.strip() else 0
        self.values: list[int] | None = None

    def __getitem__(self, place: int) -> int:
        if self.values is None:
            self.values = [int(value) for value in self.text.split(",")] if self.length else []
        return self.values[place]


class Later:
    """A classical value that is only computed if somebody asks for it, and whether what it is made of has to do with the number of a round."""

    def __init__(self, compute: Callable[[], Any], *parts: Any):
        self.compute, self.value, self.changes = compute, None, any(map(changing, parts))

    def ask(self) -> Any:
        if self.compute is not None:
            self.value, self.compute = self.compute(), None
        return self.value


class Round:
    """The number of a round of a loop, or something that follows from it, which notes whether anything has depended on it."""

    def __init__(self, value: Any):
        self.value, self.asked = value, False

    def ask(self) -> Any:
        self.asked = True
        return plain(self.value)


def changing(value: Any) -> bool:
    """Whether a value can be another one in another round."""
    return isinstance(value, Round) or isinstance(value, Later) and value.changes


class Returned(Exception):
    """A return that is reached whatever the state is."""


class Counts:
    """Of a function, without the functions that it calls: its operations, its calls, where it looks through arrays, and gates."""

    def __init__(self):
        self.operations, self.calls, self.looks = 0, Counter(), Counter()  # of the last, by how many entries matter
        self.gates: Counter[str] = Counter()  # by what they are for: KINDS
        self.result: Any = None

    def add(self, other: Counts, times: int) -> None:
        self.operations += other.operations * times
        for mine, others in ((self.calls, other.calls), (self.looks, other.looks), (self.gates, other.gates)):
            for key, number in others.items():
                mine[key] += number * times


def plain(value: Any) -> Any:
    while isinstance(value, (Later, Round)):
        value = value.ask()
    return value


def in_qubits(value: Any) -> bool:
    return isinstance(value, Qubits) or isinstance(value, (tuple, list)) and any(map(in_qubits, value))


def length(value: Any) -> int | None:
    value = plain(value)
    return value.length if isinstance(value, (Qubits, Table)) else len(value) if isinstance(value, (tuple, list)) else None


def width(value: Any) -> int:
    """How many bits a number has, or an entry of an array."""
    if isinstance(value, Qubits):
        return value.bits
    if isinstance(value, bool):
        return 1
    return max(map(width, value), default=0) if isinstance(value, (tuple, list)) else 32


def in_numbers(value: Any) -> int:
    """How many bits of a value from the state are not in arrays."""
    if isinstance(value, Qubits):
        return value.bits if value.length is None else 0
    return sum(map(in_numbers, value)) if isinstance(value, tuple) else 0


def digits(number: int) -> int:
    """How many sums or differences multiplying by a number takes, plus 1."""
    return ((3 * abs(number)) ^ abs(number)).bit_count()


def gates_of(sign: str, one: Any, other: Any) -> tuple[str, int]:
    """What an operator takes if at least one of two numbers depends on the state."""
    bits = max(width(each) for each in (one, other) if isinstance(each, Qubits))
    known = next((each for each in (one, other) if not isinstance(each, Qubits)), None)
    if sign in ("*", "div", "%"):
        known = plain(known) if isinstance(known, Later) else known
        if known is None:
            return "products", bits * bits // (2 if sign == "*" else 1)
        if not isinstance(known, int):
            return "products", bits * bits // 4  # the number of a round
        if sign == "*":
            return "products", max(digits(known) - 1, 0) * bits
        size = abs(known).bit_length()
        return "products", 0 if known & (known - 1) == 0 else max(bits - size + 1, 0) * (size + 1)
    if sign in ("&", "|", "~") and known is not None or sign == "~":
        return "sums", 0
    return "sums", bits


def qubits(value: Any) -> int:
    """How many bits of a value depend on the state."""
    value = plain(value)
    if isinstance(value, Qubits):
        return value.bits * (1 if value.length is None else value.length)
    return sum(map(qubits, value)) if isinstance(value, (tuple, list)) else 0


def shape(value: Any) -> Any:
    """What of a value matters for what is done with it, as a key."""
    if isinstance(value, Table):
        return value.name
    if isinstance(value, Qubits):
        return Qubits, value.length, value.unit, value.rest, value.bits
    if isinstance(value, (tuple, list)):
        return type(value).__name__, *map(shape, value)
    return id(value) if isinstance(value, (Later, Round)) else value


def merged(one: Any, other: Any) -> Any:
    """What is one or the other, depending on the state."""
    if isinstance(one, (tuple, list)) and isinstance(other, (tuple, list)) and len(one) == len(other):
        return tuple(map(merged, one, other))
    bits = max((width(each) for each in (one, other) if isinstance(each, Qubits)), default=width(one))
    if length(one) is not None or length(other) is not None:
        return Qubits(length(one) if length(one) == length(other) else None, bits=bits)
    (unit, rest), (other_unit, other_rest) = remainder(one), remainder(other)
    if rest is None or other_rest is None:
        return Qubits(bits=bits)
    return multiple(min(unit, other_unit, lowest_bit(rest - other_rest)), rest, bits)


def multiple(unit: int, rest: int | None, bits: int) -> Qubits:
    unit = min(unit, RECORD)
    return Qubits(None, unit, None if rest is None else rest % unit, bits) if unit > 1 else Qubits(bits=bits)


def lowest_bit(number: int) -> int:
    return number & -number or KNOWN


def remainder(value: Any) -> tuple[int, int | None]:
    """The unit and the rest of a number.  That of the number of a round is there, but nobody asks for it."""
    if changing(value):
        return KNOWN, None
    value = plain(value)
    return (value.unit, value.rest) if isinstance(value, Qubits) else (KNOWN, value % KNOWN) if isinstance(value, int) else (1, 0)


def combined(sign: str, one: Any, other: Any) -> Qubits:
    """What is known of the result if at least one of two numbers depends on the state."""
    if sign in ("=", "≠", "<", ">", "<=", ">=", "&&", "||"):
        return BIT
    bits = max(width(each) for each in (one, other) if isinstance(each, Qubits))
    unknown = any(isinstance(each, Qubits) and each.unit == 1 for each in (one, other))
    if sign not in ("+", "-", "sub", "*", "div", "&") or unknown and sign in ("+", "-", "sub"):
        return Qubits(bits=bits)
    (a, r), (b, s) = remainder(one), remainder(other)
    if sign in ("+", "-", "sub"):
        unit, rest = min(a, b), None if r is None or s is None else r + s if sign == "+" else r - s
    elif sign == "div" and b == KNOWN and s and s == lowest_bit(s) <= a:
        unit, rest = a // s, None if r is None else r // s
    elif r is None or s is None:
        known = s if b == KNOWN else r if a == KNOWN else None
        if sign != "*" or not known:
            return Qubits(bits=bits)
        unit, rest = (a if b == KNOWN else b) * lowest_bit(known), None
    elif sign == "*":
        unit, rest = min(a * b, a * lowest_bit(s), b * lowest_bit(r), KNOWN), r * s
    elif sign == "&" and lowest_bit(s if b == KNOWN else r if a == KNOWN else 1) > 1:
        unit, rest = lowest_bit(s if b == KNOWN else r), 0
    else:
        return Qubits(bits=bits)
    return multiple(unit, rest, bits)


def computed(sign: str, a: Any, b: Any) -> Any:
    if sign == "sub" and b > a:
        raise ValueError(f"{a} sub {b}")
    return {
        "+": lambda: a + b, "-": lambda: a - b, "sub": lambda: a - b, "*": lambda: a * b, "div": lambda: a // b, "%": lambda: a % b, "/": lambda: a / b,
        "^": lambda: a**b, "&": lambda: a & b, "|": lambda: a | b, "=": lambda: a == b, "≠": lambda: a != b,
        "<": lambda: a < b, ">": lambda: a > b, "<=": lambda: a <= b, ">=": lambda: a >= b,
    }[sign]()


class Program:
    """The modules that a function needs, and what has been counted of them."""

    def __init__(self, module: str, assets: Path, root: Path = ROOT):
        self.assets, self.root, self.functions, self.constants, self.types = assets, root, {}, {}, {}
        self.known: dict[str, Any] = {"true": True, "false": False}
        self.counted: dict[tuple, Counts | None] = {}
        self.asked: dict[tuple, set[str]] = {}  # what functions need to know of the numbers of rounds that they are given
        self.now, self.file, self.exact = Counts(), "", False  # exact: everything is classical, and its value is wanted
        self.inside = ""  # the function that is counted now
        self.modules: set[str] = set()
        self.load(module)

    def load(self, module: str) -> None:
        if module in self.modules:
            return
        self.modules.add(module)
        path = self.assets if module == ASSETS else self.root / (module.replace(".", "/") + ".slq")
        text = path.read_text(encoding="utf-8")
        if module == ASSETS:
            self.known.update((name, Table(name, values)) for name, values in TABLE.findall(text))
            text = TABLE.sub("", text)
        for definition in silq_syntax.Reader(text, str(path)).file():
            kind, name = definition[:2]
            if kind == "import":
                self.load(name)
            elif kind == "def":
                self.functions.setdefault(name, []).append(definition)
            else:
                (self.types if kind == "type" else self.constants)[name] = definition[2]

    # --- Types.

    def is_classical(self, kind: tuple) -> bool:
        what = kind[0]
        if what == "name":
            return self.is_classical(self.types[kind[1]]) if kind[1] in self.types else kind[1] in ("ℕ", "ℤ", "ℚ", "ℝ")
        if what == "product":
            return all(map(self.is_classical, kind[1]))
        if what == "call":
            return self.is_classical(self.functions[kind[1][1]][0][5][0][1])
        return what == "classical" or what in ("arrayof", "power") and self.is_classical(kind[1])

    def typed(self, value: Any, kind: tuple, names: dict) -> Any:
        """A value as something of this type has it."""
        what = kind[0]
        if self.exact:
            return value
        if what == "name" and kind[1] in self.types:
            return self.typed(value, self.types[kind[1]], names)
        if what == "call" and kind[1][1] in self.functions:
            _, _, _, parameters, _, statements, *_ = self.functions[kind[1][1]][0]
            given = [self.value(each, names) for each in kind[2]]
            return self.typed(value, statements[0][1], {name: each for (name, _), each in zip(parameters, given)})
        if self.is_classical(kind):
            return value
        if what == "product":
            parts = value if isinstance(value, (tuple, list)) and len(value) == len(kind[1]) else [ONE] * len(kind[1])
            return tuple(self.typed(part, each, names) for part, each in zip(parts, kind[1]))
        if what == "power":
            return Qubits(self.number(kind[2], names), bits=self.bits(kind[1], names))
        if what == "arrayof":
            return Qubits(length(value), bits=self.bits(kind[1], names))
        bits = self.bits(kind, names)
        return multiple(*remainder(value), bits) if what == "index" and kind[1][1] in ("int", "uint") else Qubits(bits=bits)

    def bits(self, kind: tuple, names: dict) -> int:
        """How many a value of this type has."""
        found = self.typed(ONE, kind, names) if kind != ("name", "𝔹") and kind[0] != "index" else None
        if found is None:
            return 1 if kind[0] == "name" else self.number(kind[2][0], names)
        parts = found if isinstance(found, tuple) else (found,)
        return sum(each.bits * (1 if each.length is None else each.length) for each in parts if isinstance(each, Qubits))

    def converted(self, value: Any, kind: tuple, names: dict) -> Any:
        """A classical value as something of another type."""
        while kind[0] == "classical" or kind[0] == "name" and kind[1] in self.types:
            kind = kind[1] if kind[0] == "classical" else self.types[kind[1]]
        if kind[0] == "power" and kind[1] == ("name", "𝔹") and isinstance(value, int):
            return [bool(value >> bit & 1) for bit in range(self.number(kind[2], names))]
        if kind[0] == "index" and isinstance(value, (list, tuple)):
            value = sum(bool(plain(bit)) << place for place, bit in enumerate(value))
        if kind[0] == "index" and isinstance(value, int):
            bits = self.number(kind[2][0], names)
            value = int(value) & (1 << bits) - 1
            return value - (1 << bits) if kind[1][1] == "int" and value >> bits - 1 else value
        return value

    # --- Expressions.

    def number(self, expression: tuple, names: dict) -> Any:
        value = plain(self.value(expression, names))
        if isinstance(value, Qubits):
            raise ValueError(f"{expression} depends on the state")
        return value

    def named(self, name: str, names: dict) -> Any:
        if name in names:
            return names[name]
        if name not in self.known:
            if name in self.functions:
                return "function", name, ()
            self.known[name] = self.exactly(lambda: self.value(self.constants[name], {}))
        return self.known[name]

    def exactly(self, compute: Callable[[], Any]) -> Any:
        """A classical value, whose computation is not counted."""
        before = self.now, self.exact
        self.now, self.exact = Counts(), True
        try:
            return plain(compute())
        finally:
            self.now, self.exact = before

    def look(self, array: Any, place: Qubits, expression: tuple) -> None:
        size = length(array)
        if size == 0:
            # That there is nothing is known before, so this fails wherever it is in a circuit.
            raise LookupError(f"{self.inside} looks into {expression[1] if expression[0] == 'name' else 'an array'}, which has no entries")
        entries = -(-(64 if size is None else size) // place.unit)  # a number without a length has bits
        self.now.looks[entries] += 1
        if size is None or in_qubits(array):
            self.now.gates["arrays"] += entries * (1 if size is None else width(array))
        else:
            self.now.gates["tables"] += entries

    def value(self, expression: tuple, names: dict) -> Any:
        what = expression[0]
        if what == "number":
            return expression[1]
        if what == "name":
            return self.named(expression[1], names)
        if what == "tuple":
            return tuple(self.value(each, names) for each in expression[1])
        if what == "array":
            return [self.value(each, names) for each in expression[1]]
        if what == "call":
            return self.call(expression, names)
        if what == "operator":
            return self.operator(expression, names)
        if what == "index":
            return self.entry(expression, names)
        one = None if what == "choice" else self.value(expression[2 if what in ("unary", "cast") else 1], names)
        if what == "choice":
            condition = self.value(expression[1], names)
            if not isinstance(condition, Qubits):
                return self.value(expression[2 if plain(condition) else 3], names)
            self.now.operations += 1
            result = merged(self.value(expression[2], names), self.value(expression[3], names))
            self.now.gates["choices"] += in_numbers(result)
            return result
        if what == "unary":
            self.now.operations += 1
            if isinstance(one, Qubits):
                self.now.gates["sums"] += one.bits if expression[1] == "-" else 0
                return Qubits(one.length, bits=one.bits)
            one = plain(one)
            return -one if expression[1] == "-" else not one if expression[1] == "!" else ~one
        if what == "cast":
            kind = expression[3]
            if isinstance(one, (int, float)) and not self.is_classical(kind) and not self.exact:
                return self.typed(one, kind, names)  # a literal
            self.now.operations += expression[1] != ":"
            if isinstance(one, (Later, Round)) and self.is_classical(kind):
                return Later(lambda: self.converted(plain(one), kind, names), one)
            return self.converted(plain(one), kind, names) if self.exact or self.is_classical(kind) else self.typed(one, kind, names)
        if what == "slice":
            first, last = self.number(expression[2], names), self.number(expression[3], names)
            self.now.operations += 1
            return Qubits(last - first, bits=width(plain(one)) if length(one) is not None else 1) if isinstance(plain(one), Qubits) else plain(one)[first:last]
        if what == "member" and expression[2] == "length":
            return length(one)
        raise NotImplementedError(what)

    def entry(self, expression: tuple, names: dict) -> Any:
        """An entry of an array or a tuple, or a function with its first arguments."""
        value = self.value(expression[1], names)
        if isinstance(value, tuple) and value and value[0] == "function":
            return "function", value[1], tuple(self.number(each, names) for each in expression[2])
        for each in expression[2]:
            place, value = self.value(each, names), plain(value)
            self.now.operations += 1
            if isinstance(place, Qubits):
                self.look(value, place, expression[1])
            if isinstance(place, Qubits) or isinstance(value, Qubits):
                value = Qubits(bits=1 if length(value) is None else width(value))
            elif isinstance(value, Table) or isinstance(place, (Later, Round)) and not in_qubits(value):
                value = Later(lambda table=value, place=place: table[plain(place)], place)
            else:
                value = value[plain(place)]
        return value

    def operator(self, expression: tuple, names: dict) -> Any:
        _, sign, one, other = expression
        a = self.value(one, names)
        if sign in ("&&", "||") and not isinstance(a, Qubits):
            if bool(plain(a)) != (sign == "||"):
                return self.value(other, names)
            # That settles it.  But if the other one is in qubits, so is this, and a condition on it has both of its branches.
            return Qubits(bits=1) if not self.exact and self.is_quantum(other, names) else a
        b = self.value(other, names)
        self.now.operations += 1
        if sign == "~":
            if in_qubits(a) or in_qubits(b):
                sizes = length(a), length(b)
                return Qubits(None if None in sizes else sum(sizes), bits=max(width(plain(a)), width(plain(b))))
            return [*plain(a), *plain(b)]
        if in_qubits(a) or in_qubits(b):
            if isinstance(a, Qubits) or isinstance(b, Qubits):
                self.takes(sign, a, b)
            return combined(sign, a, b)
        if isinstance(a, (Later, Round)) or isinstance(b, (Later, Round)):
            return Later(lambda: computed(sign, plain(a), plain(b)), a, b)
        return computed(sign, a, b)

    def is_quantum(self, expression: tuple, names: dict) -> bool:
        """Whether a value is in qubits.  It is not computed, so that does not count."""
        before, self.now = self.now, Counts()
        try:
            return in_qubits(self.value(expression, dict(names)))
        finally:
            self.now = before

    def takes(self, sign: str, one: Any, other: Any) -> None:
        kind, gates = gates_of(sign, one, other)
        self.now.gates[kind] += gates

    # --- Functions.

    def call(self, expression: tuple, names: dict) -> Any:
        _, function, given = expression
        name = function[1] if function[0] == "name" else None
        values = [self.value(each, names) for each in given]
        if name in ("dup", "measure"):
            return values[0]
        if name in ("vector", "array"):
            size = plain(values[0])
            return Qubits(size, bits=values[1].bits) if isinstance(values[1], Qubits) else [values[1]] * size
        self.now.operations += 1
        _, name, square = self.value(function, names)
        same = [each for each in self.functions[name] if len(each[3]) == len(values)] or self.functions[name]
        definition = next((each for each in same if each[7] == self.file), same[0])
        _, _, first, parameters, _, _, _, path = definition
        inner = dict(zip((each for each, _ in first), square))
        if len(values) == 1 and len(parameters) > 1:
            values = list(values[0])
        title = f"{name} ({Path(path).stem})" if len(self.functions[name]) > 1 else name
        asked = self.asked.setdefault((title, square), set())
        while True:
            numbers = {}
            for (parameter, kind), value in zip(parameters, values, strict=True):
                if not (self.is_classical(kind) or self.exact):
                    inner[parameter] = self.typed(value, kind, inner)
                elif isinstance(value, (Later, Round)) and not self.exact and parameter not in asked:
                    inner[parameter] = numbers[parameter] = Round(value)
                else:
                    inner[parameter] = plain(value)
            if self.exact:
                return self.run(definition, inner)
            key = title, square, tuple("some number" if each in numbers else shape(inner[each]) for each, _ in parameters)
            if key in self.counted:
                break
            before, self.now, self.counted[key] = (self.now, self.inside), Counts(), None
            self.inside = key[0]
            self.now.result = self.run(definition, inner)
            (self.now, self.inside), self.counted[key] = before, self.now
            if not any(each.asked for each in numbers.values()):
                break
            # It matters which number that is, so it is one of those from now on.
            asked.update(each for each, number in numbers.items() if number.asked)
            del self.counted[key]
        counted = self.counted[key]
        if counted is None:
            raise RecursionError(f"{name} calls itself, and nothing classical ends that")
        self.now.calls[key] += 1
        if values and not any(map(in_qubits, values)):
            # Something may need to know what that is, such as how far a loop goes.
            return Later(lambda: self.exactly(lambda: self.run(definition, {**inner, **{each: plain(value) for (each, _), value in zip(parameters, values)}})), *values)
        return counted.result

    def run(self, definition: tuple, given: dict) -> Any:
        names = dict(given)
        before, self.file = self.file, definition[7]
        try:
            self.block(definition[5], names)
        except Returned:
            pass
        finally:
            self.file = before
        return names.get("return")

    # --- Statements.  Beside the variables, ``names`` has what a function returns, and whether a condition on qubits is around.

    def block(self, statements: list[tuple], names: dict) -> None:
        for statement in statements:
            getattr(self, "do_" + statement[0])(*statement[1:], names)

    def do_do(self, expression: tuple, names: dict) -> None:
        self.value(expression, names)

    def do_return(self, expression: tuple, names: dict) -> None:
        value = self.value(expression, names)
        self.now.operations += 1
        names["return"] = merged(names["return"], value) if "return" in names else value
        if "condition" not in names:
            raise Returned

    def do_if(self, condition: tuple, then: list[tuple], otherwise: list[tuple], names: dict) -> None:
        holds = self.value(condition, names)
        if not isinstance(holds, Qubits):
            self.block(then if plain(holds) else otherwise, names)
            return
        self.now.operations += 1
        ways = [{**names, "condition": True} for _ in range(2)]
        self.block(then, ways[0])
        self.block(otherwise, ways[1])
        for name in ways[0].keys() & ways[1].keys() - {"condition", "return"}:
            one, other = ways[0][name], ways[1][name]
            if name not in names or one is not names[name] or other is not names[name]:
                names[name] = one if shape(one) == shape(other) else merged(one, other)
        found = [way["return"] for way in ways if "return" in way]
        if found:
            names["return"] = found[0] if len(found) == 1 else merged(*found)

    def do_for(self, name: str, over: tuple, statements: list[tuple], names: dict) -> None:
        if over[0] == "range":
            rounds: Any = range(self.number(over[1], names), self.number(over[2], names))
        else:
            array = plain(self.value(over, names))
            rounds = [Qubits(bits=array.bits)] * array.length if isinstance(array, Qubits) else array
        hidden, known, at = names.get(name), set(names), 0
        while at < len(rounds):
            before, self.now = self.now, Counts()
            outer = {each: value for each, value in names.items() if each != name}
            number = names[name] = rounds[at] if self.exact else Round(rounds[at])
            self.block(statements, names)
            for each in names.keys() - known - {"return", name}:
                del names[each]
            # What is known of a number has to hold in every round.
            changed = {each for each, value in outer.items() if shape(value) != shape(names[each])} if not self.exact else set()
            for each in changed:
                if isinstance(names[each], Qubits) and names[each].length is None:
                    names[each] = merged(outer[each], names[each])
            # If all of it is as it was before, and the number of the round has not mattered, the others are the same.
            same = not self.exact and not number.asked and not changed and names.keys() - {name} <= outer.keys()
            times = len(rounds) - at if same else 1
            self.now.operations += 1
            before.add(self.now, times)
            self.now, at = before, at + times
        names.pop(name, None)
        if name in known:
            names[name] = hidden

    def do_assign(self, sign: str, place: tuple, expression: tuple, names: dict) -> None:
        value = self.value(expression, names)
        self.now.operations += 1
        if sign not in (":=", "="):
            old = self.value(place, names)
            self.now.operations += 1
            if in_qubits(old) or in_qubits(value):
                self.takes(sign[:-1], old, value)
                value = combined(sign[:-1], old, value)
            else:
                value = computed(sign[:-1], plain(old), plain(value))
        elif sign == "=" and "condition" in names:
            self.now.gates["choices"] += in_numbers(value)
        self.put(place, value, names)

    def put(self, place: tuple, value: Any, names: dict) -> None:
        what = place[0]
        if what == "name":
            names[place[1]] = value
        elif what == "tuple":
            value = plain(value)
            for each, part in zip(place[1], [ONE] * len(place[1]) if isinstance(value, Qubits) else value, strict=True):
                self.put(each, part, names)
        elif what == "index":
            array, at = plain(self.value(place[1], names)), self.value(place[2][0], names)
            self.now.operations += 1
            if isinstance(at, Qubits):
                self.look(array, at, place[1])
            if isinstance(array, Qubits):
                return
            if isinstance(at, (Qubits, Round)):
                self.put(place[1], Qubits(len(array), bits=max(width(array), width(value))), names)
            else:
                new = [*array[:plain(at)], value, *array[plain(at) + 1:]]
                self.put(place[1], tuple(new) if isinstance(array, tuple) else new, names)
        else:
            raise NotImplementedError(what)

    # --- What it comes to.

    def count(self, call: str) -> Step:
        """All of a function, given as its name and what stands behind that in square brackets."""
        name, square = re.fullmatch(r"(\w+)(?:\[(.*)\])?", call).groups()
        first = [plain(self.value(silq_syntax.Reader(each, call).expression(), {})) for each in square.split(",")] if square else []
        definition = self.functions[name][0]
        names = dict(zip((each for each, _ in definition[2]), first))
        given = {each: 0 if self.is_classical(kind) else self.typed(ONE, kind, names) for each, kind in definition[3]}
        self.now = Counts()
        function = ("index", ("name", name), [("name", f"[{place}]") for place in range(len(first))]) if first else ("name", name)
        self.call(("call", function, [("name", each) for each in given]), {**given, **{f"[{place}]": each for place, each in enumerate(first)}})
        # Its type can have others in it.
        return Step(self.counted, next(key for key in self.now.calls if key[0] == name))


class Step:
    """A function with all that it calls."""

    def __init__(self, counted: dict[tuple, Counts], first: tuple):
        self.counted, self.first = counted, first
        order: list[tuple] = []  # what is called before who calls it

        def visit(key: tuple) -> None:
            if key not in seen:
                seen.add(key)
                for each in counted[key].calls:
                    visit(each)
                order.append(key)

        seen: set[tuple] = set()
        visit(first)
        self.operations: dict[tuple, int] = {}
        self.gates: dict[tuple, int] = {}
        for key in order:
            self.operations[key] = counted[key].operations + sum(times * self.operations[each] for each, times in counted[key].calls.items())
            self.gates[key] = counted[key].gates.total() + sum(times * self.gates[each] for each, times in counted[key].calls.items())
        self.times = Counter({first: 1})
        for key in reversed(order):
            for each, times in counted[key].calls.items():
                self.times[each] += times * self.times[key]
        self.looks: Counter[int] = Counter()
        self.kinds: Counter[str] = Counter()
        for key in order:
            for kind, gates in counted[key].gates.items():
                self.kinds[kind] += gates * self.times[key]
            for size, times in counted[key].looks.items():
                self.looks[size] += times * self.times[key]

    def total(self) -> int:
        return self.operations[self.first]

    def entries(self) -> int:
        return sum(size * times for size, times in self.looks.items())

    def qubits(self) -> int:
        """How many bits of what comes out depend on the state."""
        return qubits(self.counted[self.first].result)

    def once(self) -> tuple[int, int, int]:
        """How many functions there are, and the operations and gates in them, if each is there only once."""
        each = [self.counted[key] for key in self.operations]
        return len(each), sum(one.operations for one in each), sum(one.gates.total() for one in each)

    def lines(self, least: float, deepest: int, gates: bool = False) -> list[str]:
        """The functions that make up at least such a share of everything, with what each comes to below who calls it."""
        found, all_of = [], self.gates if gates else self.operations

        def show(key: tuple, times: int, depth: int) -> None:
            name, square, _ = key
            arguments = f"[{','.join(str(each).lower() if isinstance(each, bool) else str(each) for each in square)}]" if square else ""
            found.append(f"{'  ' * depth}{name}{arguments} × {times:,}: {times * all_of[key]:,}")
            if depth < deepest:
                for each, more in sorted(self.counted[key].calls.items(), key=lambda pair: -pair[1] * all_of[pair[0]]):
                    if times * more * all_of[each] >= least * all_of[self.first]:
                        show(each, times * more, depth + 1)

        show(self.first, 1, 0)
        return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("function", nargs="?", default=STEP, help=f"which function, with what it has in square brackets (default: {STEP})")
    parser.add_argument("--assets", type=Path, default=ROOT / "generated/doom1_assets.slq", help="the module that has been generated (default: %(default)s)")
    parser.add_argument("--module", default="src.doom", help="where the function is (default: %(default)s)")
    parser.add_argument("--share", type=float, default=1, metavar="PERCENT", help="show the functions that make up so much of it (default: %(default)s)")
    parser.add_argument("--depth", type=int, default=5, help="and are called no deeper than this (default: %(default)s)")
    parser.add_argument("--arrays", type=int, default=0, metavar="N", help="also show how often it is how many entries, for the N that make up most of them")
    parser.add_argument("--gates", action="store_true", help="show how many gates the functions take, and not how many operations")
    args = parser.parse_args(argv)
    sys.setrecursionlimit(100_000)
    step = Program(args.module, args.assets).count(args.function)
    print("\n".join(step.lines(args.share / 100, args.depth, args.gates)))
    print(f"operations: {step.total():,}")
    print(f"gates with two controls, about: {step.gates[step.first]:,} ({', '.join(f'{number:,} for {kind}' for kind, number in step.kinds.most_common())})")
    print(f"places in arrays that depend on the state: {sum(step.looks.values()):,}, which can be {step.entries():,} entries in all")
    for size, times in sorted(step.looks.items(), key=lambda pair: -pair[0] * pair[1])[:args.arrays]:
        print(f"  {times:,} times one of {size:,}: {size * times:,}")
    functions, operations, gates = step.once()
    print(f"with each function there only once: {functions:,} functions, {operations:,} operations, and about {gates:,} gates with two controls")
    print(f"qubits that come out: {step.qubits():,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
