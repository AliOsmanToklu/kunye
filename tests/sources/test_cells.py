import datetime
import decimal
import random

import pytest

from kunye import synthetic
from kunye.sources.cells import cell_text, clip, field_names, looks_like_header


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (None, None),
        ("", ""),
        (5551110000, "5551110000"),
        (5551110000.0, "5551110000"),
        (12.5, "12.5"),
        (True, "true"),
        (False, "false"),
        (datetime.date(2026, 1, 2), "2026-01-02"),
        (datetime.datetime(2026, 1, 2, 3, 4, 5), "2026-01-02T03:04:05"),
        (datetime.time(3, 4), "03:04:00"),
        (decimal.Decimal("1.20"), "1.20"),
        (b"\x00\x01", None),
        (float("nan"), None),
        (float("inf"), None),
        (1e20, "1e+20"),
    ],
)
def test_cell_text_converts_like_every_source(value: object, text: str | None) -> None:
    assert cell_text(value) == text


def test_clip_reports_a_cut() -> None:
    assert clip("abcdef", 4) == ("abcd", True)
    assert clip("ab", 4) == ("ab", False)


def test_header_detection() -> None:
    rng = random.Random(3)
    assert looks_like_header(["Ad Soyad", "TC Kimlik No", None])
    assert not looks_like_header(["Ali", synthetic.tckn(rng)])  # a value is a candidate
    assert not looks_like_header(["Ali", synthetic.email(rng)])
    assert not looks_like_header(["Ali", "12,5"])  # a number
    assert not looks_like_header(["Ali", "1.234,56"])
    assert not looks_like_header([None, " "])  # nothing to name a field


def test_field_names_dedupe_and_fill() -> None:
    assert field_names(["Telefon", "Telefon", None, ""], 5) == [
        "Telefon",
        "Telefon (2)",
        "Sütun 3",
        "Sütun 4",
        "Sütun 5",
    ]
    assert field_names(["A", "A (2)", "A"], 3) == ["A", "A (2)", "A (3)"]
    assert field_names([" Ad "], 1) == ["Ad"]
