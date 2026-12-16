import random
import time
from pathlib import Path

import pytest

from kunye import synthetic
from kunye.limits import Limits
from kunye.models import ContainerKind, Truncation
from kunye.sources.files._io import LocalBlob
from kunye.sources.files.csv_ import CsvContainer
from kunye.sources.files.text import TextContainer
from kunye.sources.files.walk import FoundFile, file_kind
from tests.sources.records import column, drain


def _found(path: Path) -> FoundFile:
    kind = file_kind(path.name)
    assert kind is not None
    return FoundFile(LocalBlob(path), path.name, kind, path.stat().st_size)


def _csv(path: Path, limits: Limits | None = None) -> CsvContainer:
    return CsvContainer(_found(path), limits or Limits())


def _write_lines(path: Path, lines: list[str], newline: str = "\n") -> Path:
    path.write_text(newline.join(lines) + newline, encoding="utf-8", newline="")
    return path


def _names(records: list) -> list[str]:  # type: ignore[type-arg]
    return [field.name for field, _ in records[0]]


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_csv_delimiters_are_sniffed(tmp_path: Path, delimiter: str) -> None:
    rng = random.Random(1)
    lines = [delimiter.join(["Ad", "E-posta", "Şehir"])]
    lines += [delimiter.join([f"Kişi {i}", synthetic.email(rng), "Ankara"]) for i in range(20)]
    container = _csv(_write_lines(tmp_path / "people.csv", lines))

    records, stats = drain(container)

    assert container.kind is ContainerKind.CSV
    assert container.name == "people.csv"
    assert _names(records) == ["Ad", "E-posta", "Şehir"]
    assert all(len(record) == 3 for record in records)
    assert (stats.rows_read, stats.rows_sampled, stats.row_estimate) == (20, 20, 20)
    assert stats.truncated is None


def test_tsv_is_always_tab_separated(tmp_path: Path) -> None:
    lines = ["Ad\tNot", "Ayşe\tbir, iki; üç", "Mehmet\tdört, beş; altı"]
    records, _ = drain(_csv(_write_lines(tmp_path / "notes.tsv", lines)))
    assert _names(records) == ["Ad", "Not"]
    assert len(column(records, "Not")) == 2


def test_csv_turkish_excel_export(tmp_path: Path) -> None:
    rng = random.Random(2)
    tckns = [synthetic.tckn(rng) for _ in range(30)]
    lines = ["Müşteri Adı;TC Kimlik No;Telefon;Telefon;;"]
    for index, number in enumerate(tckns):
        name = f'"Ayşe Çağlar {index}\nİkinci satır"' if index == 3 else f"Ayşe Çağlar {index}"
        phone = synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced")
        lines.append(f"{name};{number};{phone};;;")
    path = tmp_path / "müşteriler.csv"
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("cp1254"))

    records, stats = drain(_csv(path))

    assert _names(records) == [
        "Müşteri Adı",
        "TC Kimlik No",
        "Telefon",
        "Telefon (2)",
        "Sütun 5",
        "Sütun 6",
    ]
    hints = [field.hint for field, _ in records[0]]
    assert hints == ["Müşteri Adı", "TC Kimlik No", "Telefon", "Telefon", "", ""]
    assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (30, 30, None)
    assert set(column(records, "TC Kimlik No")) == set(tckns)
    assert sum("\n" in (cell or "") for cell in column(records, "Müşteri Adı")) == 1
    assert len([cell for cell in column(records, "Telefon") if cell]) == 30
    assert column(records, "Telefon (2)") == [None] * 30
    assert column(records, "Sütun 6") == [None] * 30


def test_csv_without_header_gets_generic_names(tmp_path: Path) -> None:
    rng = random.Random(3)
    lines = [f"{synthetic.tckn(rng)},{synthetic.email(rng)}" for _ in range(10)]
    records, stats = drain(_csv(_write_lines(tmp_path / "raw.csv", lines)))
    assert _names(records) == ["Sütun 1", "Sütun 2"]
    assert all(field.hint == "" for field, _ in records[0])
    assert stats.rows_read == 10


