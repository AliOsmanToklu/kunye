import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kunye import synthetic
from kunye.detectors import Validity, iban


@pytest.fixture
def rng() -> random.Random:
    return random.Random(1234)


def _with_check_digits(bban: str) -> str:
    """ISO 13616 check digits for a Turkish BBAN, written out independently of the code."""
    return f"TR{98 - int(bban + '292700') % 97:02d}{bban}"


@given(st.integers())
def test_generated_iban_is_valid(seed: int) -> None:
    value = synthetic.iban(random.Random(seed))
    assert len(value) == 26
    assert iban.validate(value) is Validity.VALID


@given(st.integers(), st.integers(2, 25), st.integers(1, 9))
def test_any_single_digit_change_is_invalid(seed: int, position: int, delta: int) -> None:
    value = synthetic.iban(random.Random(seed))
    changed = str((int(value[position]) + delta) % 10)
    assert iban.validate(value[:position] + changed + value[position + 1 :]) is Validity.INVALID


def test_reserve_digit_must_be_zero(rng: random.Random) -> None:
    value = synthetic.iban(rng)
    bban = value[4:9] + "1" + value[10:]
    rebuilt = _with_check_digits(bban)
    assert int(rebuilt[4:] + "2927" + rebuilt[2:4]) % 97 == 1  # the checksum itself holds
    assert iban.validate(rebuilt) is Validity.INVALID


def test_repeated_account_digits_are_placeholder(rng: random.Random) -> None:
    value = synthetic.iban(rng)
    assert iban.validate(_with_check_digits(value[4:10] + "0" * 16)) is Validity.PLACEHOLDER


def test_wrong_shape_is_invalid(rng: random.Random) -> None:
    value = synthetic.iban(rng)
    assert iban.validate(value[:-1]) is Validity.INVALID
    assert iban.validate("DE" + value[2:]) is Validity.INVALID
    assert iban.validate(value.lower()) is Validity.INVALID  # canonical form is upper-case


def test_find_variants(rng: random.Random) -> None:
    value = synthetic.iban(rng)
    formatted = synthetic.format_iban(value)
    irregular = value[:4] + " " + value[4:15] + " " + value[15:]
    texts = (value, formatted, formatted.lower(), irregular, f"IBAN: {formatted}.")
    for index, text in enumerate(texts):
        found = list(iban.find(text))
        assert [candidate.value for candidate in found] == [value], index
        assert text[found[0].start : found[0].end].replace(" ", "").upper() == value


def test_find_rejects_glued(rng: random.Random) -> None:
    value = synthetic.iban(rng)
    assert list(iban.find("X" + value)) == []
    assert list(iban.find("7" + value)) == []
    assert list(iban.find(value + "7")) == []
    assert list(iban.find(value[:-1])) == []


def test_mask_shape(rng: random.Random) -> None:
    value = synthetic.iban(rng)
    masked = iban.mask(value)
    assert masked == "TR** **** **** **** **** **** " + value[-2:]
    assert len(masked) == len(synthetic.format_iban(value)) == 32


def test_format_iban_groups_of_four(rng: random.Random) -> None:
    groups = synthetic.format_iban(synthetic.iban(rng)).split(" ")
    assert [len(group) for group in groups] == [4, 4, 4, 4, 4, 4, 2]


def test_detector_metadata() -> None:
    detector = iban.DETECTOR
    assert (detector.id, detector.category, detector.strength) == ("iban", "finans", "checksum")
    assert detector.chance_pass == 0.001
    assert "hesap no" in detector.name_hints
    assert "eft" in detector.context_words
