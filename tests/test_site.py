import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_preview_build_links_resolve_under_subpath(tmp_path):
    out = tmp_path / "site"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_site.py"), str(out)], check=True)
    html = (out / "index.html").read_text()
    refs = re.findall(r'(?:href|src)="([^"#][^"]*)"', html)
    local = [r for r in refs if not r.startswith("https://")]
    # relative only, so the page works at /wp-migration-verify/ on GitHub Pages
    assert local and not any(r.startswith("/") for r in local)
    missing = [r for r in local if not (out / r).is_file()]
    assert missing == []
    for name in ("Verified match", "Differences found", "Input failure"):
        assert name in html
    assert "downloads/report-drift.json" in html
