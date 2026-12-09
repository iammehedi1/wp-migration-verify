"""Load and validate manifest files. Inputs are opened read-only and never written."""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urlsplit

SCHEMA_ID = "wp-migration-verify/manifest"
SUPPORTED_VERSIONS = (1,)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class ManifestError(Exception):
    """The input cannot be trusted: missing, unreadable, malformed or off-schema."""

    def __init__(self, label: str, path: str, message: str):
        super().__init__(f"{label} manifest {path}: {message}")
        self.label = label
        self.path = path
        self.message = message


def _count_map(value, where: str, problems: list[str]) -> None:
    if not isinstance(value, dict):
        problems.append(f"{where} must be an object of name -> count")
        return
    for key, count in value.items():
        # bool is an int subclass; reject it so `true` is not read as 1
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            problems.append(f"{where}.{key} must be a non-negative integer")


def validate(data) -> list[str]:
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

    site = data.get("site")
    if not isinstance(site, dict) or not isinstance(site.get("home_url"), str):
        problems.append('"site.home_url" is required')
    elif not urlsplit(site["home_url"]).hostname:
        problems.append('"site.home_url" must be an absolute URL with a host')

    _count_map(data.get("content_counts"), "content_counts", problems)

    media = data.get("media")
    if not isinstance(media, list):
        problems.append('"media" must be a list')
    else:
        seen = set()
        for i, item in enumerate(media):
            if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not item["path"]:
                problems.append(f"media[{i}].path is required")
                continue
            if item["path"] in seen:
                problems.append(f"media[{i}].path {item['path']!r} is duplicated")
            seen.add(item["path"])
            if not isinstance(item.get("sha256"), str) or not SHA256_RE.match(item["sha256"]):
                problems.append(f"media[{i}].sha256 must be 64 lowercase hex characters")
            size = item.get("size")
            if not isinstance(size, int) or isinstance(size, bool) or size < 0:
                problems.append(f"media[{i}].size must be a non-negative integer")

    _count_map(data.get("url_hosts"), "url_hosts", problems)

    if "woocommerce" not in data:
        problems.append('"woocommerce" is required (use null when WooCommerce is not installed)')
    elif data["woocommerce"] is not None:
        woo = data["woocommerce"]
        if not isinstance(woo, dict):
            problems.append('"woocommerce" must be an object or null')
        else:
            _count_map(woo.get("order_counts"), "woocommerce.order_counts", problems)
    return problems


def load(path: str, label: str) -> tuple[dict, str]:
    """Read a manifest read-only. Returns (data, sha256 of the exact bytes)."""
    try:
        with open(path, "rb") as fh:  # read-only, binary: bytes are hashed as-is
            raw = fh.read()
    except FileNotFoundError:
        raise ManifestError(label, path, "file not found") from None
    except IsADirectoryError:
        raise ManifestError(label, path, "is a directory, expected a JSON file") from None
    except OSError as exc:
        raise ManifestError(label, path, f"cannot read ({exc.strerror})") from None
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise ManifestError(label, path, "not UTF-8 text") from None
    except json.JSONDecodeError as exc:
        raise ManifestError(label, path, f"invalid JSON at line {exc.lineno} column {exc.colno}: {exc.msg}") from None
    problems = validate(data)
    if problems:
        raise ManifestError(label, path, "schema check failed: " + "; ".join(problems))
    total_content = sum(data["content_counts"].values())
    if total_content == 0 and not data["media"]:
        # an empty export usually means the exporter failed; never call it a match
        raise ManifestError(label, path, "inventory is empty (no content and no media); refusing to verify")
    return data, digest
