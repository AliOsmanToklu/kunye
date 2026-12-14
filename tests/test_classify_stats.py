import dataclasses
import random
import re
from collections.abc import Callable, Iterator, Sequence

import pytest

from kunye import synthetic
from kunye.classify import NULL_MARKERS, FieldAccumulator, TextVerdict, TypeStats, judge
from kunye.detectors import DataType, get
from kunye.detectors._text import normalize
from kunye.models import Confidence, Detection, FieldMode, ReasonCode
from kunye.sources import FieldRef

_KEY = b"k" * 16


def _accumulator(
    name: str = "Alan",
    *,
    free_text: bool = False,
    distinct_cap: int = 1000,
    collect_samples: bool = True,
) -> FieldAccumulator:
    return FieldAccumulator(
        FieldRef(name, name, free_text=free_text),
        key=_KEY,
        distinct_cap=distinct_cap,
        collect_samples=collect_samples,
    )


def _fed(values: Sequence[str | None], name: str = "Alan", **options: object) -> FieldAccumulator:
    accumulator = _accumulator(name, **options)  # type: ignore[arg-type]
    for value in values:
        accumulator.add(value)
    return accumulator


def test_structured_counts() -> None:
    rng = random.Random(11)
    tckns = [synthetic.tckn(rng) for _ in range(6)]
    values: list[str | None] = [*tckns, tckns[0]]
    values += [synthetic.mutate_digit(rng, tckns[1]), synthetic.mutate_digit(rng, tckns[2])]
    values += [synthetic.complete_tckn("111111111"), "", "  ", "NULL", "n/a", " - ", None]

    accumulator = _fed(values)
    stats = accumulator.stats[DataType.TCKN]

    assert accumulator.non_empty == 10
    assert (stats.candidates, stats.valid, stats.placeholders) == (10, 7, 1)
    assert len(stats.distinct) == 6
    assert frozenset({"null", "-", "n/a"}) == NULL_MARKERS
    assert accumulator.stats[DataType.EMAIL] == TypeStats()


def _reachable(root: object) -> Iterator[object]:
    """Every object reachable from ``root`` through instance attributes and containers."""
    seen: set[int] = set()
    stack = [root]
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        yield item
        if isinstance(item, str | bytes | int | float | bool) or item is None:
            continue
        if isinstance(item, dict):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif isinstance(item, list | tuple | set | frozenset):
            stack.extend(item)
        else:
            slots = [
                name
                for cls in type(item).__mro__
                for name in getattr(cls, "__slots__", ())
                if hasattr(item, name)
            ]
            stack.extend(getattr(item, name) for name in slots)
            stack.extend(getattr(item, "__dict__", {}).values())


def test_accumulator_holds_no_raw_value() -> None:
    rng = random.Random(12)
    raw = [
        synthetic.tckn(rng),
        synthetic.format_iban(synthetic.iban(rng)),
        synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced"),
        synthetic.email(rng),
        synthetic.format_plate(synthetic.plate(rng)),
        synthetic.card(rng),
    ]
    accumulator = _fed([*raw, *(f"Notum: tel {value} burada" for value in raw)])

    forms = {form for value in raw for form in (value, re.sub(r"[^0-9]", "", value)) if form}
    for index, item in enumerate(_reachable(accumulator)):
        if isinstance(item, str):
            assert not any(form in item for form in forms), index
        elif isinstance(item, bytes):
            assert not any(form.encode() in item for form in forms), index


