import pytest

from defib.recipe import BadRecipe, Recipe


def test_same_meaning_same_key():
    a = Recipe.parse("3.8 | 2021-06-10 | mock PyTest-XDist  pytest==5.4.2")
    b = Recipe.parse("3.8|2021-06-10|pytest==5.4.2 pytest_xdist mock")
    assert a == b and a.key == b.key
    assert str(a) == "3.8 | 2021-06-10 | mock pytest==5.4.2 pytest-xdist"


def test_no_parts():
    assert Recipe.parse("3.9 | 2020-01-01 |").parts == ()


@pytest.mark.parametrize("line", [
    "",
    "3.8 | 2021-06-10",
    "2.7 | 2012-06-10 |",
    "3.8 | 10-06-2021 |",
    "3.8 | 2021-W23-4 |",
    "3.8 | 2030-01-01 |",
    "3.8 | 2021-06-10 | evil @ https://example.com/evil.whl",
    "3.8 | 2021-06-10 | git+https://example.com/evil",
    "3.8 | 2021-06-10 | ../evil",
    "3.8 | 2021-06-10 | -r/etc/passwd",
    "3.8 | 2021-06-10 | --index-url=http://evil",
    "3.8 | 2021-06-10 | mock;import",
    "3.8 | 2021-06-10 | $(id)",
    "3.8 | 2021-06-10 | mock\n--pre",
    "3.8 | 2021-06-10 | mосk",
    "3.8 | 2021-06-10 | mock Mock",
    "3.8 | 2021-06-10 | " + "a" * 400,
    "3.8 | 2021-06-10 | " + " ".join(f"p{i}" for i in range(25)),
])
def test_refused(line):
    with pytest.raises(BadRecipe):
        Recipe.parse(line)
