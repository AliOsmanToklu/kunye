import random
import re
import time
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kunye import synthetic
from kunye.detectors import DETECTORS, DataType, Detector, Validity, get, whole_value
from kunye.detectors._text import normalize

Generator = Callable[[random.Random], str]

GENERATORS: list[tuple[DataType, Generator]] = [
    (DataType.TCKN, synthetic.tckn),
    (DataType.TCKN, lambda rng: synthetic.tckn(rng, ykn=True)),
    (DataType.IBAN, synthetic.iban),
    (DataType.IBAN, lambda rng: synthetic.format_iban(synthetic.iban(rng))),
    (DataType.PHONE, synthetic.mobile),
    (DataType.PHONE, synthetic.landline),
    (DataType.PHONE, lambda rng: synthetic.format_phone(synthetic.mobile(rng), "e164_spaced")),
    (DataType.EMAIL, synthetic.email),
    (DataType.PLATE, synthetic.plate),
    (DataType.PLATE, lambda rng: synthetic.format_plate(synthetic.plate(rng))),
    *(
        (DataType.CARD, lambda rng, name=issuer: synthetic.card(rng, name))
        for issuer in ("visa", "mastercard", "amex", "troy", "discover", "jcb")
    ),
    *(
        (DataType.CARD, lambda rng, name=issuer: synthetic.card(rng, name))
        for issuer in ("diners", "unionpay", "maestro", "mir")
    ),
]


def test_registry_order_and_lookup() -> None:
    assert [detector.id for detector in DETECTORS] == [
        "tckn",
        "iban",
        "phone",
        "email",
        "plate",
        "card",
    ]
    for data_type in set(DataType) - {DataType.SPECIAL}:
        assert get(data_type).id is data_type


def _valid_whole(detector: Detector, text: str) -> bool:
    candidate = whole_value(detector, text)
    return candidate is not None and detector.validate(candidate.value) is Validity.VALID


@given(st.integers())
def test_generated_values_detected_only_by_their_own_detector(seed: int) -> None:
    rng = random.Random(seed)
    for data_type, generate in GENERATORS:
        text = normalize(generate(rng))
        for detector in DETECTORS:
            assert _valid_whole(detector, text) is (detector.id is data_type), (
                data_type,
                detector.id,
            )


@given(st.text(max_size=500))
def test_detectors_never_raise_on_arbitrary_text(text: str) -> None:
    normalized = normalize(text)
    for detector in DETECTORS:
        for candidate in detector.find(normalized):
            assert 0 <= candidate.start < candidate.end <= len(normalized)
            detector.validate(candidate.value)
            detector.mask(candidate.value)


def _visible(data_type: DataType, masked: str) -> int:
    if data_type is DataType.PHONE:
        masked = masked.replace("+90", "", 1)
    if data_type is DataType.EMAIL:
        masked = masked.rpartition(".")[0]
    return len(re.findall(r"[^\W_]", masked))


@given(st.integers())
def test_masks_reveal_at_most_four_characters(seed: int) -> None:
    rng = random.Random(seed)
    for data_type, generate in GENERATORS:
        detector = get(data_type)
        candidate = whole_value(detector, normalize(generate(rng)))
        assert candidate is not None
        masked = detector.mask(candidate.value)
        assert masked != candidate.value
        assert _visible(data_type, masked) <= 4, (data_type, masked)


@pytest.mark.parametrize(
    "text",
    ["7" * 200_000, "a." * 100_000 + "@", "TR" + "1" * 200_000, "0532 " * 40_000],
    ids=["digits", "dots", "tr-digits", "phone-groups"],
)
def test_detectors_linear_on_long_input(text: str) -> None:
    for detector in DETECTORS:
        started = time.perf_counter()
        for _ in detector.find(text):
            pass
        elapsed = time.perf_counter() - started
        assert elapsed < 2, (detector.id, elapsed)
