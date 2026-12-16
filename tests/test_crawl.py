"""crawl against two local HTTP servers standing in for the old and new site (ports 10300-10399)."""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest

from wp_migration_verify.cli import main
from wp_migration_verify.crawl import CrawlInputError, Fetch, Fetcher, compare_page, parse_route, sample

OLD, NEW = "old.example.test", "new.example.test"


def page(host, title, canonical_path, noindex=False, extra=""):
    robots = '<meta name="robots" content="noindex, nofollow">' if noindex else ""
    return (f"<html><head><title>{title} &ndash; Bakery</title>{robots}"
            f'<link rel="canonical" href="http://{host}{canonical_path}"></head><body>{extra}</body></html>')


def site(host, broken=False):
    pages = {"/": page(host, "Home", "/"), "/menu/": page(host, "Menu", "/menu/"),
             "/about/": page(host, "About", "/about/"), "/contact/": page(host, "Contact", "/contact/")}
    redirects = {"/old-menu/": f"http://{host}/menu/"}
    if broken:
        pages["/about/"] = page(host, "About", "/about/", noindex=True)
        pages["/contact/"] = page(OLD, "Contact", "/contact/")  # canonical left on the old host
        pages["/menu/"] = page(host, "Menu", "/menu/", extra=f'<img src="http://{OLD}/a.jpg">')
        del redirects["/old-menu/"]
        del pages["/"]
    return pages, redirects


def handler(host, broken):
    pages, redirects = site(host, broken)
    index = ('<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
             f"<sitemap><loc>http://{host}/wp-sitemap-pages-1.xml</loc></sitemap></sitemapindex>")
    urlset = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
              + "".join(f"<url><loc>http://{host}{p}</loc></url>" for p in ("/", "/menu/", "/about/", "/contact/"))
              + "<url><loc>http://elsewhere.example.test/x/</loc></url></urlset>")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            assert self.headers["Host"] == host  # the real host name travels, not the IP
            body, status, headers = b"", 404, {}
            if self.path == "/robots.txt":
                body, status = f"Sitemap: http://{host}/wp-sitemap.xml\n".encode(), 200
            elif self.path == "/wp-sitemap.xml":
                body, status = index.encode(), 200
            elif self.path == "/wp-sitemap-pages-1.xml":
                body, status = urlset.encode(), 200
            elif self.path in redirects:
                status, headers = 301, {"Location": redirects[self.path]}
            elif self.path in pages:
                body, status = pages[self.path].encode(), 200
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return H


def free_ports(n):
    ports = []
    for p in range(10300, 10400):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
            except OSError:
                continue
        ports.append(p)
        if len(ports) == n:
            return ports
    pytest.skip("no free port in 10300-10399")


@pytest.fixture
def sites():
    servers = []

    def start(broken):
        p_old, p_new = free_ports(2)
        for host, port, b in ((OLD, p_old, False), (NEW, p_new, broken)):
            srv = ThreadingHTTPServer(("127.0.0.1", port), handler(host, b))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            servers.append(srv)
        return [f"--connect-to={OLD}:80:127.0.0.1:{p_old}", f"--connect-to={NEW}:80:127.0.0.1:{p_new}"]

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def crawl_json(capsys, routes, *extra):
    code = main(["crawl", f"http://{OLD}", f"http://{NEW}", *routes, "--json", *extra])
    return code, json.loads(capsys.readouterr().out)


def test_identical_sites_match(sites, capsys, tmp_path):
    paths = tmp_path / "paths.txt"
    paths.write_text("# redirect sources\n/old-menu/\n")
    code, r = crawl_json(capsys, sites(False), "--paths", str(paths))
    assert code == 0, r
    assert r["inputs"]["discovered"] == 4 and r["inputs"]["sampled"] == 4
    assert "1 sitemap URLs on other hosts ignored" in r["notes"]
    assert {p["path"] for p in r["pages"]} == {"/", "/menu/", "/about/", "/contact/", "/old-menu/"}
    menu = next(p for p in r["pages"] if p["path"] == "/menu/")
    assert menu["old"]["title"] == "Menu – Bakery" and menu["new"]["canonical"] == f"http://{NEW}/menu/"


