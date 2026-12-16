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
_COLUMN = re.compile(rb"\s*`([^`]+)`\s+\w")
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


def iter_rows(fh: BinaryIO, stats: DumpStats, max_warnings: int = 50) -> Iterator[Row]:
    """Yield every row of every INSERT. Fills ``stats`` as it goes."""
    columns: dict[str, list[str]] = {}
    creating: str | None = None
    ins: _Insert | None = None
    skipping = False  # inside a statement we gave up on
    for line_no, line in enumerate(fh, 1):
        stats.lines = line_no
        if skipping:
            skipping = not line.rstrip().endswith(b";")
            continue
        if ins is None:
            if creating is not None:
                cm = _COLUMN.match(line)
                if cm:
                    columns[creating].append(cm.group(1).decode("utf-8", "replace"))
                elif line.lstrip().startswith(b")"):
                    creating = None
                continue
            if line[:1] in (b"-", b"/", b"\n", b"\r"):
                continue  # comments, /*!...*/ directives, blank lines
            cm = _CREATE.match(line)
            if cm:
                creating = cm.group(1).decode("utf-8", "replace")
                columns[creating] = []
                continue
            sm = _START.match(line)
            if not sm:
                continue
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
        _warn(stats, ins.line, f"{ins.table}: statement never ended (truncated dump?)", max_warnings)


def _warn(stats: DumpStats, line: int, message: str, cap: int) -> None:
    if len(stats.warnings) < cap:
        stats.warnings.append({"line": line, "message": message})
    elif len(stats.warnings) == cap:
        stats.warnings.append({"line": line, "message": "further warnings not shown"})
