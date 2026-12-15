import json
import random
from pathlib import Path
from typing import Any

import pytest

from kunye import synthetic
from kunye.limits import Limits
from kunye.models import ContainerKind, SkipCode, Truncation
from kunye.sources import FieldRef, SkipError
from kunye.sources.files._io import LocalBlob
from kunye.sources.files.json_ import JsonContainer, JsonlContainer, flatten
from kunye.sources.files.walk import FoundFile
from tests.sources.records import column, drain


def _json(path: Path, limits: Limits | None = None) -> JsonContainer:
    found = FoundFile(LocalBlob(path), path.name, ContainerKind.JSON, path.stat().st_size)
    return JsonContainer(found, limits or Limits())


def _jsonl(path: Path, limits: Limits | None = None) -> JsonlContainer:
    found = FoundFile(LocalBlob(path), path.name, ContainerKind.JSONL, path.stat().st_size)
    return JsonlContainer(found, limits or Limits())


def _dump(path: Path, document: object) -> Path:
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return path


def test_array_of_objects_flattens_to_paths(tmp_path: Path) -> None:
    rng = random.Random(5)
    document = [
        {
            "musteri": {"telefon": synthetic.mobile(rng), "etiketler": ["a", "b"]},
            "siparisler": [{"kargo_no": str(index)} for index in range(3)],
        }
        for _ in range(4)
    ]
    container = _json(_dump(tmp_path / "data.json", document))

    records, stats = drain(container)

    assert container.kind is ContainerKind.JSON
    assert container.name == "data.json"
    assert (stats.rows_read, stats.rows_sampled, stats.row_estimate) == (4, 4, 4)
    assert stats.truncated is None
    fields = {field for record in records for field, _ in record}
    assert fields == {
        FieldRef("$.musteri.telefon", "telefon"),
        FieldRef("$.musteri.etiketler[]", "etiketler"),
        FieldRef("$.siparisler[].kargo_no", "kargo_no"),
    }
    assert column(records, "$.musteri.etiketler[]") == ["a", "b"] * 4
    assert len(column(records, "$.siparisler[].kargo_no")) == 12


def test_keys_that_are_not_identifiers_are_quoted() -> None:
    pairs, cut = flatten(
        {"ad soyad": 1, "müşteri_adı": "x", "a.b": 2, "": 3, "_x9": 4}, max_depth=64
    )
    assert not cut
    assert [field for field, _ in pairs] == [
        FieldRef('$["ad soyad"]', "ad soyad"),
        FieldRef("$.müşteri_adı", "müşteri_adı"),
        FieldRef('$["a.b"]', "a.b"),
        FieldRef('$[""]', ""),
        FieldRef("$._x9", "_x9"),
    ]
    assert [cell for _, cell in pairs] == ["1", "x", "2", "3", "4"]


def test_digit_first_and_quote_keys_are_quoted() -> None:
    pairs, _ = flatten({"1a": 1, 'say "hi"': 2}, max_depth=64)
    assert [field.name for field, _ in pairs] == ['$["1a"]', '$["say \\"hi\\""]']


def test_top_level_object_is_one_record_and_scalars_are_values(tmp_path: Path) -> None:
    records, stats = drain(_json(_dump(tmp_path / "one.json", {"a": 1, "b": {"c": None}})))
    assert stats.rows_read == 1
    assert records == [[(FieldRef("$.a", "a"), "1"), (FieldRef("$.b.c", "c"), None)]]

    for value, expected in [(5, "5"), (True, "true"), (None, None), (2.5, "2.5"), ("x", "x")]:
        records, _ = drain(_json(_dump(tmp_path / "scalar.json", value)))
        assert records == [[(FieldRef("$", ""), expected)]]

    records, _ = drain(_json(_dump(tmp_path / "list.json", ["a", ["b", "c"]])))
    assert records == [
        [(FieldRef("$", ""), "a")],
        [(FieldRef("$[]", ""), "b"), (FieldRef("$[]", ""), "c")],
    ]


def test_json_cells_are_clipped(tmp_path: Path) -> None:
    path = _dump(tmp_path / "long.json", [{"not": "x" * 50}, {"not": "kısa"}])
    records, stats = drain(_json(path, Limits(max_cell_chars=10)))
    assert [len(cell or "") for cell in column(records, "$.not")] == [10, 4]
    assert stats.truncated is Truncation.MAX_CELL_CHARS


def test_json_utf8_bom_and_bad_bytes(tmp_path: Path) -> None:
    path = tmp_path / "bom.json"
    path.write_bytes(b'\xef\xbb\xbf[{"ad": "Ay\xfe"}]')
    records, _ = drain(_json(path))
    assert column(records, "$.ad") == ["Ay�"]


