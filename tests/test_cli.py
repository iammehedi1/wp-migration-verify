import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from wp_migration_verify.cli import main

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "fixtures"
DATA = ROOT / "tests" / "data"
SOURCE = FIX / "source.json"
MATCH = FIX / "target-match.json"
DRIFT = FIX / "target-drift.json"


def run(*args):
    """Run the installed module as a real subprocess: exit code, stdout, stderr."""
    p = subprocess.run([sys.executable, "-m", "wp_migration_verify", *map(str, args)],
                       capture_output=True, text=True, cwd=ROOT)
    return p.returncode, p.stdout, p.stderr


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_matching_pair_exits_0_and_every_check_passes():
    code, out, _ = run("compare", SOURCE, MATCH, "--json")
    report = json.loads(out)
    assert code == 0
    assert report["result"] == "match" and report["exit_code"] == 0
    assert {c["id"]: c["status"] for c in report["checks"]} == {
        "content_counts": "pass", "media": "pass", "old_domain_urls": "pass", "woocommerce_orders": "pass"}


def test_intentional_mismatch_reports_each_difference():
    code, out, _ = run("compare", SOURCE, DRIFT, "--json")
    assert code == 1
    checks = {c["id"]: c for c in json.loads(out)["checks"]}
    assert checks["media"]["missing"] == ["2023/10/flour-sacks.jpg", "2024/02/rye-loaf.jpg"]
    assert [m["path"] for m in checks["media"]["changed"]] == ["2025/12/wedding-cake.jpg"]
    assert {r["name"]: r["delta"] for r in checks["content_counts"]["rows"] if not r["match"]} == {
        "attachment": -2, "post": -2}
    assert checks["old_domain_urls"]["rows"] == [
        {"host": "juniperlane-bakery.example.com", "count": 21},
        {"host": "www.juniperlane-bakery.example.com", "count": 2}]
    assert {r["name"]: r["delta"] for r in checks["woocommerce_orders"]["rows"] if not r["match"]} == {
        "wc-completed": -3}


def test_human_output_names_result_and_failures():
    code, out, _ = run("compare", SOURCE, DRIFT)
    assert code == 1
    assert out.startswith("wp-migration-verify: DIFFERENCES FOUND (exit 1)")
    assert "missing  2024/02/rye-loaf.jpg" in out
    assert "0 passed, 4 failed, 0 skipped" in out


@pytest.mark.parametrize("bad, needle", [
    ("malformed-json.json", "invalid JSON"),
    ("wrong-version.json", "unsupported \"schema_version\" 99"),
    ("bad-fields.json", "must be 64 lowercase hex"),
    ("empty-inventory.json", "inventory is empty"),
    ("does-not-exist.json", "file not found"),
])
def test_input_failure_exits_2_and_is_never_a_match(bad, needle):
    code, out, err = run("compare", SOURCE, DATA / bad)
    assert code == 2
    assert out == ""
    assert "INPUT FAILURE (exit 2)" in err and needle in err
    code, out, _ = run("compare", SOURCE, DATA / bad, "--json")
    report = json.loads(out)
    assert code == 2 and report["result"] == "input_error" and "checks" not in report
    assert needle in report["errors"][0]["message"]


def test_directory_as_input_is_input_failure():
    assert run("compare", FIX, MATCH)[0] == 2


def test_usage_error_exits_2():
    assert run("compare", SOURCE)[0] == 2


def test_woocommerce_missing_on_one_side_fails(tmp_path):
    target = json.loads(MATCH.read_text())
    target["woocommerce"] = None
    p = tmp_path / "t.json"
    p.write_text(json.dumps(target))
    code, out, _ = run("compare", SOURCE, p, "--json")
    woo = {c["id"]: c for c in json.loads(out)["checks"]}["woocommerce_orders"]
    assert code == 1 and woo["status"] == "fail" and "missing from target" in woo["summary"]


def test_same_host_skips_url_check_unless_old_domain_given(tmp_path):
    target = json.loads(MATCH.read_text())
    target["site"]["home_url"] = "https://juniperlane-bakery.example.com"
    target["url_hosts"] = {"juniperlane-bakery.example.com": 412, "staging.example.org": 5}
    p = tmp_path / "t.json"
    p.write_text(json.dumps(target))
    code, out, _ = run("compare", SOURCE, p, "--json")
    urls = {c["id"]: c for c in json.loads(out)["checks"]}["old_domain_urls"]
    assert code == 0 and urls["status"] == "skipped"
    code, out, _ = run("compare", SOURCE, p, "--json", "--old-domain", "Staging.Example.org")
    urls = {c["id"]: c for c in json.loads(out)["checks"]}["old_domain_urls"]
    assert code == 1 and urls["rows"] == [{"host": "staging.example.org", "count": 5}]


@pytest.mark.parametrize("fmt", [[], ["--json"]])
def test_output_is_deterministic(fmt):
    first = run("compare", SOURCE, DRIFT, *fmt)
    assert all(run("compare", SOURCE, DRIFT, *fmt) == first for _ in range(3))


def test_input_files_are_byte_identical_and_untouched_after_runs():
    inputs = [SOURCE, MATCH, DRIFT, *sorted(DATA.iterdir())]
    before = {p: (sha(p), os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in inputs}
    for target in [MATCH, DRIFT, *DATA.iterdir()]:
        for fmt in ([], ["--json"]):
            run("compare", SOURCE, target, *fmt)
    after = {p: (sha(p), os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in inputs}
    assert after == before


def test_read_only_inputs_still_work(tmp_path):
    # proves the tool never needs write access to its inputs
    src, tgt = tmp_path / "s.json", tmp_path / "t.json"
    src.write_bytes(SOURCE.read_bytes())
    tgt.write_bytes(MATCH.read_bytes())
    src.chmod(0o444)
    tgt.chmod(0o444)
    assert main(["compare", str(src), str(tgt)]) == 0
    assert sha(src) == sha(SOURCE)


def test_report_embeds_input_hashes():
    report = json.loads(run("compare", SOURCE, MATCH, "--json")[1])
    assert report["inputs"]["source"]["sha256"] == sha(SOURCE)
    assert report["inputs"]["target"]["sha256"] == sha(MATCH)
