import ast
import json
import string
from collections.abc import Mapping
from importlib import resources
from pathlib import Path

import pytest

from kunye import i18n

SRC = Path(__file__).resolve().parents[1] / "src" / "kunye"

FAKE_CATALOG: dict[str, str | dict[str, str]] = {
    "x": "A: {name}",
    "p": {"one": "one field", "other": "{n} fields"},
}


@pytest.fixture
def fake_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(i18n, "catalog", lambda: FAKE_CATALOG)


@pytest.mark.usefixtures("fake_catalog")
def test_t_formats_named_params() -> None:
    assert i18n.t("x", name="a") == "A: a"


@pytest.mark.usefixtures("fake_catalog")
def test_t_plural_picks_one_or_other() -> None:
    assert i18n.t("p", n=1) == "one field"
    assert i18n.t("p", n=3) == "3 fields"


@pytest.mark.usefixtures("fake_catalog")
def test_t_missing_key_raises() -> None:
    with pytest.raises(KeyError):
        i18n.t("no.such.key")


def test_catalog_is_valid_utf8_json_with_string_or_plural_values() -> None:
    text = resources.files("kunye").joinpath("locale/tr.json").read_text(encoding="utf-8")
    data = json.loads(text)
    assert isinstance(data, dict)
    for key, value in data.items():
        assert isinstance(key, str)
        if isinstance(value, dict):
            assert set(value) == {"one", "other"}, key
            assert all(isinstance(form, str) for form in value.values()), key
        else:
            assert isinstance(value, str), key


def _placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def _expected_params(entry: str | Mapping[str, str]) -> set[str]:
    forms = list(entry.values()) if isinstance(entry, Mapping) else [entry]
    return set().union(*(_placeholders(form) for form in forms))


def test_every_key_used_in_code_exists_and_params_match() -> None:
    catalog = i18n.catalog()
    problems: list[str] = []
    calls = 0
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if node.func.id != "t" or not node.args:
                continue
            first = node.args[0]
            if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
                continue  # dynamic keys (f-strings) are checked by the tests of their callers
            calls += 1
            where = f"{path.relative_to(SRC)}:{node.lineno}"
            if first.value not in catalog:
                problems.append(f"{where}: missing key {first.value!r}")
                continue
            expected = _expected_params(catalog[first.value])
            given = {keyword.arg for keyword in node.keywords if keyword.arg}
            if expected - given or given - expected - {"n"}:
                problems.append(f"{where}: {first.value!r} expects {expected}, got {given}")
    assert calls > 0
    assert problems == []


def test_number_and_percent() -> None:
    assert (i18n.number(41230), i18n.number(7), i18n.percent(98)) == ("41.230", "7", "%98")
    assert (i18n.number(1_234_567), i18n.number(0), i18n.percent(0)) == ("1.234.567", "0", "%0")
