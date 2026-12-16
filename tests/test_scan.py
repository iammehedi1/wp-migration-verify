import gzip
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from wp_migration_verify.scan import detect_prefix, scan_dump
from wp_migration_verify.sqldump import DumpStats, iter_rows, unescape

ROOT = Path(__file__).resolve().parent.parent
DUMPS = ROOT / "tests" / "data" / "dumps"
OLD = "old-shop.example.test"


def run(*args, stdin=None):
    p = subprocess.run([sys.executable, "-m", "wp_migration_verify", *map(str, args)],
                       capture_output=True, cwd=ROOT, input=stdin)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def checks(report):
    return {c["id"]: c for c in report["checks"]}


def test_naive_replace_dump_reports_each_broken_value_with_location():
    code, out, _ = run("scan-dump", DUMPS / "naive-replace.sql", "--old-domain", OLD, "--json")
    c = checks(json.loads(out))
    assert code == 1
    rows = c["serialized_integrity"]["rows"]
    assert [(r["location"], r["key"], r["id"]) for r in rows] == [
        ("options.option_value", "widget_text", "3"), ("options.option_value", "theme_mods_twentytwentyfour", "4")]
    assert all(r["error"]["delta"] == 4 and r["hosts"] == ["www.new-shop.example.test"] for r in rows)
    assert c["old_domain_urls"]["status"] == "pass" and c["old_domain_urls"]["guid_references"] == 1


def test_source_dump_finds_old_host_in_every_encoding():
    code, out, _ = run("scan-dump", DUMPS / "source.sql", "--old-domain", OLD, "--json")
    c = checks(json.loads(out))
    assert code == 1 and c["serialized_integrity"]["status"] == "pass"
    enc = {(r["key"], r["encoding"]) for r in c["old_domain_urls"]["rows"]}
    assert ("_elementor_data", "json_escaped") in enc and ("post", "url_encoded") in enc
    assert c["mojibake"]["rows"] == [{"location": "postmeta.meta_value", "count": 1}]


def test_gzip_and_stdin_give_the_same_findings(tmp_path):
    gz = tmp_path / "d.sql.gz"
    gz.write_bytes(gzip.compress((DUMPS / "naive-replace.sql").read_bytes()))
    a = json.loads(run("scan-dump", DUMPS / "naive-replace.sql", "--json")[1])
    b = json.loads(run("scan-dump", gz, "--json")[1])
    c = json.loads(run("scan-dump", "-", "--json", stdin=(DUMPS / "naive-replace.sql").read_bytes())[1])
    assert a["checks"] == b["checks"] == c["checks"]
    assert a["input"]["sha256"] == c["input"]["sha256"]  # hash of the SQL bytes, not the gzip


def test_not_a_dump_is_input_failure(tmp_path):
    p = tmp_path / "x.sql"
    p.write_text("hello\n")
    code, _, err = run("scan-dump", p)
    assert code == 2 and "no INSERT rows" in err
    assert run("scan-dump", tmp_path / "missing.sql")[0] == 2


def test_malformed_statement_is_skipped_with_line_number_and_scan_continues():
    sql = (b"CREATE TABLE `wp_options` (\n  `option_id` bigint,\n  `option_name` varchar(191),\n  `option_value` longtext\n);\n"
           b"INSERT INTO `wp_options` VALUES (1,'a', garbage here);\n"
           b"INSERT INTO `wp_options` VALUES (2,'b','s:3:\"abcd\";');\n")
    r = scan_dump(io.BytesIO(sql), "-", [])
    c = checks(r)
    assert c["dump_parse"]["status"] == "warn" and c["dump_parse"]["rows"][0]["line"] == 6
    assert c["serialized_integrity"]["rows"][0]["key"] == "b"


def test_truncated_dump_is_reported():
    sql = b"INSERT INTO `wp_options` VALUES (1,'a','b'),(2,'c','unterminated\n"
    c = checks(scan_dump(io.BytesIO(sql), "-", []))
    assert c["dump_parse"]["status"] == "fail" and "truncated" in c["dump_parse"]["summary"]
    assert "never ended" in c["dump_parse"]["rows"][0]["message"]