def test_broken_new_site_fails_each_page_check(sites, capsys, tmp_path):
    paths = tmp_path / "paths.txt"
    paths.write_text("/old-menu/\n")
    code, r = crawl_json(capsys, sites(True), "--paths", str(paths))
    c = {x["id"]: x for x in r["checks"]}
    assert code == 1
    assert c["crawl_status"]["rows"] == ["/", "/old-menu/"]
    assert c["crawl_redirects"]["rows"] == ["/old-menu/"]
    assert c["crawl_robots"]["rows"] == ["/about/"]
    assert c["crawl_canonical"]["rows"] == ["/contact/"]
    assert c["crawl_old_host_html"]["rows"] == ["/contact/", "/menu/"]
    contact = next(p for p in r["pages"] if p["path"] == "/contact/")
    assert contact["problems"] == ["canonical points at the old host"]


def test_unreachable_new_site_is_a_failure_not_a_crash(sites, capsys):
    routes = sites(False)
    routes[1] = f"--connect-to={NEW}:80:127.0.0.1:9"  # discard port: connection refused
    code, r = crawl_json(capsys, routes, "--timeout", "2")
    assert code == 1 and all(p["new"]["error"] for p in r["pages"])


def test_no_sitemap_is_input_failure(capsys):
    port = free_ports(1)[0]
    code = main(["crawl", f"http://{OLD}", f"http://{NEW}", f"--connect-to={OLD}:80:127.0.0.1:{port}",
                 "--timeout", "2", "--json"])
    r = json.loads(capsys.readouterr().out)
    assert code == 2 and "no sitemap found" in r["errors"][0]["message"]


@pytest.mark.parametrize("spec, connect, expected", [
    ("shop.example.com:443:203.0.113.10", False, ("shop.example.com", 443, "203.0.113.10", 443)),
    ("shop.example.com:443:203.0.113.10:8443", True, ("shop.example.com", 443, "203.0.113.10", 8443)),
    ("shop.example.com:443:[2001:db8::1]", False, ("shop.example.com", 443, "2001:db8::1", 443)),
    ("[2001:db8::1]:443:203.0.113.10", False, ("2001:db8::1", 443, "203.0.113.10", 443)),
])
def test_route_specs(spec, connect, expected):
    r = parse_route(spec, connect)
    assert (r.host, r.port, r.addr, r.addr_port) == expected


@pytest.mark.parametrize("spec", [
    "shop.example.com:443", "shop.example.com:x:203.0.113.10",
    "shop.example.com:99999:203.0.113.10", "shop.example.com:0:203.0.113.10",
    "shop.example.com:443:", ":443:203.0.113.10",
])
def test_bad_route_specs(spec):
    with pytest.raises(CrawlInputError):
        parse_route(spec, False)


@pytest.mark.parametrize("spec, connect", [
    ("shop.example.com:\u00b2:203.0.113.10", False),
    ("shop.example.com:443:203.0.113.10:\u00b2", True),
])
def test_unicode_digit_route_ports_are_rejected(spec, connect):
    with pytest.raises(CrawlInputError):
        parse_route(spec, connect)


def test_https_route_keeps_sni_and_cert_name():
    # The TLS layer gets the real host name; only the TCP target changes.
    f = Fetcher([parse_route("shop.example.com:443:127.0.0.1", False)], 1, False, "t")
    seen = {}

    def fake_wrap(sock, server_hostname=None, **kw):
        seen["sni"] = server_hostname
        raise OSError("stop after handshake setup")

    f.ctx.wrap_socket = fake_wrap  # type: ignore[method-assign]
    port = free_ports(1)[0]
    srv = socket.socket()
    srv.bind(("127.0.0.1", port))
    srv.listen()
    f.routes[("shop.example.com", 443)].addr_port = port
    try:
        res = f.get("https://shop.example.com/")
    finally:
        srv.close()
    assert seen["sni"] == "shop.example.com" and res.error


def test_sample_is_deterministic_and_seeded():
    urls = [f"http://{OLD}/p{i}/" for i in range(100)]
    assert sample(urls, 10, "a") == sample(list(reversed(urls)), 10, "a")
    assert sample(urls, 10, "a") != sample(urls, 10, "b")


