"""HTML rendering of any report: one self-contained file (CSS and fonts inlined, no network).

``render_body`` returns the report sheet alone; the Pages site and the in-browser lab use it
with the same stylesheet, so the page shows exactly what the CLI writes.
"""

from __future__ import annotations

import base64
from html import escape
from importlib import resources
from typing import Any

from . import __version__

MARKS = {
    "pass": ("Pass", '<path d="M4 12.5l5 5L20 6.5"/>'),
    "fail": ("Fail", '<path d="M5.5 5.5l13 13M18.5 5.5l-13 13"/>'),
    "warn": ("Warn", '<path d="M9 9.2a3 3 0 1 1 4.2 2.8c-.8.4-1.2 1-1.2 1.9V15"/><path d="M12 18.6v.1"/>'),
    "skipped": ("Skipped", '<path d="M6 12h12"/>'),
}
RESULT = {
    "compare": {"match": "Verified match", "differences": "Differences found", "input_error": "Input failure"},
    "scan-dump": {"match": "Dump is clean", "differences": "Problems found", "input_error": "Input failure"},
    "crawl": {"match": "Pages match", "differences": "Pages differ", "input_error": "Input failure"},
}
FONTS = [("Barlow", 400, "barlow-400-latin.woff2"), ("Barlow", 600, "barlow-600-latin.woff2"),
         ("Barlow Semi Condensed", 600, "barlow-semi-condensed-600-latin.woff2"),
         ("Red Hat Mono", "300 700", "red-hat-mono-latin.woff2")]
MAX_ROWS = 200


def e(v: object) -> str:
    return escape("" if v is None else str(v), quote=True)


def n(v: object) -> str:
    if v is None:
        return "&ndash;"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return f"{v:,}"
    return e(v)


def mark(status: str, word: str | None = None) -> str:
    label, path = MARKS[status]
    return (f'<span class="mark mark-{status}"><svg viewBox="0 0 24 24" aria-hidden="true">{path}</svg>'
            f'<span class="word">{e(word or label)}</span></span>')


def table(caption: str, head: list[tuple[str, str]], rows: list[str], total: int | None = None) -> str:
    th = "".join(f'<th scope="col" class="{cls}">{e(h)}</th>' for h, cls in head)
    more = ""
    if total is not None and total > len(rows):
        more = f'<tr><td colspan="{len(head)}">{total - len(rows):,} more rows in the JSON report</td></tr>'
    return (f'<div class="table-wrap" tabindex="0" role="region" aria-label="{e(caption)}"><table>'
            f"<caption>{e(caption)}</caption><thead><tr>{th}</tr></thead><tbody>{''.join(rows)}{more}</tbody>"
            "</table></div>")


def count_rows(rows: list[dict[str, Any]], only_diff: bool = True) -> list[str]:
    out = []
    for r in rows:
        if only_diff and r.get("match", False):
            continue
        delta = r.get("delta")
        d = f"{delta:+,}" if isinstance(delta, int) else ""
        bad = isinstance(delta, int) and delta < 0
        out.append(f'<tr class="{"is-fail" if bad else ""}"><td class="data">{e(r.get("name"))}</td>'
                   f'<td class="num">{n(r.get("source"))}</td><td class="num">{n(r.get("target"))}</td>'
                   f'<td class="num delta">{d}</td><td class="hide-sm">{e(r.get("note", ""))}</td></tr>')
    return out


COUNT_HEAD = [("Name", ""), ("Source", "num"), ("Target", "num"), ("Change", "num"), ("Note", "hide-sm")]


def _dim_line(x1: float, x2: float, y: float, cls: str = "") -> str:
    """A dimension line with drafting ticks (45 degree slashes) at both ends."""
    c = f' class="{cls}"' if cls else ""
    ticks = "".join(f'<line x1="{x - 4:.1f}" y1="{y + 4}" x2="{x + 4:.1f}" y2="{y - 4}"{c}/>' for x in (x1, x2))
    return f'<line x1="{x1:.1f}" y1="{y}" x2="{x2:.1f}" y2="{y}"{c}/>{ticks}'