def test_strings_with_newlines_quotes_and_semicolons_span_lines():
    sql = b"INSERT INTO t (a, b) VALUES\n(1, 'x;\ny''z\\'s'),\n(2, 'end');\n"
    rows = list(iter_rows(io.BytesIO(sql), DumpStats()))
    assert [r.values for r in rows] == [[b"1", b"x;\ny'z's"], [b"2", b"end"]]
    assert rows[0].columns == ["a", "b"]


@pytest.mark.parametrize("raw, expected", [
    (rb"a\'b", b"a'b"), (rb"a\\b", b"a\\b"), (rb"\n\r\t\0\Z", b"\n\r\t\x00\x1a"), (rb"\%\_", rb"\%\_"),
    (b"it''s", b"it's"), (rb"\q", b"q"),
])
def test_mysql_unescape(raw, expected):
    assert unescape(raw) == expected


def test_prefix_detection_picks_the_site_prefix():
    assert detect_prefix(["wp_options", "wp_posts", "wp_2_options", "wp_2_posts", "other"]) == "wp_"
    assert detect_prefix(["x_options"]) == ""


def test_large_dump_streams_in_bounded_memory(tmp_path):
    # 20,000 rows across 200 INSERTs; asserts counts, not timing (benchmarks/ has timings).
    p = tmp_path / "big.sql"
    with p.open("wb") as fh:
        fh.write(b"CREATE TABLE `wp_postmeta` (\n  `meta_id` bigint,\n  `post_id` bigint,\n  `meta_key` varchar(255),\n"
                 b"  `meta_value` longtext\n);\n")
        for s in range(200):
            vals = ",".join(f"({s * 100 + i},{i},'k{i}','a:1:{{s:3:\"url\";s:22:\"https://{OLD}\";}}')"
                            for i in range(100))
            fh.write(f"INSERT INTO `wp_postmeta` VALUES {vals};\n".encode())
    code, out, _ = run("scan-dump", p, "--old-domain", OLD, "--json")
    r = json.loads(out)
    assert code == 1
    assert r["stats"]["rows"] == 20000 and r["stats"]["serialized_values"] == 20000
    assert checks(r)["serialized_integrity"]["total"] == 20000  # s:22 but the URL is 29 bytes
    assert len(checks(r)["serialized_integrity"]["rows"]) == 200  # listing is capped


def test_one_line_create_table_does_not_hide_following_inserts():
    sql = (b"CREATE TABLE `wp_options` (`option_id` bigint, `option_name` varchar(191), "
           b"`option_value` longtext);\n"
           b"INSERT INTO `wp_options` VALUES (1,'widget_text','s:3:\"abcd\";');\n")
    r = scan_dump(io.BytesIO(sql), "-", [], prefix="wp_")
    c = checks(r)
    assert r["stats"]["rows"] == 1
    row = c["serialized_integrity"]["rows"][0]
    assert row["location"] == "options.option_value" and row["key"] == "widget_text"


def test_create_table_with_parenthesized_types_on_a_continued_line():
    sql = (b"CREATE TABLE `wp_options` (`option_id` bigint(20), `option_name` varchar(191),\n"
           b"  `option_value` longtext);\n"
           b"INSERT INTO `wp_options` VALUES (1,'widget_text','s:3:\"abcd\";');\n")
    r = scan_dump(io.BytesIO(sql), "-", [], prefix="wp_")
    c = checks(r)
    assert r["stats"]["rows"] == 1
    row = c["serialized_integrity"]["rows"][0]
    assert row["location"] == "options.option_value" and row["key"] == "widget_text"