def test_csv_rows_wider_or_narrower_than_the_header(tmp_path: Path) -> None:
    lines = ["Ad,Şehir", "Ayşe", "Mehmet,Ankara,fazla", "Can,İzmir"]
    records, stats = drain(_csv(_write_lines(tmp_path / "ragged.csv", lines)))
    assert stats.rows_read == 3
    assert [len(record) for record in records] == [2, 3, 3]
    assert [field.name for field, _ in records[1]] == ["Ad", "Şehir", "Sütun 3"]
    assert column(records, "Şehir")[0] is None


def test_csv_sampling_is_deterministic(tmp_path: Path) -> None:
    lines = ["Sıra,Ad"] + [f"{index},Kişi" for index in range(5000)]
    container = _csv(_write_lines(tmp_path / "big.csv", lines))

    first, stats = drain(container, sample_size=1000)
    second, _ = drain(container, sample_size=1000)

    assert (stats.rows_read, stats.rows_sampled, stats.row_estimate) == (5000, 1000, 5000)
    rows = column(first, "Sıra")
    assert rows == column(second, "Sıra")
    numbers = [int(row or "") for row in rows]
    assert numbers == sorted(set(numbers))
    assert numbers[-1] >= 4990


def test_csv_limits(tmp_path: Path) -> None:
    lines = ["Sıra,Ad"] + [f"{index},Kişi" for index in range(500)]
    path = _write_lines(tmp_path / "rows.csv", lines)

    _, stats = drain(_csv(path, Limits(max_rows_read=100)))
    assert (stats.rows_read, stats.truncated) == (100, Truncation.MAX_ROWS_READ)

    _, stats = drain(_csv(path, Limits(max_rows_read=500)))
    assert (stats.rows_read, stats.truncated) == (500, None)

    _, stats = drain(_csv(path, Limits(max_file_bytes=1000)))
    assert stats.truncated is Truncation.MAX_FILE_BYTES
    assert 0 < stats.rows_read < 500

    wide = _write_lines(tmp_path / "wide.csv", ["Ad,Not", "Ayşe," + "x" * 50_000, "Can,kısa"])
    records, stats = drain(_csv(wide))
    assert [len(cell or "") for cell in column(records, "Not")] == [10_000, 4]
    assert stats.truncated is Truncation.MAX_CELL_CHARS


def test_csv_field_beyond_parser_limit_stops_at_that_row(tmp_path: Path) -> None:
    lines = ["Ad,Not"] + [f"Kişi {index},kısa" for index in range(1, 5)]
    lines += ["Kişi 5," + "x" * 200_000, "Kişi 6,kısa"]
    records, stats = drain(_csv(_write_lines(tmp_path / "huge.csv", lines)))
    assert column(records, "Ad") == ["Kişi 1", "Kişi 2", "Kişi 3", "Kişi 4"]
    assert (stats.rows_read, stats.rows_sampled) == (4, 4)
    assert stats.truncated is Truncation.PARSE_ERROR


def test_csv_parse_error_in_the_first_row(tmp_path: Path) -> None:
    records, stats = drain(_csv(_write_lines(tmp_path / "bad.csv", ["x" * 200_000])))
    assert records == []
    assert (stats.rows_read, stats.truncated) == (0, Truncation.PARSE_ERROR)


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("empty.csv", b""),
        ("bom.csv", b"\xef\xbb\xbf"),
        ("header.csv", b"Ad;Soyad\r\n"),
        ("blank.csv", b"\n\n\n"),
        ("separators.csv", b";;;\r\n;;;\r\n"),
        ("empty.txt", b""),
        ("bom.txt", b"\xef\xbb\xbf"),
        ("blank.txt", b"\n\n\n"),
        ("spaces.log", b"  \r\n\t\r\n"),
    ],
)
def test_degenerate_csv_and_text_files(tmp_path: Path, name: str, content: bytes) -> None:
    path = tmp_path / name
    path.write_bytes(content)
    found = _found(path)
    container = (
        CsvContainer(found, Limits())
        if found.kind is ContainerKind.CSV
        else TextContainer(found, Limits())
    )
    records, stats = drain(container)
    assert records == []
    assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (0, 0, None)


