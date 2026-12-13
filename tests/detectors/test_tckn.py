import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kunye import synthetic
from kunye.detectors import Candidate, Validity, tckn


def _reference_check_digits(first9: str) -> str:
    """The published rule, written independently of the code under test:
    d10 = (7 * (d1 + d3 + d5 + d7 + d9) + 9 * (d2 + d4 + d6 + d8)) mod 10,
    d11 = (d1 + ... + d10) mod 10."""
    d = [int(char) for char in first9]
    tenth = (7 * (d[0] + d[2] + d[4] + d[6] + d[8]) + 9 * (d[1] + d[3] + d[5] + d[7])) % 10
    return f"{tenth}{(sum(d) + tenth) % 10}"


@pytest.fixture
def rng() -> random.Random:
    return random.Random(1234)


@given(st.integers())
def test_generated_tckn_is_valid(seed: int) -> None:
    value = synthetic.tckn(random.Random(seed))
    assert tckn.validate(value) is Validity.VALID
    assert not tckn.is_ykn(value)


@given(st.integers())
def test_generated_ykn_is_valid_and_flagged(seed: int) -> None:
    value = synthetic.tckn(random.Random(seed), ykn=True)
    assert tckn.validate(value) is Validity.VALID
    assert tckn.is_ykn(value)


@given(st.integers(), st.integers(0, 10), st.integers(1, 9))
def test_any_single_digit_change_is_invalid(seed: int, position: int, delta: int) -> None:
    value = synthetic.tckn(random.Random(seed))
    changed = str((int(value[position]) + delta) % 10)
    mutated = value[:position] + changed + value[position + 1 :]
    assert tckn.validate(mutated) is Validity.INVALID


def test_first_digit_zero_is_invalid() -> None:
    assert tckn.validate(synthetic.complete_tckn("012345678")) is Validity.INVALID


def test_repeated_digits_are_placeholder() -> None:
    assert tckn.validate(synthetic.complete_tckn("1" * 9)) is Validity.PLACEHOLDER


def test_wrong_length_or_non_digits_invalid(rng: random.Random) -> None:
    value = synthetic.tckn(rng)
    assert tckn.validate(value[:10]) is Validity.INVALID
    assert tckn.validate(value + "0") is Validity.INVALID
    assert tckn.validate(value[:5] + "a" + value[6:]) is Validity.INVALID
    assert tckn.validate("１" + value[1:]) is Validity.INVALID  # full-width digit


def test_find_boundaries(rng: random.Random) -> None:
    value = synthetic.tckn(rng)
    assert list(tckn.find(f"TC: {value} tarihli")) == [Candidate(4, 15, value)]
    assert list(tckn.find(f"TC{value}")) == [Candidate(2, 13, value)]
    assert list(tckn.find("1" + value)) == []
    assert list(tckn.find(value + "1")) == []


def test_mask_shape(rng: random.Random) -> None:
    value = synthetic.tckn(rng)
    masked = tckn.mask(value)
    assert len(masked) == 11
    assert masked[:2] == value[:2]
    assert masked[-2:] == value[-2:]
    assert masked[2:-2] == "*" * 7


def test_detector_metadata() -> None:
    detector = tckn.DETECTOR
    assert detector.id == "tckn"
    assert detector.category == "kimlik"
    assert detector.strength == "checksum"
    assert detector.chance_pass == 0.01
    assert "kimlik no" in detector.name_hints
    assert "vatandaslik" in detector.context_words


@given(st.text("0123456789", min_size=9, max_size=9))
def test_check_digits_match_an_independent_reference(first9: str) -> None:
    completed = synthetic.complete_tckn(first9)
    assert completed[9:] == _reference_check_digits(first9)
