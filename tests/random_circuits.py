# SPDX-License-Identifier: GPL-2.0-or-later
"""Random programs in the OpenQASM that ``hqir --qasm --experimental-loops`` writes, to try the simulator in circuit/ on.

They keep to what hqir promises: a subroutine does nothing where its first parameter, one qubit ``c``, is |0⟩, ``t`` is |0⟩ before a call and
after it, ``f`` is |0⟩ before one that does something, and a subroutine with ``_inv`` at the end of its name undoes the one without.

``Program.run`` says what there is in the qubits afterwards.  It does one gate after the other on single qubits.
"""

from __future__ import annotations

from dataclasses import dataclass
import itertools
import random
from typing import Iterable, Sequence

Qubits = list[int]


@dataclass(frozen=True)
class Range:
    """Qubits of a register.  In round i of a loop, they begin at ``at + step * i``."""

    register: str
    at: int
    size: int = 1
    step: int = 0

    def __str__(self) -> str:
        def place(at: int) -> str:
            return f"{at} + {self.step} * i" if self.step > 1 else f"{at} + i" if self.step else str(at)

        if self.step < 0:
            return Range(self.register, self.at, self.size, 9999).__str__().replace("+ 9999", f"- {-self.step}")
        return f"{self.register}[{place(self.at)}]" if self.size == 1 else f"{self.register}[{place(self.at)}:{place(self.at + self.size - 1)}]"

    def of(self, given: dict[str, Qubits], turn: int) -> Qubits:
        at = self.at + self.step * turn
        assert 0 <= at and at + self.size <= len(given[self.register]), (self, turn)
        return given[self.register][at : at + self.size]

    def backwards(self, last: int) -> Range:
        """The same if the rounds go from ``last`` down to 0."""
        return Range(self.register, self.at + self.step * last, self.size, -self.step)


@dataclass(frozen=True)
class Gate:
    """X on a range, or an exchange of two, under conditions on single qubits, or on ranges of the same size for qubit after qubit."""

    targets: tuple[Range, ...]
    controls: tuple[tuple[Range, bool], ...] = ()

    def lines(self, number: int) -> list[str]:
        short = {(1, 0): "x", (1, 1): "cx", (1, 2): "ccx", (2, 0): "swap", (2, 1): "cswap"}
        name = short.get((len(self.targets), len(self.controls) * all(one for _, one in self.controls) or -len(self.controls)))
        if name is None:
            name = "".join("ctrl @ " if one else "negctrl @ " for _, one in self.controls) + short[len(self.targets), 0]
        return [f"{name} {', '.join(map(str, (*(each for each, _ in self.controls), *self.targets)))};"]

    def run(self, bits: list[int], given: dict[str, Qubits], turn: int) -> None:
        targets = [each.of(given, turn) for each in self.targets]
        controls = [(each.of(given, turn), one) for each, one in self.controls]
        for k in range(len(targets[0])):
            if all(bits[qubits[k if len(qubits) > 1 else 0]] == one for qubits, one in controls):
                if len(targets) == 1:
                    bits[targets[0][k]] ^= 1
                else:
                    a, b = targets[0][k], targets[1][k]
                    bits[a], bits[b] = bits[b], bits[a]

    def undone(self, chance: random.Random) -> Gate:
        return self

    def backwards(self, last: int) -> Gate:
        return Gate(tuple(each.backwards(last) for each in self.targets), tuple((each.backwards(last), one) for each, one in self.controls))


@dataclass(frozen=True)
class Call:
    subroutine: Subroutine
    arguments: tuple[tuple[Range, ...], ...]  # each of one range, or of several
    inverse: bool = False

    def lines(self, number: int) -> list[str]:
        found, given = [], []
        for k, argument in enumerate(self.arguments):
            if len(argument) > 1:
                found.append(f"let x{number}_{k} = {' ++ '.join(map(str, argument))};")
            given.append(f"x{number}_{k}" if len(argument) > 1 else str(argument[0]))
        name = self.subroutine.name + "_inv" * (self.inverse and not self.subroutine.items)  # a look into a table undoes itself
        return [*found, f"{name}({', '.join(given)});"]

    def run(self, bits: list[int], given: dict[str, Qubits], turn: int) -> None:
        self.subroutine.run(bits, [[qubit for each in argument for qubit in each.of(given, turn)] for argument in self.arguments], self.inverse)

    def undone(self, chance: random.Random) -> Call:
        return Call(self.subroutine, self.arguments, not self.inverse)

    def backwards(self, last: int) -> Call:
        return Call(self.subroutine, tuple(tuple(each.backwards(last) for each in argument) for argument in self.arguments), self.inverse)