def test_jsonl_skips_bad_lines(tmp_path: Path) -> None:
    rng = random.Random(6)
    lines = [json.dumps({"eposta": synthetic.email(rng)}) for _ in range(10)]
    lines[3] = '{"eposta": "kırık'
    path = tmp_path / "events.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    container = _jsonl(path)

    records, stats = drain(container)

    assert container.kind is ContainerKind.JSONL
    assert container.name == "events.jsonl"
    assert len(records) == 9
    assert all(field == FieldRef("$.eposta", "eposta") for r in records for field, _ in r)
    assert (stats.rows_read, stats.rows_sampled) == (10, 9)
    assert stats.truncated is Truncation.PARSE_ERROR


def test_jsonl_limits(tmp_path: Path) -> None:
    path = tmp_path / "rows.ndjson"
    path.write_text("".join(f'{{"sira": {index}}}\n' for index in range(500)), encoding="utf-8")

    records, stats = drain(_jsonl(path), sample_size=50)
    assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (500, 50, None)
    assert column(records, "$.sira") == column(drain(_jsonl(path), 50)[0], "$.sira")

    _, stats = drain(_jsonl(path, Limits(max_rows_read=100)))
    assert (stats.rows_read, stats.truncated) == (100, Truncation.MAX_ROWS_READ)

    records, stats = drain(_jsonl(path, Limits(max_file_bytes=1000)))
    assert stats.truncated is Truncation.MAX_FILE_BYTES  # not the cut last line's parse error
    assert 0 < len(records) <= stats.rows_read < 500

    deep = tmp_path / "deep.jsonl"
    deep.write_text('{"a": 1}\n' + "[" * 100_000 + "]" * 100_000 + "\n", encoding="utf-8")
    records, stats = drain(_jsonl(deep))
    # Dropped where the parser refuses the line, an empty record where the stack allows
    # it (see test_deep_json).
    assert records[1:] in ([], [[]])
    assert stats.truncated is Truncation.MAX_JSON_DEPTH

    nested = tmp_path / "nested.jsonl"
    nested.write_text('{"a": 1}\n' + '{"a": ' * 70 + "1" + "}" * 70 + "\n", encoding="utf-8")
    records, stats = drain(_jsonl(nested))
    assert (records[1], stats.truncated) == ([], Truncation.MAX_JSON_DEPTH)


def test_json_sampling_picks_elements(tmp_path: Path) -> None:
    path = _dump(tmp_path / "big.json", [{"sira": index} for index in range(5000)])

    records, stats = drain(_json(path), sample_size=1000)

    assert (stats.rows_read, stats.rows_sampled, stats.row_estimate) == (5000, 1000, 5000)
    numbers = [int(cell or "") for cell in column(records, "$.sira")]
    assert numbers == sorted(set(numbers))
    assert numbers[-1] >= 4990
    assert column(drain(_json(path), 1000)[0], "$.sira") == column(records, "$.sira")

    _, stats = drain(_json(path, Limits(max_rows_read=100)))
    assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (
        100,
        100,
        Truncation.MAX_ROWS_READ,
    )


