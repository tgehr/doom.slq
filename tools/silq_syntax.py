# SPDX-License-Identifier: GPL-2.0-or-later
"""Read the part of Silq that the port is written in, for tools/count.py.

A file becomes a list of definitions, and everything in it a tuple whose first entry says what it is:

    ("import", module)
    ("type", name, type)
    ("constant", name, expression)
    ("def", name, square, parameters, result, statements, line, path)

``square`` are the parameters in square brackets.  Each parameter is a name and a type, and a function that is only
an expression has one statement, a return.  Expressions, types and statements are described where they are read.
"""

from __future__ import annotations

from pathlib import Path
import re

TOKEN = re.compile(
    r"""\s+|//[^\n]*|(?P<number>\d+(?:\.\d+)?(?!\.\d))|(?P<name>[A-Za-z_]\w*|[𝔹ℕℤℚℝ𝟙])"""
    r"""|(?P<sign>:=|\.\.|⇒|<=|>=|\+=|-=|\*=|\|=|&=|~=|&&|\|\||[-+*/%^&|~!=≠<>(){}\[\],;:.×])|(?P<text>"[^"]*")"""
)
# What binds tighter comes later.
BINARY = (("||",), ("&&",), ("=", "≠"), ("<", ">", "<=", ">="), ("|",), ("&",), ("~",), ("+", "-", "sub"), ("*", "div", "%", "/"))
ASSIGNMENTS = {":=", "=", "+=", "-=", "*=", "|=", "&=", "~="}
CASTS = {":", "as", "coerce", "pun"}