@dataclass(frozen=True)
class Loop:
    rounds: int
    body: tuple[Gate | Call, ...]
    down: bool = False

    def lines(self, number: int) -> list[str]:
        head = f"for int i in [{self.rounds - 1}:-1:0] {{" if self.down else f"for int i in [0:{self.rounds - 1}] {{"
        return [head, *("  " + line for k, each in enumerate(self.body) for line in each.lines(k)), "}"]

    def run(self, bits: list[int], given: dict[str, Qubits], turn: int) -> None:
        for k in range(self.rounds):
            for each in self.body:
                each.run(bits, given, self.rounds - 1 - k if self.down else k)

    def undone(self, chance: random.Random) -> Loop:
        """The loop counts the other way, or its places go the other way."""
        body = tuple(each.undone(chance) for each in reversed(self.body))
        if chance.random() < 0.5:
            return Loop(self.rounds, body, not self.down)
        return Loop(self.rounds, tuple(each.backwards(self.rounds - 1) for each in body), self.down)


Statement = Gate | Call | Loop


def undone(body: Iterable[Statement], chance: random.Random) -> list[Statement]:
    return [each.undone(chance) for each in reversed(list(body))]


@dataclass(frozen=True, eq=False)
class Subroutine:
    name: str
    sizes: dict[str, int]  # of its parameters
    body: tuple[Statement, ...] = ()
    reverse: tuple[Statement, ...] = ()
    items: tuple[int, ...] = ()  # of a table: then it adds the one to ``f`` whose number is in ``a``

    def __str__(self) -> str:
        parameters = ", ".join(f"qubit {name}" if name == "c" else f"qubit[{size}] {name}" for name, size in self.sizes.items())
        if self.items:
            return self.look(parameters)
        text = ""
        for name, body in ((self.name, self.body), (f"{self.name}_inv", self.reverse)):
            lines = ["  " + line for k, each in enumerate(body) for line in each.lines(k)]
            text += "\n".join([f"def {name}({parameters}) {{", *lines, "}", "", ""])
        return text

    def look(self, parameters: str) -> str:
        """As hqir writes it: all items come by, and one qubit, ``t[0]``, says whether it is the one."""
        width, index, last = self.sizes["f"], self.sizes["a"], len(self.items) - 1
        digits = "".join(format(item, f"0{width}b") for item in reversed(self.items))
        down = "\n".join(f"  ctrl @ negctrl @ x t[{k + 1}], a[{k}], t[{k}];" for k in reversed(range(index)))
        up = "\n".join(f"  {'ccx' if last >> k & 1 else 'ctrl @ negctrl @ x'} t[{k + 1}], a[{k}], t[{k}];" for k in range(index))
        return f"""const bit[{len(digits)}] d{self.name} = "{digits}";
def {self.name}({parameters}) {{
  cx c, t[{index}];
{down}
  for int j in [0:{last}] {{
    for int b in [0:{width - 1}] {{
      if (d{self.name}[{width} * j + b]) cx t[0], f[b];
    }}
    if (j < {last}) {{
      int l = 0;
      while ((j >> l & 1) == 1) {{
        ccx t[l + 1], a[l], t[l];
        l += 1;
      }}
      cx t[l + 1], t[l];
      while (l > 0) {{
        l -= 1;
        ctrl @ negctrl @ x t[l + 1], a[l], t[l];
      }}
    }}
  }}
{up}
  cx c, t[{index}];
}}

"""

    def run_look(self, bits: list[int], given: dict[str, Qubits]) -> None:
        a, f, t, index, last = given["a"], given["f"], given["t"], self.sizes["a"], len(self.items) - 1

        def add(k: int, *wanted: int) -> None:
            """The control of the next larger block goes to this one, if the number has that bit."""
            bits[t[k]] ^= bits[t[k + 1]] & (not wanted or bits[a[k]] == wanted[0])

        bits[t[index]] ^= bits[given["c"][0]]
        for k in reversed(range(index)):
            add(k, 0)
        for j, item in enumerate(self.items):
            for k, qubit in enumerate(f):
                bits[qubit] ^= item >> k & bits[t[0]]
            if j < last:
                level = 0
                while j >> level & 1:
                    add(level, 1)
                    level += 1
                add(level)
                for k in reversed(range(level)):
                    add(k, 0)
        for k in range(index):
            add(k, last >> k & 1)
        bits[t[index]] ^= bits[given["c"][0]]

    def run(self, bits: list[int], places: Sequence[Qubits], inverse: bool) -> None:
        assert [len(qubits) for qubits in places] == list(self.sizes.values()), self.name
        given = dict(zip(self.sizes, places))
        if self.items:
            self.run_look(bits, given)
        else:
            for each in self.reverse if inverse else self.body:
                each.run(bits, given, 0)