def test_sample_always_includes_the_home_page_when_present():
    urls = [f"http://{OLD}", f"http://{OLD}/", *[f"http://{OLD}/p{i}/" for i in range(20)]]
    for seed in ("s0", "s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9", "a", "b"):
        assert len(sample(urls, 1, seed)) == 1
        assert sample(urls, 1, seed)[0] in (f"http://{OLD}", f"http://{OLD}/")
        picked = sample(urls, 5, seed)
        assert len(picked) == 5
        paths = {urlsplit(u).path or "/" for u in picked}
        assert len(paths) == 5


def test_fetcher_reports_malformed_urls_as_page_errors():
    f = Fetcher([], 1, False, "t")
    cases = [
        ("http://[::1/", "Invalid IPv6 URL"),
        ("http://host:99999/", "Port out of range"),
        ("http://host:0/x", "invalid port"),
        ("ftp://host/x", "unsupported or incomplete"),
        ("mailto:x@example", "unsupported or incomplete"),
        ("http://host/a\x00b", "InvalidURL"),
    ]
    for url, needle in cases:
        res = f.get(url)
        assert res.status is None and res.error and needle in res.error


def test_port_zero_is_rejected_before_connecting(monkeypatch):
    import wp_migration_verify.crawl as crawl_mod

    def refuse(*_args, **_kwargs):
        raise AssertionError("connection attempted")

    monkeypatch.setattr(crawl_mod.socket, "create_connection", refuse)
    res = Fetcher([], 1, False, "t").get("http://127.0.0.1:0/x")
    assert res.status is None and "invalid port" in (res.error or "")


@pytest.mark.parametrize("old, new, needle", [
    ("http://old.example.test:99999", "http://new.example.test", "not a valid URL"),
    ("http://old.example.test", "http://new.example.test:99999", "not a valid URL"),
    ("http://old.example.test:0", "http://new.example.test", "invalid port"),
    ("http://[::1", "http://new.example.test", "not a valid URL"),
])
def test_malformed_base_urls_are_input_failures(capsys, old, new, needle):
    code = main(["crawl", old, new, "--json"])
    report = json.loads(capsys.readouterr().out)
    assert code == 2 and report["result"] == "input_error"
    assert needle in report["errors"][0]["message"]