class Reader:
    def __init__(self, text: str, path: str):
        self.text, self.path, self.at = text, path, 0
        self.tokens = [(match.lastgroup, match.group(), match.start()) for match in TOKEN.finditer(text) if match.lastgroup]
        # What is not a token is left out by finditer, so look whether that has happened.
        if left := re.sub(TOKEN, "", text):
            raise SyntaxError(f"{path}: {left[:20]!r} is not in the part of Silq that is understood here")
        self.tokens.append((None, "", len(text)))

    def line(self) -> int:
        return self.text.count("\n", 0, self.tokens[self.at][2]) + 1

    def peek(self) -> str:
        return self.tokens[self.at][1]

    def next(self) -> str:
        self.at += 1
        return self.tokens[self.at - 1][1]

    def take(self, token: str) -> bool:
        if self.peek() != token:
            return False
        self.at += 1
        return True

    def want(self, token: str) -> None:
        if not self.take(token):
            raise SyntaxError(f"{self.path}:{self.line()}: {self.peek()!r} in the place of {token!r}")

    def listed(self, end: str, read) -> list:
        """What stands between here and a closing bracket, with commas."""
        found = []
        while not self.take(end):
            found.append(read())
            if not self.take(","):
                self.want(end)
                break
        return found

    # --- Definitions.

    def file(self) -> list[tuple]:
        found = []
        while self.peek():
            if self.take("import"):
                module = self.next()
                while self.take("."):
                    module += "." + self.next()
                found.append(("import", module))
                self.want(";")
            elif self.peek() == "def":
                found.append(self.function())
            else:
                name = self.next()
                self.want(":=")
                # Names of types have small letters after the first one, and those of constants do not.
                is_type = self.peek() in ("int", "uint") or re.fullmatch(r"[A-Z][A-Za-z]*[a-z]\w*", name) is not None
                found.append(("type", name, self.type()) if is_type else ("constant", name, self.expression()))
                self.want(";")
        return found

    def function(self) -> tuple:
        line = self.line()
        self.want("def")
        name = self.next()
        square = self.listed("]", self.parameter) if self.take("[") else []
        parameters = self.listed(")", self.parameter) if self.take("(") else []
        self.take("lifted")
        result = self.type() if self.take(":") else None
        if self.take("⇒"):
            statements = [("return", self.type() if name[0].isupper() else self.expression())]
            self.want(";")
        else:
            statements = self.block()
        return ("def", name, square, parameters, result, statements, line, self.path)

    def parameter(self) -> tuple[str, tuple]:
        self.take("const")
        name = self.next()
        self.want(":")
        return name, self.type()

    # --- Statements: ("if", condition, statements, statements), ("for", name, expression, statements), ("return", expression),
    # ("assign", sign, place, expression) and ("do", expression).

    def block(self) -> list[tuple]:
        self.want("{")
        found = []
        while not self.take("}"):
            found.append(self.statement())
        return found

    def statement(self) -> tuple:
        if self.take("if"):
            condition, then, otherwise = self.expression(), self.block(), []
            if self.take("else"):
                otherwise = [self.statement()] if self.peek() == "if" else self.block()
            return ("if", condition, then, otherwise)
        if self.take("for"):
            name = self.next()
            self.want("in")
            first = self.binary()
            return ("for", name, ("range", first, self.binary()) if self.take("..") else first, self.block())
        if self.take("return"):
            found = ("return", self.expression())
        else:
            self.take("const")
            place = self.binary(3)
            found = ("assign", self.next(), place, self.expression()) if self.peek() in ASSIGNMENTS else ("do", place)
        self.want(";")
        return found

    # --- Expressions: ("number", value), ("name", name), ("tuple", items), ("array", items), ("choice", condition, one, other),
    # ("operator", sign, one, other), ("unary", sign, one), ("cast", kind, one, type), ("call", function, arguments),
    # ("index", one, places), ("slice", one, first, last), ("member", one, name).

    def expression(self) -> tuple:
        found = self.choice() if self.peek() == "if" else self.binary()
        while self.peek() in CASTS:
            found = ("cast", self.next(), found, self.type())
        return found

    def choice(self) -> tuple:
        self.want("if")
        condition = self.expression()
        self.want("then")
        one = self.expression()
        self.want("else")
        return ("choice", condition, one, self.expression())

    def binary(self, level: int = 0) -> tuple:
        if level == len(BINARY):
            return self.unary()
        found = self.binary(level + 1)
        while self.peek() in BINARY[level]:
            found = ("operator", self.next(), found, self.choice() if self.peek() == "if" else self.binary(level + 1))
        return found

    def unary(self) -> tuple:
        if self.peek() in ("-", "!", "~"):
            return ("unary", self.next(), self.unary())
        found = self.primary()
        return ("operator", "^", found, self.unary()) if self.take("^") else found

    def primary(self) -> tuple:
        kind, text, _ = self.tokens[self.at]
        if text == "if":
            return self.choice()
        self.at += 1
        if kind == "number":
            found = ("number", float(text) if "." in text else int(text))
        elif kind == "name":
            found = ("name", text)
        elif text == "(":
            items, lone = [], True
            while not self.take(")"):
                items.append(self.expression())
                lone = not self.take(",") and len(items) == 1
            found = items[0] if lone and items else ("tuple", items)
        elif text == "[":
            found = ("array", self.listed("]", self.expression))
        else:
            self.at -= 1
            raise SyntaxError(f"{self.path}:{self.line()}: {text!r} is no expression")
        while True:
            if self.take("("):
                found = ("call", found, self.listed(")", self.expression))
            elif self.take("."):
                found = ("member", found, self.next())
            elif self.take("["):
                first = self.expression()
                if self.take(".."):
                    found = ("slice", found, first, self.expression())
                    self.want("]")
                else:
                    found = ("index", found, [first, *(self.listed("]", self.expression) if self.take(",") else self.want("]") or [])])
            else:
                return found

    # --- Types: ("name", name), ("classical", type), ("product", types), ("power", type, expression), ("arrayof", type),
    # ("index", type, places) as in int[32], and ("call", type, arguments).

    def type(self) -> tuple:
        parts = [self.factor()]
        while self.take("×"):
            parts.append(self.factor())
        return parts[0] if len(parts) == 1 else ("product", parts)

    def factor(self) -> tuple:
        if self.take("!"):
            return ("classical", self.factor())
        if self.take("("):
            found = self.type()
            self.want(")")
        else:
            found = ("name", self.next())
        while True:
            if self.take("["):
                found = ("arrayof", found) if self.take("]") else ("index", found, self.listed("]", self.expression))
            elif self.take("("):
                found = ("call", found, self.listed(")", self.expression))
            elif self.take("^"):
                found = ("power", found, self.unary())
            else:
                return found


def read(path: Path) -> list[tuple]:
    return Reader(path.read_text(encoding="utf-8"), str(path)).file()
