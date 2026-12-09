"""Compare two validated manifests. Pure functions: same inputs, same report."""

from __future__ import annotations

from urllib.parse import urlsplit

from . import __version__

REPORT_VERSION = 1
EXIT_MATCH, EXIT_DIFFERENCES, EXIT_INPUT_ERROR = 0, 1, 2


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _count_rows(source: dict, target: dict) -> list[dict]:
    rows = []
    for name in sorted(set(source) | set(target)):
        s, t = source.get(name, 0), target.get(name, 0)
        rows.append({"name": name, "source": s, "target": t, "delta": t - s, "match": s == t})
    return rows


def _content_counts(src: dict, tgt: dict) -> dict:
    rows = _count_rows(src["content_counts"], tgt["content_counts"])
    bad = [r for r in rows if not r["match"]]
    summary = (
        f"{len(bad)} of {len(rows)} content types differ"
        if bad
        else f"all {len(rows)} content types match ({sum(r['source'] for r in rows):,} items)"
    )
    return {"id": "content_counts", "title": "Content counts", "status": "fail" if bad else "pass",
            "summary": summary, "rows": rows}


def _media(src: dict, tgt: dict) -> dict:
    s = {m["path"]: m for m in src["media"]}
    t = {m["path"]: m for m in tgt["media"]}
    missing = sorted(p for p in s if p not in t)
    extra = sorted(p for p in t if p not in s)
    changed = [
        {"path": p, "source_sha256": s[p]["sha256"], "target_sha256": t[p]["sha256"],
         "source_size": s[p]["size"], "target_size": t[p]["size"]}
        for p in sorted(s.keys() & t.keys())
        if (s[p]["sha256"], s[p]["size"]) != (t[p]["sha256"], t[p]["size"])
    ]
    failed = bool(missing or changed)
    summary = (
        f"{len(missing)} missing, {len(changed)} changed, {len(extra)} extra "
        f"(source has {len(s)} files, target has {len(t)})"
    )
    if not failed:
        summary = f"all {len(s)} source files present with identical checksums" + (
            f"; {len(extra)} extra in target" if extra else ""
        )
    return {"id": "media", "title": "Media files", "status": "fail" if failed else "pass",
            "summary": summary, "missing": missing, "changed": changed, "extra": extra}


def _old_domain_urls(src: dict, tgt: dict, extra_hosts: list[str]) -> dict:
    target_host = _host(tgt["site"]["home_url"])
    old = {_host(src["site"]["home_url"])} | {h.strip().lower() for h in extra_hosts if h.strip()}
    old.discard(target_host)
    base = {"id": "old_domain_urls", "title": "Old-domain URLs", "old_hosts": sorted(old)}
    if not old:
        return {**base, "status": "skipped", "rows": [],
                "summary": "source and target share a host; pass --old-domain to check another host"}
    rows = []
    for host, count in sorted(tgt["url_hosts"].items()):
        h = host.lower()
        if count and any(h == o or h.endswith("." + o) for o in old):
            rows.append({"host": h, "count": count})
    total = sum(r["count"] for r in rows)
    summary = (
        ("1 reference to old hosts remains" if total == 1
         else f"{total:,} references to old hosts remain") + " in target content"
        if total
        else "no references to " + ", ".join(sorted(old)) + " in target content"
    )
    return {**base, "status": "fail" if total else "pass", "summary": summary, "rows": rows}


def _woocommerce(src: dict, tgt: dict) -> dict:
    base = {"id": "woocommerce_orders", "title": "WooCommerce orders"}
    s, t = src["woocommerce"], tgt["woocommerce"]
    if s is None and t is None:
        return {**base, "status": "skipped", "rows": [], "summary": "WooCommerce not present in either manifest"}
    if s is None or t is None:
        side = "target" if t is None else "source"
        return {**base, "status": "fail", "rows": [],
                "summary": f"WooCommerce data missing from {side} manifest"}
    rows = _count_rows(s["order_counts"], t["order_counts"])
    bad = [r for r in rows if not r["match"]]
    summary = (
        f"{len(bad)} of {len(rows)} order statuses differ"
        if bad
        else f"all {len(rows)} order statuses match ({sum(r['source'] for r in rows):,} orders)"
    )
    return {**base, "status": "fail" if bad else "pass", "summary": summary, "rows": rows}


def _input(path: str, data: dict, digest: str) -> dict:
    return {"path": path, "sha256": digest, "home_url": data["site"]["home_url"],
            "generated_at": data.get("generated_at"), "schema_version": data["schema_version"]}


def compare(src: dict, src_path: str, src_sha: str, tgt: dict, tgt_path: str, tgt_sha: str,
            old_domains: list[str] | None = None) -> dict:
    checks = [
        _content_counts(src, tgt),
        _media(src, tgt),
        _old_domain_urls(src, tgt, old_domains or []),
        _woocommerce(src, tgt),
    ]
    failed = sum(c["status"] == "fail" for c in checks)
    return {
        "tool": "wp-migration-verify",
        "tool_version": __version__,
        "report_version": REPORT_VERSION,
        "result": "differences" if failed else "match",
        "exit_code": EXIT_DIFFERENCES if failed else EXIT_MATCH,
        "inputs": {"source": _input(src_path, src, src_sha), "target": _input(tgt_path, tgt, tgt_sha)},
        "totals": {s: sum(c["status"] == s for c in checks) for s in ("pass", "fail", "skipped")},
        "checks": checks,
    }


def input_error_report(errors: list[dict]) -> dict:
    return {
        "tool": "wp-migration-verify",
        "tool_version": __version__,
        "report_version": REPORT_VERSION,
        "result": "input_error",
        "exit_code": EXIT_INPUT_ERROR,
        "errors": errors,
    }
