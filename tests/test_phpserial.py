import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from wp_migration_verify.phpserial import check, dumps, looks_serialized

scalars = st.one_of(st.none(), st.booleans(), st.integers(-2**63, 2**63 - 1),
                    st.floats(allow_nan=False, allow_infinity=False), st.text(max_size=40),
                    st.binary(max_size=40))
values = st.recursive(scalars, lambda c: st.one_of(
    st.lists(c, max_size=5), st.dictionaries(st.one_of(st.text(max_size=8), st.integers(0, 99)), c, max_size=5)),
    max_leaves=25)


@given(values)
@settings(max_examples=400)
def test_every_serialized_value_is_valid(v):
    assert check(dumps(v)) is None


@given(st.text(min_size=1, max_size=30), st.integers(1, 9))
def test_growing_a_string_is_caught_with_exact_delta(text, grow):
    assume('"' not in text)
    old = dumps({"url": "https://old.example/" + text})
    new = old.replace(b"https://old.example/", b"https://old.example/" + b"x" * grow)  # naive replace
    err = check(new)
    assert err is not None and err.actual is not None and err.declared is not None
    assert err.actual - err.declared == grow


CASES = {
    # value: expected valid?
    'a:1:{s:4:"home";s:27:"https://shop.example.test/a";}': True,
    'a:1:{s:4:"home";s:27:"https://new-shop.example.test/a";}': False,
    "b:0;": True, "b:2;": False, "i:+5;": True, "i:;": False, "d:1e5;": True, "d:-INF;": True,
    "d:1e;": False, 'O:3:"a b":0:{}': False, 'O:1:"A":1:{i:0;i:1;}': True,
    "a:1:{N;i:1;}": False, "a:2:{i:0;i:5;i:1;R:2;}": True, "a:2:{i:0;i:5;i:1;r:2;}": False,
    'a:2:{i:0;O:1:"A":0:{}i:1;r:2;}': True, "a:1:{i:0;R:1;}": True, "a:1:{i:0;R:0;}": False,
    'C:1:"A":3:{abc}': True, 'S:1:"\\61";': True, "a:1:{i:0;i:1;": False, "i:1": False,
    'E:3:"A:B";': True, 'E:1:"A";': False, 'E:2:"A:";': False, 'E:4:"A::B";': False,
    'E:4:"A:B:";': False,
    "a:0:{}trailing": True, "  i:1;\n": True, "a:-1:{}": False, "": False,
}


@pytest.mark.parametrize("value,valid", CASES.items())
def test_known_cases(value, valid):
    assert (check(value) is None) is valid


def test_multibyte_lengths_count_bytes():
    assert check('s:2:"é";') is None  # é is 2 bytes in UTF-8
    assert check('s:1:"é";') is not None


def test_deep_nesting_does_not_blow_the_stack():
    deep = b"a:1:{i:0;" * 3000 + b"N;" + b"}" * 3000
    assert check(deep) is None
    assert "nesting" in check(b"a:1:{i:0;" * 5000 + b"N;" + b"}" * 5000).message


def test_depth_limit_matches_php_at_4096_levels():
    assert check(b"a:1:{i:0;" * 4096 + b"N;" + b"}" * 4096) is None
    err = check(b"a:1:{i:0;" * 4097 + b"N;" + b"}" * 4097)
    assert err is not None and "nesting" in err.message
    assert check(b"a:1:{i:0;" * 4095 + b"a:0:{}" + b"}" * 4095) is None
    assert check(b"a:1:{i:0;" * 4096 + b"a:0:{}" + b"}" * 4096) is None
    err = check(b"a:1:{i:0;" * 4097 + b"a:0:{}" + b"}" * 4097)
    assert err is not None and "nesting" in err.message
    assert check(b"a:1:{i:0;" * 4096 + b'O:1:"A":0:{}' + b"}" * 4096) is not None
    assert check(b"a:1:{i:0;" * 4096 + b'C:1:"A":3:{abc}' + b"}" * 4096) is None


def test_error_offset_points_at_the_broken_string():
    err = check('a:2:{i:0;s:3:"abc";i:1;s:3:"abcd";}')
    assert err.offset == 23 and err.declared == 3 and err.actual == 4


@pytest.mark.parametrize("value,expected", [
    ("N;", True), ("a:0:{}", True), ('s:3:"abc";', True), ("i:5;", True), ("b:1;", True),
    ("hello", False), ("a:0:{", False), ('s:3:"abc"', False), ("i:5", False), ("x:1;", False),
])
def test_looks_serialized_matches_wordpress(value, expected):
    assert looks_serialized(value.encode()) is expected