def test_csv_error_in_the_second_pass_marks_parse_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A file that grows a too-long field between the two passes.
    lines = ["Ad,Not", "Kişi 1,kısa", "Kişi 2," + "x" * 200_000]
    container = _csv(_write_lines(tmp_path / "changed.csv", lines))
    monkeypatch.setattr(container, "_count", lambda opener, encoding, delimiter: (True, 2, None))
    records, stats = drain(container)
    assert column(records, "Ad") == ["Kişi 1"]
    assert (stats.rows_sampled, stats.truncated) == (1, Truncation.PARSE_ERROR)


def test_utf16_csv_is_read(tmp_path: Path) -> None:
    path = tmp_path / "liste.csv"
    path.write_bytes("\ufeffAd;Şehir\r\nAyşe;İzmir\r\n".encode("utf-16-le"))
    records, _ = drain(_csv(path))
    assert _names(records) == ["Ad", "Şehir"]
    assert column(records, "Şehir") == ["İzmir"]


def test_semicolons_win_over_decimal_commas(tmp_path: Path) -> None:
    # csv.Sniffer picks "," when both split every row evenly; Turkish exports use ";".
    lines = [f"Kişi {index};{index},5;Ankara" for index in range(20)]
    records, _ = drain(_csv(_write_lines(tmp_path / "olcum.csv", lines)))
    assert all(len(record) == 3 for record in records)
    assert column(records, "Sütun 2")[:2] == ["0,5", "1,5"]


def test_semicolons_with_a_quoted_comma_column(tmp_path: Path) -> None:
    lines = ["Ad;Not;Şehir"] + [f'Kişi {index};"bir, iki";Van' for index in range(20)]
    records, _ = drain(_csv(_write_lines(tmp_path / "notlar.csv", lines)))
    assert _names(records) == ["Ad", "Not", "Şehir"]
    assert column(records, "Not")[0] == "bir, iki"


def test_delimiter_detection_is_fast_on_hostile_input(tmp_path: Path) -> None:
    # csv.Sniffer's quote regex takes seconds on this 64 KiB pattern.
    path = tmp_path / "kotu.csv"
    path.write_text(';"a' * 21_845, encoding="utf-8")
    started = time.perf_counter()
    drain(_csv(path))
    assert time.perf_counter() - started < 3.0


def test_carriage_return_line_ends_keep_their_delimiter(tmp_path: Path) -> None:
    lines = ["Ad;Not;Şehir"] + [f"Kişi {index};bir, iki;Van" for index in range(20)]
    records, _ = drain(_csv(_write_lines(tmp_path / "mac.csv", lines, newline="\r")))
    assert _names(records) == ["Ad", "Not", "Şehir"]
    assert len(records) == 20


def test_rows_wider_than_max_fields_are_cut(tmp_path: Path) -> None:
    header = ";".join(f"a{index}" for index in range(50))
    rows = [";".join("x" for _ in range(50)) for _ in range(3)]
    records, stats = drain(
        _csv(_write_lines(tmp_path / "genis.csv", [header, *rows]), Limits(max_fields=5))
    )
    assert {len(record) for record in records} == {5}
    assert _names(records) == ["a0", "a1", "a2", "a3", "a4"]
    assert stats.truncated is Truncation.MAX_FIELDS
    headerless = [";".join("1" for _ in range(5000)) for _ in range(2)]
    path = _write_lines(tmp_path / "basliksiz.csv", headerless)
    records, stats = drain(_csv(path, Limits(max_fields=10)))
    assert {len(record) for record in records} == {10}
    assert stats.truncated is Truncation.MAX_FIELDS


def test_a_line_too_long_for_the_limits_stops_the_read(tmp_path: Path) -> None:
    # max_fields cells of max_cell_chars each, plus separators: 2 * (10 + 1) characters.
    lines = ["a;b", "x;y", "z" * 100, "u;v"]
    records, stats = drain(
        _csv(_write_lines(tmp_path / "uzun.csv", lines), Limits(max_fields=2, max_cell_chars=10))
    )
    assert (stats.rows_read, stats.truncated) == (1, Truncation.PARSE_ERROR)
    assert column(records, "a") == ["x"]