def test_samples_are_masked_distinct_and_capped() -> None:
    rng = random.Random(13)
    phones = [synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced") for _ in range(10)]

    stats = _fed([*phones, *phones]).stats[DataType.PHONE]
    assert 1 <= len(stats.samples) <= 3
    assert len(set(stats.samples)) == len(stats.samples)
    assert all("*" in sample for sample in stats.samples)

    text = _fed([f"cep tel: {phone}" for phone in phones]).stats[DataType.PHONE]
    assert 1 <= len(text.text_samples) <= 3
    assert all("*" in sample for sample in text.text_samples)

    quiet = _fed(phones, collect_samples=False).stats[DataType.PHONE]
    assert (quiet.samples, quiet.text_samples, quiet.valid) == ([], [], 10)


def test_distinct_cap() -> None:
    rng = random.Random(14)
    values: list[str | None] = [synthetic.email(rng) for _ in range(20)]
    stats = _fed(values, distinct_cap=5).stats[DataType.EMAIL]
    assert (stats.valid, len(stats.distinct)) == (20, 5)


def test_phone_formatted_and_service_counts() -> None:
    rng = random.Random(15)
    styles = ["e164_spaced", "e164", "intl00", "trunk_spaced", "trunk", "bare", "parens"]
    values: list[str | None] = [
        synthetic.format_phone(synthetic.mobile(rng), style)  # type: ignore[arg-type]
        for style in styles
    ]
    service = "0850" + "".join(rng.choice("0123456789") for _ in range(7))
    values.append(f"{service[:4]} {service[4:7]} {service[7:9]} {service[9:]}")

    stats = _fed(values).stats[DataType.PHONE]

    assert (stats.candidates, stats.valid, stats.service_numbers) == (8, 7, 1)
    assert stats.formatted == 6  # every style but "bare"


def _first(data_type: DataType, text: str) -> tuple[str, object]:
    normal = normalize(text)
    return normal, next(get(data_type).find(normal))


_Case = Callable[[random.Random], tuple[DataType, str]]

_JUDGE_CASES: list[tuple[str, _Case, TextVerdict | None]] = [
    (
        "tckn_with_context",
        lambda rng: (DataType.TCKN, f"TC kimlik: {synthetic.tckn(rng)}"),
        TextVerdict.CONFIRMED,
    ),
    (
        "tckn_alone",
        lambda rng: (DataType.TCKN, f"Müşteri {synthetic.tckn(rng)} kaydı"),
        TextVerdict.PROBABLE,
    ),
    (
        "iban_alone",
        lambda rng: (DataType.IBAN, f"Gönderen {synthetic.iban(rng)} oldu"),
        TextVerdict.PROBABLE,
    ),
    (
        "formatted_phone_alone",
        lambda rng: (
            DataType.PHONE,
            f"Ayşe {synthetic.format_phone(synthetic.mobile(rng), 'trunk_spaced')} arasın",
        ),
        TextVerdict.PROBABLE,
    ),
    (
        "bare_phone_alone",
        lambda rng: (DataType.PHONE, f"Ayşe {synthetic.mobile(rng)} arasın"),
        TextVerdict.IGNORED,
    ),
    (
        "bare_phone_with_context",
        lambda rng: (DataType.PHONE, f"cep {synthetic.mobile(rng)}"),
        TextVerdict.CONFIRMED,
    ),
    (
        "plate_alone",
        lambda rng: (DataType.PLATE, f"Ayşe {synthetic.format_plate(synthetic.plate(rng))} geldi"),
        TextVerdict.IGNORED,
    ),
    (
        "plate_with_context",
        lambda rng: (DataType.PLATE, f"Araç {synthetic.format_plate(synthetic.plate(rng))}"),
        TextVerdict.CONFIRMED,
    ),
    (
        "contrary_word",
        lambda rng: (DataType.TCKN, f"Sipariş no {synthetic.tckn(rng)}"),
        TextVerdict.IGNORED,
    ),
    (
        "contrary_and_context_words",
        lambda rng: (DataType.TCKN, f"Sipariş sahibi TC {synthetic.tckn(rng)}"),
        TextVerdict.CONFIRMED,
    ),
    (
        "email",
        lambda rng: (DataType.EMAIL, f"Sipariş için {synthetic.email(rng)}"),
        TextVerdict.CONFIRMED,
    ),
    (
        "invalid",
        lambda rng: (DataType.TCKN, f"TC {synthetic.mutate_digit(rng, synthetic.tckn(rng))}"),
        None,
    ),
]


@pytest.mark.parametrize(
    ("build", "expected"),
    [(build, expected) for _, build, expected in _JUDGE_CASES],
    ids=[name for name, _, _ in _JUDGE_CASES],
)
def test_judge(build: _Case, expected: TextVerdict | None) -> None:
    data_type, text = build(random.Random(16))
    normal, candidate = _first(data_type, text)
    assert judge(get(data_type), normal, candidate) is expected  # type: ignore[arg-type]


def test_free_text_counters() -> None:
    rng = random.Random(17)
    tckn = synthetic.tckn(rng)
    values: list[str | None] = [
        f"TC {tckn} ve TC {synthetic.tckn(rng)}",  # two confirmed in one value
        f"Sipariş {synthetic.tckn(rng)}",  # ignored
        f"Kayıt {synthetic.mutate_digit(rng, tckn)}",  # a candidate that does not validate
    ]
    stats = _fed(values).stats[DataType.TCKN]
    assert (stats.text_candidates, stats.text_valid) == (4, 3)
    assert (stats.confirmed, stats.probable, stats.ignored) == (2, 0, 1)
    assert stats.text_values == 1
    assert stats.candidates == 0  # no value is a TCKN as a whole


def test_mode() -> None:
    rng = random.Random(18)
    assert _accumulator(free_text=True).mode() is FieldMode.FREE_TEXT
    assert _accumulator("Açıklama").mode() is FieldMode.FREE_TEXT
    assert _accumulator("Telefon").mode() is FieldMode.STRUCTURED

    prose = "Bu müşteri geçen hafta aradı ve bilgi istedi."
    assert _fed([prose] * 3 + ["Ankara"] * 7).mode() is FieldMode.FREE_TEXT
    assert _fed([prose] * 2 + ["Ankara"] * 8).mode() is FieldMode.STRUCTURED
    assert _fed(["iki kelime"] * 10).mode() is FieldMode.STRUCTURED  # short, not prose

    contains = [f"tel:{synthetic.mobile(rng)}" for _ in range(3)]
    assert _fed(contains + ["Ankara"] * 7).mode() is FieldMode.FREE_TEXT
    assert _fed(contains[:2] + ["Ankara"] * 8).mode() is FieldMode.STRUCTURED
    phones = [synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced") for _ in range(10)]
    assert _fed(phones, "Telefon").mode() is FieldMode.STRUCTURED


def test_formatted_values_do_not_make_a_field_free_text() -> None:
    rng = random.Random(19)
    values: list[str | None] = [synthetic.format_iban(synthetic.iban(rng)) for _ in range(100)]
    assert all(len(value or "") >= 30 for value in values)
    assert _fed(values, "Hesap").mode() is FieldMode.STRUCTURED


def test_type_stats_defaults() -> None:
    stats = TypeStats()
    assert all(getattr(stats, field.name) in (0, set(), []) for field in dataclasses.fields(stats))


def _finished(accumulator: FieldAccumulator, rows: int) -> dict[DataType, Detection]:
    found = accumulator.finish(rows_sampled=rows, row_estimate=rows, exact=True)
    assert found is not None
    return {detection.data_type: detection for detection in found.detections}


def test_a_full_distinct_set_does_not_mean_low_diversity() -> None:
    # More values than the cap (arrays inside rows): the distinct share is only a lower
    # bound, so it must not lower the level.
    rng = random.Random(43)
    emails = _fed([synthetic.email(rng) for _ in range(6000)], name="alan_1", distinct_cap=100)
    [email] = _finished(emails, 1000).values()
    assert email.confidence is Confidence.HIGH
    assert ReasonCode.LOW_DIVERSITY not in {r.code for r in email.reasons}
    assert "distinct_ratio" not in email.stats
    plates = [synthetic.format_plate(synthetic.plate(rng)) for _ in range(3000)]
    [plate] = _finished(_fed(plates, name="alan_2", distinct_cap=100), 1000).values()
    assert plate.confidence is Confidence.MEDIUM  # the most a plate gets without a name hint


def test_a_text_field_of_whole_values_is_structured() -> None:
    rng = random.Random(45)
    values = [synthetic.tckn(rng) for _ in range(50)] + ["bir not satırı"] * 50
    assert _fed(values, free_text=True).mode() is FieldMode.STRUCTURED
    values = [synthetic.tckn(rng) for _ in range(49)] + ["bir not satırı"] * 51
    assert _fed(values, free_text=True).mode() is FieldMode.FREE_TEXT
