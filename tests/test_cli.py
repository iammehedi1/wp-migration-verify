import copy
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
V1 = DATA / "v1"


def run(*args, stdin=None):
    """Run the installed module as a real subprocess: exit code, stdout, stderr."""
    p = subprocess.run([sys.executable, "-m", "wp_migration_verify", *map(str, args)],
                       capture_output=True, text=True, cwd=ROOT, input=stdin)
    return p.returncode, p.stdout, p.stderr


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def checks_of(out):
    return {c["id"]: c for c in json.loads(out)["checks"]}


def write(tmp_path, data, name="t.json"):
    p = tmp_path / name
    p.write_text(json.dumps(data))
    return p


def test_matching_pair_exits_0_with_only_expected_warnings():
    code, out, _ = run("compare", SOURCE, MATCH, "--json")
    report = json.loads(out)
    assert code == 0 and report["result"] == "match"
    status = {c["id"]: c["status"] for c in report["checks"]}
    assert len(status) == 15
    assert {k for k, v in status.items() if v != "pass"} == {"table_rows", "serialized_integrity"}
    assert status["table_rows"] == "warn"  # sessions and scheduler logs move on their own
    assert status["serialized_integrity"] == "warn"  # broken before the migration, not by it


def test_strict_turns_warnings_into_exit_1():
    code, out, _ = run("compare", SOURCE, MATCH, "--json", "--strict")
    assert code == 1 and json.loads(out)["strict"] is True


def test_drift_fails_every_check_with_the_specific_finding():
    code, out, _ = run("compare", SOURCE, DRIFT, "--json")
    assert code == 1
    c = checks_of(out)
    assert all(x["status"] == "fail" for x in c.values()), {k: v["status"] for k, v in c.items()}
    assert "downgraded from https to http" in c["site_urls"]["summary"]
    assert c["critical_settings"]["summary"] == "target discourages search engines (blog_public=0)"
    assert c["database"]["missing"] == ["redirection_items"]
    assert "lost utf8mb4" in c["database"]["summary"]
    assert [r["name"] for r in c["table_rows"]["rows"] if not r["volatile"]] == ["postmeta"]
    assert {r["key"] for r in c["serialized_integrity"]["rows"] if r["new"]} == {"widget_text", "_jlb_map_settings"}
    assert {r["encoding"] for r in c["old_domain_urls"]["rows"]} == {"plain", "json_escaped", "url_encoded", "bare"}
    assert sum(r["count"] for r in c["old_domain_urls"]["rows"]) == 23
    assert c["media"]["missing"] == ["2023/10/flour-sacks.jpg", "2024/02/rye-loaf.jpg"]
    assert [m["path"] for m in c["media"]["changed"]] == ["2026/11/shop-front.jpg"]
    assert c["media"]["attachments_missing"] == ["2023/10/flour-sacks.jpg", "2024/02/rye-loaf.jpg"]
    assert "missing from the legacy posts table although sync is on" in c["woocommerce_hpos"]["summary"]
    assert "administrators 2 -> 3" in c["users_roles"]["summary"]
    assert "jlb_nightly_stock_sync" in c["cron"]["summary"]
    assert "jlb-stock-sync.php" in c["plugins_theme"]["summary"]


def test_human_output_names_result_and_failures():
    code, out, _ = run("compare", SOURCE, DRIFT)
    assert code == 1
    assert out.startswith("wp-migration-verify compare: DIFFERENCES FOUND (exit 1)")
    assert "missing  2024/02/rye-loaf.jpg" in out
    assert "widget_text #141: string declares 61 bytes" in out
    assert out.rstrip().endswith("0 passed, 0 warnings, 15 failed, 0 skipped")


def test_v1_manifests_still_work_and_v2_checks_say_why_they_skip():
    code, out, _ = run("compare", V1 / "source.json", V1 / "target-drift.json", "--json")
    c = checks_of(out)
    assert code == 1
    assert c["media"]["missing"] == ["2023/10/flour-sacks.jpg", "2024/02/rye-loaf.jpg"]
    assert c["old_domain_urls"]["rows"][0]["encoding"] == "absolute URL"
    assert c["cron"]["status"] == "skipped" and "re-export with exporter v0.2" in c["cron"]["summary"]
    assert run("compare", V1 / "source.json", V1 / "target-match.json")[0] == 0


