import gzip
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from wp_migration_verify import __version__, web  # noqa: E402


def test_site_links_resolve_under_subpath(tmp_path):
    out = tmp_path / "site"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_site.py"), str(out)], check=True)
    html = (out / "index.html").read_text()
    refs = re.findall(r'(?:href|src)="([^"#][^"]*)"', html)
    local = [r for r in refs if not r.startswith("https://")]
    # relative only, so the page works at /wp-migration-verify/ on GitHub Pages
    assert local and not any(r.startswith("/") for r in local)
    missing = [r for r in local if r != "./" and not (out / r).is_file()]
    assert missing == []
    assert "Differences found" in html and "DECLARED 65 BYTES" in html
    source_manifest = json.loads((ROOT / "evidence" / "migration-lab" / "source.json").read_text())
    tables = len(source_manifest["database"]["tables"])
    assert f"{tables} tables" in html and "25 tables" not in html
    for name in json.loads((out / "py" / "files.json").read_text()):
        assert (out / "py" / "wp_migration_verify" / name).is_file()
    # without --pyodide the lab says so instead of failing silently
    assert 'id="try" aria-labelledby="try-h" data-missing' in html


def test_web_entry_points_match_cli_verdicts():
    assert web.check_value('s:3:"abcd";')["exit_code"] == 1
    assert web.check_value('s:4:"abcd";')["exit_code"] == 0
    assert web.check_value("plain text")["exit_code"] == 2
    trimmed = web.check_value('  a:1:{s:1:"a";s:3:"abcd";}')
    assert trimmed["exit_code"] == 1 and trimmed["error"]["offset"] == 13
    assert trimmed["before"] == 'a:1:{s:1:"a";'
    dump = (ROOT / "tests" / "data" / "dumps" / "naive-replace.sql").read_bytes()
    assert web.scan(dump, "naive.sql", "old-shop.example.test")["exit_code"] == 1
    assert web.scan(b"hello", "x.sql", "")["exit_code"] == 2
    good = gzip.compress(dump, mtime=0)
    corrupt = good[:10] + b"\xff\xff\xff\xff" + good[-8:]
    bad = web.scan(corrupt, "bad.sql.gz", "")
    assert bad["exit_code"] == 2 and bad["result"] == "input_error"
    ev = ROOT / "evidence" / "migration-lab"
    src = (ev / "source.json").read_bytes()
    r = web.compare_manifests(src, "source.json", (ev / "target-naive.json").read_bytes(), "target-naive.json")
    assert r["exit_code"] == 1 and "Serialized PHP values" in r["html"]
    assert web.compare_manifests(src, "a", b"{", "b")["exit_code"] == 2


def test_committed_evidence_reports_regenerate_identically():
    """The compare reports on the page are what the current code says about the committed manifests."""
    from wp_migration_verify.compare import compare
    from wp_migration_verify.manifest import load
    ev = ROOT / "evidence" / "migration-lab"
    for name, target in (("compare-clean", "target-clean"), ("compare-naive", "target-naive"), ("compare-drift", "target-drift")):
        want = json.loads((ev / f"{name}.json").read_text())
        sd, ss = load(str(ev / "source.json"), "source")
        td, ts = load(str(ev / f"{target}.json"), "target")
        got = json.loads(json.dumps(compare(sd, want["inputs"]["source"]["path"], ss, td, want["inputs"]["target"]["path"], ts)))
        assert got.pop("tool_version") == __version__
        want.pop("tool_version")
        assert got == want, name
