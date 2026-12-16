"""Load and validate manifest files. Inputs are opened read-only and never written.

Schema version 2 adds optional sections (database, settings, serialized, users, cron,
plugins, theme, WooCommerce HPOS and subscriptions, url_refs). Version 1 files are still
accepted and upgraded in memory; checks that need a v2 section report "skipped".
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from urllib.parse import urlsplit

SCHEMA_ID = "wp-migration-verify/manifest"
SUPPORTED_VERSIONS = (1, 2)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
Manifest = dict[str, Any]


class ManifestError(Exception):
    """The input cannot be trusted: missing, unreadable, malformed or off-schema."""

    def __init__(self, label: str, path: str, message: str):
        super().__init__(f"{label} manifest {path}: {message}")
        self.label = label
        self.path = path
        self.message = message


def _is_count(v: object) -> bool:
    # bool is an int subclass; reject it so `true` is not read as 1
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _count_map(value: object, where: str, problems: list[str]) -> None:
    if not isinstance(value, dict):
        problems.append(f"{where} must be an object of name -> count")
        return
    for key, count in value.items():
        if not _is_count(count):
            problems.append(f"{where}.{key} must be a non-negative integer")


def _str_map(value: object, where: str, problems: list[str]) -> None:
    if not isinstance(value, dict) or not all(isinstance(v, (str, type(None))) for v in value.values()):
        problems.append(f"{where} must be an object of name -> string")


def _media_files(media: object, where: str, problems: list[str], hashes_required: bool) -> None:
    if not isinstance(media, list):
        problems.append(f'"{where}" must be a list')
        return
    seen: set[str] = set()
    for i, item in enumerate(media):
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not item["path"]:
            problems.append(f"{where}[{i}].path is required")
            continue
        if item["path"] in seen:
            problems.append(f"{where}[{i}].path {item['path']!r} is duplicated")
        seen.add(item["path"])
        digest = item.get("sha256")
        if not (digest is None and not hashes_required) and not (isinstance(digest, str) and SHA256_RE.match(digest)):
            problems.append(f"{where}[{i}].sha256 must be 64 lowercase hex characters"
                            + ("" if hashes_required else " or null"))
        if not _is_count(item.get("size")):
            problems.append(f"{where}[{i}].size must be a non-negative integer")


def _site(data: Manifest, problems: list[str]) -> None:
    site = data.get("site")
    if not isinstance(site, dict) or not isinstance(site.get("home_url"), str):
        problems.append('"site.home_url" is required')
    elif not urlsplit(site["home_url"]).hostname:
        problems.append('"site.home_url" must be an absolute URL with a host')


def _woo(data: Manifest, problems: list[str]) -> None:
    if "woocommerce" not in data:
        problems.append('"woocommerce" is required (use null when WooCommerce is not installed)')
        return
    woo = data["woocommerce"]
    if woo is None:
        return
    if not isinstance(woo, dict):
        problems.append('"woocommerce" must be an object or null')
        return
    _count_map(woo.get("order_counts"), "woocommerce.order_counts", problems)
    if woo.get("subscriptions") is not None:
        _count_map(woo["subscriptions"], "woocommerce.subscriptions", problems)
    hpos = woo.get("hpos")
    if hpos is not None:
        if not isinstance(hpos, dict) or not isinstance(hpos.get("enabled"), bool):
            problems.append('"woocommerce.hpos.enabled" must be true or false')
        else:
            for k in ("orders_table", "legacy_posts", "placeholders", "missing_in_posts", "missing_in_orders_table"):
                if k in hpos and hpos[k] is not None and not _is_count(hpos[k]):
                    problems.append(f"woocommerce.hpos.{k} must be a non-negative integer or null")


def _v2_sections(data: Manifest, problems: list[str]) -> None:
    media = data.get("media")
    if not isinstance(media, dict):
        problems.append('"media" must be an object with "files"')
    else:
        if not isinstance(media.get("hash_sample"), int) or isinstance(media.get("hash_sample"), bool) \
                or media["hash_sample"] < 1:
            problems.append('"media.hash_sample" must be a positive integer (1 = every file hashed)')
        _media_files(media.get("files"), "media.files", problems, hashes_required=False)
        missing = media.get("attachments_missing")
        if missing is not None and (not isinstance(missing, list) or not all(isinstance(m, str) for m in missing)):
            problems.append('"media.attachments_missing" must be a list of paths')
    _count_map(data.get("url_hosts", {}), "url_hosts", problems)
    refs = data.get("url_refs")
    if refs is not None and (not isinstance(refs, list) or not all(
            isinstance(r, dict) and isinstance(r.get("host"), str) and isinstance(r.get("location"), str)
            and isinstance(r.get("encoding"), str) and _is_count(r.get("count")) for r in refs)):
        problems.append('"url_refs" must be a list of {location, key, host, encoding, count}')
    ser = data.get("serialized")
    if ser is not None:
        if not isinstance(ser, dict) or not _is_count(ser.get("checked")) or not isinstance(ser.get("broken"), list):
            problems.append('"serialized" must be {checked: int, broken: [...]}')
        else:
            for i, b in enumerate(ser["broken"]):
                if not isinstance(b, dict) or not isinstance(b.get("location"), str):
                    problems.append(f"serialized.broken[{i}].location is required")
    db = data.get("database")
    if db is not None:
        if not isinstance(db, dict) or not isinstance(db.get("tables"), dict):
            problems.append('"database.tables" must be an object')
        else:
            for name, t in db["tables"].items():
                if not isinstance(t, dict) or ("rows" in t and t["rows"] is not None and not _is_count(t["rows"])):
                    problems.append(f"database.tables.{name} must be an object with integer rows")
    if data.get("mojibake") is not None:
        _count_map(data["mojibake"], "mojibake", problems)
    scan = data.get("url_scan")
    if scan is not None and (not isinstance(scan, dict) or not isinstance(scan.get("old_hosts"), list)):
        problems.append('"url_scan.old_hosts" must be a list of hosts')
    for key in ("settings",):
        if data.get(key) is not None:
            _str_map(data[key], key, problems)
    users = data.get("users")
    if users is not None:
        if not isinstance(users, dict) or not _is_count(users.get("total")):
            problems.append('"users.total" must be a non-negative integer')
        else:
            _count_map(users.get("roles"), "users.roles", problems)
    cron = data.get("cron")
    if cron is not None:
        if not isinstance(cron, dict) or not _is_count(cron.get("single")):
            problems.append('"cron.single" must be a non-negative integer')
        else:
            _count_map(cron.get("recurring"), "cron.recurring", problems)
    plugins = data.get("plugins")
    if plugins is not None:
        if not isinstance(plugins, dict):
            problems.append('"plugins" must be an object')
        else:
            for k in ("active", "mu"):
                if plugins.get(k) is not None:
                    _str_map(plugins[k], f"plugins.{k}", problems)
    theme = data.get("theme")
    if theme is not None:
        _str_map(theme, "theme", problems)


def validate(data: object) -> list[str]:
    """Return a list of schema problems; empty means the manifest is usable."""
    if not isinstance(data, dict):
        return ["top level must be a JSON object"]
    problems: list[str] = []
    if data.get("schema") != SCHEMA_ID:
        problems.append(f'"schema" must be "{SCHEMA_ID}"')
    version = data.get("schema_version")
    if version not in SUPPORTED_VERSIONS:
        problems.append(
            f'unsupported "schema_version" {version!r}; supported: '
            + ", ".join(str(v) for v in SUPPORTED_VERSIONS)
        )
        return problems  # later rules assume a known version
    _site(data, problems)
    _count_map(data.get("content_counts"), "content_counts", problems)
    if version == 1:
        _media_files(data.get("media"), "media", problems, hashes_required=True)
        _count_map(data.get("url_hosts"), "url_hosts", problems)
    else:
        _v2_sections(data, problems)
    _woo(data, problems)
    return problems


def upgrade(data: Manifest) -> Manifest:
    """Return a v2-shaped manifest. A v1 file keeps its data; v2-only sections are absent."""
    if data["schema_version"] == 2:
        return data
    out = dict(data)
    out["media"] = {"hash_sample": 1, "files": data["media"]}
    return out


def load(path: str, label: str) -> tuple[Manifest, str]:
    """Read a manifest read-only. Returns (v2-shaped data, sha256 of the exact bytes)."""
    try:
        with open(path, "rb") as fh:  # read-only, binary: bytes are hashed as-is
            raw = fh.read()
    except FileNotFoundError:
        raise ManifestError(label, path, "file not found") from None
    except IsADirectoryError:
        raise ManifestError(label, path, "is a directory, expected a JSON file") from None
    except OSError as exc:
        raise ManifestError(label, path, f"cannot read ({exc.strerror})") from None
    return parse(raw, path, label), hashlib.sha256(raw).hexdigest()


def parse(raw: bytes, path: str, label: str) -> Manifest:
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise ManifestError(label, path, "not UTF-8 text") from None
    except json.JSONDecodeError as exc:
        raise ManifestError(label, path, f"invalid JSON at line {exc.lineno} column {exc.colno}: {exc.msg}") from None
    problems = validate(data)
    if problems:
        raise ManifestError(label, path, "schema check failed: " + "; ".join(problems))
    data = upgrade(data)
    if sum(data["content_counts"].values()) == 0 and not data["media"]["files"]:
        # an empty export usually means the exporter failed; never call it a match
        raise ManifestError(label, path, "inventory is empty (no content and no media); refusing to verify")
    return data