def dimension(err: dict[str, Any]) -> str:
    """Draw the declared and the measured length of a broken s:N:"..." string as two dimension lines."""
    declared, actual = err.get("declared"), err.get("actual")
    if not isinstance(declared, int) or not isinstance(actual, int):
        return ""
    delta = actual - declared
    x0, span = 16.0, 368.0
    # the overflow is a few bytes out of hundreds: give it a readable minimum width
    dw = max(abs(delta) / max(declared, actual, 1) * span, 40.0) if delta else 0.0
    end = x0 + span
    xd, xa = (end - dw, end) if delta > 0 else (end, end - dw)
    lo, hi = min(xd, xa), max(xd, xa)
    gap = (f'<rect x="{lo:.1f}" y="46" width="{hi - lo:.1f}" height="22" class="dim-red" fill-opacity=".18" stroke="none"/>'
           f'<text x="{(lo + hi) / 2:.1f}" y="62" text-anchor="middle" class="dim-text dim-red">{delta:+d}</text>') if delta else ""
    return (f'<svg viewBox="0 0 400 118" role="img" aria-label="Declared {declared} bytes, measured {actual} bytes ({delta:+d})">'
            f'<g fill="none" stroke="#14181d" stroke-width="1">'
            f'<rect x="{x0}" y="46" width="{lo - x0:.1f}" height="22" fill="#e8ecec"/>'
            f'<line x1="{x0}" y1="12" x2="{x0}" y2="104"/><line x1="{xd:.1f}" y1="12" x2="{xd:.1f}" y2="68"/>'
            f'<line x1="{xa:.1f}" y1="46" x2="{xa:.1f}" y2="104" class="dim-red"/>'
            f'{_dim_line(x0, xd, 24)}{_dim_line(x0, xa, 92, "dim-red")}</g>{gap}'
            f'<text x="{x0 + 8}" y="62" class="dim-text">s:{declared}:"&#8230;";</text>'
            f'<text x="{(x0 + xd) / 2:.1f}" y="17" text-anchor="middle" class="dim-label">DECLARED {declared:,} BYTES</text>'
            f'<text x="{(x0 + xa) / 2:.1f}" y="110" text-anchor="middle" class="dim-label">MEASURED {actual:,} BYTES</text>'
            "</svg>")


def serialized_rows(rows: list[dict[str, Any]], total: int | None) -> str:
    out = []
    for r in rows[:12]:
        err = r.get("error") or {}
        tag = "" if r.get("new", True) else "<span>already broken on the source</span>"
        hosts = ", ".join(r.get("hosts") or [])
        cap = (f'<span class="data">{e(r.get("location"))}</span><span>key <span class="data">{e(r.get("key") or "-")}</span></span>'
               f'<span>row <span class="data">{e(r.get("id") or "-")}</span></span>'
               f'<span>{n(r.get("bytes"))} bytes</span>' + (f'<span>hosts <span class="data">{e(hosts)}</span></span>' if hosts else "")
               + tag)
        out.append(f'<figure class="dim"><figcaption>{cap}</figcaption>{dimension(err)}'
                   f'<p class="dim-msg">Byte {n(err.get("offset"))}: {e(err.get("message", "does not unserialize"))}</p></figure>')
    rest = rows[12:]
    if rest:
        out.append(table("More broken values", [("Location", ""), ("Key", ""), ("Row", "num"), ("Error", "")], [
            f'<tr><td class="data">{e(r.get("location"))}</td><td class="data">{e(r.get("key"))}</td>'
            f'<td class="num">{e(r.get("id"))}</td><td>{e((r.get("error") or {}).get("message"))}</td></tr>'
            for r in rest[:MAX_ROWS]], (total or len(rows)) - 12))
    return "".join(out)


