import pytest

from wp_migration_verify.urls import find_host_refs, host_pattern, scheme_hosts

PAT = host_pattern(["old-shop.example.test"])


@pytest.mark.parametrize("value,expected", [
    (b'<a href="https://old-shop.example.test/shop/">', [("old-shop.example.test", "plain")]),
    (b'{"url":"https:\\/\\/old-shop.example.test\\/a.jpg"}', [("old-shop.example.test", "json_escaped")]),
    (b'{"url":"https:\\\\\\/\\\\\\/old-shop.example.test"}', [("old-shop.example.test", "json_escaped")]),
    (b"share?u=https%3A%2F%2Fold-shop.example.test%2Fp%2F1", [("old-shop.example.test", "url_encoded")]),
    (b'<img src="//old-shop.example.test/x.png">', [("old-shop.example.test", "protocol_relative")]),
    (b's:21:"old-shop.example.test";', [("old-shop.example.test", "bare")]),
    (b"mail orders@old-shop.example.test", [("old-shop.example.test", "bare")]),
    (b"http://www.old-shop.example.test/", [("www.old-shop.example.test", "plain")]),
    (b"https://new-old-shop.example.test/", []),          # different host that ends the same way
    (b"https://old-shop.example.test.evil.example/", []),  # old host as a prefix of another host
    (b"https://xold-shop.example.test/", []),
    (b"see old-shop.example.test.", [("old-shop.example.test", "bare")]),
])
def test_host_refs_by_encoding(value, expected):
    assert sorted(find_host_refs(value, PAT).elements()) == expected


def test_overlapping_old_hosts_count_each_occurrence_once():
    pat = host_pattern(["example.test", "old-shop.example.test"])
    assert find_host_refs(b"https://old-shop.example.test/", pat) == {("old-shop.example.test", "plain"): 1}


def test_scheme_hosts_inventory():
    v = b'https://A.example/ http:\\/\\/b.example https%3a%2f%2fc.example //d.example'
    assert scheme_hosts(v) == {"a.example": 1, "b.example": 1, "c.example": 1}


def test_empty_host_pattern_matches_nothing():
    assert find_host_refs(b"abc, def;", host_pattern([])) == {}
    assert find_host_refs(b"abc, def;", host_pattern([""])) == {}
    assert find_host_refs(b"abc, def;", host_pattern(["   "])) == {}
