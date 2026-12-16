"""scan-dump: check a SQL dump before (or after) it is imported, with no database server.

Finds serialized values PHP can no longer unserialize, references to old hosts in every
encoding, and double-encoded UTF-8 (mojibake from a latin1 round trip).
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import BinaryIO

from . import __version__
from .phpserial import check, looks_serialized
from .sqldump import DumpStats, iter_rows, open_dump
from .urls import find_host_refs, host_pattern, scheme_hosts

REPORT_VERSION = 2
KEY_COLUMNS = {
    "options": "option_name", "sitemeta": "meta_key", "postmeta": "meta_key", "usermeta": "meta_key",
    "termmeta": "meta_key", "commentmeta": "meta_key", "posts": "post_type",
    "wc_orders_meta": "meta_key", "woocommerce_order_itemmeta": "meta_key",
}
# UTF-8 text that was read as latin1 and encoded to UTF-8 again: "Ã©" for "é", "â€™" for "’".
MOJIBAKE = re.compile(rb"\xc3[\x82\x83]\xc2[\x80-\xbf]|\xc3\xa2\xe2\x82\xac")
MAX_LISTED = 200


class _HashingReader:
    """Wrap a binary stream and sha256 the bytes as they are read (one pass over the file)."""

    def __init__(self, fh: BinaryIO):
        self.fh, self.sha, self.bytes = fh, hashlib.sha256(), 0

    def __iter__(self):  # type: ignore[no-untyped-def]
        for line in self.fh:
            self.sha.update(line)
            self.bytes += len(line)
            yield line


def detect_prefix(tables: list[str]) -> str:
    """The table prefix: the shortest one that has both <p>options and <p>posts."""
    names = set(tables)
    cands = [t[: -len("options")] for t in names if t.endswith("options") and t[: -len("options")] + "posts" in names]
    return min(cands, key=len) if cands else ""


def scan_dump(fh: BinaryIO, path: str, old_hosts: list[str], prefix: str | None = None) -> dict[str, object]:
    stats = DumpStats()
    reader = _HashingReader(fh)
    hosts = sorted({h.strip().lower() for h in old_hosts if h and h.strip()})
    pattern = host_pattern(hosts) if hosts else None
    broken: list[dict[str, object]] = []
    broken_total = 0
    serialized = strings = 0
    refs: Counter[tuple[str, str, str, str]] = Counter()
    guid_refs = 0
    mojibake: Counter[str] = Counter()
    for row in iter_rows(reader, stats):  # type: ignore[arg-type]
        cols = row.columns
        key_col = None
        for suffix, kc in KEY_COLUMNS.items():
            if row.table.endswith(suffix):
                key_col = kc
                break
        key = ""
        if key_col and key_col in cols:
            k = row.values[cols.index(key_col)]
            key = k.decode("utf-8", "replace") if k is not None else ""
        row_id = row.values[0].decode("utf-8", "replace") if row.values and row.values[0] is not None else ""
        for i, value in enumerate(row.values):
            if value is None or not row.strings[i] or len(value) < 4:
                continue
            strings += 1
            col = cols[i] if i < len(cols) else f"column{i + 1}"
            if looks_serialized(value):
                serialized += 1
                err = check(value)
                if err is not None:
                    broken_total += 1
                    if len(broken) < MAX_LISTED:
                        entry: dict[str, object] = {
                            "table": row.table, "column": col, "id": row_id, "key": key,
                            "bytes": len(value), "line": row.line, "error": err.as_dict()}
                        entry["hosts"] = sorted(scheme_hosts(value))
                        broken.append(entry)
            if pattern is not None:
                found = find_host_refs(value, pattern)
                if found:
                    if col == "guid":
                        guid_refs += sum(found.values())
                    else:
                        for (host, enc), n in found.items():
                            refs[(row.table, col, key, host + "\t" + enc)] += n
            if MOJIBAKE.search(value):
                mojibake[f"{row.table}.{col}"] += 1
    pfx = prefix if prefix is not None else detect_prefix(list(stats.tables))

    def loc(table: str, col: str) -> str:
        return f"{table[len(pfx):] if pfx and table.startswith(pfx) else table}.{col}"

    for b in broken:
        b["location"] = loc(str(b.pop("table")), str(b.pop("column")))
    ref_rows = sorted(
        ({"location": loc(t, c), "key": k, "host": he.split("\t")[0], "encoding": he.split("\t")[1], "count": n}
         for (t, c, k, he), n in refs.items()),
        key=lambda r: (str(r["location"]), str(r["key"]), str(r["host"]), str(r["encoding"])))
    checks = [
        _serialized_check(broken, broken_total, serialized),
        _refs_check(ref_rows, hosts, guid_refs),
        _mojibake_check(mojibake, strings, pfx),
        _parse_check(stats),
    ]
    failed = any(c["status"] == "fail" for c in checks)
    return {
        "tool": "wp-migration-verify", "tool_version": __version__, "report_version": REPORT_VERSION,
        "command": "scan-dump",
        "result": "differences" if failed else "match",
        "exit_code": 1 if failed else 0,
        "input": {"path": path, "sha256": reader.sha.hexdigest(), "bytes": reader.bytes, "table_prefix": pfx,
                  "old_hosts": hosts},
        "stats": {"lines": stats.lines, "insert_statements": stats.statements, "rows": stats.rows,
                  "tables": len(stats.tables), "string_values": strings, "serialized_values": serialized},
        "totals": {s: sum(c["status"] == s for c in checks) for s in ("pass", "warn", "fail", "skipped")},
        "checks": checks,
    }


def _serialized_check(broken: list[dict[str, object]], total: int, checked: int) -> dict[str, object]:
    base = {"id": "serialized_integrity", "title": "Serialized PHP values", "rows": broken, "total": total}
    if total:
        return {**base, "status": "fail",
                "summary": f"{total:,} of {checked:,} serialized values no longer unserialize"
                + (f" (first {len(broken)} listed)" if total > len(broken) else "")}
    return {**base, "status": "pass", "summary": f"all {checked:,} serialized values unserialize"}


def _refs_check(rows: list[dict[str, object]], old_hosts: list[str], guid_refs: int) -> dict[str, object]:
    base = {"id": "old_domain_urls", "title": "Old-domain references", "rows": rows, "guid_references": guid_refs}
    if not old_hosts:
        return {**base, "status": "skipped", "summary": "no --old-domain given"}
    total = sum(int(str(r["count"])) for r in rows)
    note = f"; {guid_refs:,} in posts.guid ignored (GUIDs keep the old host)" if guid_refs else ""
    if total:
        encs = Counter[str]()
        for r in rows:
            encs[str(r["encoding"])] += int(str(r["count"]))
        by = ", ".join(f"{n:,} {e.replace('_', '-')}" for e, n in sorted(encs.items()))
        return {**base, "status": "fail", "summary": f"{total:,} references to old hosts ({by}){note}"}
    return {**base, "status": "pass", "summary": "no references to " + ", ".join(sorted(old_hosts)) + note}


def _mojibake_check(counts: Counter[str], checked: int, pfx: str) -> dict[str, object]:
    rows = [{"location": (k[len(pfx):] if pfx and k.startswith(pfx) else k), "count": n}
            for k, n in sorted(counts.items())]
    base = {"id": "mojibake", "title": "Double-encoded UTF-8", "rows": rows}
    total = sum(counts.values())
    if total:
        return {**base, "status": "warn",
                "summary": f"{total:,} value{' contains' if total == 1 else 's contain'} double-encoded UTF-8 (e.g. Ã© for é)"}
    return {**base, "status": "pass", "summary": f"no double-encoded UTF-8 in {checked:,} text values"}


def _parse_check(stats: DumpStats) -> dict[str, object]:
    base = {"id": "dump_parse", "title": "Dump parsing", "rows": stats.warnings}
    if stats.truncated:
        return {**base, "status": "fail", "summary": "dump is truncated: the last INSERT statement never ended"}
    if not stats.rows:
        return {**base, "status": "fail", "summary": f"no INSERT rows found in {stats.lines:,} lines"}
    if stats.warnings:
        return {**base, "status": "warn",
                "summary": f"{len(stats.warnings)} statements could not be parsed and were skipped"}
    return {**base, "status": "pass",
            "summary": f"{stats.rows:,} rows in {len(stats.tables)} tables from {stats.statements:,} INSERT statements"}


def scan_path(path: str, old_hosts: list[str], prefix: str | None = None) -> dict[str, object]:
    with open_dump(path) as fh:
        return scan_dump(fh, path, old_hosts, prefix)
