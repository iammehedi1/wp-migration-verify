"""Validate PHP serialize() output without PHP.

WordPress stores arrays and objects in options, postmeta, usermeta and termmeta as PHP
serialized strings. A string is written as ``s:<byte length>:"<bytes>";``. A plain text
search-replace that changes a URL's length (``sed`` on a SQL dump, a text editor, some
"find and replace" plugins) leaves the declared length stale. PHP's ``unserialize()`` then
returns false and WordPress silently treats the whole option as missing: widgets vanish,
theme settings reset, page-builder layouts break.

``check()`` follows the grammar of PHP's var_unserializer (PHP 8.x, ``allowed_classes``
false) and is tested against PHP ``unserialize()`` on generated and mutated inputs
(tests/test_phpserial_differential.py). It works on bytes: PHP lengths count bytes, not
characters. The parser is iterative, so deeply nested input cannot exhaust the Python stack.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# PHP trim() default characters; maybe_unserialize() trims before unserialize().
_PHP_TRIM = b" \t\n\r\x00\x0b"
_INT = re.compile(rb"[+-]?[0-9]+;")
_UINT = re.compile(rb"[0-9]+")
_FLOAT = re.compile(rb"(?:[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|NAN|-?INF);")
_CLASS = re.compile(rb"[A-Za-z0-9_\x80-\xff\\]+")
_NEXT_TOKEN = re.compile(rb'(?:[Nbidsa]:|[OCSrRE]:|N;|\})')
MAX_DEPTH = 4096  # PHP's default unserialize_max_depth


@dataclass(frozen=True)
class SerialError:
    """Why a value does not unserialize. ``offset`` is a byte offset into the trimmed value."""

    offset: int
    message: str
    declared: int | None = None  # for string length errors: the s:<N> in the data
    actual: int | None = None  # best guess at the real byte length, when one can be found

    def as_dict(self) -> dict[str, object]:
        d: dict[str, object] = {"offset": self.offset, "message": self.message}
        if self.declared is not None:
            d["declared"] = self.declared
        if self.actual is not None:
            d["actual"] = self.actual
            d["delta"] = self.actual - self.declared if self.declared is not None else None
        return d


class _Fail(Exception):
    def __init__(self, err: SerialError):
        self.err = err


def trim(value: bytes | str) -> bytes:
    """Strip the characters PHP trim() removes before unserialize()."""
    data = value.encode("utf-8") if isinstance(value, str) else value
    return data.strip(_PHP_TRIM)


def looks_serialized(data: bytes) -> bool:
    """Port of WordPress is_serialized($data, strict = true): would maybe_unserialize() try it?"""
    d = trim(data)
    if d == b"N;":
        return True
    if len(d) < 4 or d[1:2] != b":" or d[-1:] not in (b";", b"}"):
        return False
    token = d[:1]
    if token == b"s":
        if d[-2:-1] != b'"':
            return False
        return re.match(rb"s:[0-9]+:", d) is not None
    if token in (b"a", b"O", b"E"):
        return re.match(token + rb":[0-9]+:", d) is not None
    if token in (b"b", b"i", b"d"):
        return re.match(token + rb":[0-9.E+-]+;\Z", d) is not None
    return False


def _string_actual_length(data: bytes, start: int) -> int | None:
    """Find where a string that starts at ``start`` most plausibly ends.

    The real end is a ``";`` followed by the next token (or ``}`` or end of data). The first
    such position after ``start`` is the best guess; for a URL rewritten by sed this is exact.
    """
    pos = start
    while True:
        end = data.find(b'";', pos)
        if end == -1:
            return None
        after = end + 2
        if after == len(data) or _NEXT_TOKEN.match(data, after):
            return end - start
        pos = end + 1


class _Checker:
    def __init__(self, data: bytes):
        self.d = data
        self.pos = 0
        self.slots: list[bool] = []  # True when the slot holds an object (target of r:)

    def fail(self, message: str, offset: int | None = None, **kw: int | None) -> _Fail:
        return _Fail(SerialError(self.pos if offset is None else offset, message, **kw))

    def expect(self, lit: bytes) -> None:
        if not self.d.startswith(lit, self.pos):
            got = self.d[self.pos:self.pos + len(lit)]
            raise self.fail(f"expected {lit.decode()!r}, found {got.decode('latin-1')!r}"
                            if got else f"expected {lit.decode()!r}, found end of data")
        self.pos += len(lit)

    def uint(self) -> int:
        m = _UINT.match(self.d, self.pos)
        if not m:
            raise self.fail("expected a length or count")
        self.pos = m.end()
        return int(m.group())

    def bytes_string(self, what: str) -> int:
        """Parse ``<len>:"<bytes>"`` and return the start offset of the bytes."""
        at = self.pos - 2  # points at the type letter
        n = self.uint()
        self.expect(b':"')
        start = self.pos
        end = start + n
        if self.d[end:end + 1] != b'"':
            actual = _string_actual_length(self.d, start)
            raise self.fail(
                f"{what} declares {n} bytes but the closing quote is not there"
                + (f"; the text runs {actual} bytes ({actual - n:+d})" if actual is not None else ""),
                offset=at, declared=n, actual=actual)
        self.pos = end + 1
        return start

    def run(self) -> SerialError | None:
        try:
            self.value_tree()
        except _Fail as f:
            return f.err
        return None  # PHP 8.3+ warns about trailing data but still returns the value

    def value_tree(self) -> None:
        stack: list[list[int]] = []  # each frame: [members left, 1 if object else 0]
        expecting_key = False
        while True:
            if stack and expecting_key:
                frame = stack[-1]
                if frame[0] == 0:
                    self.expect(b"}")
                    stack.pop()
                    if not stack:
                        return
                    expecting_key = self._after_value(stack)
                    continue
                self.key(bool(frame[1]))
                expecting_key = False
                continue
            opened = self.value(len(stack))
            if opened is not None:
                count, is_obj = opened
                stack.append([count, int(is_obj)])
                expecting_key = True
                continue
            if not stack:
                return
            expecting_key = self._after_value(stack)

    @staticmethod
    def _after_value(stack: list[list[int]]) -> bool:
        stack[-1][0] -= 1
        return True  # the parent container now expects its next key (or its closing brace)

    def key(self, in_object: bool) -> None:
        t = self.d[self.pos:self.pos + 2]
        if t == b"i:":
            self.pos += 2
            m = _INT.match(self.d, self.pos)
            if not m:
                raise self.fail("bad integer key")
            self.pos = m.end()
        elif t == b"s:":
            self.pos += 2
            self.bytes_string("string key")
            self.expect(b";")
        elif t == b"S:":
            self.pos += 2
            self.escaped_string()
            self.expect(b";")
        else:
            where = "object property name" if in_object else "array key"
            raise self.fail(f"{where} must be an integer or string")

    def escaped_string(self) -> None:
        at = self.pos - 2
        n = self.uint()
        self.expect(b':"')
        for _ in range(n):
            c = self.d[self.pos:self.pos + 1]
            if not c:
                raise self.fail("escaped string runs past end of data", offset=at)
            if c == b"\\":
                if not re.match(rb"[0-9a-fA-F]{2}", self.d[self.pos + 1:self.pos + 3]):
                    raise self.fail("bad escape in S: string")
                self.pos += 3
            else:
                self.pos += 1
        self.expect(b'"')

    def value(self, depth: int) -> tuple[int, bool] | None:
        """Parse one value. Returns (member count, is object) when it opens a container."""
        d, p = self.d, self.pos
        if d.startswith(b"N;", p):
            self.pos += 2
            self.slots.append(False)
            return None
        tag = d[p:p + 2]
        if len(tag) < 2 or tag[1:2] != b":":
            raise self.fail("expected a value (N; b: i: d: s: a: O: ...)"
                            if tag else "unexpected end of data")
        self.pos += 2
        t = tag[:1]
        if t == b"b":
            if d[self.pos:self.pos + 2] not in (b"0;", b"1;"):
                raise self.fail("boolean must be b:0; or b:1;")
            self.pos += 2
        elif t == b"i":
            m = _INT.match(d, self.pos)
            if not m:
                raise self.fail("bad integer")
            self.pos = m.end()
        elif t == b"d":
            m = _FLOAT.match(d, self.pos)
            if not m:
                raise self.fail("bad float")
            self.pos = m.end()
        elif t == b"s":
            self.bytes_string("string")
            self.expect(b";")
        elif t == b"S":
            self.escaped_string()
            self.expect(b";")
        elif t in (b"r", b"R"):
            at = self.pos - 2
            m = _INT.match(d, self.pos)
            if not m:
                raise self.fail("bad reference")
            self.pos = m.end()
            ref = int(m.group()[:-1])
            if ref < 1 or ref > len(self.slots) or (t == b"r" and not self.slots[ref - 1]):
                raise self.fail(f"reference {t.decode()}:{ref} points at no "
                                + ("object" if t == b"r" else "value"), offset=at)
            return None  # references do not take a slot of their own
        elif t == b"a":
            n = self.uint()
            if depth > MAX_DEPTH or (depth >= MAX_DEPTH and n > 0):
                raise self.fail(f"nesting deeper than {MAX_DEPTH} levels", offset=p)
            self.expect(b":{")
            self.slots.append(False)
            return n, False
        elif t == b"O":
            if depth >= MAX_DEPTH:
                raise self.fail(f"nesting deeper than {MAX_DEPTH} levels", offset=p)
            self.class_name()
            self.expect(b":")
            n = self.uint()
            self.expect(b":{")
            self.slots.append(True)
            return n, True
        elif t == b"C":
            if depth > MAX_DEPTH:
                raise self.fail(f"nesting deeper than {MAX_DEPTH} levels", offset=p)
            self.class_name()
            self.expect(b":")
            n = self.uint()
            self.expect(b":{")
            if d[self.pos + n:self.pos + n + 1] != b"}":
                raise self.fail(f"custom-serialized object declares {n} bytes of payload")
            self.pos += n + 1
            self.slots.append(True)
            return None
        elif t == b"E":
            # Enums need the class at unserialize time; only the structure is checked here.
            at = self.pos - 2
            start = self.bytes_string("enum name")
            name = self.d[start:self.pos - 1]
            self.expect(b";")
            class_part, sep, case_part = name.partition(b":")
            if not sep or not class_part or not case_part or b":" in case_part:
                raise self.fail("enum value must be written as Class:Case", offset=at)
        else:
            raise self.fail(f"unknown type {t.decode('latin-1')!r}")
        self.slots.append(False)
        return None

    def class_name(self) -> None:
        at = self.pos - 2
        n = self.uint()
        self.expect(b':"')
        name = self.d[self.pos:self.pos + n]
        if len(name) != n or self.d[self.pos + n:self.pos + n + 1] != b'"':
            raise self.fail(f"class name declares {n} bytes but the closing quote is not there",
                            offset=at, declared=n, actual=_string_actual_length(self.d, self.pos))
        if not _CLASS.fullmatch(name):
            raise self.fail("invalid class name", offset=at)
        self.pos += n + 1


def check(value: bytes | str) -> SerialError | None:
    """Return None when PHP would unserialize ``value`` (after WordPress's trim), else why not."""
    return _Checker(trim(value)).run()


def dumps(value: object) -> bytes:
    """Serialize a Python value like PHP serialize(). Used by tests and the demo."""
    if value is None:
        return b"N;"
    if isinstance(value, bool):
        return b"b:1;" if value else b"b:0;"
    if isinstance(value, int):
        return b"i:%d;" % value
    if isinstance(value, float):
        return b"d:" + repr(value).encode() + b";"
    if isinstance(value, str):
        value = value.encode("utf-8")
    if isinstance(value, bytes):
        return b's:%d:"%s";' % (len(value), value)
    if isinstance(value, (list, dict)):
        items = enumerate(value) if isinstance(value, list) else value.items()
        body = b"".join(dumps(k) + dumps(v) for k, v in items)
        return b"a:%d:{%s}" % (len(value), body)
    raise TypeError(f"cannot serialize {type(value).__name__}")
