"""Differential test for the PHP URL pattern functions in exporter/export-manifest.php."""

import base64
import json
import pathlib
import shutil
import subprocess

import pytest

from wp_migration_verify.urls import find_host_refs, host_pattern, scheme_hosts

ROOT = pathlib.Path(__file__).resolve().parent.parent
PHP = shutil.which("php")
EXPORTER = ROOT / "exporter" / "export-manifest.php"
FUNCTIONS = ("wpmv_scheme_hosts", "wpmv_host_pattern", "wpmv_classify", "wpmv_host_refs", "wpmv_options")
ORACLE = r"""
$data = json_decode(stream_get_contents(STDIN), true);
$hosts = $data["hosts"];
$pattern = wpmv_host_pattern($hosts);
$out = array("pattern_null" => null === $pattern, "cases" => array());
foreach ($data["cases"] as $case) {
    $value = base64_decode($case);
    $refs = null === $pattern ? array() : wpmv_host_refs($value, $pattern);
    $schemes = wpmv_scheme_hosts($value);
    ksort($refs);
    ksort($schemes);
    $out["cases"][] = array("scheme" => $schemes, "refs" => $refs);
}
echo json_encode($out);
"""
CORPUS = [
    b'<a href="https://old-shop.example.test/shop/">',
    b'{"url":"https:\\/\\/old-shop.example.test\\/a.jpg"}',
    b"share?u=https%3A%2F%2Fold-shop.example.test%2Fp%2F1",
    b'<img src="//old-shop.example.test/x.png">',
    b's:21:"old-shop.example.test";',
    b"mail orders@old-shop.example.test",
    b"http://www.old-shop.example.test/",
    b"https://new-old-shop.example.test/",
    b"https://old-shop.example.test.evil.example/",
    b"see old-shop.example.test.",
    b"https://A.example/ http:\\/\\/b.example https%3a%2f%2fc.example //d.example",
    b"https://old-shop.example.test/ https://old-shop.example.test/a",
    b"xhttps://sub.old-shop.example.test/a",
    b"OLD-SHOP.EXAMPLE.TEST",
    b"",
]


def _function_source(name: str) -> str:
    text = EXPORTER.read_text(encoding="utf-8")
    start = text.index(f"function {name}(")
    end = text.index("\n}\n", start) + 3
    return text[start:end]


def _run_php(tmp_path, hosts: list[str], corpus: list[bytes]):
    script = tmp_path / "oracle.php"
    script.write_text("<?php\n" + "\n".join(_function_source(name) for name in FUNCTIONS) + ORACLE,
                      encoding="utf-8")
    payload = json.dumps({"hosts": hosts, "cases": [base64.b64encode(c).decode() for c in corpus]})
    res = subprocess.run([PHP, str(script)], input=payload, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


@pytest.mark.skipif(PHP is None, reason="php not on PATH (CI always has it)")
def test_url_patterns_agree_with_python(tmp_path):
    out = _run_php(tmp_path, ["old-shop.example.test"], CORPUS)
    assert out["pattern_null"] is False
    pattern = host_pattern(["old-shop.example.test"])
    for raw, got in zip(CORPUS, out["cases"], strict=True):
        refs: dict[str, int] = {}
        for (host, encoding), count in find_host_refs(raw, pattern).items():
            key = host + "\t" + encoding
            refs[key] = refs.get(key, 0) + count
        assert (got["scheme"] or {}) == dict(scheme_hosts(raw))
        assert (got["refs"] or {}) == refs


@pytest.mark.skipif(PHP is None, reason="php not on PATH (CI always has it)")
def test_empty_old_hosts_produce_no_pattern(tmp_path):
    out = _run_php(tmp_path, ["", "   "], [b"abc, def;"])
    assert out["pattern_null"] is True
    assert out["cases"][0]["refs"] == []
    assert find_host_refs(b"abc, def;", host_pattern(["", "   "])) == {}


@pytest.mark.skipif(PHP is None, reason="php not on PATH (CI always has it)")
def test_blank_old_host_arguments_are_ignored(tmp_path):
    script = tmp_path / "options.php"
    script.write_text(
        "<?php\n" + _function_source("wpmv_options") +
        "\n$cases = json_decode(stream_get_contents(STDIN), true);\n"
        "$out = array();\n"
        "foreach ($cases as $case) { $out[] = wpmv_options($case); }\n"
        "echo json_encode($out);\n",
        encoding="utf-8",
    )
    cases = [
        ["old-host="],
        ["old-host=", "old-host= Old.Example ", "hash-sample=2"],
        [],
    ]
    res = subprocess.run([PHP, str(script)], input=json.dumps(cases),
                         capture_output=True, text=True, check=True)
    assert json.loads(res.stdout) == [
        {"old-host": [], "hash-sample": 1},
        {"old-host": ["old.example"], "hash-sample": 2},
        {"old-host": [], "hash-sample": 1},
    ]
