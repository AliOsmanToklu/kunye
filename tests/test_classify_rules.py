import random

import pytest

from kunye import synthetic
from kunye.classify import (
    FieldAccumulator,
    TypeStats,
    classify_free_text,
    classify_structured,
)
from kunye.detectors import DataType, get
from kunye.kvkk import VerbisCategory
from kunye.models import REASON_PARAMS, Confidence, FieldMode, ReasonCode
from kunye.sources import FieldRef

H, M, L = Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW


def _stats(
    candidates: int,
    valid: int,
    *,
    distinct: int | None = None,
    formatted: int = 0,
    placeholders: int = 0,
) -> TypeStats:
    """Counters only; ``distinct`` fake digests (default: every valid value distinct)."""
    count = valid if distinct is None else distinct
    return TypeStats(
        candidates=candidates,
        valid=valid,
        formatted=formatted,
        placeholders=placeholders,
        distinct={index.to_bytes(8, "big") for index in range(count)},
    )


T, IB, C = DataType.TCKN, DataType.IBAN, DataType.CARD
E, P, A = DataType.EMAIL, DataType.PHONE, DataType.PLATE

_STRUCTURED = [
    # checksum types: HIGH at v 0.90, r 0.50, valid 5
    ("tckn_high", T, _stats(10, 9), 10, False, False, H),
    ("tckn_high_r_at_half", T, _stats(10, 9), 18, False, False, H),
    ("tckn_r_below_half", T, _stats(10, 9), 19, False, False, M),
    ("tckn_v_below_high", T, _stats(100, 89), 100, False, False, M),
    ("tckn_high_min_valid", T, _stats(5, 5), 5, False, False, H),
    ("tckn_four_valid_is_mixed_low", T, _stats(4, 4), 4, False, False, L),
    ("tckn_two_valid", T, _stats(2, 2), 2, False, False, None),
    ("tckn_medium_at_half", T, _stats(10, 5), 10, False, False, M),
    ("tckn_below_medium_is_mixed", T, _stats(11, 5), 11, False, False, L),
    ("tckn_hint_medium", T, _stats(10, 3), 10, True, False, M),
    ("tckn_hint_medium_one_valid", T, _stats(3, 1), 3, True, False, M),
    ("tckn_hint_below_medium", T, _stats(11, 3), 11, True, False, L),
    ("tckn_hint_unvalidated", T, _stats(1000, 10), 1000, True, False, L),
    ("tckn_hint_empty", T, _stats(0, 0), 0, True, False, L),
    ("tckn_mixed", T, _stats(20, 3), 20, False, False, L),
    ("tckn_mixed_below_factor", T, _stats(31, 3), 31, False, False, None),
    ("tckn_nothing", T, _stats(0, 0), 0, False, False, None),
    ("iban_high", IB, _stats(6, 6), 6, False, False, H),
    ("iban_mixed", IB, _stats(300, 3), 300, False, False, L),
    ("card_mixed_below_factor", C, _stats(20, 5), 20, False, False, None),
    # e-mail
    ("email_high", E, _stats(10, 9), 10, False, False, H),
    ("email_medium", E, _stats(10, 9), 19, False, False, M),
    ("email_medium_at_r", E, _stats(100, 5), 25, False, False, M),
    ("email_below_medium_r", E, _stats(100, 5), 26, False, False, L),
    ("email_one_valid", E, _stats(1, 1), 1, False, False, L),
    ("email_hint", E, _stats(0, 0), 0, True, False, L),
    ("email_nothing", E, _stats(3, 0), 3, False, False, None),
    # phone: HIGH needs a hint or half of the valid numbers formatted
    ("phone_hint_high", P, _stats(10, 9), 10, True, False, H),
    ("phone_formatted_high", P, _stats(10, 10, formatted=5), 10, False, False, H),
    ("phone_formatted_below", P, _stats(10, 10, formatted=4), 10, False, False, M),
    ("phone_bare_medium", P, _stats(10, 8), 10, False, False, M),
    ("phone_bare_below", P, _stats(10, 7), 10, False, False, None),
    ("phone_hint_low", P, _stats(10, 7), 10, True, False, L),
    # plate: HIGH with a hint at v 0.80; without one MEDIUM needs d 0.50
    ("plate_hint_high", A, _stats(10, 8), 10, True, False, H),
    ("plate_hint_low", A, _stats(10, 7), 10, True, False, L),
    ("plate_medium", A, _stats(10, 9, distinct=5), 10, False, False, M),
    ("plate_medium_at_v_080", A, _stats(10, 8), 10, False, False, M),
    ("plate_below_medium", A, _stats(10, 7), 10, False, False, None),
    ("plate_contrary_medium", A, _stats(10, 8), 10, False, True, M),
    ("plate_low_distinct", A, _stats(10, 9, distinct=4), 10, False, False, None),
    # adjustments
    ("contrary_high", T, _stats(10, 10), 10, False, True, M),
    ("contrary_leaves_medium", T, _stats(10, 5), 10, False, True, M),
    ("contrary_never_below_low", T, _stats(20, 3), 20, False, True, L),
    ("low_diversity", T, _stats(20, 20, distinct=3), 20, False, False, M),
    ("diversity_at_limit", T, _stats(20, 20, distinct=4), 20, False, False, H),
    ("low_diversity_with_hint", T, _stats(20, 20, distinct=1), 20, True, False, H),
    ("low_diversity_few_valid", T, _stats(19, 19, distinct=1), 19, False, False, H),
    ("both_adjustments", T, _stats(20, 20, distinct=1), 20, False, True, L),
    ("low_diversity_never_below_low", E, _stats(100, 20, distinct=1), 200, False, False, L),
]


