from collections.abc import Sequence

from kunye import synthetic
from kunye.classify import FieldAccumulator
from kunye.detectors import DataType
from kunye.kvkk import VerbisCategory
from kunye.models import Confidence, FieldMode, FieldResult, ReasonCode
from kunye.sources import FieldRef


def _finish(
    name: str, values: Sequence[str | None], *, rows: int | None = None, free_text: bool = False
) -> FieldResult | None:
    accumulator = FieldAccumulator(
        FieldRef(name, name, free_text), key=b"k" * 16, distinct_cap=1000, collect_samples=True
    )
    for value in values:
        accumulator.add(value)
    return accumulator.finish(rows_sampled=len(values), row_estimate=rows, exact=rows is None)


def test_a_special_name_gives_a_low_name_only_finding_without_samples() -> None:
    result = _finish("kan_grubu", ["A Rh+", "0 Rh-", None, "B Rh+"])
    assert result is not None
    [found] = result.detections
    assert found.data_type is DataType.SPECIAL
    assert found.category is VerbisCategory.SAGLIK_BILGILERI
    assert found.special
    assert found.confidence is Confidence.LOW
    assert [reason.code for reason in found.reasons] == [ReasonCode.SPECIAL_NAME_ONLY]
    assert found.estimated_records == 3  # the filled values
    assert found.samples == ()  # not even masked ones


def test_the_count_is_scaled_like_every_other_finding() -> None:
    result = _finish("hastalik", ["a", "b", "c", "d"], rows=400)
    assert result is not None
    assert result.detections[0].estimated_records == 400


def test_two_categories_in_one_name_are_two_findings() -> None:
    result = _finish("saglik_ve_din", ["x", "y"])
    assert result is not None
    assert [found.category for found in result.detections] == [
        VerbisCategory.FELSEFI_INANC_DIN_MEZHEP_VE_DIGER_INANCLAR,
        VerbisCategory.SAGLIK_BILGILERI,
    ]


def test_an_empty_field_has_nothing_to_report() -> None:
    assert _finish("kan_grubu", [None, "", "null"]) is None


def test_free_text_is_not_searched_for_special_names() -> None:
    prose = ["Hasta bugün kontrole geldi ve ilacını düzenli olarak kullandığını söyledi."] * 6
    result = _finish("saglik_aciklama", prose)  # "aciklama" makes it free text
    assert result is None
    assert _finish("saglik", prose, free_text=True) is None


def test_a_special_name_and_a_detector_hit_are_both_reported() -> None:
    import random

    rng = random.Random(7)
    values = [synthetic.tckn(rng) for _ in range(10)]
    result = _finish("saglik_no", values)
    assert result is not None
    types = [found.data_type for found in result.detections]
    assert DataType.TCKN in types
    assert types[-1] is DataType.SPECIAL
    assert result.mode is FieldMode.STRUCTURED


def test_a_contrary_name_is_not_special() -> None:
    assert _finish("siparis_hastalik_kodu", ["1", "2"]) is None
