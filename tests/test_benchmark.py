"""The benchmark of design §7.5: field-level precision and recall on the synthetic
corpus. The printed table holds numbers only, never a value."""

from collections import Counter
from functools import cache

from kunye.classify import FieldAccumulator, TextVerdict, judge
from kunye.corpus import (
    DECOY,
    FREE_TEXT,
    POSITIVE,
    LabelledColumn,
    benchmark_columns,
    benchmark_notes,
)
from kunye.detectors import DETECTORS, DataType
from kunye.detectors._text import normalize
from kunye.models import Confidence
from kunye.sources import FieldRef

_COUNTED = (Confidence.MEDIUM, Confidence.HIGH)


@cache
def _columns() -> tuple[LabelledColumn, ...]:
    return tuple(benchmark_columns())


def _predict(column: LabelledColumn) -> dict[DataType, Confidence]:
    accumulator = FieldAccumulator(
        FieldRef(column.name, column.name),
        key=bytes(16),
        distinct_cap=len(column.values),
        collect_samples=False,
    )
    for value in column.values:
        accumulator.add(value)
    size = len(column.values)
    result = accumulator.finish(rows_sampled=size, row_estimate=size, exact=True)
    if result is None:
        return {}
    return {detection.data_type: detection.confidence for detection in result.detections}


def _share(part: int, whole: int) -> float:
    return part / whole if whole else 1.0


def test_benchmark_targets() -> None:
    tp: Counter[DataType] = Counter()
    fp: Counter[DataType] = Counter()
    fn: Counter[DataType] = Counter()
    high_on_decoys = 0
    for column in _columns():
        predicted = _predict(column)
        if not column.truth and column.group in (DECOY, FREE_TEXT):
            high_on_decoys += sum(level is Confidence.HIGH for level in predicted.values())
        if column.group not in (POSITIVE, DECOY):
            continue
        counted = {data_type for data_type, level in predicted.items() if level in _COUNTED}
        for data_type in (d.id for d in DETECTORS):
            truth, guess = data_type in column.truth, data_type in counted
            tp[data_type] += truth and guess
            fp[data_type] += guess and not truth
            fn[data_type] += truth and not guess

    recall: dict[DataType, float] = {}
    for data_type in DataType:
        precision = _share(tp[data_type], tp[data_type] + fp[data_type])
        recall[data_type] = _share(tp[data_type], tp[data_type] + fn[data_type])
        print(
            f"{data_type.value} P={precision:.3f} R={recall[data_type]:.3f} "
            f"TP={tp[data_type]} FP={fp[data_type]} FN={fn[data_type]}"
        )
    all_tp, all_fp, all_fn = sum(tp.values()), sum(fp.values()), sum(fn.values())
    precision_all = _share(all_tp, all_tp + all_fp)
    recall_all = _share(all_tp, all_tp + all_fn)
    print(f"all P={precision_all:.3f} R={recall_all:.3f} high_on_decoys={high_on_decoys}")

    assert precision_all >= 0.95
    assert recall_all >= 0.90
    assert all(recall[data_type] >= 0.80 for data_type in DataType)
    assert high_on_decoys == 0


def test_free_text_columns_are_found() -> None:
    """Not a §7.5 target: notes with context are found, and decoy notes stay quiet."""
    for column in _columns():
        if column.group != FREE_TEXT:
            continue
        predicted = _predict(column)
        if not column.truth:
            assert all(level is not Confidence.HIGH for level in predicted.values())
        elif (column.values[0] or "").startswith("Müşteri bilgisi"):
            [data_type] = column.truth
            assert predicted.get(data_type) is Confidence.HIGH, data_type.value


def test_free_text_confirmed_precision() -> None:
    confirmed = confirmed_true = 0
    for note in benchmark_notes():
        text = normalize(note.text)
        for detector in DETECTORS:
            for candidate in detector.find(text):
                if judge(detector, text, candidate) is TextVerdict.CONFIRMED:
                    confirmed += 1
                    confirmed_true += (detector.id, candidate.value) in note.embedded
    precision = _share(confirmed_true, confirmed)
    print(f"free text confirmed P={precision:.3f} confirmed={confirmed}")
    assert precision >= 0.95
