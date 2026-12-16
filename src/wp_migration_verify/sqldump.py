"""Stream rows out of a MySQL/MariaDB SQL dump without a database server.

Reads the output of ``mysqldump`` / ``wp db export`` (one extended INSERT per line) and
phpMyAdmin-style dumps (one tuple per line), plain or gzip. Memory stays bounded by the
largest single INSERT statement, not by the file. Statements it cannot parse are skipped
and reported with their line number; they never abort the scan.
"""

from __future__ import annotations

import gzip
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import BinaryIO

_START = re.compile(rb"\s*(?:INSERT|REPLACE)(?:\s+(?:IGNORE|LOW_PRIORITY|DELAYED|HIGH_PRIORITY))*\s+INTO\s+"
                    rb"`?([^`\s(]+)`?\s*(?:\(([^)]*)\))?\s*VALUES\s*", re.I)
_CREATE = re.compile(rb"\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([^`\s(]+)`?", re.I)
_PARTIAL_START = re.compile(rb"\s*(?:INSERT|REPLACE)\b", re.I)
_COLUMN = re.compile(rb"^[\s(]*`([^`]+)`\s+\w")
_TOKEN = re.compile(rb"\s*(?:'((?:[^'\\]|\\.|'')*)'|(NULL)\b|(0x[0-9A-Fa-f]*)|"
                    rb"([-+]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?)|(_binary\s*|[(),;]))", re.S)
_ESCAPES = {b"0": b"\x00", b"b": b"\x08", b"n": b"\n", b"r": b"\r", b"t": b"\t", b"Z": b"\x1a"}
_ESCAPE_RE = re.compile(rb"\\(.)|''", re.S)
Value = bytes | None  # strings as raw bytes (lengths matter); numbers as their text


def unescape(s: bytes) -> bytes:
    """Undo MySQL string-literal escaping (mysqldump writes \\' \\\\ \\n \\0 ...)."""
    if b"\\" not in s and b"''" not in s:
        return s

    def repl(m: re.Match[bytes]) -> bytes:
        c = m.group(1)
        if c is None:
            return b"'"
        if c in (b"%", b"_"):
            return b"\\" + c  # MySQL keeps the backslash for these two
        return _ESCAPES.get(c, c)

    return _ESCAPE_RE.sub(repl, s)


@dataclass
class Row:
    table: str
    columns: list[str]
    values: list[Value]
    strings: list[bool]  # True where the value was a quoted string literal
    line: int


@dataclass
class DumpStats:
    lines: int = 0
    statements: int = 0
    rows: int = 0
    truncated: bool = False
    tables: dict[str, int] = field(default_factory=dict)
    warnings: list[dict[str, object]] = field(default_factory=list)


class _SyntaxProblem(Exception):
    pass


def open_dump(path: str) -> BinaryIO:
    """Open a dump read-only; gzip is detected by its magic bytes, not the file name."""
    fh = open(path, "rb")  # noqa: SIM115 - returned to the caller, who closes it
    magic = fh.read(2)
    fh.seek(0)
    if magic == b"\x1f\x8b":
        fh.close()
        return gzip.open(path, "rb")  # type: ignore[return-value]
    return fh


class _Insert:
    """Incremental parser for one INSERT statement, fed line by line."""

    def __init__(self, table: str, columns: list[str], start_line: int):
        self.table, self.columns, self.line = table, columns, start_line
        self.buf = b""
        self.pos = 0
        self.state = "tuple"  # tuple -> value -> sep -> after
        self.values: list[Value] = []
        self.strings: list[bool] = []
        self.binary_next = False
        self.done = False

    def feed(self, data: bytes, line_no: int) -> list[Row]:
        self.buf = self.buf[self.pos:] + data
        self.pos = 0
        rows: list[Row] = []
        while not self.done:
            m = _TOKEN.match(self.buf, self.pos)
            if m is None:
                rest = self.buf[self.pos:].lstrip()
                if not rest or rest.startswith(b"'"):
                    break  # need more input (unterminated string or end of line)
                raise _SyntaxProblem(f"unexpected {rest[:20]!r}")
            if m.end() == len(self.buf) and m.group(4) is not None:
                break  # a number may continue on the next chunk
            self.pos = m.end()
            s, null, hexv, num, punct = m.groups()
            if self.state == "value":
                if punct is not None and punct.startswith(b"_binary"):
                    continue
                if s is not None:
                    self.values.append(unescape(s))
                    self.strings.append(True)
                elif null is not None:
                    self.values.append(None)
                    self.strings.append(False)
                elif hexv is not None or num is not None:
                    self.values.append(hexv if hexv is not None else num)
                    self.strings.append(False)
                elif punct == b")" and not self.values:
                    rows.append(self._row(line_no))
                    self.state = "after"
                    continue
                else:
                    raise _SyntaxProblem(f"expected a value, found {punct!r}")
                self.state = "sep"
            elif self.state == "sep":
                if punct == b",":
                    self.state = "value"
                elif punct == b")":
                    rows.append(self._row(line_no))
                    self.state = "after"
                else:
                    raise _SyntaxProblem("expected , or ) between values")
            elif self.state == "tuple":
                if punct != b"(":
                    raise _SyntaxProblem("expected ( to start a row")
                self.state = "value"
            else:  # after a tuple
                if punct == b",":
                    self.state = "tuple"
                elif punct == b";":
                    self.done = True
                else:
                    raise _SyntaxProblem("expected , or ; after a row")
        return rows

    def _row(self, line_no: int) -> Row:
        row = Row(self.table, self.columns, self.values, self.strings, line_no)
        self.values, self.strings = [], []
        return row


