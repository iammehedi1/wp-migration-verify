"""Build the GitHub Pages walkthrough from committed CI evidence.

Usage: python scripts/build_site.py [OUT_DIR] [--pyodide CORE_TARBALL]   (default OUT_DIR: _site)

Every report on the page is rendered here by the package's own renderer from the unedited JSON
the CI migration lab wrote (evidence/migration-lab/). With --pyodide, the pinned Pyodide core
is checked against its sha256 and unpacked so the page can run the package in the browser.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tarfile
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from wp_migration_verify import __version__  # noqa: E402
from wp_migration_verify.render_html import dimension, mark, render_body, render_html, stylesheet  # noqa: E402

REPO = "https://github.com/iammehedi1/wp-migration-verify"
EVIDENCE = ROOT / "evidence" / "migration-lab"
PYODIDE_VERSION = "314.0.8"
PYODIDE_SHA256 = "ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37"
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "pyodide-lock.json", "python_stdlib.zip")
REPORTS = ["scan-naive-dump", "compare-naive", "crawl-naive", "compare-clean", "scan-clean-dump", "crawl-clean",
           "compare-drift", "crawl-drift", "source-vs-source", "scan-source-dump"]
FONTS = ["barlow-400-latin.woff2", "barlow-600-latin.woff2", "barlow-semi-condensed-600-latin.woff2",
         "red-hat-mono-latin.woff2", "OFL-Barlow.txt", "OFL-RedHatMono.txt"]

CHECKS = [
    # (command, title, what it compares, fails when, warns when)
    ("compare", "Site URLs", "home and siteurl", "siteurl on another host than home, still on the old host, or https became http", ""),
    ("compare", "Critical settings", "blog_public, permalink_structure, users_can_register, default_role, plus other tracked options", "one of those four changed", "another tracked option changed"),
    ("compare", "Tables, engines, charsets", "every table with the site prefix", "a table is missing, or lost utf8mb4", "collation or engine changed; mixed collations"),
    ("compare", "Table row counts", "rows per table", "a table lost rows", "a volatile table (logs, sessions, caches, queues) lost rows"),
    ("compare", "Content counts", "items per post type", "any count differs", ""),
    ("compare", "Serialized PHP values", "every serialized value in options and the meta tables", "a value broke during the move", "a value was already broken on the source"),
    ("compare", "Double-encoded UTF-8", "text columns, counted per location", "the count grew on the target", "present, but already on the source"),
    ("compare", "Old-domain references", "all text columns in 5 encodings: plain, JSON-escaped, URL-encoded, protocol-relative, bare host", "any reference to an old host remains", ""),
    ("compare", "Uploads", "size and sha256 of every file (or a fixed sample), attachment rows", "a file is missing or changed; an attachment points at no file", "attachments already missing on the source"),
    ("compare", "WooCommerce orders", "orders per status, HPOS or legacy storage", "any status count differs", ""),
    ("compare", "WooCommerce HPOS", "the orders table against legacy posts and placeholders", "out of sync while sync is on; orders without placeholders", ""),
    ("compare", "WooCommerce subscriptions", "subscriptions per status, when present", "any status count differs", ""),
    ("compare", "Users and roles", "users per role", "fewer users, a role lost users, or the administrator count changed", "more users on the target"),
    ("compare", "WP-Cron events", "recurring hooks", "a recurring hook is not scheduled", "new recurring hooks on the target"),
    ("compare", "Plugins and theme", "active and must-use plugins, drop-ins, theme, versions", "an active or must-use plugin, or the theme, is missing or changed", "a version or drop-in changed"),
    ("scan-dump", "Serialized PHP values", "every serialized value in a mysqldump or phpMyAdmin dump, before import", "a value does not unserialize (byte offset given)", ""),
    ("scan-dump", "Old-domain references", "every text value in the dump, same 5 encodings", "any reference to an old host", ""),
    ("scan-dump", "Double-encoded UTF-8", "every text value in the dump", "", "values look double-encoded"),
    ("scan-dump", "Dump parsing", "every INSERT statement, gzip or plain", "the dump is truncated", "statements skipped (line numbers given)"),
    ("crawl", "HTTP status", "sampled sitemap URLs plus listed paths, old against new", "status differs, or the new site errors", "the old site errors"),
    ("crawl", "Redirect targets", "Location header, old host swapped for the new", "a redirect is gone or points elsewhere", ""),
    ("crawl", "Page titles", "the title element", "the title differs", ""),
    ("crawl", "Canonical URLs", "link rel=canonical", "canonical on the old host, or different", ""),
    ("crawl", "Robots meta", "meta name=robots", "the new page is noindex and the old one was not", ""),
    ("crawl", "Old host in new HTML", "the new page's HTML", "", "the new page still mentions the old host"),
]


def e(v: object) -> str:
    return escape(str(v), quote=True)


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((EVIDENCE / f"{name}.json").read_text(encoding="utf-8"))
    return data


def exit_mark(report: dict[str, Any]) -> str:
    code = report["exit_code"]
    return mark("pass" if code == 0 else "fail", f"exit {code}")


def first_broken(scan: dict[str, Any], key: str) -> dict[str, Any]:
    rows = next(c for c in scan["checks"] if c["id"] == "serialized_integrity")["rows"]
    return next(r for r in rows if r.get("key") == key)


def lab_table(r: dict[str, dict[str, Any]]) -> str:
    def cell(name: str, note: str) -> str:
        if name not in r:
            return f'<td>{mark("skipped", "not run")}</td>'
        return f'<td>{exit_mark(r[name])}<a class="cell-link" href="reports/{name}.html">{e(note)}</a></td>'
    rows = [
        ("A", "Clean", "<code>wp db export</code>, import, uploads copied, then <code>wp search-replace</code> (serialization-aware)",
         cell("scan-clean-dump", "4 checks pass"), cell("compare-clean", "15 checks pass"), cell("crawl-clean", "34 pages match")),
        ("B", "Naive", "the same dump rewritten with <code>sed s/old/new/g</code>, then imported",
         cell("scan-naive-dump", "4 broken values"), cell("compare-naive", "3 values unreadable"), cell("crawl-naive", "pages look fine")),
        ("C", "Drift", "clean migration, then 10 deliberate faults (<code>lab/drift.php</code>)",
         "<td>" + mark("skipped", "no dump") + "</td>", cell("compare-drift", "12 checks fail"), cell("crawl-drift", "noindex, redirects lost")),
    ]
    body = "".join(f'<tr><th scope="row" class="rev">{a}</th><td><strong>{b}</strong><br><span class="muted">{c}</span></td>{d}{f}{g}</tr>'
                   for a, b, c, d, f, g in rows)
    return ('<div class="table-wrap" tabindex="0" role="region" aria-label="Migration lab results"><table class="revisions">'
            "<caption>Migration lab: three migrations of one WordPress + WooCommerce site, each checked three ways</caption>"
            '<thead><tr><th scope="col">Rev</th><th scope="col">Migration</th><th scope="col">scan-dump</th>'
            f'<th scope="col">compare</th><th scope="col">crawl</th></tr></thead><tbody>{body}</tbody></table></div>')


def checks_table() -> str:
    rows = "".join(
        f'<tr><td><code>{e(cmd)}</code></td><td>{e(title)}</td><td>{e(what)}</td><td>{e(fail) or "&ndash;"}</td>'
        f'<td class="hide-sm">{e(warn) or "&ndash;"}</td></tr>' for cmd, title, what, fail, warn in CHECKS)
    return ('<div class="table-wrap" tabindex="0" role="region" aria-label="All checks"><table class="checks">'
            f"<caption>{len(CHECKS)} checks across three commands</caption><thead><tr>"
            '<th scope="col">Command</th><th scope="col">Check</th><th scope="col">Compares</th>'
            f'<th scope="col">Fails when</th><th scope="col" class="hide-sm">Warns when</th></tr></thead><tbody>{rows}</tbody></table></div>')


def page(r: dict[str, dict[str, Any]], prov: dict[str, Any], pyodide: bool) -> str:
    w = first_broken(r["scan-naive-dump"], "widget_text")
    err = w["error"]
    v = prov["versions"]
    run_id = prov["run_url"].rstrip("/").rsplit("/", 1)[-1]
    drift_fails = r["compare-drift"]["totals"]["fail"]
    lab_state = "" if pyodide else " data-missing"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>wp-migration-verify: prove a WordPress migration lost nothing</title>
<meta name="description" content="Read-only checks for WordPress migrations: broken serialized data, old-domain URLs in every encoding, uploads, WooCommerce HPOS, and an old-vs-new crawl before DNS. Proven in CI on two WordPress containers.">
<link rel="stylesheet" href="report.css">
<link rel="stylesheet" href="site.css">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="site-head">
  <a class="wordmark" href="./">wp-migration-verify</a>
  <nav aria-label="Sections"><ul>
    <li><a href="#lab-runs">Lab runs</a></li><li><a href="#report">Report</a></li><li><a href="#try">Try it</a></li>
    <li><a href="#checks">Checks</a></li><li><a href="#install">Install</a></li><li><a href="{REPO}">GitHub</a></li>
  </ul></nav>
</header>
<main id="main">
<section class="hero" aria-labelledby="hero-h">
  <div class="hero-text">
    <h1 id="hero-h">Prove a WordPress migration lost nothing.</h1>
    <p class="lede">A read-only CLI that checks the moved site against the old one: serialized PHP values a text replace broke,
    old-domain URLs in every encoding, uploads by checksum, WooCommerce orders and HPOS sync, users, cron, plugins,
    and an old-against-new crawl that works before DNS changes.</p>
    <p class="actions"><a class="btn btn-primary" href="#try">Run it in your browser</a><a class="btn" href="{REPO}">Source on GitHub</a></p>
  </div>
  <figure class="dim hero-dim">
    <figcaption><span>Lab revision B, <span class="data">wp_options</span> row {e(w["id"])}</span><span>key <span class="data">widget_text</span></span><span>{w["bytes"]:,} bytes</span></figcaption>
    {dimension(err)}
    <p class="dim-msg">A <code>sed</code> host swap made this string 4 bytes longer than its <code>s:65:</code> header.
    <code>scan-dump</code> flags it at byte {err["offset"]} before import. After import, WordPress could not read it and
    silently reset the widget to an empty <span class="data">{{"_multiwidget":1}}</span>.</p>
  </figure>
  <dl class="hero-block">
    <div><dt>Lab run</dt><dd><a href="{e(prov["run_url"])}">GitHub Actions run {e(run_id)}</a></dd></div>
    <div><dt>Commit</dt><dd class="data">{e(prov["commit"][:12])}</dd></div>
    <div><dt>Stack</dt><dd>WordPress {e(v["wordpress"])}, WooCommerce {e(v["woocommerce"])}, PHP {e(v["php"])}, MariaDB {e(v["db"].split("-")[0])}</dd></div>
    <div><dt>Site data</dt><dd>fictional (Juniper Lane Bakery), seeded by <code>lab/seed.php</code></dd></div>
  </dl>
</section>

<section class="band" id="lab-runs" aria-labelledby="lab-h">
  <h2 id="lab-h">The lab: two WordPress containers, three migrations</h2>
  <p class="intro">CI seeds a WooCommerce shop on one container, exports a manifest, migrates it to a second container
  three ways and checks each result with all three commands. Every cell links to the unedited report.
  The workflow asserts each finding below; it fails if the tool misses one.</p>
  {lab_table(r)}
  <ul class="findings">
    <li><strong>Revision B is the point.</strong> The naive migration passes the crawl: every sampled page returns the same status,
    title and canonical. Only the data checks see it. <code>scan-dump</code> finds 4 broken values in the dump;
    <code>compare</code> finds 3 the new site cannot read, because WordPress had already overwritten the fourth (<code>widget_text</code>) with an empty default.</li>
    <li><strong>Revision C</strong> fails {drift_fails} of 15 compare checks: missing uploads, a dropped table, utf8mb3 terms,
    lost orders out of HPOS sync, a removed must-use plugin, a missing cron hook, an extra administrator, double-encoded text,
    and <code>blog_public=0</code>, which the crawl also reports as noindex on 26 pages.</li>
    <li><strong>Control.</strong> Two exports of the unchanged source compare clean (exit 0), so the checks do not fail on noise.</li>
  </ul>
  <p class="files">Raw files: <a href="evidence/provenance.json">provenance</a>, <a href="evidence/source.json">source manifest</a>,
  <a href="evidence/target-naive.json">naive target manifest</a>, <a href="evidence/naive-wordpress-view.json">what WordPress returned</a>,
  <a href="evidence/search-replace-clean.txt">wp search-replace output</a>, <a href="evidence/timings.tsv">timings</a>.</p>
</section>

<section class="band" id="report" aria-labelledby="report-h">
  <h2 id="report-h">The report</h2>
  <p class="intro">This is <code>compare --format html</code> for revision B, rendered from the lab's JSON. The CLI writes the
  same sheet as one self-contained file. Text and JSON formats carry the same findings.</p>
  {render_body(r["compare-naive"])}
</section>

<section class="band" id="try" aria-labelledby="try-h"{lab_state}>
  <h2 id="try-h">Try it in your browser</h2>
  <p class="intro">The package runs here on <a href="https://pyodide.org/">Pyodide</a> {PYODIDE_VERSION}, served from this site.
  Your files stay in this tab: nothing is uploaded. First run loads about 9 MB.</p>
  <div class="tools">
    <form class="tool" id="t-value" aria-labelledby="tv-h">
      <h3 id="tv-h">Check one value</h3>
      <label for="tv-in">A serialized value, as stored in the database</label>
      <textarea id="tv-in" rows="4" spellcheck="false">a:1:{{s:4:"home";s:30:"https://www.new-shop.example.test";}}</textarea>
      <button type="submit" class="btn btn-primary">Check value</button>
    </form>
    <form class="tool" id="t-scan" aria-labelledby="ts-h">
      <h3 id="ts-h">Scan a SQL dump</h3>
      <label for="ts-file">mysqldump or phpMyAdmin export (.sql or .sql.gz)</label>
      <input type="file" id="ts-file" accept=".sql,.gz,application/sql,application/gzip">
      <label for="ts-hosts">Old hosts, space-separated</label>
      <input type="text" id="ts-hosts" value="old-shop.example.test" spellcheck="false" autocomplete="off">
      <div class="row"><button type="submit" class="btn btn-primary">Scan dump</button>
      <button type="button" class="btn" id="ts-sample">Use the sample dump</button></div>
      <p class="hint">Sample: <a href="samples/naive-replace.sql">naive-replace.sql</a>, a synthetic 33-line dump after a <code>sed</code> replace.</p>
    </form>
    <form class="tool" id="t-compare" aria-labelledby="tc-h">
      <h3 id="tc-h">Compare two manifests</h3>
      <label for="tc-src">Source manifest (JSON from the exporter)</label>
      <input type="file" id="tc-src" accept=".json,application/json">
      <label for="tc-tgt">Target manifest</label>
      <input type="file" id="tc-tgt" accept=".json,application/json">
      <label for="tc-lab">Or use the lab's manifests</label>
      <select id="tc-lab"><option value="">Choose files above</option><option value="target-clean">A clean</option>
      <option value="target-naive" selected>B naive</option><option value="target-drift">C drift</option></select>
      <button type="submit" class="btn btn-primary">Compare</button>
    </form>
  </div>
  <p class="status" id="lab-status" role="status" aria-live="polite">Nothing run yet. Choose a tool above.</p>
  <div id="lab-out" class="lab-out" tabindex="-1"></div>
</section>

<section class="band" id="checks" aria-labelledby="checks-h">
  <h2 id="checks-h">What it checks</h2>
  <p class="intro">Fail sets exit code 1. Warn is shown but only fails with <code>--strict</code>. A check that cannot run on the
  given inputs says skipped and why. Exit code 2 means an input was missing, broken or empty: nothing was verified.</p>
  {checks_table()}
</section>

<section class="band" id="install" aria-labelledby="install-h">
  <h2 id="install-h">Install and run</h2>
  <p class="intro">Python 3.10 or newer, standard library only. The exporter is one PHP file run with WP-CLI; it only reads.</p>
  <div class="steps">
    <div><h3>1. Install</h3><pre><code>pipx install git+{REPO}@v{__version__}</code></pre></div>
    <div><h3>2. Export both sites</h3><pre><code>wp eval-file export-manifest.php old-host=old.example.com &gt; source.json
wp eval-file export-manifest.php old-host=old.example.com &gt; target.json</code></pre></div>
    <div><h3>3. Check</h3><pre><code>wp-migration-verify scan-dump dump.sql.gz --old-domain old.example.com
wp-migration-verify compare source.json target.json --format html &gt; report.html
wp-migration-verify crawl https://old.example.com https://new.example.com \\
  --resolve new.example.com:443:192.0.2.10</code></pre></div>
  </div>
  <p class="intro"><code>--resolve</code> and <code>--connect-to</code> work like curl's: the request goes to the new server while
  Host, SNI and certificate checks use the real name, so the crawl runs before DNS moves. The crawl sends GET requests only and
  follows no redirects.</p>
</section>

<section class="band" id="tested" aria-labelledby="tested-h">
  <h2 id="tested-h">How it is tested</h2>
  <ul class="findings">
    <li>Unit and property tests on Python 3.10 and 3.13; the serialized-data checker is tested against PHP's own <code>unserialize()</code> on 6,000 generated cases.</li>
    <li>The exporter passes PHPStan level 6 with WordPress, WooCommerce and WP-CLI stubs, and <code>php -l</code>.</li>
    <li>The migration lab above runs on every change to the lab or exporter: real containers, real WP-CLI, fictional data.</li>
    <li>Subscriptions in the lab are simulated rows in the WooCommerce orders table; the Subscriptions plugin itself was not installed.</li>
    <li>Not tested: multisite networks, MySQL 5.7, object-storage uploads (S3 offload), sites larger than the lab's 25 tables.</li>
  </ul>
</section>
</main>
<footer class="site-foot">
  <p>wp-migration-verify {__version__}, MIT licence. Built from commit <span class="data">{e(prov["commit"][:12])}</span> evidence.
  Fonts: Barlow and Red Hat Mono (<a href="fonts/OFL-Barlow.txt">OFL</a>, <a href="fonts/OFL-RedHatMono.txt">OFL</a>).
  Pyodide is MPL-2.0. By <a href="https://mehediwp.com/">Mehedi Hassan</a>.</p>
</footer>
<script type="module" src="lab.js"></script>
</body>
</html>
"""