def detail(c: dict[str, Any]) -> str:
    cid, rows = c["id"], c.get("rows") or []
    if cid == "media":
        parts = []
        if c["missing"]:
            parts.append('<p class="subhead">Missing in target</p><ul class="pathlist">'
                         + "".join(f"<li>{e(p)}</li>" for p in c["missing"][:MAX_ROWS]) + "</ul>")
        if c["changed"]:
            parts.append(table("Changed files", [("Path", ""), ("Source bytes", "num"), ("Target bytes", "num")], [
                f'<tr class="is-fail"><td class="data">{e(m["path"])}</td><td class="num">{n(m["source_size"])}</td>'
                f'<td class="num delta">{n(m["target_size"])}</td></tr>' for m in c["changed"][:MAX_ROWS]], len(c["changed"])))
        if c.get("attachments_missing"):
            parts.append('<p class="subhead">Attachments in the database with no file on disk</p><ul class="pathlist">'
                         + "".join(f"<li>{e(p)}</li>" for p in c["attachments_missing"][:MAX_ROWS]) + "</ul>")
        if c.get("extra"):
            parts.append(f'<p class="detail-note">{len(c["extra"]):,} files exist only on the target (not a failure).</p>')
        t = c.get("totals")
        if t:
            parts.append(f'<p class="detail-note">Source {n(t["source_files"])} files, {n(t["source_bytes"])} bytes. '
                         f'Target {n(t["target_files"])} files, {n(t["target_bytes"])} bytes. '
                         f'{n(t["checksums_compared"])} sha256 checksums compared'
                         + (f' (one file in {t["hash_sample"]} hashed)' if t.get("hash_sample", 1) > 1 else "") + ".</p>")
        return "".join(parts)
    if cid == "serialized_integrity":
        return serialized_rows(rows, c.get("total"))
    if cid == "old_domain_urls":
        if not rows:
            return ""
        return table("References to old hosts", [("Location", ""), ("Key", ""), ("Host", ""), ("Encoding", ""), ("Count", "num")], [
            f'<tr class="is-fail"><td class="data">{e(r["location"])}</td><td class="data">{e(r.get("key") or "")}</td>'
            f'<td class="data">{e(r["host"])}</td><td>{e(str(r["encoding"]).replace("_", "-"))}</td>'
            f'<td class="num">{n(r["count"])}</td></tr>' for r in rows[:MAX_ROWS]], len(rows))
    if cid == "mojibake" and rows and "location" in rows[0]:
        return table("Values with double-encoded UTF-8", [("Location", ""), ("Values", "num")], [
            f'<tr><td class="data">{e(r["location"])}</td><td class="num">{n(r["count"])}</td></tr>' for r in rows])
    if cid == "dump_parse":
        if not rows:
            return ""
        return table("Statements skipped", [("Line", "num"), ("Problem", "")], [
            f'<tr><td class="num">{n(r["line"])}</td><td>{e(r["message"])}</td></tr>' for r in rows])
    if cid.startswith("crawl_"):
        return ('<ul class="pathlist">' + "".join(f"<li>{e(p)}</li>" for p in rows) + "</ul>") if rows else ""
    if cid in ("database", "plugins_theme", "critical_settings", "site_urls", "woocommerce_hpos"):
        diff = [r for r in rows if not r.get("match", False)]
        if cid == "site_urls":
            diff = rows
        if not diff:
            return ""
        return table("Differences", [("Name", ""), ("Source", ""), ("Target", ""), ("Note", "hide-sm")], [
            f'<tr><td class="data">{e(r.get("name"))}</td><td class="data">{n(r.get("source"))}</td>'
            f'<td class="data">{n(r.get("target"))}</td><td class="hide-sm">{e(r.get("note", ""))}</td></tr>' for r in diff])
    body = count_rows(rows)
    if cid == "table_rows":
        body = [b.replace('<td class="hide-sm"></td>', '<td class="hide-sm">' + ("volatile" if r.get("volatile") else "") + "</td>")
                for b, r in zip(body, [r for r in rows if not r.get("match", False)], strict=True)]
    return table("Differences", COUNT_HEAD, body) if body else ""


def _field(label: str, value: str, cls: str = "", wide: bool = False) -> str:
    return f'<div class="{"wide" if wide else ""}"><dt>{e(label)}</dt><dd class="{cls}">{value}</dd></div>'


