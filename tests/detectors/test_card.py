import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kunye import synthetic
from kunye.detectors import Validity, card

ISSUER_NAMES = [issuer.name for issuer in card.ISSUERS]


def _reference_luhn(digits: str) -> bool:
    """Luhn written independently of the code under test, with the doubling table."""
    doubled = (0, 2, 4, 6, 8, 1, 3, 5, 7, 9)
    total = sum(
        doubled[int(char)] if index % 2 else int(char)
        for index, char in enumerate(reversed(digits))
    )
    return total % 10 == 0


@pytest.fixture
def rng() -> random.Random:
    return random.Random(1234)


def test_issuer_table_matches_the_design() -> None:
    assert ISSUER_NAMES == [
        "visa",
        "mastercard",
        "amex",
        "troy",
        "discover",
        "jcb",
        "diners",
        "unionpay",
        "maestro",
        "mir",
    ]
    by_name = {issuer.name: issuer for issuer in card.ISSUERS}
    assert by_name["troy"].ranges == ((9792, 9792), (2205, 2205))
    assert by_name["troy"].lengths == frozenset({16})
    assert by_name["mastercard"].ranges == ((51, 55), (2221, 2720))
    assert by_name["amex"].lengths == frozenset({15})
    assert by_name["visa"].lengths == frozenset({13, 16, 19})


@pytest.mark.parametrize("issuer", ISSUER_NAMES)
@pytest.mark.parametrize("seed", range(25))
def test_generated_cards_valid_for_every_issuer(issuer: str, seed: int) -> None:
    value = synthetic.card(random.Random(seed), issuer)
    assert card.validate(value) is Validity.VALID
    assert card.brand(value) == issuer


@given(st.integers(), st.sampled_from(ISSUER_NAMES), st.integers(0, 18), st.integers(1, 9))
def test_any_single_digit_change_is_invalid(
    seed: int, issuer: str, position: int, delta: int
) -> None:
    value = synthetic.card(random.Random(seed), issuer)
    position %= len(value)
    changed = str((int(value[position]) + delta) % 10)
    assert card.validate(value[:position] + changed + value[position + 1 :]) is Validity.INVALID


def test_luhn_valid_imei_and_iccid_are_rejected(rng: random.Random) -> None:
    for _ in range(50):
        imei, iccid = synthetic.imei(rng), synthetic.iccid(rng)
        assert (len(imei), imei[:2], card.luhn_ok(imei)) == (15, "35", True)
        assert (len(iccid), iccid[:2], card.luhn_ok(iccid)) == (19, "89", True)
        assert card.validate(imei) is Validity.INVALID
        assert card.validate(iccid) is Validity.INVALID


def test_unknown_prefix_rejected(rng: random.Random) -> None:
    body = "1" + "".join(rng.choice("0123456789") for _ in range(14))
    value = synthetic.luhn_complete(body)
    assert card.luhn_ok(value)
    assert card.validate(value) is Validity.INVALID


def test_repeated_account_digits_are_placeholder() -> None:
    value = synthetic.luhn_complete("411111" + "1" * 9)
    assert card.validate(value) is Validity.PLACEHOLDER


def test_wrong_length_or_non_digits_invalid(rng: random.Random) -> None:
    value = synthetic.card(rng, "mastercard")
    short = synthetic.luhn_complete(value[:-2])  # 15 digits, Luhn-valid
    assert (len(short), card.luhn_ok(short)) == (15, True)
    assert card.validate(short) is Validity.INVALID
    assert card.validate(value[:4] + " " + value[4:]) is Validity.INVALID


def test_find_variants(rng: random.Random) -> None:
    value = synthetic.card(rng, "mastercard")
    groups = [value[i : i + 4] for i in range(0, 16, 4)]
    texts = (value, " ".join(groups), "-".join(groups), f"Kart: {' '.join(groups)} son")
    for index, text in enumerate(texts):
        assert [candidate.value for candidate in card.find(text)] == [value], index
    amex = synthetic.card(rng, "amex")
    spaced = f"{amex[:4]} {amex[4:10]} {amex[10:]}"
    assert [candidate.value for candidate in card.find(spaced)] == [amex]


def test_find_four_groups_with_tail(rng: random.Random) -> None:
    value = synthetic.card(rng, "unionpay")
    while len(value) == 16:
        value = synthetic.card(rng, "unionpay")
    text = " ".join(value[i : i + 4] for i in range(0, len(value), 4))
    assert [candidate.value for candidate in card.find(text)] == [value]


def test_find_rejects_mixed_separators(rng: random.Random) -> None:
    value = synthetic.card(rng, "visa")
    while len(value) != 16:
        value = synthetic.card(rng, "visa")
    mixed = f"{value[:4]} {value[4:8]}-{value[8:12]} {value[12:]}"
    assert list(card.find(mixed)) == []


def test_find_boundaries(rng: random.Random) -> None:
    value = synthetic.card(rng, "visa")
    assert value not in [candidate.value for candidate in card.find("9" + value)]
    assert value not in [candidate.value for candidate in card.find(value + "9")]


def test_mask_shape(rng: random.Random) -> None:
    value = synthetic.card(rng, "troy")
    assert card.mask(value) == "**** **** **** " + value[-4:]


def test_detector_metadata() -> None:
    detector = card.DETECTOR
    assert (detector.id, detector.category, detector.strength) == ("card", "finans", "checksum")
    assert detector.chance_pass == 0.03
    assert "kredi karti" in detector.name_hints
    assert "troy" in detector.context_words


def _grouped(value: str) -> str:
    return " ".join(value[i : i + 4] for i in range(0, len(value), 4))


def test_find_grouped_card_followed_by_expiry_or_cvv(rng: random.Random) -> None:
    for issuer in ("visa", "mastercard", "troy"):
        value = synthetic.card(rng, issuer)
        while len(value) != 16:
            value = synthetic.card(rng, issuer)
        # a short number that does not complete a longer valid card
        cvv = next(f"{n:03d}" for n in range(100, 1000) if not card.luhn_ok(value + f"{n:03d}"))
        for index, text in enumerate(
            (
                f"Kart: {_grouped(value)} 12/27",
                f"{_grouped(value)} {cvv}",
                f"{_grouped(value)} 08/26 CVV {cvv}",
                f"{'-'.join(_grouped(value).split())}-{cvv[:2]}",
            )
        ):
            found = [candidate.value for candidate in card.find(text)]
            assert found == [value], (issuer, index)


@given(st.text("0123456789", min_size=12, max_size=19))
def test_luhn_matches_an_independent_reference(digits: str) -> None:
    assert card.luhn_ok(digits) is _reference_luhn(digits)
    completed = synthetic.luhn_complete(digits[:-1])
    assert _reference_luhn(completed)