def test_create_table_with_multiple_columns_on_a_continued_line():
    sql = (b"CREATE TABLE `wp_options` (\n"
           b"  `option_id` bigint, `option_name` varchar(191), `option_value` longtext);\n"
           b"INSERT INTO `wp_options` VALUES (1,'widget_text','s:3:\"abcd\";');\n")
    r = scan_dump(io.BytesIO(sql), "-", [], prefix="wp_")
    c = checks(r)
    assert r["stats"]["rows"] == 1
    row = c["serialized_integrity"]["rows"][0]
    assert row["location"] == "options.option_value" and row["key"] == "widget_text"


def test_truncated_insert_header_and_partial_values_are_reported():
    cases = [
        b"INSERT INTO `wp_options` VALUES (1,'a','b');\nINSERT INTO `wp_options` (`option_id`,",
        b"INSERT INTO `wp_options` VALUES (1,'a','b');\nINSERT INTO `wp_options` VALUES (2,'c',NU",
        b"INSERT INTO `wp_options` VALUES (1,'a','b');\nINSERT INTO `wp_options` VALUES (2,'c',_bin",
    ]
    for sql in cases:
        r = scan_dump(io.BytesIO(sql), "-", [])
        c = checks(r)
        assert r["stats"]["rows"] == 1
        assert c["dump_parse"]["status"] == "fail"
        assert "truncated" in c["dump_parse"]["summary"]


def test_multiline_valid_insert_headers_are_not_truncated():
    cases = [
        (b"INSERT INTO `wp_options` VALUES (1,'a','b');\n"
         b"INSERT INTO `wp_options` (`option_id`,\n `option_name`) VALUES (2,'c');\n"),
        (b"INSERT INTO `wp_options` VALUES (1,'a','b');\n"
         b"INSERT INTO `wp_options`\nVALUES (2,'c');\n"),
    ]
    for sql in cases:
        r = scan_dump(io.BytesIO(sql), "-", [])
        c = checks(r)
        assert r["stats"]["rows"] == 1
        assert c["dump_parse"]["status"] == "pass"


def test_create_table_ignores_constraints_and_backticks_in_comments():
    sql = (
        b"CREATE TABLE `wp_options` (\n"
        b"  `option_id` bigint,\n"
        b"  `option_name` varchar(191),\n"
        b"  `note` varchar(50) COMMENT 'see (`note` text)',\n"
        b"  `option_value` longtext CHECK (`option_value` IS NOT NULL),\n"
        b"  PRIMARY KEY (`option_id`),\n"
        b"  KEY `idx_name` (`option_name`),\n"
        b"  CONSTRAINT `fk` FOREIGN KEY (`option_id`) REFERENCES `wp_posts` (`ID`)\n"
        b");\n"
        b"INSERT INTO `wp_options` VALUES (1,'widget_text','note','s:3:\"abcd\";');\n"
    )
    r = scan_dump(io.BytesIO(sql), "-", [], prefix="wp_")
    row = checks(r)["serialized_integrity"]["rows"][0]
    assert row["location"] == "options.option_value" and row["key"] == "widget_text"


def test_corrupt_gzip_is_an_input_failure_not_a_traceback(tmp_path):
    good = gzip.compress((DUMPS / "naive-replace.sql").read_bytes(), mtime=0)
    corrupt = [
        good[:len(good) // 2],
        good[:10] + b"\xff\xff\xff\xff" + good[-8:],
    ]
    for i, data in enumerate(corrupt):
        p = tmp_path / f"bad{i}.sql.gz"
        p.write_bytes(data)
        code, out, _ = run("scan-dump", p, "--json")
        report = json.loads(out)
        assert code == 2 and report["result"] == "input_error"
        assert "cannot read" in report["errors"][0]["message"]


def test_blank_old_domain_is_ignored(tmp_path):
    code, out, _ = run("scan-dump", DUMPS / "source.sql", "--old-domain", "", "--json")
    r = json.loads(out)
    assert code == 0 and checks(r)["old_domain_urls"]["status"] == "skipped"
    assert r["input"]["old_hosts"] == []
    code, out, _ = run("scan-dump", DUMPS / "source.sql", "--old-domain", "  ", "--json")
    assert code == 0 and json.loads(out)["input"]["old_hosts"] == []