@dataclass(frozen=True)
class Item:
    """What a subroutine looks for that has been made by ``Program.tree``."""

    width: int
    index: int  # so many qubits of ``a``, its last ones, say which one
    data: int  # so many qubits are the array
    exchanges: bool  # it is exchanged with the last qubits of ``m``, and not added to ``f``


class Program:
    """Makes one subroutine after the other, which call those before them, and a program that calls the last ones."""

    def __init__(self, seed: int, size: int = 14) -> None:
        self.chance = random.Random(seed)
        self.subroutines: list[Subroutine] = []
        self.items: dict[Subroutine, Item] = {}
        kinds = [self.table, self.addition, self.sums, self.copies, self.tree, self.tree, self.caller, self.caller, self.caller]
        for kind in [self.sums, self.table, self.tree, self.copies, *self.chance.choices(kinds, k=size)]:
            kind()
        # As in the circuit of a step, the program calls one subroutine without a condition. Here that calls the last five, and keeps some of what
        # they give. The first qubits can hold anything: conditions, and what the calls look at and change.
        top = [each for each in self.subroutines if not each.items][-5:]
        self.given, fresh, shared = 2, 0, max(each.sizes["t"] for each in top)
        body: list[Statement] = []
        for each in top:
            places = []
            for name, n in each.sizes.items():
                if name in "am":
                    places.append((Range("m", self.given, n),))
                    self.given += n
                else:
                    places.append((Range("m", self.chance.randrange(2)) if name == "c" else Range("f", fresh, n) if name == "f" else Range("t", 0, n),))
            call = Call(each, tuple(places))
            body += self.copied(call, shared) if "f" in each.sizes and self.chance.random() < 0.7 else [call]
            fresh += each.sizes.get("f", 0)
        whole = self.add(body, m=self.given, f=fresh, t=shared + max(each.sizes.get("f", 0) for each in top))
        ends = [*itertools.accumulate(whole.sizes.values())]
        self.qubits = ends[-1]
        self.body = [Call(whole, tuple((Range("q", end - n, n),) for end, n in zip(ends, whole.sizes.values())))]

    def __str__(self) -> str:
        body = "\n".join(line for k, each in enumerate(self.body) for line in each.lines(k))
        return f'OPENQASM 3.0;\ninclude "stdgates.inc";\n\n{"".join(map(str, self.subroutines))}qubit[{self.qubits}] q;\n{body}\n'

    def start(self) -> list[int]:
        """Something for the first qubits."""
        return [self.chance.randrange(2) for _ in range(self.given)]

    def run(self, start: Sequence[int]) -> list[int]:
        bits = [*start, *[0] * (self.qubits - len(start))]
        for each in self.body:
            each.run(bits, {"q": list(range(self.qubits))}, 0)
        return bits

    # -- what they are made of --------------------------------------------------------------

    def add(self, body: list[Statement], **sizes: int) -> Subroutine:
        made = Subroutine(f"s{len(self.subroutines)}", {name: size for name, size in sizes.items() if size}, tuple(body), tuple(undone(body, self.chance)))
        self.subroutines.append(made)
        return made

    def part(self, register: str, size: int, wanted: int, step: int = 0, rounds: int = 1) -> Range:
        """Some qubits of a register with ``size`` of them."""
        spread = abs(step) * (rounds - 1)
        return Range(register, self.chance.randrange(size - wanted - spread + 1) + (spread if step < 0 else 0), wanted, step)

    def on(self, *controls: Range) -> tuple[tuple[Range, bool], ...]:
        return tuple((each, self.chance.random() < 0.75) for each in controls)

    def copied(self, call: Call, free: int, *controls: tuple[Range, bool]) -> list[Statement]:
        """A call of which some results are kept, and the rest is undone: what stays is copied to ``free``, and the call is undone on the copy."""
        (result,) = call.arguments[list(call.subroutine.sizes).index("f")]
        some = self.chance.randint(1, result.size)
        at = self.chance.randrange(result.size - some + 1)
        kept = Range(result.register, result.at + at, some)
        copy = Range(call.arguments[-1][0].register, free, some)
        rest = (Range(result.register, result.at, at), copy, Range(result.register, kept.at + some, result.size - at - some))
        onCopy = tuple(tuple(each for each in rest if each.size) if name == "f" else given for name, given in zip(call.subroutine.sizes, call.arguments))
        return [call, Gate((copy,), (*controls, (kept, True))), Call(call.subroutine, onCopy, True)]

    # -- kinds of subroutines ---------------------------------------------------------------

    def table(self) -> None:
        index, width = self.chance.randint(1, 4), self.chance.choice((1, 3, 8, 24, 70))
        items = tuple(self.chance.getrandbits(width) for _ in range(self.chance.randint(1, 1 << index)))
        self.subroutines.append(Subroutine(f"s{len(self.subroutines)}", {"c": 1, "a": index, "f": width, "t": index + 1}, items=items))

    def addition(self) -> None:
        """Adds ``a`` to ``m``, with the carries in ``t``, as hqir does it."""
        n = self.chance.randint(4, 70)
        c, one = (Range("c", 0), True), lambda at, step=0: (Range("a", at, 1, step), True)
        outer: list[Statement] = [
            Gate((Range("t", 1, n - 2),), ((Range("a", 1, n - 2), True),)),
            Gate((Range("t", 0, n - 1),), ((Range("a", 1, n - 1), True),)),
            Gate((Range("m", 1, n - 2),), ((Range("a", 1, n - 2), True),)),
        ]
        body = [
            *outer,
            Gate((Range("t", 0),), (one(0), (Range("m", 0), True))),
            Loop(n - 2, (Gate((Range("t", 1, 1, 1),), ((Range("m", 1, 1, 1), True), (Range("t", 0, 1, 1), True))),)),
            Loop(
                n - 2,
                (
                    Gate((Range("m", n - 1, 1, -1),), (c, (Range("t", n - 2, 1, -1), True))),
                    Gate((Range("t", n - 2, 1, -1),), ((Range("m", n - 2, 1, -1), True), (Range("t", n - 3, 1, -1), True))),
                ),
            ),
            Gate((Range("m", 1),), (c, (Range("t", 0), True))),
            Gate((Range("t", 0),), (one(0), (Range("m", 0), True))),
            Gate((Range("m", 0),), (c, one(0))),
            *outer,
        ]
        self.add(body, c=1, a=n, m=n, t=n - 1)

    def sums(self) -> None:
        """Computes something in ``t``, adds some of it to ``m`` and ``f``, and undoes the rest."""
        chance, n = self.chance, self.chance.choice((3, 8, 20, 33, 70))
        a, m, f, t = n + chance.randrange(5), chance.choice((0, n)), n + chance.randrange(40), n + 4
        work: list[Statement] = []
        for _ in range(chance.randint(1, 5)):
            some, kind = chance.randint(1, n), chance.randrange(6)
            if kind == 0:
                work.append(Gate((self.part("t", t, 1),), self.on(self.part("a", a, 1), self.part("a", a, 1))))
            elif kind == 1:
                work.append(Gate((self.part("t", t, some),), self.on(self.part("a", a, some))))
            elif kind == 2:
                work.append(Gate((self.part("t", t, some),), self.on(self.part("a", a, 1))))
            elif kind == 3:
                work.append(Gate((self.part("t", t, min(some, 4)),)))
            elif kind == 4:  # carries
                inner = [Gate((Range("t", 1, 1, 1),), self.on(Range("a", 0, 1, 1), Range("t", 0, 1, 1)))]
                if chance.random() < 0.5:
                    inner.insert(chance.randrange(2), Gate((Range("t", 1, 1, 1),), self.on(Range("a", 1, 1, 1))))
                work.append(Loop(chance.randint(2, n - 1), tuple(inner)))
            else:
                step, rounds = chance.choice((1, 2)), chance.randint(2, max(2, n // 2))
                if step * (rounds - 1) < n:
                    work.append(Loop(rounds, (Gate((self.part("t", t, 1, step, rounds),), self.on(self.part("a", a, 1, step, rounds))),)))
        isControlled = chance.random() < 0.8
        c = ((Range("c", 0), True),) if isControlled else ()
        use = []
        for register, size in (("m", m), ("f", f)):
            for _ in range(chance.randint(1, 3) if size else 0):
                some = chance.randint(1, n)
                use.append(Gate((self.part(register, size, some),), c + self.on(self.part("t", t, some))))
        if m and chance.random() < 0.3:
            use.append(Gate((Range("m", 0), Range("m", 1)), c + self.on(self.part("t", t, 1))))
        self.add([*work, *use, *undone(work, chance)], c=int(isControlled), a=a, m=m, f=f, t=t)

    def copies(self) -> None:
        """Adds and exchanges long ranges."""
        chance, n = self.chance, self.chance.choice((40, 300, 700, 1500))
        c, body = (Range("c", 0), True), []
        for _ in range(chance.randint(1, 4)):
            some, kind = chance.randint(n // 2, n), chance.randrange(4)
            if kind == 0:
                body.append(Gate((self.part("f", n, some),), (c, *self.on(self.part("a", 2 * n, some)))))
            elif kind == 1:
                body.append(Gate((self.part("m", 2 * n, some),), (c, *self.on(self.part("a", 2 * n, some), self.part("a", 2 * n, 1)))))
            elif kind == 2:
                body.append(Gate((self.part("m", n, some), Range("m", n + chance.randrange(n - some + 1), some)), (c,)))
            else:
                body.append(Gate((Range("m", 0, some), Range("m", n, some)), (c, *self.on(self.part("a", 2 * n, some)))))
        self.add(body, c=1, a=2 * n, m=2 * n, f=n, t=1)

    def tree(self) -> None:
        """Looks for an item, by two qubits of a number, and by the others within one of up to four parts.  It is added to ``f`` or exchanged."""
        chance = self.chance
        below = chance.choice([None, *self.items])
        inner = self.items[below] if below else Item(chance.choice((1, 4, 32, 64, 70)), 0, 0, chance.random() < 0.5)
        count, size, gap = chance.randint(2, 4), inner.data or inner.width, chance.choice((0, 0, 5))
        item = Item(inner.width, inner.index + 2, count * (size + gap), inner.exchanges)
        number = 0 if item.exchanges else item.data  # where that begins in ``a``
        high = [Range("a", number + inner.index + k) for k in range(2)]
        body: list[Statement] = []
        for k in range(count):
            # Nothing has to be looked at to tell the last one from one that there is not.
            isAlone = k == count - 1 and k % 2 == 0 and chance.random() < 0.5
            control = Range("t", 0) if isAlone else Range("t", 1)
            find = [Gate((Range("t", 0),), ((Range("c", 0), True), (high[1], k > 1)))]
            if not isAlone:
                find.append(Gate((control,), ((Range("t", 0), True), (high[0], k % 2 == 1))))
            place, last = Range("m" if item.exchanges else "a", k * (size + gap), size), Range("m", item.data, item.width)
            use: Statement
            if below:
                low = (Range("a", number, inner.index),)
                given = {"c": (control,), "a": low if item.exchanges else (place, *low), "m": (place, last), "f": (Range("f", 0, item.width),)}
                use = Call(below, tuple(given.get(name, (Range("t", 2, n),)) for name, n in below.sizes.items()))
            elif item.exchanges:
                use = Gate((place, last) if chance.random() < 0.5 else (last, place), ((control, True),))
            else:
                use = Gate((Range("f", 0, item.width),), ((control, True), (place, True)))
            body += [*find, use, *reversed(find)]
        t = 2 + (below.sizes["t"] if below else 0)
        if item.exchanges:
            self.items[self.add(body, c=1, a=item.index, m=item.data + item.width, t=t)] = item
        else:
            self.items[self.add(body, c=1, a=item.data + item.index, f=item.width, t=t)] = item

    def caller(self) -> None:
        """Calls others, which leave their results in ``t`` or ``f``, uses these, and undoes some of it."""
        chance = self.chance
        a, m, f = chance.choice((150, 1000, 5000)), chance.choice((0, 300, 5000)), chance.randint(20, 90)
        most = {"c": 1, "a": a, "m": m, "f": 5000, "t": 20000}
        fits = [each for each in self.subroutines if "c" in each.sizes and all(n <= most[name] for name, n in each.sizes.items())]
        adding = [each for each in fits if "f" in each.sizes]
        pure = [each for each in adding if "m" not in each.sizes]
        free = max(each.sizes["t"] for each in fits)  # the first qubits of `t` are for what is called
        sizes = {"t": free, "f": f}  # with what is used for a while, and then again
        c = Range("c", 0)
        body: list[Statement] = []
        later: list[Statement] = []

        def call(other: Subroutine, control: Range, result: Range | None) -> Call:
            own = {"c": control, "f": result, "t": Range("t", 0, other.sizes["t"])}
            return Call(other, tuple((own[name],) if name in own else self.pieces(name, a if name == "a" else m, n) for name, n in other.sizes.items()))

        for _ in range(chance.choice((3, 6, 25))):
            kind = chance.randrange(7)
            other = chance.choice(pure if kind in (0, 1, 5, 6) else adding if kind == 2 else fits)
            n = other.sizes.get("f", 0)
            some = chance.randint(1, min(n, f)) if n else 0
            if kind == 0:  # into `t`, and it is undone in the end
                result = Range("t", free, n)
                free += n
                body += [made := call(other, c, result), Gate((self.part("f", f, some),), ((c, True), (Range("t", result.at + n - some, some), True)))]
                later.append(made)
            elif kind == 1:  # a copy is kept, and it is undone on that
                body += self.copied(call(other, c, Range("f", f, n)), free, (c, True))
                f += n
                free += n
            elif kind == 2:  # one of two, whose results are in the same place
                another = chance.choice(adding)
                choice, one, two = self.part("a", a, 1), Range("t", free), Range("t", free + 1)
                switch = [Gate((one,), ((c, True), (choice, True))), Gate((two,), ((c, True), (choice, False)))]
                body += [*switch, call(other, one, Range("f", f, n)), call(another, two, Range("f", f, another.sizes["f"]))]
                later += switch
                f += max(n, another.sizes["f"])
                free += 2
            elif kind == 3:  # once
                body.append(call(other, c, Range("f", f, n) if n else None))
                f += n
            elif kind == 4:  # something changes for a while, in a place that is used again
                result = chance.choice((Range("t", free, n), Range("f", f, n)))
                sizes[result.register] = max(sizes[result.register], result.at + n)
                made = call(other, c, result if n else None)
                seen = made.arguments[1 + ("m" in other.sizes and "a" in other.sizes)][0]
                some = min(seen.size, chance.randint(1, 20))
                body += [made, Gate((self.part("f", 20, some),), ((c, True), (Range(seen.register, seen.at, some), True))), made.undone(chance)]
            else:  # again and again, with places of its own each time
                rounds = chance.randint(2, 6)
                made = call(other, c, Range("f", f, n, n))
                moving = tuple(
                    (Range("a", given[0].at, given[0].size, 1),) if given[0].register == "a" and len(given) == 1 and given[0].at + given[0].size + rounds <= a else given
                    for given in made.arguments
                )
                use = Gate((self.part("f", f, 1),), ((c, True), (Range("f", f + chance.randrange(n), 1, n), True)))
                body.append(Loop(rounds, (Call(other, moving), use)))
                f += n * rounds
        self.add([*body, *undone(later, chance)], c=1, a=a, m=m, f=max(f, sizes["f"]), t=max(free, sizes["t"]))

    def pieces(self, register: str, size: int, wanted: int) -> tuple[Range, ...]:
        """So many qubits of a register: in one piece, in several ones, or some from each element of an array."""
        chance, kind = self.chance, self.chance.randrange(5)
        if kind == 0 and wanted >= 24 and size >= wanted + wanted // 2:
            count = chance.randint(8, 12)
            each, last = divmod(wanted, count)
            stride = min(each + chance.randint(1, 40), (size - last) // count)
            return (*(Range(register, k * stride, each) for k in range(count)), *([Range(register, size - last, last)] if last else []))
        if kind > 1 or wanted < 4:
            return (self.part(register, size, wanted),)
        cuts = [0, *sorted(chance.sample(range(1, wanted), chance.randint(1, 3))), wanted]
        sizes = [y - x for x, y in zip(cuts, cuts[1:])]
        # In any order, but no qubit twice.
        found, at, spare = {}, 0, size - wanted
        for k in chance.sample(range(len(sizes)), len(sizes)):
            gap = chance.randint(0, spare)
            found[k] = Range(register, at + gap, sizes[k])
            at += gap + sizes[k]
            spare -= gap
        return tuple(found[k] for k in range(len(sizes)))
