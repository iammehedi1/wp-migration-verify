"""Plain-text rendering of any report (compare, scan-dump, crawl, input error)."""

from __future__ import annotations

from typing import Any

STATUS_LABEL = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "skipped": "SKIP"}
RESULT_LABEL = {"match": "VERIFIED MATCH", "differences": "DIFFERENCES FOUND", "input_error": "INPUT FAILURE"}
SCAN_LABEL = {"match": "CLEAN", "differences": "PROBLEMS FOUND", "input_error": "INPUT FAILURE"}
MAX_LINES = 12


def _v(x: Any) -> str:
    return "-" if x is None else (f"{x:,}" if isinstance(x, int) and not isinstance(x, bool) else str(x))


def _more(lines: list[str], total: int) -> list[str]:
    if total > MAX_LINES:
        return [*lines[:MAX_LINES], f"       ... {total - MAX_LINES:,} more (see --format json)"]
    return lines


def _details(c: dict[str, Any]) -> list[str]:
    cid, out = c["id"], []
    if c["status"] in ("pass", "skipped") and cid not in ("media",):
        return []
    if cid == "media":
        out += [f"       missing  {p}" for p in c["missing"]]
        out += [f"       changed  {m['path']}  size {m['source_size']:,} -> {m['target_size']:,}" for m in c["changed"]]
        out += [f"       no file  {p}  (attachment in database)" for p in c.get("attachments_missing", [])]
        return _more(out, len(out))
    if cid == "serialized_integrity":
        for r in c["rows"]:
            err = r.get("error") or {}
            where = f"{r['location']} {r.get('key') or ''} #{r.get('id', '')}".strip()
            tag = "" if r.get("new", True) else "  (already broken on source)"
            out.append(f"       {where}: {err.get('message', 'does not unserialize')}{tag}")
        return _more(out, c.get("total", len(out)))
    if cid == "old_domain_urls":
        out = [f"       {r['host']:<30} {r['encoding']:<17} {r['count']:>6,}  {r['location']} {r.get('key') or ''}".rstrip()
               for r in c["rows"]]
        return _more(out, len(out))
    if cid == "mojibake" and c["rows"] and "location" in c["rows"][0]:  # scan-dump shape
        return _more([f"       {r['location']:<30} {r['count']:>6,}" for r in c["rows"]], len(c["rows"]))
    if cid == "dump_parse":
        return _more([f"       line {r['line']}: {r['message']}" for r in c["rows"]], len(c["rows"]))
    if cid.startswith("crawl_"):
        return _more([f"       {p}" for p in c["rows"]], len(c["rows"]))
    rows = [r for r in c.get("rows", []) if not r.get("match", False)]
    for r in rows:
        line = f"       {r.get('name', ''):<32} {_v(r.get('source')):>12} -> {_v(r.get('target')):<12}"
        if "delta" in r:
            line += f" ({r['delta']:+,})"
        if r.get("note"):
            line += f"  {r['note']}"
        out.append(line.rstrip())
    return _more(out, len(out))


def render_text(report: dict[str, Any]) -> str:
    cmd = report.get("command", "compare")
    labels = SCAN_LABEL if cmd == "scan-dump" else RESULT_LABEL
    lines = [f"wp-migration-verify {cmd}: {labels[report['result']]} (exit {report['exit_code']})"]
    if report["result"] == "input_error":
        lines += [f"  {e['label']}: {e['path']}: {e['message']}" for e in report["errors"]]
        lines.append("Nothing was verified. Fix the input and run again.")
        return "\n".join(lines) + "\n"
    if cmd == "compare":
        for label in ("source", "target"):
            i = report["inputs"][label]
            lines.append(f"{label:<8}{i['path']}  {i['home_url']}  sha256:{i['sha256'][:12]}")
    elif cmd == "scan-dump":
        i, s = report["input"], report["stats"]
        lines.append(f"dump    {i['path']}  {i['bytes']:,} bytes  sha256:{i['sha256'][:12]}  prefix {i['table_prefix'] or '-'}")
        lines.append(f"        {s['rows']:,} rows, {s['string_values']:,} text values, "
                     f"{s['serialized_values']:,} serialized")
    else:
        i = report["inputs"]
        lines.append(f"old     {i['old']}")
        lines.append(f"new     {i['new']}")
        lines.append(f"sample  {i['sampled']} of {i['discovered']:,} sitemap URLs from {i['sitemap']}"
                     + (f", plus {i['extra_paths']} listed paths" if i.get("extra_paths") else ""))
    lines.append("")
    for c in report["checks"]:
        lines.append(f"[{STATUS_LABEL[c['status']]}] {c['title']}: {c['summary']}")
        lines += _details(c)
    if cmd == "crawl":
        bad = [p for p in report["pages"] if p["status"] != "pass"]
        if bad:
            lines.append("")
        for p in bad[:MAX_LINES]:
            lines.append(f"  {p['path']}: " + "; ".join(p["problems"] + p["warnings"]))
    t = report["totals"]
    lines += ["", f"{t['pass']} passed, {t['warn']} warnings, {t['fail']} failed, {t['skipped']} skipped"]
    return "\n".join(lines) + "\n"
