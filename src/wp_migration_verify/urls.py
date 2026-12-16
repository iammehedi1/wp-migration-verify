"""Find references to a host in raw database values, in every encoding WordPress data uses.

A migration that rewrites ``https://old.example`` but not ``https:\\/\\/old.example``
(JSON inside postmeta, e.g. page-builder layouts) or ``https%3A%2F%2Fold.example``
(URL-encoded share links, form redirects) leaves the site loading assets from the old host.
A plain host with no scheme (cookie domains, ``s:15:"old.example.com"`` in plugin settings,
email addresses) is a reference too.

The same two patterns are used by exporter/export-manifest.php (PCRE); a differential test
runs both on one corpus.
"""

from __future__ import annotations

import re
from collections import Counter

ENCODINGS = ("plain", "json_escaped", "url_encoded", "protocol_relative", "bare")

# Any absolute http(s) URL host, in plain, JSON-escaped (any number of backslashes) or
# URL-encoded form. Used when the old host is not known yet (generic host inventory).
SCHEME_URL = re.compile(rb"(?i)https?(?::/{2}|:(?:\\+/){2}|%3a%2f%2f)([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)")


def host_pattern(hosts: list[str]) -> re.Pattern[bytes]:
    """Occurrences of any of ``hosts`` or a subdomain of one. Each occurrence matches once."""
    cleaned = sorted({h.strip().lower() for h in hosts if h and h.strip()}, key=len, reverse=True)
    if not cleaned:
        return re.compile(rb"(?!)")
    alts = b"|".join(re.escape(h.encode()) for h in cleaned)
    return re.compile(rb"(?i)(?:(?<=%2f|%40)|(?<![a-z0-9.-]))((?:[a-z0-9-]+\.)*(?:" + alts + rb"))(?![a-z0-9-]|\.[a-z0-9])")


def classify(prefix: bytes) -> str:
    """Name the encoding from the bytes just before a host."""
    p = prefix.lower()
    if re.search(rb"https?%3a%2f%2f\Z", p):
        return "url_encoded"
    if re.search(rb"https?:(?:\\+/){2}\Z", p):
        return "json_escaped"
    if re.search(rb"https?://\Z", p):
        return "plain"
    if p.endswith(b"//") or re.search(rb"(?:\\+/){2}\Z", p):
        return "protocol_relative"
    return "bare"


def scheme_hosts(value: bytes) -> Counter[str]:
    """Count hosts of absolute http(s) URLs in any encoding."""
    return Counter(m.group(1).lower().decode("ascii") for m in SCHEME_URL.finditer(value))


def find_host_refs(value: bytes, pattern: re.Pattern[bytes]) -> Counter[tuple[str, str]]:
    """Count (host found, encoding) for a host_pattern(). Subdomains count as their own host."""
    found: Counter[tuple[str, str]] = Counter()
    for m in pattern.finditer(value):
        start = m.start(1)
        found[(m.group(1).lower().decode("ascii"), classify(value[max(0, start - 32):start]))] += 1
    return found
