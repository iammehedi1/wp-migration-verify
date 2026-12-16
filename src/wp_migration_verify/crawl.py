"""crawl: sample sitemap URLs and compare the old and new site page by page.

Works before DNS changes: ``--resolve host:port:addr`` and ``--connect-to
host:port:addr:port`` behave like curl's options of the same name. The TCP connection goes
to the given address while the Host header, TLS SNI and certificate check use the real
host name, so the new server is tested exactly as visitors will reach it after cutover.

Read-only: only GET requests, redirects are recorded but not followed, bodies are capped.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import re
import socket
import ssl
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import __version__

MAX_BODY = 4 * 1024 * 1024
MAX_SITEMAPS = 50
SM_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


class CrawlInputError(Exception):
    pass


@dataclass
class Route:
    """Where to connect for a host:port, like curl --resolve / --connect-to."""

    host: str
    port: int
    addr: str
    addr_port: int


def parse_route(spec: str, connect_to: bool) -> Route:
    """``host:port:addr`` (--resolve) or ``host:port:addr:port`` (--connect-to). IPv6 in [brackets]."""
    parts = re.findall(r"\[[^\]]*\]|[^:]+", spec)
    want = 4 if connect_to else 3
    if len(parts) != want or not parts[1].isdigit() or (connect_to and not parts[3].isdigit()):
        form = "HOST:PORT:ADDR:PORT" if connect_to else "HOST:PORT:ADDR"
        raise CrawlInputError(f"{spec!r} is not {form}")
    addr = parts[2].strip("[]")
    return Route(parts[0].lower(), int(parts[1]), addr, int(parts[3]) if connect_to else int(parts[1]))


@dataclass
class Fetch:
    url: str
    status: int | None = None
    location: str | None = None
    title: str | None = None
    canonical: str | None = None
    robots: str | None = None
    body_bytes: int = 0
    ms: int = 0
    error: str | None = None
    body: bytes = field(default=b"", repr=False)


class _Head(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: str | None = None
        self.canonical: str | None = None
        self.robots: str | None = None
        self._in_title = False
        self._title_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title" and self.title is None:
            self._in_title = True
        elif tag == "link" and "canonical" in a.get("rel", "").lower().split() and self.canonical is None:
            self.canonical = a.get("href")
        elif tag == "meta" and a.get("name", "").lower() == "robots" and self.robots is None:
            self.robots = a.get("content", "").lower()

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_title:
            self._in_title = False
            self.title = " ".join("".join(self._title_parts).split())

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)


class Fetcher:
    def __init__(self, routes: list[Route], timeout: float, insecure: bool, user_agent: str):
        self.routes = {(r.host, r.port): r for r in routes}
        self.timeout = timeout
        self.ctx = ssl.create_default_context()
        if insecure:
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE
        self.ua = user_agent

    def get(self, url: str, limit: int = MAX_BODY) -> Fetch:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        port = parts.port or (443 if parts.scheme == "https" else 80)
        conn: http.client.HTTPConnection
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=self.timeout, context=self.ctx)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=self.timeout)
        route = self.routes.get((host, port))
        if route is not None:
            # Connect elsewhere; Host header, SNI and certificate name stay the real host.
            target = (route.addr, route.addr_port)
            conn._create_connection = (  # type: ignore[attr-defined]
                lambda _addr, timeout=None, source_address=None: socket.create_connection(target, timeout))
        path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
        f = Fetch(url)
        t0 = time.monotonic()
        try:
            conn.request("GET", path, headers={"User-Agent": self.ua, "Accept": "text/html,application/xml;q=0.9,*/*;q=0.5",
                                               "Accept-Encoding": "identity"})
            resp = conn.getresponse()
            f.status = resp.status
            loc = resp.getheader("Location")
            f.location = urljoin(url, loc) if loc else None
            f.body = resp.read(limit)
            f.body_bytes = len(f.body)
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            f.error = f"{type(exc).__name__}: {exc}"
        finally:
            conn.close()
            f.ms = int((time.monotonic() - t0) * 1000)
        if f.body and f.status and f.status < 300:
            head = _Head()
            with contextlib.suppress(Exception):
                head.feed(f.body.decode("utf-8", "replace"))
            f.title, f.canonical, f.robots = head.title, head.canonical, head.robots
            if f.canonical:
                f.canonical = urljoin(url, f.canonical)
        return f


def _sitemap_locs(body: bytes) -> tuple[str, list[str]]:
    """Return ('index'|'urlset', locs). Raises ValueError on non-sitemap XML."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise ValueError(f"not XML ({exc})") from None
    tag = root.tag.replace(SM_NS, "")
    if tag not in ("sitemapindex", "urlset"):
        raise ValueError(f"root element is <{tag}>, not a sitemap")
    locs = [(el.text or "").strip() for el in root.iter(SM_NS + "loc")]
    return ("index" if tag == "sitemapindex" else "urlset"), [u for u in locs if u]