def _refuse_deep_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make json.loads refuse nested arrays as a parser out of stack does."""
    loads = json.loads

    def refusing(text: str, *args: Any, **kwargs: Any) -> Any:
        if text.lstrip().startswith("[["):
            raise RecursionError
        return loads(text, *args, **kwargs)

    monkeypatch.setattr(json, "loads", refusing)


def test_deep_json(tmp_path: Path) -> None:
    path = tmp_path / "bomb.json"
    path.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
    # Whether the parser refuses this depth depends on the interpreter's stack: Python
    # 3.14 measures the C stack, and Linux's 8 MiB main thread parses it. Either way the
    # scan goes on and nothing below max_json_depth is read.
    try:
        records, stats = drain(_json(path))
    except SkipError as error:
        assert error.code is SkipCode.TOO_DEEP
    else:
        assert (records, stats.truncated) == ([[]], Truncation.MAX_JSON_DEPTH)

    document: object = {"telefon": "x"}
    for _ in range(70):
        document = {"alt": document}
    records, stats = drain(_json(_dump(tmp_path / "nested.json", document)))
    assert records == [[]]
    assert stats.truncated is Truncation.MAX_JSON_DEPTH


def test_a_document_the_parser_refuses_is_too_deep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _refuse_deep_documents(monkeypatch)
    path = tmp_path / "bomb.json"
    path.write_text("[[]]", encoding="utf-8")
    with pytest.raises(SkipError) as caught:
        drain(_json(path))
    assert caught.value.code is SkipCode.TOO_DEEP


def test_a_line_the_parser_refuses_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _refuse_deep_documents(monkeypatch)
    path = tmp_path / "deep.jsonl"
    path.write_text('{"a": 1}\n[[]]\n', encoding="utf-8")
    records, stats = drain(_jsonl(path))
    assert (len(records), stats.truncated) == (1, Truncation.MAX_JSON_DEPTH)


def test_flatten_depth_limit() -> None:
    assert flatten({"a": {"b": {"c": 1}}}, max_depth=3) == (
        [(FieldRef("$.a.b.c", "c"), "1")],
        False,
    )
    assert flatten({"a": {"b": {"c": {"d": 1}}}, "e": 2}, max_depth=3) == (
        [(FieldRef("$.e", "e"), "2")],
        True,
    )


def test_json_larger_than_limit_is_skipped(tmp_path: Path) -> None:
    path = _dump(tmp_path / "big.json", [{"a": "x" * 10} for _ in range(50)])
    with pytest.raises(SkipError) as caught:
        drain(_json(path, Limits(max_file_bytes=100)))
    assert caught.value.code is SkipCode.TOO_LARGE
    assert caught.value.params == {"limit": "max_file_bytes"}


def test_json_that_grew_after_the_walk_is_skipped(tmp_path: Path) -> None:
    path = _dump(tmp_path / "grew.json", [{"a": "x" * 10} for _ in range(50)])
    container = JsonContainer(
        FoundFile(LocalBlob(path), path.name, ContainerKind.JSON, 10), Limits(max_file_bytes=100)
    )
    with pytest.raises(SkipError) as caught:
        drain(container)
    assert caught.value.code is SkipCode.TOO_LARGE


def test_broken_json_propagates_its_error(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text('[{"a": ', encoding="utf-8")
    with pytest.raises(ValueError):
        drain(_json(path))


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("empty.json", b""),
        ("spaces.json", b" \r\n\t"),
        ("bom.json", b"\xef\xbb\xbf"),
        ("list.json", b"[]"),
        ("object.json", b"{}"),
        ("empty.jsonl", b""),
        ("blank.jsonl", b"\n\n"),
    ],
)
def test_degenerate_json_files(tmp_path: Path, name: str, content: bytes) -> None:
    path = tmp_path / name
    path.write_bytes(content)
    container = _json(path) if name.endswith(".json") else _jsonl(path)
    records, stats = drain(container)
    assert records == []
    assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (0, 0, None)


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be", "utf-32-le"])
def test_json_with_a_unicode_byte_order_mark(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "kayit.json"
    path.write_bytes('\ufeff[{"şehir": "İzmir"}]'.encode(encoding))
    records, _ = drain(_json(path))
    assert column(records, "$.şehir") == ["İzmir"]
    lines = tmp_path / "olay.jsonl"
    lines.write_bytes('\ufeff{"şehir": "İzmir"}\n{"şehir": "Van"}\n'.encode(encoding))
    records, _ = drain(_jsonl(lines))
    assert column(records, "$.şehir") == ["İzmir", "Van"]


def test_json_lines_saved_as_json_are_read_as_lines(tmp_path: Path) -> None:
    # mongoexport and BigQuery write one object per line into a ".json" file.
    path = tmp_path / "export.json"
    path.write_text('{"ad": "Ali"}\n{"ad": "Ayşe"}\n{"ad": "Can"}\n', encoding="utf-8")
    records, stats = drain(_json(path))
    assert column(records, "$.ad") == ["Ali", "Ayşe", "Can"]
    assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (3, 3, None)


def test_object_wrapping_one_array_is_read_like_the_array(tmp_path: Path) -> None:
    path = _dump(tmp_path / "sarili.json", {"data": [{"n": index} for index in range(100)]})
    records, stats = drain(_json(path), sample_size=10)
    assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (100, 10, None)
    assert {field.name for record in records for field, _ in record} == {"$.data[].n"}
    assert {field.hint for record in records for field, _ in record} == {"n"}
    scalars = _dump(tmp_path / "liste.json", {"telefonlar": ["a", "b", "c"]})
    records, stats = drain(_json(scalars))
    assert [(field.name, field.hint) for record in records for field, _ in record] == [
        ("$.telefonlar[]", "telefonlar")
    ] * 3
    assert stats.rows_read == 3


def test_object_with_an_array_beside_other_members_stays_one_record(tmp_path: Path) -> None:
    path = _dump(tmp_path / "api.json", {"sayfa": 1, "data": [{"n": 1}, {"n": 2}]})
    records, stats = drain(_json(path))
    assert stats.rows_read == 1
    assert column(records, "$.data[].n") == ["1", "2"]
