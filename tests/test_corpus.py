from collections import Counter

from kunye.corpus import LabelledColumn, benchmark_columns, benchmark_notes
from kunye.detectors import DETECTORS, DataType, Validity, whole_value
from kunye.detectors._text import normalize


def _valid_share(column: LabelledColumn, data_type: DataType) -> float:
    detector = next(item for item in DETECTORS if item.id is data_type)
    filled = [value for value in column.values if value is not None and value.strip()]
    valid = 0
    for value in filled:
        whole = whole_value(detector, normalize(value))
        valid += whole is not None and detector.validate(whole.value) is Validity.VALID
    return valid / len(filled) if filled else 0.0


def test_corpus_shape() -> None:
    columns = benchmark_columns()
    groups = Counter(column.group for column in columns)
    assert groups["positive"] == 108
    assert groups["decoy"] >= 50
    assert groups["free_text"] == 15
    positives = [column for column in columns if column.group == "positive"]
    per_type = Counter(next(iter(column.truth)) for column in positives)
    assert per_type == dict.fromkeys(set(DataType) - {DataType.SPECIAL}, 18)
    assert {len(column.values) for column in positives} == {20, 1000}
    decoys = [column for column in columns if column.group == "decoy"]
    assert {len(column.values) for column in decoys} == {20, 1000}
    assert all(column.truth == frozenset() for column in columns if column.group == "decoy")
    assert all(
        column.name == "notlar" and len(column.values) == 30
        for column in columns
        if column.group == "free_text"
    )
    notes = benchmark_notes()
    assert len(notes) == 15 * 30
    texts = [value for column in columns if column.group == "free_text" for value in column.values]
    assert [note.text for note in notes] == texts


def test_corpus_is_deterministic() -> None:
    assert benchmark_columns(7) == benchmark_columns(7)
    assert benchmark_notes(7) == benchmark_notes(7)
    assert benchmark_columns(7) != benchmark_columns(8)


def test_column_repr_holds_no_values() -> None:
    column = benchmark_columns()[0]
    note = benchmark_notes()[0]
    assert "values" not in repr(column)
    assert note.text not in repr(note)


def test_positive_columns_hold_at_least_half_valid_values() -> None:
    for index, column in enumerate(benchmark_columns()):
        if column.group == "positive":
            [data_type] = column.truth
            assert _valid_share(column, data_type) >= 0.5, index


def test_positive_noise_levels_are_exact() -> None:
    sizes = Counter()  # type: ignore[var-annotated]
    for column in benchmark_columns():
        if column.group == "positive" and len(column.values) == 1000:
            sizes[sum(value is None for value in column.values)] += 1
    assert sizes == {0: 18, 150: 18, 400: 18}


def test_decoy_columns_are_not_mostly_valid() -> None:
    for index, column in enumerate(benchmark_columns()):
        if column.group == "decoy":
            for data_type in (d.id for d in DETECTORS):
                assert _valid_share(column, data_type) < 0.5, (index, data_type.value)


def test_free_text_notes_embed_canonical_values() -> None:
    notes = benchmark_notes()
    embedded = [note for note in notes if note.embedded]
    assert len(embedded) == 12 * 30
    assert len(notes) - len(embedded) == 3 * 30
    for index, note in enumerate(embedded):
        [(data_type, value)] = note.embedded
        detector = next(item for item in DETECTORS if item.id is data_type)
        found = {candidate.value for candidate in detector.find(normalize(note.text))}
        assert value in found, index