def discover(fetcher: Fetcher, base: str, sitemap: str | None, notes: list[str]) -> tuple[str, list[str]]:
    """Find the sitemap on the old site and return (sitemap URL, page URLs)."""
    candidates = [urljoin(base, sitemap)] if sitemap else []
    if not sitemap:
        robots = fetcher.get(urljoin(base, "/robots.txt"), 256 * 1024)
        if robots.status == 200:
            candidates += re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots.body.decode("utf-8", "replace"))
        candidates += [urljoin(base, p) for p in ("/wp-sitemap.xml", "/sitemap_index.xml", "/sitemap.xml")]
    for cand in dict.fromkeys(candidates):
        f = fetcher.get(cand, 20 * 1024 * 1024)
        if f.status != 200:
            notes.append(f"{cand}: {f.error or f.status}")
            continue
        try:
            kind, locs = _sitemap_locs(f.body)
        except ValueError as exc:
            notes.append(f"{cand}: {exc}")
            continue
        if kind == "urlset":
            return cand, locs
        pages: list[str] = []
        for child in locs[:MAX_SITEMAPS]:
            cf = fetcher.get(child, 20 * 1024 * 1024)
            try:
                if cf.status != 200:
                    raise ValueError(f"HTTP {cf.error or cf.status}")
                pages += _sitemap_locs(cf.body)[1]
            except ValueError as exc:
                notes.append(f"{child}: {exc}")
        if len(locs) > MAX_SITEMAPS:
            notes.append(f"sitemap index lists {len(locs)} sitemaps; read the first {MAX_SITEMAPS}")
        return cand, pages
    raise CrawlInputError("no sitemap found on the old site (" + "; ".join(notes) + ")")


def sample(urls: list[str], n: int, seed: str) -> list[str]:
    """Deterministic sample: same inputs, same pages. The home page is always included."""
    unique = sorted(set(urls))
    ranked = sorted(unique, key=lambda u: hashlib.sha256((seed + "\n" + u).encode()).hexdigest())
    return sorted(ranked[:n])


def _swap(url: str | None, old: str, new: str) -> str | None:
    """Map an old-site URL onto the new base (scheme, host and port)."""
    if not url:
        return url
    u, o, n = urlsplit(url), urlsplit(old), urlsplit(new)
    if (u.hostname or "").lower() != (o.hostname or "").lower():
        return url
    return urlunsplit((n.scheme, n.netloc, u.path, u.query, u.fragment))


def _noindex(robots: str | None) -> bool:
    return bool(robots and "noindex" in robots)


def compare_page(path: str, a: Fetch, b: Fetch, old: str, new: str, old_host_re: re.Pattern[bytes]) -> dict[str, Any]:
    problems: list[str] = []
    warnings: list[str] = []
    if b.error:
        problems.append(f"new site: {b.error}")
    elif a.error:
        warnings.append(f"old site: {a.error}")
    elif a.status != b.status:
        problems.append(f"status {a.status} -> {b.status}")
    if a.location or b.location:
        expected = _swap(a.location, old, new)
        if expected != b.location:
            problems.append(f"redirect {a.location} -> {b.location} (expected {expected})")
    if a.status == 200 and b.status == 200:
        if (a.title or "") != (b.title or ""):
            problems.append("title differs")
        if b.canonical and urlsplit(b.canonical).hostname == urlsplit(old).hostname != urlsplit(new).hostname:
            problems.append("canonical points at the old host")
        elif _swap(a.canonical, old, new) != b.canonical:
            problems.append("canonical differs")
        if _noindex(b.robots) and not _noindex(a.robots):
            problems.append("new page is noindex")
        leftovers = len(old_host_re.findall(b.body))
        if leftovers:
            warnings.append(f"{leftovers} old-host references in HTML")
    return {"path": path, "status": "fail" if problems else ("warn" if warnings else "pass"),
            "problems": problems, "warnings": warnings,
            "old": _page(a), "new": _page(b)}


def _page(f: Fetch) -> dict[str, Any]:
    return {"url": f.url, "status": f.status, "location": f.location, "title": f.title, "canonical": f.canonical,
            "robots": f.robots, "bytes": f.body_bytes, "ms": f.ms, "error": f.error}