@pytest.mark.parametrize(
    ("data_type", "stats", "non_empty", "hint", "contrary", "expected"),
    [case[1:] for case in _STRUCTURED],
    ids=[case[0] for case in _STRUCTURED],
)
def test_structured_rules(
    data_type: DataType,
    stats: TypeStats,
    non_empty: int,
    hint: bool,
    contrary: bool,
    expected: Confidence | None,
) -> None:
    confidence, reasons = classify_structured(
        get(data_type), stats, non_empty, hint=hint, contrary=contrary
    )
    assert confidence is expected
    assert (reasons == ()) is (expected is None)


def test_free_text_rules() -> None:
    def level(
        *, confirmed: int = 0, probable: int = 0, ignored: int = 0, valid: int = 0, found: int = 0
    ) -> Confidence | None:
        stats = TypeStats(
            confirmed=confirmed,
            probable=probable,
            ignored=ignored,
            text_valid=valid,
            text_candidates=found,
        )
        return classify_free_text(get(T), stats)[0]

    assert level(confirmed=3, valid=3, found=3) is H
    assert level(confirmed=2, valid=2, found=2) is M
    assert level(confirmed=1, valid=1, found=1) is M
    assert level(probable=3, valid=3, found=6) is M
    assert level(probable=3, valid=3, found=7) is L
    assert level(probable=1, valid=1, found=1) is L
    assert level(ignored=5, valid=5, found=5) is None
    assert level() is None


def _codes(reasons: tuple) -> list[ReasonCode]:  # type: ignore[type-arg]
    return [reason.code for reason in reasons]


def test_reasons_follow_the_documented_order_and_params() -> None:
    _, reasons = classify_structured(get(T), _stats(1000, 10), 1000, hint=True, contrary=False)
    assert _codes(reasons) == [
        ReasonCode.HINT_UNVALIDATED,
        ReasonCode.CHECKSUM_VALID,
        ReasonCode.FILLED_SHARE,
    ]
    assert dict(reasons[1].params) == {"valid": 10, "candidates": 1000, "percent": 1}

    _, reasons = classify_structured(get(T), _stats(11, 3), 11, hint=True, contrary=False)
    assert _codes(reasons) == [
        ReasonCode.NAME_HINT,
        ReasonCode.CHECKSUM_VALID,
        ReasonCode.FILLED_SHARE,
        ReasonCode.MIXED_COLUMN,
    ]

    phones = _stats(30, 30, distinct=3, formatted=24, placeholders=2)
    confidence, reasons = classify_structured(get(P), phones, 40, hint=False, contrary=True)
    assert confidence is L
    assert _codes(reasons) == [
        ReasonCode.STRUCTURE_VALID,
        ReasonCode.FILLED_SHARE,
        ReasonCode.FORMATTED_PHONES,
        ReasonCode.PLACEHOLDERS,
        ReasonCode.CONTRARY_NAME,
        ReasonCode.LOW_DIVERSITY,
    ]
    assert [dict(reason.params) for reason in reasons] == [
        {"valid": 30, "candidates": 30, "percent": 100},
        {"percent": 75},
        {"percent": 80},
        {"count": 2},
        {},
        {"percent": 10},
    ]

    _, reasons = classify_free_text(
        get(T), TypeStats(confirmed=1, probable=3, text_valid=4, text_candidates=6)
    )
    assert _codes(reasons) == [
        ReasonCode.TEXT_CONFIRMED,
        ReasonCode.TEXT_PROBABLE,
        ReasonCode.TEXT_VALID_SHARE,
    ]
    assert [dict(reason.params) for reason in reasons] == [
        {"count": 1},
        {"count": 3},
        {"percent": 67},
    ]

    every = [case for case in _STRUCTURED if case[-1] is not None]
    for name, data_type, stats, non_empty, hint, contrary, _ in every:
        _, reasons = classify_structured(
            get(data_type), stats, non_empty, hint=hint, contrary=contrary
        )
        for reason in reasons:
            assert set(reason.params) == REASON_PARAMS[reason.code], name


