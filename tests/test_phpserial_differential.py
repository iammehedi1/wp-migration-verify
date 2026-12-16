"""Differential test: our validator must agree with PHP's own unserialize().

Builds a deterministic corpus of valid serialized values (WordPress-shaped) and mutations
of them (length edits, byte inserts and deletes, truncation, naive search-replace), then asks
a real PHP binary about every case in one process. Skipped when php is not on PATH; CI
installs PHP so it always runs there.
"""

import base64
import json
import random
import shutil
import subprocess

import pytest

from wp_migration_verify.phpserial import check, dumps

PHP = shutil.which("php")
ORACLE = r"""
$cases = json_decode(stream_get_contents(STDIN), true);
$out = [];
foreach ($cases as $c) {
    $s = trim(base64_decode($c));
    $r = @unserialize($s, ['allowed_classes' => false]);
    $out[] = ($r !== false || str_starts_with($s, 'b:0;')) ? 1 : 0;
}
echo json_encode($out);
"""
ALPHABET = b'aisdbNOrR:;{}"0123456789-.'


def wordpressy(rng: random.Random, depth: int = 0):
    pick = rng.randrange(9 if depth < 3 else 6)
    if pick == 0:
        return None
    if pick == 1:
        return rng.random() < 0.5
    if pick == 2:
        return rng.randrange(-10**6, 10**6)
    if pick == 3:
        return round(rng.uniform(-1000, 1000), rng.randrange(4))
    if pick in (4, 5):
        host = rng.choice(["old-shop.example.test", "cdn.example.net", "shop.example.org"])
        return rng.choice([f"https://{host}/wp-content/uploads/2024/0{rng.randrange(1, 9)}/a.jpg",
                           "plain text", "café ☃", "", 'quote " and ; brace }'])
    if pick == 6:
        return [wordpressy(rng, depth + 1) for _ in range(rng.randrange(4))]
    return {rng.choice(["title", "url", "id", 3, 7, "widget_text"]) : wordpressy(rng, depth + 1)
            for _ in range(rng.randrange(4))}


def mutate(rng: random.Random, data: bytes) -> bytes:
    kind = rng.randrange(6)
    if not data:
        return data
    i = rng.randrange(len(data))
    if kind == 0:  # bump a digit (stale or wrong length)
        digits = [k for k, c in enumerate(data) if 48 <= c <= 57]
        if digits:
            k = rng.choice(digits)
            return data[:k] + bytes([48 + (data[k] - 47) % 10]) + data[k + 1:]
    if kind == 1:
        return data[:i] + data[i + 1:]
    if kind == 2:
        return data[:i] + bytes([rng.choice(ALPHABET)]) + data[i:]
    if kind == 3:
        return data[:i]
    if kind == 4:  # naive search-replace that changes the URL length
        return data.replace(b"old-shop.example.test", b"www.new-shop.example.test")
    return data[:i] + bytes([rng.choice(ALPHABET)]) + data[i + 1:]


@pytest.mark.skipif(PHP is None, reason="php not on PATH (CI always has it)")
def test_validator_agrees_with_php_unserialize():
    rng = random.Random(20261216)
    corpus = []
    for _ in range(1500):
        v = dumps(wordpressy(rng))
        corpus.append(v)
        for _ in range(3):
            corpus.append(mutate(rng, v))
    stdin = json.dumps([base64.b64encode(c).decode() for c in corpus])
    res = subprocess.run([PHP, "-d", "error_reporting=0", "-r", ORACLE], input=stdin,
                         capture_output=True, text=True, check=True)
    php = json.loads(res.stdout)
    ours = [int(check(c) is None) for c in corpus]
    disagree = [(c, p) for c, p, o in zip(corpus, php, ours, strict=False) if p != o]
    assert not disagree, f"{len(disagree)} of {len(corpus)} disagree, first: {disagree[:3]}"
    assert sum(php) > 1500 and len(corpus) - sum(php) > 1000  # both outcomes well represented


@pytest.mark.skipif(PHP is None, reason="php not on PATH (CI always has it)")
def test_depth_boundary_agrees_with_php_unserialize():
    def nested(depth, tail):
        return b"a:1:{i:0;" * (depth - 1) + tail + b"}" * (depth - 1)

    cases = [
        b"a:1:{i:0;" * 4096 + b"N;" + b"}" * 4096,
        b"a:1:{i:0;" * 4097 + b"N;" + b"}" * 4097,
        nested(4097, b"a:0:{}"),
        nested(4098, b"a:0:{}"),
        nested(4099, b"a:0:{}"),
        nested(4097, b'O:1:"A":0:{}'),
        nested(4097, b'C:1:"A":0:{}'),
        nested(4097, b'C:1:"A":3:{abc}'),
        nested(4098, b'C:1:"A":3:{abc}'),
    ]
    stdin = json.dumps([base64.b64encode(c).decode() for c in cases])
    res = subprocess.run([PHP, "-d", "error_reporting=0", "-r", ORACLE], input=stdin,
                         capture_output=True, text=True, check=True)
    php = json.loads(res.stdout)
    ours = [int(check(c) is None) for c in cases]
    assert ours == php == [1, 0, 1, 0, 0, 0, 1, 1, 0]
