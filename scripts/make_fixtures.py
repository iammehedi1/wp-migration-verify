"""Write the fictional v2 fixtures (fixtures/*.json). Deterministic: same code, same bytes.

Usage: python scripts/make_fixtures.py
The drift target has one realistic mistake per check, so the sample report shows them all.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "fixtures"
OLD, NEW = "juniperlane-bakery.example.com", "shop.juniperlane.example.net"


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def media(year_month: str, name: str, size: int) -> dict[str, object]:
    path = f"{year_month}/{name}"
    return {"path": path, "sha256": sha(path + str(size)), "size": size}


def source() -> dict[str, object]:
    files = []
    for ym, name, size in [
        ("2023/01", "baguette-rack.jpg", 143028), ("2023/10", "flour-sacks.jpg", 201554),
        ("2024/02", "rye-loaf.jpg", 98211), ("2024/02", "rye-loaf-300x200.jpg", 14310),
        ("2024/06", "summer-menu.pdf", 61022), ("2025/03", "croissant-tray.jpg", 176400),
        ("2025/03", "croissant-tray-1024x683.jpg", 88123), ("2025/12", "wedding-cake.jpg", 312877),
        ("2025/12", "wedding-cake-768x512.jpg", 70210), ("2026/11", "shop-front.jpg", 254119),
    ]:
        files.append(media(ym, name, size))
    tables = {name: {"engine": "InnoDB", "collation": "utf8mb4_unicode_520_ci", "rows": rows} for name, rows in [
        ("commentmeta", 12), ("comments", 140), ("links", 0), ("options", 812), ("postmeta", 6610), ("posts", 1984),
        ("term_relationships", 410), ("term_taxonomy", 64), ("termmeta", 20), ("terms", 64), ("usermeta", 2140),
        ("users", 106), ("wc_orders", 1236), ("wc_orders_meta", 8800), ("wc_order_addresses", 2472),
        ("woocommerce_order_items", 3120), ("woocommerce_order_itemmeta", 27400), ("woocommerce_sessions", 37),
        ("actionscheduler_actions", 905), ("actionscheduler_logs", 2710), ("redirection_items", 48),
    ]}
    return {
        "schema": "wp-migration-verify/manifest", "schema_version": 2,
        "generated_at": "2026-11-29T15:00:00Z", "generator": "fixture (fictional data)",
        "site": {"name": "Juniper Lane Bakery (fictional)", "home_url": f"https://{OLD}", "siteurl": f"https://{OLD}",
                 "wp_version": "6.9", "php_version": "8.2.27", "db_server": "10.11.10-MariaDB",
                 "multisite": False, "table_prefix": "wp_"},
        "settings": {"blog_public": "1", "permalink_structure": "/%postname%/", "users_can_register": "0",
                     "default_role": "customer", "timezone_string": "Europe/London", "gmt_offset": "0",
                     "WPLANG": "", "show_on_front": "page", "page_on_front": "12", "page_for_posts": "14",
                     "blog_charset": "UTF-8"},
        "database": {"charset": "utf8mb4", "collate": "", "tables": tables},
        "content_counts": {"attachment": 410, "nav_menu_item": 18, "page": 12, "post": 84, "product": 41,
                           "shop_coupon": 6, "wp_block": 3},
        "media": {"hash_sample": 1, "files": files, "attachments_missing": []},
        "url_hosts": {OLD: 4, "fonts.example.org": 2},
        "url_scan": {"old_hosts": [OLD], "values_scanned": 41230},
        "url_refs": [{"location": "posts.post_content", "key": "post", "host": OLD, "encoding": "plain", "count": 4}],
        "serialized": {"checked": 3120, "broken_total": 1, "broken": [
            {"location": "options.option_value", "key": "_transient_feed_0ff4b43bd116a9d8720d689c80e7dfd4", "id": "9921",
             "bytes": 18311, "hosts": [], "error": {"offset": 5120, "message": "string declares 412 bytes but the "
                                                    "closing quote is not there", "declared": 412}}]},
        "mojibake": {},
        "users": {"total": 106, "roles": {"administrator": 2, "customer": 98, "editor": 3, "shop_manager": 3}},
        "cron": {"recurring": {"action_scheduler_run_queue": 1, "delete_expired_transients": 1,
                               "wc_cleanup_sessions": 1, "woocommerce_cleanup_logs": 1,
                               "wp_scheduled_delete": 1, "wp_update_plugins": 1, "jlb_nightly_stock_sync": 1},
                 "single": 3},
        "plugins": {"active": {"woocommerce/woocommerce.php": "10.3.4", "redirection/redirection.php": "5.5.2",
                               "wordpress-seo/wp-seo.php": "26.4"},
                    "mu": {"jlb-stock-sync.php": "1.4.0"}, "dropins": ["object-cache.php"]},
        "theme": {"stylesheet": "juniper-child", "template": "storefront", "version": "1.2.0"},
        "woocommerce": {
            "version": "10.3.4",
            "order_counts": {"wc-cancelled": 31, "wc-completed": 1103, "wc-failed": 9, "wc-on-hold": 4,
                             "wc-pending": 12, "wc-processing": 22, "wc-refunded": 55},
            "hpos": {"enabled": True, "sync": True, "orders_table": 1236, "legacy_posts": 1236, "placeholders": 0,
                     "missing_in_posts": 0, "missing_in_orders_table": 0},
            "subscriptions": {"wc-active": 64, "wc-cancelled": 20, "wc-on-hold": 3, "wc-pending-cancel": 2},
        },
    }


def clean(src: dict) -> dict:
    t = copy.deepcopy(src)
    t["generated_at"] = "2026-11-29T16:40:00Z"
    t["site"].update(home_url=f"https://{NEW}", siteurl=f"https://{NEW}", php_version="8.3.14",
                     db_server="11.4.4-MariaDB")
    t["url_hosts"] = {NEW: 4, "fonts.example.org": 2}
    t["url_refs"] = []
    t["database"]["tables"]["woocommerce_sessions"]["rows"] = 4     # sessions expire on their own
    t["database"]["tables"]["actionscheduler_logs"]["rows"] = 2716
    return t


def drift(src: dict) -> dict:
    t = clean(src)
    t["generated_at"] = "2026-11-29T16:55:00Z"
    t["site"]["siteurl"] = f"http://{NEW}"                       # https lost
    t["settings"]["blog_public"] = "0"                           # staging setting carried over
    del t["database"]["tables"]["redirection_items"]            # plugin table left out of the dump
    t["database"]["tables"]["terms"]["collation"] = "utf8mb3_general_ci"
    t["database"]["tables"]["postmeta"]["rows"] = 6598
    t["content_counts"].update(post=82, attachment=408)
    t["media"]["files"] = [f for f in t["media"]["files"] if f["path"] not in ("2023/10/flour-sacks.jpg", "2024/02/rye-loaf.jpg")]
    t["media"]["files"][-1] = {**t["media"]["files"][-1], "size": 131072, "sha256": sha("truncated")}
    t["media"]["attachments_missing"] = ["2023/10/flour-sacks.jpg", "2024/02/rye-loaf.jpg"]
    t["url_refs"] = [
        {"location": "options.option_value", "key": "jlb_footer_settings", "host": OLD, "encoding": "plain", "count": 2},
        {"location": "postmeta.meta_value", "key": "_elementor_data", "host": OLD, "encoding": "json_escaped", "count": 17},
        {"location": "posts.post_content", "key": "post", "host": OLD, "encoding": "url_encoded", "count": 3},
        {"location": "options.option_value", "key": "jlb_cookie_banner", "host": OLD, "encoding": "bare", "count": 1},
    ]
    t["serialized"]["broken_total"] = 3
    t["serialized"]["broken"] = src["serialized"]["broken"] + [
        {"location": "options.option_value", "key": "widget_text", "id": "141", "bytes": 902,
         "hosts": [NEW], "error": {"offset": 211, "message": "string declares 61 bytes but the closing quote is not "
                                   "there; the text runs 63 bytes (+2)", "declared": 61, "actual": 63, "delta": 2}},
        {"location": "postmeta.meta_value", "key": "_jlb_map_settings", "id": "88120", "bytes": 340,
         "hosts": [NEW], "error": {"offset": 44, "message": "string declares 49 bytes but the closing quote is not "
                                   "there; the text runs 51 bytes (+2)", "declared": 49, "actual": 51, "delta": 2}},
    ]
    t["mojibake"] = {"posts.post_content": 6}
    t["users"] = {"total": 105, "roles": {"administrator": 3, "customer": 96, "editor": 3, "shop_manager": 3}}
    del t["cron"]["recurring"]["jlb_nightly_stock_sync"]
    t["plugins"]["mu"] = {}
    t["plugins"]["dropins"] = []
    t["woocommerce"]["order_counts"]["wc-completed"] = 1100
    t["woocommerce"]["hpos"].update(orders_table=1233, legacy_posts=1232, missing_in_posts=1)
    t["woocommerce"]["subscriptions"]["wc-active"] = 63
    return t


def write(name: str, data: dict) -> None:
    (OUT / name).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    src = source()
    write("source.json", src)
    write("target-match.json", clean(src))
    write("target-drift.json", drift(src))
    print("wrote fixtures/source.json, target-match.json, target-drift.json")
