"""Compare two validated manifests. Pure functions: same inputs, same report.

Every check returns {id, title, status, summary, ...details}. Status is one of:
  pass     verified equal (or an accepted difference)
  warn     a difference worth reading that does not by itself mean data was lost
  fail     data or behaviour was lost or changed; exit code 1
  skipped  not checkable with these manifests; the summary says why
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from . import __version__
from .manifest import Manifest

REPORT_VERSION = 2
EXIT_MATCH, EXIT_DIFFERENCES, EXIT_INPUT_ERROR = 0, 1, 2
Check = dict[str, Any]
STATUSES = ("pass", "warn", "fail", "skipped")

# Settings whose change breaks a site or opens it up; other listed settings only warn.
FAIL_SETTINGS = {"blog_public", "permalink_structure", "users_can_register", "default_role"}
# Tables whose row counts move on their own (logs, sessions, queues, caches).
VOLATILE_TABLE = re.compile(r"(^options$|^sitemeta$|log|session|cache|transient|actionscheduler|_lock|queue)")


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _plural(n: int, word: str, plural: str | None = None) -> str:
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


def _signed(n: int, word: str) -> str:
    return f"{n:+,} {word if abs(n) == 1 else word + 's'}"


def _skip(cid: str, title: str, why: str) -> Check:
    return {"id": cid, "title": title, "status": "skipped", "summary": why, "rows": []}


def _need(cid: str, title: str, src: Manifest, tgt: Manifest, key: str) -> Check | None:
    """Skip a check when a section is absent from either manifest (e.g. a v1 file)."""
    missing = [label for label, m in (("source", src), ("target", tgt)) if m.get(key) is None]
    if missing:
        return _skip(cid, title, f'"{key}" not in {" and ".join(missing)} manifest '
                     "(re-export with exporter v0.2 or later)")
    return None


def _count_rows(source: dict[str, int], target: dict[str, int]) -> list[dict[str, Any]]:
    rows = []
    for name in sorted(set(source) | set(target)):
        s, t = source.get(name, 0), target.get(name, 0)
        rows.append({"name": name, "source": s, "target": t, "delta": t - s, "match": s == t})
    return rows


def site_urls(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    base = {"id": "site_urls", "title": "Site URLs (home, siteurl)"}
    rows = []
    for key in ("home_url", "siteurl"):
        s, t = src["site"].get(key), tgt["site"].get(key)
        if s is not None or t is not None:
            rows.append({"name": "home" if key == "home_url" else "siteurl", "source": s, "target": t})
    problems = []
    th, ts = tgt["site"]["home_url"], tgt["site"].get("siteurl")
    if ts and _host(ts) != _host(th):
        problems.append(f"target home ({_host(th)}) and siteurl ({_host(ts)}) point at different hosts")
    for r in rows:
        if r["source"] and r["target"] and r["source"].startswith("https:") and r["target"].startswith("http:"):
            problems.append(f"target {r['name']} downgraded from https to http")
    old = _host(src["site"]["home_url"])
    if ts and _host(ts) == old and _host(th) != old:
        problems.append(f"target siteurl still points at the old host {old}")
    if problems:
        return {**base, "status": "fail", "summary": "; ".join(problems), "rows": rows}
    moved = _host(th) != old
    return {**base, "status": "pass", "rows": rows,
            "summary": (f"home moved {old} to {_host(th)}; siteurl consistent" if moved
                        else f"same host {old}; home and siteurl consistent")}


def critical_settings(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "critical_settings", "Critical settings"
    skipped = _need(cid, title, src, tgt, "settings")
    if skipped:
        return skipped
    s, t = src["settings"], tgt["settings"]
    rows = []
    for name in sorted(set(s) | set(t)):
        sv, tv = s.get(name), t.get(name)
        rows.append({"name": name, "source": sv, "target": tv, "match": sv == tv,
                     "severity": "fail" if name in FAIL_SETTINGS else "warn"})
    bad = [r for r in rows if not r["match"]]
    notes = []
    if s.get("blog_public") == "1" and t.get("blog_public") == "0":
        notes.append("target discourages search engines (blog_public=0)")
    status = "fail" if any(r["severity"] == "fail" for r in bad) else ("warn" if bad else "pass")
    others = [r["name"] for r in bad if not (notes and r["name"] == "blog_public")]
    summary = "; ".join(notes + ([", ".join(others) + (" differs" if len(others) == 1 else " differ")] if others else []))
    summary = summary or f"all {len(rows)} settings match"
    return {"id": cid, "title": title, "status": status, "summary": summary, "rows": rows}


def _charset(collation: str | None) -> str:
    return (collation or "").split("_", 1)[0]


def database(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "database", "Tables, engines, charsets"
    skipped = _need(cid, title, src, tgt, "database")
    if skipped:
        return skipped
    st, tt = src["database"]["tables"], tgt["database"]["tables"]
    missing = sorted(set(st) - set(tt))
    extra = sorted(set(tt) - set(st))
    rows, fails, warns = [], [], []
    for name in sorted(set(st) & set(tt)):
        a, b = st[name], tt[name]
        notes = []
        ca, cb = _charset(a.get("collation")), _charset(b.get("collation"))
        if ca == "utf8mb4" and cb and cb != "utf8mb4":
            notes.append(f"charset {ca} -> {cb}: 4-byte characters (emoji, some CJK) are lost")
            fails.append(name)
        elif a.get("collation") != b.get("collation"):
            notes.append(f"collation {a.get('collation')} -> {b.get('collation')}")
            warns.append(name)
        if a.get("engine") != b.get("engine"):
            notes.append(f"engine {a.get('engine')} -> {b.get('engine')}")
            warns.append(name)
        if notes:
            rows.append({"name": name, "source": f"{a.get('engine')} {a.get('collation')}",
                         "target": f"{b.get('engine')} {b.get('collation')}", "note": "; ".join(notes)})
    for name in missing:
        rows.append({"name": name, "source": "present", "target": "missing", "note": "table not in target"})
    collations = sorted({t.get("collation") for t in tt.values() if t.get("collation")})
    parts = []
    if missing:
        parts.append(f"{_plural(len(missing), 'table')} missing in target")
    if fails:
        parts.append(f"{_plural(len(set(fails)), 'table')} lost utf8mb4")
    if warns:
        parts.append(f"{_plural(len(set(warns)), 'table')} changed engine or collation")
    if len(collations) > 1:
        parts.append(f"target mixes {len(collations)} collations ({', '.join(collations)})")
    status = "fail" if missing or fails else ("warn" if warns or len(collations) > 1 else "pass")
    summary = "; ".join(parts) if parts else f"all {len(st)} tables present with the same engine and collation"
    if extra and status == "pass":
        summary += f"; {_plural(len(extra), 'extra table')} in target"
    return {"id": cid, "title": title, "status": status, "summary": summary, "rows": rows,
            "missing": missing, "extra": extra, "target_collations": collations,
            "charset": {"source": src["database"].get("charset"), "target": tgt["database"].get("charset")}}


def table_rows(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "table_rows", "Table row counts"
    skipped = _need(cid, title, src, tgt, "database")
    if skipped:
        return skipped
    st, tt = src["database"]["tables"], tgt["database"]["tables"]
    rows: list[dict[str, Any]] = []
    lost: list[str] = []
    volatile: list[str] = []
    grew: list[str] = []
    for name in sorted(set(st) & set(tt)):
        a, b = st[name].get("rows"), tt[name].get("rows")
        if a is None or b is None or a == b:
            continue
        vol = bool(VOLATILE_TABLE.search(name))
        rows.append({"name": name, "source": a, "target": b, "delta": b - a, "match": False, "volatile": vol})
        (volatile if vol else lost if b < a else grew).append(name)
    compared = len(set(st) & set(tt))
    if lost:
        status, summary = "fail", f"{_plural(len(lost), 'table')} lost rows: {', '.join(lost[:6])}"
    elif volatile or grew:
        status = "warn"
        summary = "; ".join(p for p in (
            f"{_plural(len(grew), 'table')} gained rows" if grew else "",
            f"{_plural(len(volatile), 'volatile table')} changed (logs, sessions, queues, options)" if volatile else "",
        ) if p)
    else:
        status, summary = "pass", f"all {compared} tables have the same row count"
    return {"id": cid, "title": title, "status": status, "summary": summary, "rows": rows}


def content_counts(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    rows = _count_rows(src["content_counts"], tgt["content_counts"])
    bad = [r for r in rows if not r["match"]]
    summary = (
        f"{len(bad)} of {len(rows)} content types differ"
        if bad
        else f"all {len(rows)} content types match ({sum(r['source'] for r in rows):,} items)"
    )
    return {"id": "content_counts", "title": "Content counts", "status": "fail" if bad else "pass",
            "summary": summary, "rows": rows}


def _broken_key(b: dict[str, Any]) -> tuple[str, str, str]:
    return (b["location"], str(b.get("key", "")), str(b.get("id", "")))


def serialized_integrity(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "serialized_integrity", "Serialized PHP values"
    skipped = _need(cid, title, src, tgt, "serialized")
    if skipped:
        return skipped
    before = {_broken_key(b) for b in src["serialized"]["broken"]}
    rows = []
    for b in sorted(tgt["serialized"]["broken"], key=_broken_key):
        rows.append({**b, "new": _broken_key(b) not in before})
    new = [r for r in rows if r["new"]]
    old = [r for r in rows if not r["new"]]
    checked = tgt["serialized"]["checked"]
    if new:
        keys = sorted({str(r.get("key") or r["location"]) for r in new})
        return {"id": cid, "title": title, "status": "fail", "rows": rows,
                "summary": f"{_plural(len(new), 'value')} broken by the migration "
                           f"({', '.join(keys[:5])}{', ...' if len(keys) > 5 else ''}); "
                           "WordPress reads each as false"}
    if old:
        return {"id": cid, "title": title, "status": "warn", "rows": rows,
                "summary": f"{_plural(len(old), 'value')} already broken on the source; none added"}
    return {"id": cid, "title": title, "status": "pass", "rows": rows,
            "summary": f"all {checked:,} serialized values unserialize on the target"}


def mojibake(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "mojibake", "Double-encoded UTF-8"
    skipped = _need(cid, title, src, tgt, "mojibake")
    if skipped:
        return skipped
    rows = _count_rows(src["mojibake"], tgt["mojibake"])
    grew = [r for r in rows if r["delta"] > 0]
    total_s, total_t = sum(src["mojibake"].values()), sum(tgt["mojibake"].values())
    if grew:
        return {"id": cid, "title": title, "status": "fail", "rows": rows,
                "summary": f"values with double-encoded UTF-8 (Ã© for é) went from {total_s:,} to {total_t:,}: "
                           "the data passed through a latin1 connection or dump"}
    if total_t:
        return {"id": cid, "title": title, "status": "warn", "rows": rows,
                "summary": f"{_plural(total_t, 'value')} with double-encoded UTF-8, already on the source"}
    return {"id": cid, "title": title, "status": "pass", "rows": rows, "summary": "no double-encoded UTF-8 found"}


def _is_old(host: str, old: set[str], target_host: str = "") -> bool:
    if target_host and host == target_host:
        return False
    return any(host == o or host.endswith("." + o) for o in old)


def old_domain_urls(src: Manifest, tgt: Manifest, extra_hosts: list[str]) -> Check:
    target_host = _host(tgt["site"]["home_url"])
    old = {_host(src["site"]["home_url"])} | {h.strip().lower() for h in extra_hosts if h.strip()}
    old.discard(target_host)
    base = {"id": "old_domain_urls", "title": "Old-domain references", "old_hosts": sorted(old)}
    if not old:
        return {**base, "status": "skipped", "rows": [],
                "summary": "source and target share a host; pass --old-domain to check another host"}
    refs = tgt.get("url_refs")
    scanned = {h.lower() for h in tgt.get("url_scan", {}).get("old_hosts", [])}
    if refs is not None and all(_is_old(o, scanned) for o in old):
        rows = sorted(({"location": r["location"], "key": r.get("key", ""), "host": r["host"],
                        "encoding": r["encoding"], "count": r["count"]}
                       for r in refs if _is_old(r["host"].lower(), old, target_host)),
                      key=lambda r: (r["location"], r["key"], r["host"], r["encoding"]))
        detail = "all encodings"
    else:
        rows = [{"location": "posts, postmeta, options", "key": "", "host": h.lower(), "encoding": "absolute URL",
                 "count": n} for h, n in sorted(tgt.get("url_hosts", {}).items())
                if n and _is_old(h.lower(), old, target_host)]
        detail = "absolute URLs only; export the target with old-host=<host> to also scan bare and protocol-relative"
    total = sum(r["count"] for r in rows)
    if total:
        return {**base, "status": "fail", "rows": rows, "scope": detail,
                "summary": f"{_plural(total, 'reference')} to old hosts remain in target content"}
    return {**base, "status": "pass", "rows": rows, "scope": detail,
            "summary": "no references to " + ", ".join(sorted(old)) + f" in target content ({detail})"}


def media(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    sm, tm = src["media"], tgt["media"]
    s = {m["path"]: m for m in sm["files"]}
    t = {m["path"]: m for m in tm["files"]}
    missing = sorted(p for p in s if p not in t)
    extra = sorted(p for p in t if p not in s)
    changed, hashed = [], 0
    for p in sorted(s.keys() & t.keys()):
        a, b = s[p], t[p]
        both_hashed = a.get("sha256") is not None and b.get("sha256") is not None
        hashed += both_hashed
        if a["size"] != b["size"] or (both_hashed and a["sha256"] != b["sha256"]):
            changed.append({"path": p, "source_sha256": a.get("sha256"), "target_sha256": b.get("sha256"),
                            "source_size": a["size"], "target_size": b["size"]})
    src_missing = set(sm.get("attachments_missing") or [])
    tgt_missing = tm.get("attachments_missing")
    broken_refs = sorted(set(tgt_missing or []) - src_missing)
    failed = bool(missing or changed or broken_refs)
    sbytes, tbytes = sum(m["size"] for m in s.values()), sum(m["size"] for m in t.values())
    parts = [f"{_plural(len(missing), 'file')} missing", f"{len(changed)} changed", f"{len(extra)} extra"]
    if broken_refs:
        parts.append(f"{_plural(len(broken_refs), 'attachment')} in the database point at no file")
    summary = ", ".join(parts) + f" (source {len(s):,} files / {sbytes:,} bytes, target {len(t):,} / {tbytes:,})"
    if not failed:
        summary = (f"all {len(s):,} source files present ({sbytes:,} bytes); sizes match, "
                   f"{hashed:,} checksums compared") + (f"; {len(extra)} extra in target" if extra else "")
    sample = max(sm["hash_sample"], tm["hash_sample"])
    return {"id": "media", "title": "Uploads", "status": "fail" if failed else ("warn" if src_missing else "pass"),
            "summary": summary + ("; " + _plural(len(src_missing), "attachment") + " already missing on source"
                                  if src_missing and not failed else ""),
            "missing": missing, "changed": changed, "extra": extra, "attachments_missing": broken_refs,
            "attachments_missing_before": sorted(src_missing),
            "totals": {"source_files": len(s), "target_files": len(t), "source_bytes": sbytes, "target_bytes": tbytes,
                       "checksums_compared": hashed, "hash_sample": sample}}


def woocommerce_orders(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    base = {"id": "woocommerce_orders", "title": "WooCommerce orders"}
    s, t = src["woocommerce"], tgt["woocommerce"]
    if s is None and t is None:
        return {**base, "status": "skipped", "rows": [], "summary": "WooCommerce not present in either manifest"}
    if s is None or t is None:
        side = "target" if t is None else "source"
        return {**base, "status": "fail", "rows": [], "summary": f"WooCommerce data missing from {side} manifest"}
    rows = _count_rows(s["order_counts"], t["order_counts"])
    bad = [r for r in rows if not r["match"]]
    summary = (
        f"{len(bad)} of {len(rows)} order statuses differ ({_signed(sum(r['delta'] for r in bad), 'order')})"
        if bad
        else f"all {len(rows)} order statuses match ({sum(r['source'] for r in rows):,} orders)"
    )
    return {**base, "status": "fail" if bad else "pass", "summary": summary, "rows": rows}


def _hpos_problems(h: dict[str, Any]) -> list[str]:
    p = []
    if h.get("enabled") and h.get("sync"):
        for k, where in (("missing_in_posts", "legacy posts table"), ("missing_in_orders_table", "HPOS table")):
            if h.get(k):
                p.append(f"{_plural(h[k], 'order')} missing from the {where} although sync is on")
    elif h.get("enabled") and h.get("placeholders") is not None and h.get("orders_table") is not None \
            and h["placeholders"] < h["orders_table"]:
        p.append(f"{h['orders_table'] - h['placeholders']:,} HPOS orders have no placeholder post (order IDs can collide)")
    elif not h.get("enabled") and h.get("sync") and h.get("missing_in_orders_table"):
        p.append(f"{_plural(h['missing_in_orders_table'], 'order')} not yet copied to the HPOS table")
    return p


def woocommerce_hpos(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "woocommerce_hpos", "WooCommerce order storage (HPOS)"
    s, t = (src["woocommerce"] or {}).get("hpos"), (tgt["woocommerce"] or {}).get("hpos")
    if s is None and t is None:
        return _skip(cid, title, "no HPOS data in either manifest")
    if s is None or t is None:
        return _skip(cid, title, f"no HPOS data in {'source' if s is None else 'target'} manifest")
    keys = ("enabled", "sync", "orders_table", "legacy_posts", "placeholders", "missing_in_posts",
            "missing_in_orders_table")
    rows = [{"name": k, "source": s.get(k), "target": t.get(k), "match": s.get(k) == t.get(k)} for k in keys]
    problems = []
    if s["enabled"] != t["enabled"]:
        store = "the HPOS table" if s["enabled"] else "legacy posts"
        other = "HPOS" if t["enabled"] else "legacy posts"
        problems.append(f"source reads orders from {store}, target from {other}")
    problems += ["target: " + p for p in _hpos_problems(t)]
    mode = ("HPOS" if t["enabled"] else "legacy posts") + (" with sync" if t.get("sync") else "")
    if problems:
        return {"id": cid, "title": title, "status": "fail", "summary": "; ".join(problems), "rows": rows}
    return {"id": cid, "title": title, "status": "pass", "rows": rows,
            "summary": f"both sides use {mode}; order tables consistent"}


def woocommerce_subscriptions(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "woocommerce_subscriptions", "WooCommerce subscriptions"
    s, t = (src["woocommerce"] or {}).get("subscriptions"), (tgt["woocommerce"] or {}).get("subscriptions")
    if s is None and t is None:
        return _skip(cid, title, "no subscriptions in either manifest")
    rows = _count_rows(s or {}, t or {})
    bad = [r for r in rows if not r["match"]]
    if bad:
        return {"id": cid, "title": title, "status": "fail", "rows": rows,
                "summary": f"{len(bad)} of {len(rows)} subscription statuses differ "
                           f"({_signed(sum(r['delta'] for r in bad), 'subscription')})"}
    return {"id": cid, "title": title, "status": "pass", "rows": rows,
            "summary": f"all {len(rows)} subscription statuses match ({sum(r['source'] for r in rows):,})"}


def users_roles(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "users_roles", "Users and roles"
    skipped = _need(cid, title, src, tgt, "users")
    if skipped:
        return skipped
    rows = _count_rows(src["users"]["roles"], tgt["users"]["roles"])
    total_s, total_t = src["users"]["total"], tgt["users"]["total"]
    fewer = [r for r in rows if r["delta"] < 0]
    admin = next((r for r in rows if r["name"] == "administrator" and not r["match"]), None)
    more = [r for r in rows if r["delta"] > 0]
    parts = []
    if total_t != total_s:
        parts.append(f"users {total_s:,} -> {total_t:,}")
    if admin:
        parts.append(f"administrators {admin['source']} -> {admin['target']}")
    parts += [f"{r['name']} {r['delta']:+,}" for r in fewer + more if r is not admin]
    status = "fail" if fewer or admin or total_t < total_s else ("warn" if more or total_t > total_s else "pass")
    summary = "; ".join(parts) if parts else f"all {total_s:,} users and {len(rows)} roles match"
    return {"id": cid, "title": title, "status": status, "summary": summary, "rows": rows,
            "totals": {"source": total_s, "target": total_t}}


def cron(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "cron", "WP-Cron events"
    skipped = _need(cid, title, src, tgt, "cron")
    if skipped:
        return skipped
    s, t = src["cron"]["recurring"], tgt["cron"]["recurring"]
    missing = sorted(set(s) - set(t))
    extra = sorted(set(t) - set(s))
    rows = [{"name": h, "source": s.get(h, 0), "target": t.get(h, 0), "match": h in s and h in t}
            for h in sorted(set(s) | set(t)) if not (h in s and h in t)]
    single = (src["cron"]["single"], tgt["cron"]["single"])
    if missing:
        hint = "; the cron option looks reset" if not t else ""
        return {"id": cid, "title": title, "status": "fail", "rows": rows,
                "summary": f"{_plural(len(missing), 'recurring hook')} not scheduled on target "
                           f"({', '.join(missing[:5])}{', ...' if len(missing) > 5 else ''}){hint}"}
    note = f"; single events {single[0]} -> {single[1]} (one-off events run and disappear)" if single[0] != single[1] else ""
    return {"id": cid, "title": title, "status": "warn" if extra else "pass", "rows": rows,
            "summary": (f"all {len(s)} recurring hooks scheduled" + (f"; {len(extra)} new on target" if extra else ""))
            + note}


def plugins_theme(src: Manifest, tgt: Manifest, _: list[str]) -> Check:
    cid, title = "plugins_theme", "Plugins and theme"
    skipped = _need(cid, title, src, tgt, "plugins")
    if skipped:
        return skipped
    rows, fails, warns = [], [], []
    for kind in ("active", "mu"):
        s, t = src["plugins"].get(kind) or {}, tgt["plugins"].get(kind) or {}
        label = "plugin" if kind == "active" else "mu-plugin"
        for name in sorted(set(s) | set(t)):
            sv, tv = s.get(name), t.get(name)
            if name in s and name not in t:
                rows.append({"name": name, "kind": label, "source": sv, "target": None, "note": "not active on target"})
                fails.append(name)
            elif name not in s:
                rows.append({"name": name, "kind": label, "source": None, "target": tv, "note": "only on target"})
                warns.append(name)
            elif sv != tv:
                rows.append({"name": name, "kind": label, "source": sv, "target": tv, "note": "version differs"})
                warns.append(name)
    sd, td = set(src["plugins"].get("dropins") or []), set(tgt["plugins"].get("dropins") or [])
    for name in sorted(sd ^ td):
        rows.append({"name": name, "kind": "drop-in", "source": "present" if name in sd else None,
                     "target": "present" if name in td else None,
                     "note": "missing on target" if name in sd else "only on target"})
        warns.append(name)
    st, tt = src.get("theme") or {}, tgt.get("theme") or {}
    for key in ("stylesheet", "template"):
        if st.get(key) != tt.get(key):
            rows.append({"name": f"theme {key}", "kind": "theme", "source": st.get(key), "target": tt.get(key),
                         "note": "different theme active"})
            fails.append(f"theme {key}")
    if st.get("version") != tt.get("version") and st.get("stylesheet") == tt.get("stylesheet"):
        rows.append({"name": "theme version", "kind": "theme", "source": st.get("version"),
                     "target": tt.get("version"), "note": "version differs"})
        warns.append("theme version")
    n = len(src["plugins"].get("active") or {})
    if fails:
        return {"id": cid, "title": title, "status": "fail", "rows": rows,
                "summary": f"{len(fails)} missing or changed on target: {', '.join(fails[:5])}"}
    return {"id": cid, "title": title, "status": "warn" if warns else "pass", "rows": rows,
            "summary": (f"all {n} active plugins and the theme match" if not warns
                        else f"same plugins and theme active; {len(warns)} version or drop-in differences")}


CHECKS: list[Callable[[Manifest, Manifest, list[str]], Check]] = [
    site_urls, critical_settings, database, table_rows, content_counts, serialized_integrity,
    mojibake, old_domain_urls, media, woocommerce_orders, woocommerce_hpos, woocommerce_subscriptions,
    users_roles, cron, plugins_theme,
]


def _input(path: str, data: Manifest, digest: str) -> dict[str, Any]:
    site = data["site"]
    return {"path": path, "sha256": digest, "home_url": site["home_url"],
            "generated_at": data.get("generated_at"), "schema_version": data["schema_version"],
            "environment": {k: site.get(k) for k in ("wp_version", "php_version", "db_server") if site.get(k)}}


def compare(src: Manifest, src_path: str, src_sha: str, tgt: Manifest, tgt_path: str, tgt_sha: str,
            old_domains: list[str] | None = None, strict: bool = False) -> dict[str, Any]:
    checks = [fn(src, tgt, old_domains or []) for fn in CHECKS]
    failed = any(c["status"] == "fail" or (strict and c["status"] == "warn") for c in checks)
    return {
        "tool": "wp-migration-verify",
        "tool_version": __version__,
        "report_version": REPORT_VERSION,
        "command": "compare",
        "strict": strict,
        "result": "differences" if failed else "match",
        "exit_code": EXIT_DIFFERENCES if failed else EXIT_MATCH,
        "inputs": {"source": _input(src_path, src, src_sha), "target": _input(tgt_path, tgt, tgt_sha)},
        "totals": {s: sum(c["status"] == s for c in checks) for s in STATUSES},
        "checks": checks,
    }


def input_error_report(errors: list[dict[str, str]], command: str = "compare") -> dict[str, Any]:
    return {
        "tool": "wp-migration-verify",
        "tool_version": __version__,
        "report_version": REPORT_VERSION,
        "command": command,
        "result": "input_error",
        "exit_code": EXIT_INPUT_ERROR,
        "errors": errors,
    }
