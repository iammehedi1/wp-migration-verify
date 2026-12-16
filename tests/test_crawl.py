"""crawl against two local HTTP servers standing in for the old and new site (ports 10300-10399)."""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from wp_migration_verify.cli import main
from wp_migration_verify.crawl import CrawlInputError, Fetcher, parse_route, sample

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
])
def test_route_specs(spec, connect, expected):
    r = parse_route(spec, connect)
    assert (r.host, r.port, r.addr, r.addr_port) == expected


@pytest.mark.parametrize("spec", ["shop.example.com:443", "shop.example.com:x:203.0.113.10"])
def test_bad_route_specs(spec):
    with pytest.raises(CrawlInputError):
        parse_route(spec, False)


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