def _accumulator(name: str, values: list[str], *, free_text: bool = False) -> FieldAccumulator:
    accumulator = FieldAccumulator(
        FieldRef(name, name, free_text=free_text),
        key=b"k" * 16,
        distinct_cap=1000,
        collect_samples=True,
    )
    for value in values:
        accumulator.add(value)
    return accumulator


def test_finish_builds_detections() -> None:
    rng = random.Random(20)
    phones = [synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced") for _ in range(50)]
    accumulator = _accumulator("Cep Telefonu", phones)

    result = accumulator.finish(rows_sampled=50, row_estimate=50, exact=True)

    assert result is not None
    assert (result.name, result.mode, result.non_empty) == (
        "Cep Telefonu",
        FieldMode.STRUCTURED,
        50,
    )
    [detection] = result.detections
    assert detection.data_type is DataType.PHONE
    assert detection.category is VerbisCategory.ILETISIM
    assert detection.special is False
    assert detection.confidence is H
    assert set(detection.stats) == {
        "candidates",
        "valid",
        "placeholders",
        "validity",
        "ratio",
        "distinct_ratio",
        "formatted",
        "service_numbers",
    }
    assert detection.stats["validity"] == 1.0
    assert all(
        round(value, 4) == value for value in detection.stats.values() if isinstance(value, float)
    )
    assert 1 <= len(detection.samples) <= 3
    assert all("*" in sample for sample in detection.samples)
    assert detection.estimated_records == 50

    scaled = accumulator.finish(rows_sampled=50, row_estimate=1234, exact=False)
    assert scaled is not None
    assert scaled.detections[0].estimated_records == 1234
    unknown = accumulator.finish(rows_sampled=50, row_estimate=None, exact=False)
    assert unknown is not None
    assert unknown.detections[0].estimated_records == 50


def test_finish_in_free_text() -> None:
    rng = random.Random(21)
    lines = [f"cep tel: {synthetic.mobile(rng)} arayın" for _ in range(4)] + ["merhaba"] * 4
    result = _accumulator("(text)", lines, free_text=True).finish(
        rows_sampled=8, row_estimate=8, exact=True
    )
    assert result is not None
    assert result.mode is FieldMode.FREE_TEXT
    [detection] = result.detections
    assert (detection.data_type, detection.confidence) == (DataType.PHONE, H)
    assert dict(detection.stats) == {
        "candidates": 4,
        "valid": 4,
        "confirmed": 4,
        "probable": 0,
        "ignored": 0,
    }
    assert detection.estimated_records == 4
    assert 1 <= len(detection.samples) <= 3


def test_ratios_of_empty_counts_are_zero() -> None:
    _, reasons = classify_structured(get(E), _stats(0, 0), 0, hint=True, contrary=False)
    assert _codes(reasons) == [ReasonCode.HINT_UNVALIDATED]


def test_order_number_column_stays_quiet() -> None:
    rng = random.Random(22)
    numbers = [str(rng.randint(10**10, 10**11 - 1)) for _ in range(1000)]

    assert (
        _accumulator("siparis_no", numbers).finish(rows_sampled=1000, row_estimate=1000, exact=True)
        is None
    )

    result = _accumulator("tc_no", numbers).finish(rows_sampled=1000, row_estimate=1000, exact=True)
    assert result is not None
    [detection] = result.detections
    assert (detection.data_type, detection.confidence) == (DataType.TCKN, L)
    assert detection.reasons[0].code is ReasonCode.HINT_UNVALIDATED
