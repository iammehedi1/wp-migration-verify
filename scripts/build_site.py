"""Build the Pages preview: run the real CLI on the fixtures and render the result.

Usage: python scripts/build_site.py [OUT_DIR]   (default: _site)
Fails (non-zero) if any CLI run returns an unexpected exit code.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/iammehedi1/wp-migration-verify"

# (slug, args, expected exit code)
RUNS = [
    ("drift", ["fixtures/source.json", "fixtures/target-drift.json"], 1),
    ("match", ["fixtures/source.json", "fixtures/target-match.json"], 0),
    ("input-error", ["fixtures/source.json", "tests/data/malformed-json.json"], 2),
]


def cli(*args: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, "-m", "wp_migration_verify", *args],
                       capture_output=True, text=True, cwd=ROOT,
                       env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    return p.returncode, p.stdout + p.stderr


def commit() -> str:
    sha = os.environ.get("GITHUB_SHA")
    if not sha:
        try:
            sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                                 cwd=ROOT, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            sha = "unknown"
    return sha[:12]


def e(value) -> str:
    return escape(str(value), quote=True)


def colorize(text: str) -> str:
    out = e(text)
    for tag, cls in (("[FAIL]", "k-fail"), ("[PASS]", "k-pass"), ("[SKIP]", "k-skip")):
        out = out.replace(tag, f'<span class="{cls}">{tag}</span>')
    return out


def delta(n: int) -> str:
    if n == 0:
        return "0"
    cls = "delta-neg" if n < 0 else "delta-pos"
    return f'<span class="{cls}">{n:+,}</span>'


def count_table(rows: list[dict], caption: str, first: str) -> str:
    body = "".join(
        f'<tr class="{"" if r["match"] else "diff"}"><td class="mono">{e(r["name"])}</td>'
        f'<td class="num">{r["source"]:,}</td><td class="num">{r["target"]:,}</td>'
        f'<td class="num">{delta(r["delta"])}</td><td class="hide-sm">{"Match" if r["match"] else "Differs"}</td></tr>'
        for r in rows
    )
    return (f'<div class="table-wrap"><table><caption>{e(caption)}</caption><thead><tr>'
            f'<th scope="col">{e(first)}</th><th scope="col" class="num">Source</th>'
            f'<th scope="col" class="num">Target</th><th scope="col" class="num">Change</th>'
            f'<th scope="col" class="hide-sm">Status</th></tr></thead><tbody>{body}</tbody></table></div>')


def media_body(c: dict) -> str:
    rows = [f'<tr class="diff"><td>Missing</td><td class="mono">{e(p)}</td><td>Not in target</td></tr>'
            for p in c["missing"]]
    rows += [f'<tr class="diff"><td>Changed</td><td class="mono">{e(m["path"])}</td>'
             f'<td>Size {m["source_size"]:,} to {m["target_size"]:,} bytes; checksum differs</td></tr>'
             for m in c["changed"]]
    rows += [f'<tr><td>Extra</td><td class="mono">{e(p)}</td><td>Only in target</td></tr>' for p in c["extra"]]
    if not rows:
        rows = ['<tr><td colspan="3" class="empty-row">Every source file is present with an identical checksum.</td></tr>']
    return ('<div class="table-wrap"><table><caption>Files that need attention</caption><thead><tr>'
            '<th scope="col">Problem</th><th scope="col">Path in uploads</th><th scope="col">Detail</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def url_body(c: dict) -> str:
    if c["status"] == "skipped":
        return f'<p class="empty-row">{e(c["summary"])}</p>'
    rows = "".join(f'<tr class="diff"><td class="mono">{e(r["host"])}</td><td class="num">{r["count"]:,}</td></tr>'
                   for r in c["rows"]) or '<tr><td colspan="2" class="empty-row">No old-host references found.</td></tr>'
    return (f'<p>Old hosts searched: {", ".join(f"<code>{e(h)}</code>" for h in c["old_hosts"])}.</p>'
            '<div class="table-wrap"><table><caption>Old-host references left in target content</caption>'
            '<thead><tr><th scope="col">Host</th><th scope="col" class="num">References</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def check_section(c: dict) -> str:
    if c["id"] == "content_counts":
        body = count_table(c["rows"], "Rows per post type", "Post type")
    elif c["id"] == "woocommerce_orders":
        body = count_table(c["rows"], "Orders per status", "Status") if c["rows"] else f'<p class="empty-row">{e(c["summary"])}</p>'
    elif c["id"] == "media":
        body = media_body(c)
    else:
        body = url_body(c)
    label = {"pass": "Pass", "fail": "Fail", "skipped": "Skipped"}[c["status"]]
    return (f'<section class="check" aria-labelledby="check-{c["id"]}"><div class="check-head">'
            f'<span class="badge {c["status"]}">{label}</span><h3 id="check-{c["id"]}">{e(c["title"])}</h3>'
            f'<p>{e(c["summary"])}</p></div><div class="check-body">{body}</div></section>')


def human_size(n: int) -> str:
    return f"{n:,} bytes" if n < 1024 else f"{n / 1024:.1f} KB"


def download_row(href: str, path: Path, what: str) -> str:
    data = path.read_bytes()
    return (f'<tr><td><a href="{e(href)}" download>{e(Path(href).name)}</a></td><td>{e(what)}</td>'
            f'<td class="num">{human_size(len(data))}</td>'
            f'<td class="mono hide-sm">{hashlib.sha256(data).hexdigest()[:16]}</td></tr>')


def build(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    (out / "downloads").mkdir(parents=True)
    results = {}
    for slug, args, expected in RUNS:
        code_text, text = cli("compare", *args)
        code_json, js = cli("compare", *args, "--json")
        if code_text != expected or code_json != expected:
            sys.exit(f"build_site: run {slug!r} exited {code_text}/{code_json}, expected {expected}")
        (out / "downloads" / f"report-{slug}.json").write_text(js)
        (out / "downloads" / f"report-{slug}.txt").write_text(text)
        results[slug] = {"cmd": "wp-migration-verify compare " + " ".join(args), "text": text,
                         "report": json.loads(js), "code": expected}

    shutil.copytree(ROOT / "fixtures", out / "fixtures")
    shutil.copytree(ROOT / "schema", out / "schema")
    shutil.copytree(ROOT / "site" / "fonts", out / "fonts")
    shutil.copy(ROOT / "site" / "style.css", out / "style.css")
    shutil.copy(ROOT / "tests" / "data" / "malformed-json.json", out / "fixtures" / "malformed-json.json")

    drift = results["drift"]["report"]
    src, tgt = drift["inputs"]["source"], drift["inputs"]["target"]
    t = drift["totals"]
    checks_html = "".join(check_section(c) for c in drift["checks"])

    def run_block(slug: str, title: str) -> str:
        r = results[slug]
        return (f'<p class="label" id="run-{slug}">{e(title)} <span class="kind">exit {r["code"]}</span></p>'
                f'<pre tabindex="0" aria-label="{e(title)} command and output"><code>$ {e(r["cmd"])}\n'
                f'{colorize(r["text"])}$ echo $?\n{r["code"]}</code></pre>')

    downloads = "".join([
        download_row("downloads/report-drift.json", out / "downloads/report-drift.json", "JSON report for the sample above (exit 1)"),
        download_row("downloads/report-match.json", out / "downloads/report-match.json", "JSON report, matching pair (exit 0)"),
        download_row("downloads/report-input-error.json", out / "downloads/report-input-error.json", "JSON report, malformed input (exit 2)"),
        download_row("fixtures/source.json", ROOT / "fixtures/source.json", "Fixture: old site manifest"),
        download_row("fixtures/target-match.json", ROOT / "fixtures/target-match.json", "Fixture: clean migration"),
        download_row("fixtures/target-drift.json", ROOT / "fixtures/target-drift.json", "Fixture: migration with gaps"),
        download_row("fixtures/malformed-json.json", ROOT / "tests/data/malformed-json.json", "Broken manifest used for the exit 2 example"),
        download_row("schema/manifest.v1.schema.json", ROOT / "schema/manifest.v1.schema.json", "Manifest schema, version 1"),
    ])

    sha = commit()
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>WordPress Migration Verify: sample report</title>
<meta name="description" content="A sample migration report produced by wp-migration-verify, a read-only CLI that compares two WordPress manifest snapshots.">
<link rel="preload" href="fonts/ibm-plex-sans-latin.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="style.css">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="site">
<div class="wrap">
<h1>WordPress Migration Verify</h1>
<p class="lede">A read-only command line check that compares a manifest of the old site with one of the new site. It reports missing media, content count gaps, leftover old-domain URLs and WooCommerce order counts, and says plainly whether anything was verified at all.</p>
<nav class="toc" aria-label="On this page"><ul>
<li><a href="#report">Sample report</a></li>
<li><a href="#exit-codes">Exit codes</a></li>
<li><a href="#commands">Commands</a></li>
<li><a href="#downloads">Downloads</a></li>
<li><a href="{REPO_URL}">Source on GitHub</a></li>
</ul></nav>
</div>
</header>
<main id="main" tabindex="-1">
<div class="wrap">
<p class="synthetic"><strong>Synthetic data.</strong> Every site, file and order on this page is fictional. The report was generated by the CLI from the repository fixtures when this page was built, at commit <code>{e(sha)}</code>.</p>

<h2 id="report">Sample report</h2>
<p>The old shop at <code>{e(src["home_url"])}</code> was moved to <code>{e(tgt["home_url"])}</code>. The target fixture has deliberate gaps, so every check fails.</p>
<div class="verdict{' is-match' if drift['result'] == 'match' else ''}">
<div>
<p class="result">Differences found<span class="code">exit {drift["exit_code"]}</span></p>
<dl>
<dt>Source</dt><dd><code>{e(src["path"])}</code>, sha256 <code>{e(src["sha256"][:12])}</code></dd>
<dt>Target</dt><dd><code>{e(tgt["path"])}</code>, sha256 <code>{e(tgt["sha256"][:12])}</code></dd>
</dl>
</div>
<p class="totals"><strong>{t["fail"]}</strong> failed<br>{t["pass"]} passed, {t["skipped"]} skipped</p>
</div>
{checks_html}
<p class="label">The same report as terminal output <span class="kind">human-readable mode</span></p>
<pre tabindex="0" aria-label="Terminal output of the sample report"><code>$ {e(results["drift"]["cmd"])}
{colorize(results["drift"]["text"])}</code></pre>

<h2 id="exit-codes">Exit codes</h2>
<p>Scripts and CI jobs should branch on the exit code, never on the text. An input failure is not a pass: it means nothing was compared.</p>
<div class="table-wrap"><table class="legend">
<caption>Exit code legend</caption>
<thead><tr><th scope="col">Code</th><th scope="col">Meaning</th><th scope="col">Example</th></tr></thead>
<tbody>
<tr><td>0</td><td><strong>Verified match.</strong> Both manifests are valid and every check passed or was skipped with a stated reason.</td><td><a href="#run-match">Matching pair</a></td></tr>
<tr><td>1</td><td><strong>Differences found.</strong> Both manifests are valid and at least one check failed.</td><td><a href="#report">Sample report</a></td></tr>
<tr><td>2</td><td><strong>Input failure.</strong> A manifest is missing, unreadable, not JSON, off-schema or empty, or the command line is wrong. Nothing was verified.</td><td><a href="#run-input-error">Malformed manifest</a></td></tr>
</tbody></table></div>
{run_block("match", "Matching pair")}
{run_block("input-error", "Malformed manifest")}

<h2 id="commands">Commands</h2>
<p>Python 3.10 or newer, standard library only. Inputs are opened read-only and are never written.</p>
<p class="label">Install from a clone <span class="kind">writes only to the virtual environment</span></p>
<pre tabindex="0"><code>python3 -m venv .venv
.venv/bin/pip install -e .</code></pre>
<p class="label">Compare two manifests <span class="kind">read-only</span></p>
<pre tabindex="0"><code>wp-migration-verify compare source.json target.json
wp-migration-verify compare source.json target.json --json &gt; report.json
wp-migration-verify compare source.json target.json --old-domain staging.example.org</code></pre>
<p class="label">Export a manifest with WP-CLI <span class="kind">read-only on the site, run on the server that holds it</span></p>
<pre tabindex="0"><code>wp eval-file exporter/export-manifest.php &gt; manifest.json</code></pre>
<p class="note">Keep real manifests on the machine that produced them. They list every upload path and order count of a live store.</p>

<h2 id="downloads">Downloads</h2>
<div class="table-wrap downloads"><table>
<caption>Reports and fixtures from this build</caption>
<thead><tr><th scope="col">File</th><th scope="col">What it is</th><th scope="col" class="num">Size</th><th scope="col" class="hide-sm">sha256 (first 16)</th></tr></thead>
<tbody>{downloads}</tbody></table></div>
</div>
</main>
<footer><div class="wrap">
<p>wp-migration-verify, MIT licensed. <a href="{REPO_URL}">Source, tests and release notes on GitHub</a>. Set in IBM Plex, used under the SIL Open Font License (<a href="fonts/OFL.txt">license</a>).</p>
</div></footer>
</body>
</html>
"""
    (out / "index.html").write_text(html)
    print(f"build_site: wrote {out}/index.html from commit {sha}")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_site")