def crawl(old: str, new: str, *, sitemap: str | None = None, n: int = 50, seed: str = "wp-migration-verify",
          routes: list[Route] | None = None, timeout: float = 15.0, insecure: bool = False, workers: int = 4,
          extra_paths: list[str] | None = None, fetcher_factory: Callable[..., Fetcher] = Fetcher) -> dict[str, Any]:
    for label, base in (("old", old), ("new", new)):
        if urlsplit(base).scheme not in ("http", "https") or not urlsplit(base).hostname:
            raise CrawlInputError(f"{label} base {base!r} must be an absolute http(s) URL")
    fetcher = fetcher_factory(routes or [], timeout, insecure, f"wp-migration-verify/{__version__} (read-only crawl)")
    notes: list[str] = []
    sitemap_url, urls = discover(fetcher, old, sitemap, notes)
    old_host = (urlsplit(old).hostname or "").lower()
    on_site = [u for u in urls if (urlsplit(u).hostname or "").lower() == old_host]
    if len(on_site) < len(urls):
        notes.append(f"{len(urls) - len(on_site)} sitemap URLs on other hosts ignored")
    picked = sample([*on_site, urljoin(old, "/")], n, seed)
    paths = list(dict.fromkeys(urlunsplit(("", "", urlsplit(u).path or "/", urlsplit(u).query, "")) for u in picked))
    sampled = len(paths)
    paths += [p for p in dict.fromkeys(extra_paths or []) if p not in paths]
    old_host_re = re.compile(re.escape(old_host).encode(), re.I) if old_host != urlsplit(new).hostname else re.compile(b"(?!)")

    def one(path: str) -> dict[str, Any]:
        a = fetcher.get(urljoin(old, path))
        b = fetcher.get(urljoin(new, path))
        return compare_page(path, a, b, old, new, old_host_re)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        pages = list(pool.map(one, paths))
    return crawl_report(old, new, sitemap_url, len(on_site), sampled, pages, notes, seed)


CRAWL_CHECKS = [
    ("crawl_status", "HTTP status", ("status ", "new site: ")),
    ("crawl_redirects", "Redirect targets", ("redirect ",)),
    ("crawl_titles", "Page titles", ("title ",)),
    ("crawl_canonical", "Canonical URLs", ("canonical ",)),
    ("crawl_robots", "Robots meta", ("new page is noindex",)),
]


def read_paths(path: str) -> list[str]:
    """Extra paths, one per line (# comments allowed): redirect sources, top landing pages."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = [ln.strip() for ln in fh]
    except OSError as exc:
        raise CrawlInputError(f"cannot read --paths file {path}: {exc.strerror or exc}") from None
    paths = [ln for ln in lines if ln and not ln.startswith("#")]
    bad = [p for p in paths if not p.startswith("/")]
    if bad:
        raise CrawlInputError(f"--paths entries must start with /: {bad[0]!r}")
    return paths


def crawl_report(old: str, new: str, sitemap_url: str, discovered: int, sampled: int, pages: list[dict[str, Any]],
                 notes: list[str], seed: str) -> dict[str, Any]:
    checks = []
    for cid, title, prefixes in CRAWL_CHECKS:
        bad = [p for p in pages if any(m.startswith(prefixes) for m in p["problems"])]
        checks.append({"id": cid, "title": title, "status": "fail" if bad else "pass",
                       "rows": [p["path"] for p in bad],
                       "summary": (f"{len(bad)} of {len(pages)} pages differ" if bad
                                   else f"all {len(pages)} sampled pages match")})
    leftovers = [p for p in pages if any("old-host references" in w for w in p["warnings"])]
    checks.append({"id": "crawl_old_host_html", "title": "Old host in new HTML",
                   "status": "warn" if leftovers else "pass", "rows": [p["path"] for p in leftovers],
                   "summary": (f"{len(leftovers)} of {len(pages)} new pages still mention the old host"
                               if leftovers else "no sampled new page mentions the old host")})
    failed = any(c["status"] == "fail" for c in checks)
    return {
        "tool": "wp-migration-verify", "tool_version": __version__, "report_version": 2, "command": "crawl",
        "result": "differences" if failed else "match", "exit_code": 1 if failed else 0,
        "inputs": {"old": old, "new": new, "sitemap": sitemap_url, "discovered": discovered,
                   "sampled": sampled, "extra_paths": len(pages) - sampled, "seed": seed},
        "notes": notes,
        "totals": {s: sum(c["status"] == s for c in checks) for s in ("pass", "warn", "fail", "skipped")},
        "checks": checks,
        "pages": pages,
    }
