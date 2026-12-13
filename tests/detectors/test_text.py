import re
import unicodedata

from hypothesis import given
from hypothesis import strategies as st

from kunye.detectors._text import few_distinct, normalize


def test_normalize_fullwidth_digits_become_ascii() -> None:
    assert normalize("１２３") == "123"


def test_normalize_dashes_and_spaces() -> None:
    assert normalize("a–b c−d") == "a-b c-d"


def test_normalize_turns_every_space_separator_into_space() -> None:
    separators = [chr(code) for code in range(0x110000) if unicodedata.category(chr(code)) == "Zs"]
    assert len(separators) >= 17
    assert all(normalize(f"a{char}b") == "a b" for char in separators)


def test_normalize_keeps_arabic_indic_digits_non_ascii() -> None:
    assert not re.search("[0-9]", normalize("١٢"))


@given(st.text())
def test_normalize_is_idempotent(text: str) -> None:
    once = normalize(text)
    assert normalize(once) == once


def test_few_distinct() -> None:
    assert few_distinct("1112")
    assert not few_distinct("123")