def test_mixed_v1_source_and_v2_target(tmp_path):
    code, out, _ = run("compare", V1 / "source.json", MATCH, "--json")
    assert code in (0, 1) and json.loads(out)["result"] != "input_error"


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


@pytest.mark.parametrize("mutate, needle", [
    (lambda d: d["media"].update(hash_sample=0), "media.hash_sample"),
    (lambda d: d["users"].update(total=-1), "users.total"),
    (lambda d: d["woocommerce"]["hpos"].update(enabled="yes"), "hpos.enabled"),
    (lambda d: d.update(url_refs=[{"host": "x"}]), "url_refs"),
    (lambda d: d["cron"]["recurring"].update(x=True), "cron.recurring.x"),
])
def test_v2_schema_violations_are_input_failures(tmp_path, mutate, needle):
    data = json.loads(MATCH.read_text())
    mutate(data)
    code, _, err = run("compare", SOURCE, write(tmp_path, data))
    assert code == 2 and needle in err


def test_directory_as_input_is_input_failure():
    assert run("compare", FIX, MATCH)[0] == 2


def test_usage_error_exits_2():
    assert run("compare", SOURCE)[0] == 2


def test_woocommerce_missing_on_one_side_fails(tmp_path):
    target = json.loads(MATCH.read_text())
    target["woocommerce"] = None
    code, out, _ = run("compare", SOURCE, write(tmp_path, target), "--json")
    woo = checks_of(out)["woocommerce_orders"]
    assert code == 1 and woo["status"] == "fail" and "missing from target" in woo["summary"]


def test_hpos_storage_switch_is_a_failure(tmp_path):
    target = json.loads(MATCH.read_text())
    target["woocommerce"]["hpos"].update(enabled=False, sync=False)
    hpos = checks_of(run("compare", SOURCE, write(tmp_path, target), "--json")[1])["woocommerce_hpos"]
    assert hpos["status"] == "fail" and "source reads orders from the HPOS table, target from legacy posts" in hpos["summary"]


def test_hpos_without_placeholders_is_a_failure(tmp_path):
    target = json.loads(MATCH.read_text())
    target["woocommerce"]["hpos"].update(sync=False, placeholders=1200)
    hpos = checks_of(run("compare", SOURCE, write(tmp_path, target), "--json")[1])["woocommerce_hpos"]
    assert hpos["status"] == "fail" and "36 HPOS orders have no placeholder post" in hpos["summary"]


def test_same_host_skips_url_check_unless_old_domain_given(tmp_path):
    target = json.loads(MATCH.read_text())
    target["site"]["home_url"] = target["site"]["siteurl"] = "https://juniperlane-bakery.example.com"
    target["url_scan"]["old_hosts"] = ["staging.example.org"]
    target["url_refs"] = [{"location": "posts.post_content", "key": "post", "host": "staging.example.org",
                           "encoding": "plain", "count": 5}]
    p = write(tmp_path, target)
    code, out, _ = run("compare", SOURCE, p, "--json")
    assert code == 0 and checks_of(out)["old_domain_urls"]["status"] == "skipped"
    code, out, _ = run("compare", SOURCE, p, "--json", "--old-domain", "Staging.Example.org")
    urls = checks_of(out)["old_domain_urls"]
    assert code == 1 and urls["rows"][0]["host"] == "staging.example.org" and urls["rows"][0]["count"] == 5


def test_target_exported_without_old_host_falls_back_to_absolute_urls(tmp_path):
    target = json.loads(DRIFT.read_text())
    target["url_scan"]["old_hosts"] = []
    target["url_hosts"] = {"juniperlane-bakery.example.com": 9, "www.juniperlane-bakery.example.com": 1}
    urls = checks_of(run("compare", SOURCE, write(tmp_path, target), "--json")[1])["old_domain_urls"]
    assert sum(r["count"] for r in urls["rows"]) == 10 and "export the target with old-host" in urls["scope"]


