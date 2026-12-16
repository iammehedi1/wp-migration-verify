"""Assert the exact findings of the migration lab (lab/run.sh). Exit 1 with a message on any miss."""

import json
import sys
from pathlib import Path

OUT = Path(sys.argv[1])


def report(name):
    return json.loads((OUT / f"{name}.json").read_text())


def checks(name):
    return {c["id"]: c for c in report(name)["checks"]}


def expect(cond, msg):
    if not cond:
        sys.exit(f"lab assertion failed: {msg}")
    print(f"ok: {msg}")


clean = checks("compare-clean")
expect(all(c["status"] != "fail" for c in clean.values()), "clean migration: no check fails")
expect(clean["serialized_integrity"]["status"] == "pass", "clean migration: every serialized value unserializes")
expect(clean["old_domain_urls"]["status"] == "pass", "clean migration: no old-host reference in any encoding")
expect(clean["woocommerce_hpos"]["status"] == "pass", "clean migration: HPOS tables consistent")

src = json.loads((OUT / "source.json").read_text())
encodings = {r["encoding"] for r in src["url_refs"]}
expect({"plain", "json_escaped", "url_encoded", "protocol_relative", "bare"} <= encodings,
       f"source manifest saw the old host in all five encodings ({sorted(encodings)})")
expect(src["woocommerce"]["subscriptions"] and src["woocommerce"]["hpos"]["enabled"], "source has HPOS and subscriptions")

naive_scan = checks("scan-naive-dump")["serialized_integrity"]
keys = {r["key"] for r in naive_scan["rows"]}
expect(naive_scan["status"] == "fail" and {"wpmv_demo_settings", "widget_text"} <= keys,
       f"scan-dump catches the sed damage before import ({naive_scan['total']} values: {sorted(keys)[:6]})")
expect(all(r["error"].get("delta") == 4 for r in naive_scan["rows"] if "delta" in r["error"]),
       "every located length error is +4 bytes (len('www.new-shop') - len('old-shop'))")

naive = checks("compare-naive")["serialized_integrity"]
nkeys = {r["key"] for r in naive["rows"] if r["new"]}
expect(naive["status"] == "fail" and {"wpmv_demo_settings", "_wpmv_map_settings"} <= nkeys
       and any(k.startswith("theme_mods_") for k in nkeys), f"compare flags {len(nkeys)} broken keys after import")
view = json.loads((OUT / "naive-wordpress-view.json").read_text())
expect(view["wpmv_demo_settings"] == "false (option unreadable)", "WordPress itself reads the corrupted option as false")
# widget_text was broken in the dump (scan-dump lists it) but WordPress rewrote it with an empty default on first
# load after import: the widget content is gone and the stored value is valid again. Only the pre-import scan sees it.
widget = view["widget_text"]
expect("widget_text" in keys and "widget_text" not in nkeys and isinstance(widget, dict)
       and not any(isinstance(v, dict) and v.get("text") for v in widget.values()),
       "widget_text: broken in the dump, silently reset by WordPress after import (only scan-dump catches it)")

drift = checks("compare-drift")
for cid in ("media", "database", "critical_settings", "cron", "woocommerce_orders", "woocommerce_hpos",
            "woocommerce_subscriptions", "users_roles", "plugins_theme", "mojibake"):
    expect(drift[cid]["status"] == "fail", f"drift: {cid} fails ({drift[cid]['summary']})")
expect("wpmv_redirects" in drift["database"]["missing"], "drift: dropped plugin table reported missing")
expect(any(p.endswith("rye-loaf.jpg") for p in drift["media"]["missing"]), "drift: missing original upload listed")
expect("2026/10/price-list.pdf" in drift["media"]["missing"], "drift: missing non-attachment file listed")

crawl = report("crawl-drift")
c = {x["id"]: x for x in crawl["checks"]}
expect(c["crawl_robots"]["status"] == "fail", "crawl: new site is noindex (blog_public=0)")
expect({"/old-menu/", "/trade/", "/find-us/"} <= set(c["crawl_redirects"]["rows"]) | set(c["crawl_status"]["rows"]),
       "crawl: redirects lost with the mu-plugin and its table")
expect(report("crawl-clean")["exit_code"] == 0, "crawl: clean migration matches page by page")
print("migration lab: every expected finding detected")