def test_paths_file_must_be_utf8_and_allows_a_bom(capsys, tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff\xfe/bad\n")
    code = main(["crawl", f"http://{OLD}", f"http://{NEW}", "--paths", str(bad), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert code == 2 and "not UTF-8" in report["errors"][0]["message"]
    good = tmp_path / "good.txt"
    good.write_bytes(b"\xef\xbb\xbf# comment\r\n/menu/\r\n")
    from wp_migration_verify.crawl import read_paths
    assert read_paths(str(good)) == ["/menu/"]


def test_malformed_canonical_does_not_crash_compare_page():
    import re
    a = Fetch(url=f"http://{OLD}/x", status=200)
    b = Fetch(url=f"http://{NEW}/x", status=200, canonical="http://[bad")
    page = compare_page("/x", a, b, f"http://{OLD}", f"http://{NEW}", re.compile(b"(?!)"))
    assert "canonical differs" in page["problems"]


def test_old_site_errors_warn_and_fail_strict(capsys):
    p_old, p_new = free_ports(2)
    base = handler(OLD, False)

    class OldBroken(base):
        def do_GET(self):
            if self.path not in ("/robots.txt", "/wp-sitemap.xml", "/wp-sitemap-pages-1.xml"):
                self.close_connection = True
                return
            super().do_GET()

    servers = []
    try:
        for cls, port in ((OldBroken, p_old), (handler(NEW, False), p_new)):
            srv = ThreadingHTTPServer(("127.0.0.1", port), cls)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            servers.append(srv)
        routes = [f"--connect-to={OLD}:80:127.0.0.1:{p_old}", f"--connect-to={NEW}:80:127.0.0.1:{p_new}"]
        code, report = crawl_json(capsys, routes)
        status = {c["id"]: c for c in report["checks"]}["crawl_status"]
        assert code == 0 and status["status"] == "warn" and status["rows"]
        code, report = crawl_json(capsys, routes, "--strict")
        assert code == 1 and report["result"] == "differences"
    finally:
        for s in servers:
            s.shutdown()
            s.server_close()


def test_malformed_canonical_in_html_does_not_crash_crawl(capsys):
    p_old, p_new = free_ports(2)
    base_new = handler(NEW, False)

    class NewBadCanonical(base_new):
        def do_GET(self):
            if self.path == "/menu/":
                body = (b"<html><head><title>Menu &ndash; Bakery</title>"
                        b'<link rel="canonical" href="http://[bad"></head><body></body></html>')
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    servers = []
    try:
        for cls, port in ((handler(OLD, False), p_old), (NewBadCanonical, p_new)):
            srv = ThreadingHTTPServer(("127.0.0.1", port), cls)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            servers.append(srv)
        routes = [f"--connect-to={OLD}:80:127.0.0.1:{p_old}", f"--connect-to={NEW}:80:127.0.0.1:{p_new}"]
        code, report = crawl_json(capsys, routes)
        page = next(p for p in report["pages"] if p["path"] == "/menu/")
        assert code == 1 and page["status"] == "fail"
        assert "invalid canonical URL" in page["new"]["error"]
        assert "canonical differs" not in page["problems"]
        assert any(c["id"] == "crawl_status" and c["status"] == "fail" for c in report["checks"])
    finally:
        for s in servers:
            s.shutdown()
            s.server_close()


@pytest.mark.parametrize("sitemap", ["http://[bad", "http://host:99999/x", "ftp://host/x"])
def test_malformed_sitemap_option_is_input_failure(capsys, sitemap):
    code = main(["crawl", f"http://{OLD}", f"http://{NEW}", "--sitemap", sitemap, "--json"])
    report = json.loads(capsys.readouterr().out)
    assert code == 2 and report["result"] == "input_error"
    assert "not a valid URL" in report["errors"][0]["message"]


def test_huge_route_port_is_input_failure():
    huge = "9" * 4301
    with pytest.raises(CrawlInputError):
        parse_route(f"shop.example.com:{huge}:203.0.113.10", False)
    with pytest.raises(CrawlInputError):
        parse_route(f"shop.example.com:443:203.0.113.10:{huge}", True)


def test_old_site_error_after_headers_stays_a_warning():
    import re
    a = Fetch(url=f"http://{OLD}/x", status=200, error="IncompleteRead: connection closed early")
    b = Fetch(url=f"http://{NEW}/x", status=200, title="Different title",
              canonical=f"http://{NEW}/x", robots="index")
    page = compare_page("/x", a, b, f"http://{OLD}", f"http://{NEW}", re.compile(b"(?!)"))
    assert page["status"] == "warn"
    assert page["problems"] == []


def test_new_subdomain_of_old_host_is_not_an_old_host_reference(capsys):
    sub = f"www.{OLD}"
    p_old, p_new = free_ports(2)
    servers = []
    try:
        for cls, port in ((handler(OLD, False), p_old), (handler(sub, False), p_new)):
            srv = ThreadingHTTPServer(("127.0.0.1", port), cls)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            servers.append(srv)
        routes = [f"--connect-to={OLD}:80:127.0.0.1:{p_old}", f"--connect-to={sub}:80:127.0.0.1:{p_new}"]
        code = main(["crawl", f"http://{OLD}", f"http://{sub}", *routes, "--json"])
        report = json.loads(capsys.readouterr().out)
        assert code == 0
        assert all(page["status"] == "pass" for page in report["pages"])
        old_host_check = next(c for c in report["checks"] if c["id"] == "crawl_old_host_html")
        assert old_host_check["status"] == "pass"
    finally:
        for s in servers:
            s.shutdown()
            s.server_close()


def test_old_host_leftovers_include_old_subdomains_and_encoded_urls_but_not_the_new_host():
    from wp_migration_verify.urls import host_pattern

    sub = f"www.{OLD}"
    body = (f'<a href="https://{sub}/a">new</a><img src="https://cdn.{OLD}/i.png">'
            f'<a href="/share?u=https%3A%2F%2F{OLD}%2Fpost">share</a>').encode()
    a = Fetch(url=f"http://{OLD}/x", status=200)
    b = Fetch(url=f"http://{sub}/x", status=200, body=body)
    page = compare_page("/x", a, b, f"http://{OLD}", f"http://{sub}", host_pattern([OLD]))
    assert page["warnings"] == ["2 old-host references in HTML"]