def unpack_pyodide(tarball: Path, out: Path) -> None:
    digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
    if digest != PYODIDE_SHA256:
        sys.exit(f"pyodide tarball sha256 {digest} does not match the pinned {PYODIDE_SHA256}")
    dest = out / "pyodide"
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tarball, "r:bz2") as tf:
        for name in PYODIDE_FILES:
            member = tf.getmember(f"pyodide/{name}")
            src = tf.extractfile(member)
            assert src is not None
            (dest / name).write_bytes(src.read())


def build(out: Path, pyodide_tarball: Path | None) -> None:
    if out.exists():
        shutil.rmtree(out)
    for sub in ("reports", "evidence", "fonts", "samples", "py/wp_migration_verify"):
        (out / sub).mkdir(parents=True)
    reports = {name: load(name) for name in REPORTS}
    prov = json.loads((EVIDENCE / "provenance.json").read_text(encoding="utf-8"))
    for name, rep in reports.items():
        (out / "reports" / f"{name}.html").write_text(render_html(rep), encoding="utf-8")
    for f in sorted(EVIDENCE.iterdir()):
        shutil.copy2(f, out / "evidence" / f.name)
    assets = ROOT / "src" / "wp_migration_verify" / "assets"
    for name in FONTS:
        shutil.copy2(assets / name, out / "fonts" / name)
    (out / "report.css").write_text(stylesheet(embed_fonts=False), encoding="utf-8")
    for name in ("site.css", "lab.js"):
        shutil.copy2(ROOT / "site" / name, out / name)
    shutil.copy2(ROOT / "tests" / "data" / "dumps" / "naive-replace.sql", out / "samples" / "naive-replace.sql")
    pkg = sorted(p.name for p in (ROOT / "src" / "wp_migration_verify").glob("*.py"))
    for name in pkg:
        shutil.copy2(ROOT / "src" / "wp_migration_verify" / name, out / "py" / "wp_migration_verify" / name)
    (out / "py" / "files.json").write_text(json.dumps(pkg), encoding="utf-8")
    if pyodide_tarball:
        unpack_pyodide(pyodide_tarball, out)
    (out / "index.html").write_text(page(reports, prov, pyodide_tarball is not None), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")


def main(argv: list[str]) -> int:
    args = list(argv)
    tarball = None
    if "--pyodide" in args:
        i = args.index("--pyodide")
        tarball = Path(args[i + 1])
        del args[i:i + 2]
    build(Path(args[0]) if args else ROOT / "_site", tarball)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