def test_sampled_hashes_compare_sizes_for_unhashed_files(tmp_path):
    src = json.loads(SOURCE.read_text())
    tgt = json.loads(MATCH.read_text())
    for d in (src, tgt):
        d["media"]["hash_sample"] = 4
        for f in d["media"]["files"][::2]:
            f["sha256"] = None
    tgt["media"]["files"][0]["size"] += 1  # unhashed file, size still compared
    media = checks_of(run("compare", write(tmp_path, src, "s.json"), write(tmp_path, tgt), "--json")[1])["media"]
    assert media["status"] == "fail" and [c["path"] for c in media["changed"]] == [tgt["media"]["files"][0]["path"]]
    assert media["totals"]["checksums_compared"] == 5


def test_settings_change_that_only_warns(tmp_path):
    target = json.loads(MATCH.read_text())
    target["settings"]["timezone_string"] = "UTC"
    c = checks_of(run("compare", SOURCE, write(tmp_path, target), "--json")[1])["critical_settings"]
    assert c["status"] == "warn" and c["summary"] == "timezone_string differs"


@pytest.mark.parametrize("fmt", [[], ["--json"], ["--format", "html"]])
def test_output_is_deterministic(fmt):
    first = run("compare", SOURCE, DRIFT, *fmt)
    assert all(run("compare", SOURCE, DRIFT, *fmt) == first for _ in range(2))