def title_block(r: dict[str, Any]) -> str:
    cmd = r.get("command", "compare")
    verdict = RESULT[cmd][r["result"]]
    status = "pass" if r["result"] == "match" else "fail"
    t = r.get("totals", {})
    if r["result"] == "input_error":
        note = "Nothing was verified. Fix the input and run again."
    else:
        note = (f"{len(r['checks'])} checks: {t.get('fail', 0)} failed, {t.get('warn', 0)} warnings, "
                f"{t.get('pass', 0)} passed, {t.get('skipped', 0)} skipped." + (" Strict mode: warnings fail." if r.get("strict") else ""))
    tally = "" if r["result"] == "input_error" else '<dl class="tally">' + "".join(
        f'<div class="{"is-zero" if not t.get(k) else ""}"><dt>{mark(k)}</dt><dd>{t.get(k, 0):,}</dd></div>'
        for k in ("fail", "warn", "pass", "skipped")) + "</dl>"
    fields = [_field("Command", f"<code>wp-migration-verify {e(cmd)}</code>"),
              _field("Exit code", f'<span class="tb-exit">{r["exit_code"]}</span>')]
    if r["result"] == "input_error":
        fields += [_field(err["label"], f'<span class="data">{e(err["path"])}</span><br>{e(err["message"])}', wide=True)
                   for err in r["errors"]]
    elif cmd == "compare":
        for label in ("source", "target"):
            i = r["inputs"][label]
            env = i.get("environment") or {}
            envs = ", ".join(f"{k.replace('_version', '').replace('_', ' ')} {v}" for k, v in env.items())
            fields.append(_field(f"{label} site", f'{e(i["home_url"])}' + (f"<br><span class=\"data\">{e(envs)}</span>" if envs else "")))
        for label in ("source", "target"):
            i = r["inputs"][label]
            fields.append(_field(f"{label} manifest sha256", e(i["sha256"]), "data", wide=True))
    elif cmd == "scan-dump":
        i, s = r["input"], r["stats"]
        fields += [_field("Dump", f'<span class="data">{e(i["path"])}</span>', wide=True),
                   _field("Size", f"{n(i['bytes'])} bytes"), _field("Table prefix", f'<code>{e(i["table_prefix"] or "-")}</code>'),
                   _field("Rows read", f"{n(s['rows'])} in {n(s['tables'])} tables"),
                   _field("Serialized values", f"{n(s['serialized_values'])} of {n(s['string_values'])} text values"),
                   _field("Dump sha256", e(i["sha256"]), "data", wide=True)]
    else:
        i = r["inputs"]
        fields += [_field("Old site", e(i["old"])), _field("New site", e(i["new"])),
                   _field("Sitemap", f'<span class="data">{e(i["sitemap"])}</span>', wide=True),
                   _field("Pages compared", f"{n(i['sampled'])} sampled of {n(i['discovered'])}"
                          + (f" + {n(i.get('extra_paths'))} listed" if i.get("extra_paths") else "")),
                   _field("Sample seed", f'<code>{e(i["seed"])}</code>')]
    fields.append(_field("Tool", f"wp-migration-verify {e(r.get('tool_version', __version__))}, report v{e(r.get('report_version'))}"))
    return (f'<header class="titleblock"><div class="tb-verdict"><h1 class="verdict">{mark(status, verdict)}</h1>'
            f'<p class="verdict-note">{e(note)}</p>{tally}</div><dl class="tb-fields">{"".join(fields)}</dl></header>')


def crawl_pages(r: dict[str, Any]) -> str:
    rows = []
    for p in r["pages"][:MAX_ROWS]:
        o, w = p["old"], p["new"]
        status = f'{n(o["status"] or "error")} &rarr; {n(w["status"] or "error")}'
        notes = "; ".join(p["problems"] + p["warnings"]) or "same status, title and canonical"
        rows.append(f'<tr class="{"is-fail" if p["status"] == "fail" else ""}"><td>{mark(p["status"])}</td>'
                    f'<td class="data">{e(p["path"])}</td><td class="num">{status}</td>'
                    f'<td class="hide-sm">{e(w.get("title") or o.get("title") or "")}</td><td>{e(notes)}</td></tr>')
    return ('<section class="block" aria-labelledby="pages-h"><h2 id="pages-h">Pages</h2>'
            + table("Every page compared", [("Result", ""), ("Path", ""), ("Status", "num"), ("Title", "hide-sm"), ("Finding", "")],
                    rows, len(r["pages"])) + "</section>")