def _mask_sql(line: bytes) -> bytes:
    """Blank quoted strings and comments so identifiers inside them are not parsed."""
    out = bytearray(line)
    n = len(out)
    i = 0
    while i < n:
        c = out[i]
        if c in (0x27, 0x22):
            quote = c
            out[i] = 0x20
            i += 1
            while i < n:
                ch = out[i]
                out[i] = 0x20
                if ch == 0x5C and i + 1 < n:
                    out[i + 1] = 0x20
                    i += 2
                    continue
                if ch == quote:
                    if i + 1 < n and out[i + 1] == quote:
                        out[i + 1] = 0x20
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if c == 0x2D and i + 1 < n and out[i + 1] == 0x2D:
            for j in range(i, n):
                out[j] = 0x20
            break
        if c == 0x23:
            for j in range(i, n):
                out[j] = 0x20
            break
        if c == 0x2F and i + 1 < n and out[i + 1] == 0x2A:
            out[i] = 0x20
            out[i + 1] = 0x20
            i += 2
            while i < n:
                if out[i] == 0x2A and i + 1 < n and out[i + 1] == 0x2F:
                    out[i] = 0x20
                    out[i + 1] = 0x20
                    i += 2
                    break
                out[i] = 0x20
                i += 1
            continue
        i += 1
    return bytes(out)


def _column_names(line: bytes) -> list[str]:
    masked = _mask_sql(line)
    segments: list[bytes] = []
    depth = 0
    start = 0
    for i, ch in enumerate(masked):
        if ch == 0x28:
            depth += 1
        elif ch == 0x29:
            if depth:
                depth -= 1
        elif ch == 0x2C and depth == 0:
            segments.append(masked[start:i])
            start = i + 1
    segments.append(masked[start:])
    names: list[str] = []
    for segment in segments:
        stripped = segment.lstrip()
        first = stripped.split(None, 1)[0].upper() if stripped else b""
        if first in (b"CONSTRAINT", b"CHECK", b"KEY", b"PRIMARY", b"UNIQUE", b"INDEX", b"FOREIGN"):
            continue
        match = _COLUMN.match(stripped)
        if match:
            names.append(match.group(1).decode("utf-8", "replace"))
    return names


def iter_rows(fh: BinaryIO, stats: DumpStats, max_warnings: int = 50) -> Iterator[Row]:
    """Yield every row of every INSERT. Fills ``stats`` as it goes."""
    columns: dict[str, list[str]] = {}
    creating: str | None = None
    ins: _Insert | None = None
    skipping = False  # inside a statement we gave up on
    partial_header = False
    for line_no, line in enumerate(fh, 1):
        stats.lines = line_no
        ended = line.rstrip().endswith(b";")
        if ended:
            partial_header = False
        if skipping:
            skipping = not ended
            continue
        if ins is None:
            if creating is not None:
                columns[creating].extend(_column_names(line))
                stripped = line.strip()
                if stripped.startswith(b")") or stripped.endswith(b");"):
                    creating = None
                continue
            if line[:1] in (b"-", b"/", b"\n", b"\r"):
                continue  # comments, /*!...*/ directives, blank lines
            cm = _CREATE.match(line)
            if cm:
                creating = cm.group(1).decode("utf-8", "replace")
                columns[creating] = []
                rest = line[cm.end():].lstrip()
                if rest.startswith(b"("):
                    rest = rest[1:]
                columns[creating].extend(_column_names(rest))
                if rest.rstrip().endswith(b";"):
                    creating = None
                continue
            sm = _START.match(line)
            if not sm:
                if _PARTIAL_START.match(line) and not ended:
                    partial_header = True
                continue
            partial_header = False
            stats.statements += 1
            table = sm.group(1).decode("utf-8", "replace")
            cols = ([c.strip().strip(b"`").decode("utf-8", "replace") for c in sm.group(2).split(b",")]
                    if sm.group(2) else columns.get(table, []))
            ins = _Insert(table, cols, line_no)
            data = line[sm.end():]
        else:
            data = line
        try:
            rows = ins.feed(data, line_no)
        except _SyntaxProblem as exc:
            _warn(stats, ins.line, f"{ins.table}: {exc}; rest of statement skipped", max_warnings)
            skipping = not line.rstrip().endswith(b";")
            ins = None
            continue
        for row in rows:
            stats.rows += 1
            stats.tables[row.table] = stats.tables.get(row.table, 0) + 1
            yield row
        if ins.done:
            ins = None
    if ins is not None:
        stats.truncated = True
        _warn(stats, ins.line, f"{ins.table}: statement never ended (truncated dump?)", max_warnings)
    elif creating is not None or skipping or partial_header:
        stats.truncated = True


def _warn(stats: DumpStats, line: int, message: str, cap: int) -> None:
    if len(stats.warnings) < cap:
        stats.warnings.append({"line": line, "message": message})
    elif len(stats.warnings) == cap:
        stats.warnings.append({"line": line, "message": "further warnings not shown"})