def test_input_files_are_byte_identical_and_untouched_after_runs():
    inputs = [SOURCE, MATCH, DRIFT, *sorted(p for p in DATA.rglob("*") if p.is_file())]
    before = {p: (sha(p), os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in inputs}
    for target in [MATCH, DRIFT, *DATA.glob("*.json")]:
        for fmt in ([], ["--json"], ["--format", "html"]):
            run("compare", SOURCE, target, *fmt)
    for dump in (DATA / "dumps").iterdir():
        run("scan-dump", dump, "--old-domain", "old-shop.example.test")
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


def test_report_embeds_input_hashes_and_environment():
    report = json.loads(run("compare", SOURCE, MATCH, "--json")[1])
    assert report["inputs"]["source"]["sha256"] == sha(SOURCE)
    assert report["inputs"]["target"]["sha256"] == sha(MATCH)
    assert report["inputs"]["target"]["environment"]["php_version"] == "8.3.14"


def test_help_lists_every_command_and_exit_codes():
    code, out, _ = run("--help")
    assert code == 0
    for word in ("compare", "scan-dump", "crawl", "check-value", "exit codes: 0 verified match"):
        assert word in out


# ---- check-value

def test_check_value_valid_broken_and_not_serialized():
    assert run("check-value", stdin='a:1:{s:1:"a";s:3:"abc";}')[0] == 0
    code, out, _ = run("check-value", stdin='a:1:{s:1:"a";s:3:"abcd";}')
    assert code == 1 and "broken at byte 13" in out and "(+1)" in out
    code, out, _ = run("check-value", "--json", stdin='a:1:{s:1:"a";s:3:"abcd";}')
    assert json.loads(out)["error"]["delta"] == 1
    assert run("check-value", stdin="plain text")[0] == 2


# ---- deep-copy guard: the comparer must never mutate loaded manifests

def test_compare_does_not_mutate_its_inputs():
    from wp_migration_verify.compare import compare
    from wp_migration_verify.manifest import load
    s, ss = load(str(SOURCE), "source")
    t, ts = load(str(DRIFT), "target")
    s0, t0 = copy.deepcopy(s), copy.deepcopy(t)
    compare(s, "s", ss, t, "t", ts, ["extra.example"], strict=True)
    assert s == s0 and t == t0


@pytest.mark.parametrize("mutate, needle", [
    (lambda d: d.update(schema_version=True), 'unsupported "schema_version" True'),
    (lambda d: d.update(schema_version=1.0), 'unsupported "schema_version" 1.0'),
    (lambda d: d["site"].update(siteurl=123), 'site.siteurl'),
    (lambda d: d["site"].update(siteurl=""), 'site.siteurl'),
    (lambda d: d["site"].update(home_url="http://[::1"), 'site.home_url'),
    (lambda d: d["url_scan"].update(old_hosts=[1]), 'url_scan'),
    (lambda d: d.update(url_scan=None), 'url_scan'),
    (lambda d: d["url_refs"][0].update(key=1), 'url_refs'),
    (lambda d: d["plugins"].update(dropins=5), 'plugins.dropins'),
    (lambda d: d["database"]["tables"]["options"].update(collation=5),
     'database.tables.options.collation'),
    (lambda d: d["serialized"]["broken"][0].update(error="bad"), 'serialized.broken[0].error'),
    (lambda d: d["serialized"]["broken"][0].update(hosts=[1]), 'serialized.broken[0].hosts'),
    (lambda d: d["woocommerce"]["hpos"].update(sync="yes"), 'woocommerce.hpos.sync'),
])
def test_malformed_manifest_fields_are_input_failures(tmp_path, mutate, needle):
    data = json.loads(DRIFT.read_text())
    mutate(data)
    code, _, err = run("compare", SOURCE, write(tmp_path, data))
    assert code == 2 and needle in err


@pytest.mark.parametrize("version", [True, 1.0])
def test_v1_schema_version_must_be_an_integer(tmp_path, version):
    data = json.loads((V1 / "target-match.json").read_text())
    data["schema_version"] = version
    code, _, err = run("compare", V1 / "source.json", write(tmp_path, data))
    assert code == 2 and "unsupported" in err


def test_manifest_parser_rejects_excessive_json_nesting(monkeypatch):
    from wp_migration_verify import manifest

    def too_deep(*_args, **_kwargs):
        raise RecursionError("too deep")

    monkeypatch.setattr(manifest.json, "loads", too_deep)
    with pytest.raises(manifest.ManifestError) as exc:
        manifest.parse(b"{}", "x.json", "target")
    assert "nesting" in str(exc.value)



def test_manifest_parser_rejects_integers_over_the_digit_limit():
    from wp_migration_verify import manifest

    with pytest.raises(manifest.ManifestError) as exc:
        manifest.parse(b'{"schema_version": ' + b"9" * 5000 + b"}", "x.json", "target")
    assert "invalid JSON" in str(exc.value)

def test_check_value_trims_like_php_before_reporting_bytes_and_offset():
    code, out, _ = run("check-value", stdin='  a:1:{s:1:"a";s:3:"abcd";}')
    assert code == 1 and "broken at byte 13" in out
    assert "  ...a:1:{s:1" in out
    code, out, _ = run("check-value", stdin="  i:1;\n")
    assert code == 0 and "4 bytes" in out


def test_old_domain_check_ignores_the_new_target_host_under_the_old_host(tmp_path):
    src = json.loads(SOURCE.read_text())
    tgt = json.loads(MATCH.read_text())
    src["site"]["home_url"] = src["site"]["siteurl"] = "https://old.example"
    tgt["site"]["home_url"] = tgt["site"]["siteurl"] = "https://www.old.example"
    tgt["url_scan"] = {"old_hosts": ["old.example"], "values_scanned": 10}
    tgt["url_refs"] = [{"location": "posts.post_content", "key": "post", "host": "www.old.example",
                        "encoding": "plain", "count": 3}]
    tgt["url_hosts"] = {"www.old.example": 3}
    code, out, _ = run("compare", write(tmp_path, src, "s.json"), write(tmp_path, tgt), "--json")
    urls = checks_of(out)["old_domain_urls"]
    assert code == 0 and urls["status"] == "pass" and urls["rows"] == []

    tgt["url_scan"] = {"old_hosts": [], "values_scanned": 10}
    code, out, _ = run("compare", write(tmp_path, src, "s.json"), write(tmp_path, tgt), "--json")
    urls = checks_of(out)["old_domain_urls"]
    assert code == 0 and urls["status"] == "pass" and urls["rows"] == []
