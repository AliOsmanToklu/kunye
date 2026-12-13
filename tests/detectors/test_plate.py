import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kunye import synthetic
from kunye.detectors import Validity, plate


@pytest.fixture
def rng() -> random.Random:
    return random.Random(1234)


@given(st.integers())
def test_generated_plates_valid(seed: int) -> None:
    value = synthetic.plate(random.Random(seed))
    assert plate.validate(value) is Validity.VALID
    assert 1 <= int(value[:2]) <= 81


def test_generated_plates_cover_every_shape() -> None:
    rng = random.Random(5)
    shapes = set()
    for _ in range(300):
        value = synthetic.plate(rng)
        letters = sum(char.isalpha() for char in value)
        shapes.add((letters, len(value) - 2 - letters))
    assert shapes == {(1, 4), (1, 5), (2, 3), (2, 4), (3, 2), (3, 3)}


def test_find_variants(rng: random.Random) -> None:
    value = synthetic.plate(rng)
    for index, text in enumerate(
        (
            synthetic.format_plate(value),
            synthetic.format_plate(value, "-"),
            synthetic.format_plate(value, ""),
            "TR " + synthetic.format_plate(value),
            f"Araç plakası: {synthetic.format_plate(value)}.",
        )
    ):
        assert [candidate.value for candidate in plate.find(text)] == [value], index


def test_find_lowercase_and_dotless_i(rng: random.Random) -> None:
    assert [candidate.value for candidate in plate.find("34 ıst 01")] == ["34IST01"]
    assert [candidate.value for candidate in plate.find("34 İST 01")] == ["34IST01"]
    value = synthetic.plate(rng)
    lowered = synthetic.format_plate(value).lower()
    found = list(plate.find(f"plaka {lowered} idi"))
    assert [candidate.value for candidate in found] == [value]
    assert f"plaka {lowered} idi"[found[0].start : found[0].end] == lowered


@pytest.mark.parametrize("value", ["00A1234", "82AB123", "34ABCD12", "34A123", "34ABC1234"])
def test_validate_rejects_bad_shapes(value: str) -> None:
    assert plate.validate(value) is Validity.INVALID


def test_find_not_inside_words(rng: random.Random) -> None:
    value = synthetic.format_plate(synthetic.plate(rng), "")
    assert list(plate.find("X" + value)) == []
    assert list(plate.find("ş" + value)) == []
    assert list(plate.find(value + "X")) == []
    assert list(plate.find("9" + value)) == []


def test_mask_shape(rng: random.Random) -> None:
    value = synthetic.plate(rng)
    assert plate.mask(value) == value[:2] + " *****"


def test_detector_metadata() -> None:
    detector = plate.DETECTOR
    assert (detector.id, detector.category, detector.strength) == ("plate", "kimlik", "structure")
    assert detector.chance_pass is None
    assert "arac plaka" in detector.name_hints
    assert "otopark" in detector.context_words
