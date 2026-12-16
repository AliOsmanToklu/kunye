import re
from collections.abc import Iterator

from kunye.detectors import Candidate, DataType, Detector, Strength, Validity, whole_value
from kunye.detectors._base import spans_whole
from kunye.kvkk import VerbisCategory


def _find_x_runs(text: str) -> Iterator[Candidate]:
    for match in re.finditer("x+", text):
        yield Candidate(match.start(), match.end(), match.group())


FAKE = Detector(
    id=DataType.TCKN,
    category=VerbisCategory.KIMLIK,
    strength=Strength.STRUCTURE,
    chance_pass=None,
    find=_find_x_runs,
    validate=lambda value: Validity.VALID,
    mask=lambda value: "*" * len(value),
    name_hints=(),
    context_words=(),
)


def test_whole_value_accepts_exact_cell_with_surrounding_space() -> None:
    assert whole_value(FAKE, "  xxx ") == Candidate(2, 5, "xxx")


def test_whole_value_rejects_partial_or_multiple() -> None:
    assert whole_value(FAKE, "a xxx") is None
    assert whole_value(FAKE, "xx xx") is None
    assert whole_value(FAKE, "   ") is None


def test_label_comes_from_the_catalog() -> None:
    assert FAKE.label == "T.C. Kimlik Numarası (YKN dahil)"
    assert {data_type.value for data_type in DataType} == {
        "tckn",
        "iban",
        "phone",
        "email",
        "plate",
        "card",
        "special",  # a field name, not a detector (kunye.detectors.special)
    }


def test_candidate_repr_does_not_show_the_value() -> None:
    # A candidate that ends up in a log line or a traceback must not carry the value.
    value = "x" * 7 + "secretvalue"
    candidate = Candidate(0, len(value), value)
    assert "secretvalue" not in repr(candidate)
    assert candidate.value == value


def test_spans_whole_reads_a_list_already_found() -> None:
    assert spans_whole([Candidate(1, 4, "xxx")], " xxx  ") == Candidate(1, 4, "xxx")
    assert spans_whole([Candidate(0, 3, "xxx")], "xxx y") is None
    assert spans_whole([Candidate(0, 2, "xx"), Candidate(3, 5, "xx")], "xx xx") is None
    assert spans_whole([], "abc") is None
    assert spans_whole([Candidate(0, 0, "")], "") is None