LEGEND = (
    '<section class="block" aria-labelledby="legend-h"><h2 id="legend-h">Reading this sheet</h2><div class="legend">'
    "<div><dl>" + "".join(f"<dt>{mark(s)}</dt><dd>{d}</dd>" for s, d in (
        ("pass", "verified equal, or an accepted difference"),
        ("fail", "data or behaviour lost or changed; exit 1"),
        ("warn", "worth reading; does not fail the run unless <code>--strict</code>"),
        ("skipped", "not checkable with these inputs; the reason is stated"))) + "</dl></div>"
    "<div><dl><dt><code>0</code></dt><dd>verified match: nothing failed</dd><dt><code>1</code></dt>"
    "<dd>differences: at least one check failed</dd><dt><code>2</code></dt><dd>input failure: nothing was verified</dd></dl></div>"
    "</div></section>")


def render_body(r: dict[str, Any]) -> str:
    cmd = r.get("command", "compare")
    out = [f'<article class="sheet" data-result="{e(r["result"])}" data-command="{e(cmd)}">', title_block(r)]
    if r["result"] != "input_error":
        sched = []
        for i, c in enumerate(r["checks"], 1):
            zone = f"z{i:02d}"
            sched.append(f'<tr class="is-{c["status"]}"><td class="zone-cell"><a class="zone" href="#{zone}" '
                         f'aria-label="Zone {i}: {e(c["title"])}">{i:02d}</a></td><td>{e(c["title"])}</td>'
                         f"<td>{mark(c['status'])}</td><td>{e(c['summary'])}</td></tr>")
        out.append('<section class="block schedule" aria-labelledby="sched-h"><h2 id="sched-h">Check schedule</h2>'
                   + table("Every check, in report order", [("Zone", ""), ("Check", ""), ("Result", ""), ("Finding", "")], sched)
                   + "</section>")
        if cmd == "crawl":
            out.append(crawl_pages(r))
        details = []
        for i, c in enumerate(r["checks"], 1):
            body = detail(c)
            if not body and c["status"] == "pass":
                continue
            extra = f'<p class="detail-note">{e(c["scope"])}</p>' if c.get("scope") and c["status"] != "pass" else ""
            details.append(f'<section class="detail" id="z{i:02d}" aria-labelledby="z{i:02d}-h"><div class="detail-head">'
                           f'<span class="zone">{i:02d}</span><h3 id="z{i:02d}-h">{e(c["title"])}</h3>{mark(c["status"])}</div>'
                           f'<p class="detail-summary">{e(c["summary"])}</p>{body}{extra}</section>')
        if details:
            out.append('<section class="block" aria-labelledby="det-h"><h2 id="det-h">Findings in detail</h2>'
                       + "".join(details) + "</section>")
    out.append(LEGEND)
    out.append('<footer class="sheet-foot"><span>Read-only: inputs are only read; crawl sends GET requests only.</span>'
               '<span>wp-migration-verify &middot; MIT &middot; github.com/iammehedi1/wp-migration-verify</span></footer>')
    out.append("</article>")
    return "".join(out)


def stylesheet(embed_fonts: bool) -> str:
    assets = resources.files("wp_migration_verify") / "assets"
    css = (assets / "report.css").read_text(encoding="utf-8")
    faces = []
    for family, weight, name in FONTS:
        if embed_fonts:
            src = "data:font/woff2;base64," + base64.b64encode((assets / name).read_bytes()).decode("ascii")
        else:
            src = f"fonts/{name}"
        faces.append(f'@font-face{{font-family:"{family}";font-weight:{weight};font-style:normal;font-display:swap;'
                     f'src:url("{src}") format("woff2");}}')
    return "\n".join(faces) + "\n" + css


def render_html(report: dict[str, Any]) -> str:
    cmd = report.get("command", "compare")
    title = f"{RESULT[cmd][report['result']]} - wp-migration-verify {cmd}"
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{e(title)}</title><style>{stylesheet(True)}\nbody{{margin:0;background:#dfe4e4}}</style></head>"
            f"<body><main>{render_body(report)}</main></body></html>\n")
