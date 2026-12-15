import datetime
import random
import sys
import time
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path

import openpyxl
import openpyxl.xml
import pytest
from openpyxl.chart import BarChart, Reference

from kunye import synthetic
from kunye.limits import Limits
from kunye.models import ContainerKind, SkipCode, Skipped, Truncation
from kunye.sources.files._io import LocalBlob
from kunye.sources.files.walk import FoundFile
from kunye.sources.files.xlsx import XlsxSheet, xlsx_sheets
from tests.sources.records import column, drain

_BILLION_LAUGHS = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [
 <!ENTITY lol "lol">
 <!ENTITY lol1 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
 <!ENTITY lol2 "&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;">
 <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
 <!ENTITY lol4 "&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;">
 <!ENTITY lol5 "&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;">
 <!ENTITY lol6 "&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;">
 <!ENTITY lol7 "&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;">
 <!ENTITY lol8 "&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;">
 <!ENTITY lol9 "&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;">
]>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>&lol9;</t></is></c></row></sheetData>
</worksheet>"""


def _book(path: Path, sheets: Mapping[str, Sequence[Sequence[object]]]) -> Path:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)  # type: ignore[arg-type]
    for title, rows in sheets.items():
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    workbook.save(path)
    return path


def _found(path: Path) -> FoundFile:
    return FoundFile(LocalBlob(path), path.name, ContainerKind.XLSX_SHEET, path.stat().st_size)


def _sheets(path: Path, limits: Limits | None = None) -> list[XlsxSheet | Skipped]:
    return list(xlsx_sheets(_found(path), limits or Limits()))


def _only(path: Path, limits: Limits | None = None) -> XlsxSheet:
    [sheet] = _sheets(path, limits)
    assert isinstance(sheet, XlsxSheet)
    return sheet


def test_openpyxl_uses_defusedxml() -> None:
    assert openpyxl.xml.DEFUSEDXML is True


def test_each_sheet_is_a_container(tmp_path: Path) -> None:
    rng = random.Random(8)
    path = _book(
        tmp_path / "a.xlsx",
        {
            "Müşteriler": [["Ad", "E-posta"], ["Ayşe", synthetic.email(rng)]],
            "Notlar": [["Not"], ["ilk"], ["ikinci"]],
        },
    )
    sheets = _sheets(path)

    assert all(isinstance(s, XlsxSheet) and s.kind is ContainerKind.XLSX_SHEET for s in sheets)
    names = [sheet.name for sheet in sheets if isinstance(sheet, XlsxSheet)]
    assert names == ["a.xlsx › Müşteriler", "a.xlsx › Notlar"]
    first = sheets[0]
    assert isinstance(first, XlsxSheet)
    records, stats = drain(first)
    assert [field.name for field, _ in records[0]] == ["Ad", "E-posta"]
    assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (1, 1, None)
    second = sheets[1]
    assert isinstance(second, XlsxSheet)
    assert column(drain(second)[0], "Not") == ["ilk", "ikinci"]


def test_numeric_cells_become_text(tmp_path: Path) -> None:
    rng = random.Random(9)
    phone = int(synthetic.mobile(rng))
    tckn = int(synthetic.tckn(rng))
    header = ["Telefon", "TC", "Ondalık", "Tarih", "Bayrak", "Kesir", "Boş"]
    row = [phone, tckn, float(phone), datetime.date(2024, 1, 2), True, 2.5, None]
    path = _book(tmp_path / "numbers.xlsx", {"Sayfa": [header, row]})

    [record], _ = drain(_only(path))
    cells = dict((field.name, cell) for field, cell in record)

    assert cells["Telefon"] == str(phone)
    assert cells["TC"] == str(tckn)
    assert cells["Ondalık"] == str(phone)  # no ".0"
    assert (cells["Tarih"] or "").startswith("2024-01-02")
    assert cells["Bayrak"] == "true"
    assert cells["Kesir"] == "2.5"
    assert cells["Boş"] is None


def test_header_and_sampling(tmp_path: Path) -> None:
    rows: list[Sequence[object]] = [["Sıra", "Ad"]]
    rows += [[index, "Kişi"] for index in range(3000)]
    sheet = _only(_book(tmp_path / "big.xlsx", {"Sayfa": rows}))

    records, stats = drain(sheet, sample_size=500)

    assert (stats.rows_read, stats.rows_sampled, stats.row_estimate) == (3000, 500, 3000)
    numbers = [int(cell or "") for cell in column(records, "Sıra")]
    assert numbers == sorted(set(numbers))
    assert numbers[-1] >= 2990
    assert column(drain(sheet, 500)[0], "Sıra") == column(records, "Sıra")

    limited = _only(_book(tmp_path / "rows.xlsx", {"S": rows}), Limits(max_rows_read=100))
    _, stats = drain(limited)
    assert (stats.rows_read, stats.truncated) == (100, Truncation.MAX_ROWS_READ)


def test_sheet_without_header_blank_rows_and_long_cells(tmp_path: Path) -> None:
    rng = random.Random(10)
    rows: list[Sequence[object]] = [
        [synthetic.email(rng), "kısa"],
        [None, None],
        ["  ", None],
        [synthetic.email(rng), "x" * 50, "   "],  # a blank cell at the end adds no field
    ]
    sheet = _only(_book(tmp_path / "raw.xlsx", {"Sayfa": rows}), Limits(max_cell_chars=10))
    records, stats = drain(sheet)
    assert [[field.name for field, _ in record] for record in records] == [
        ["Sütun 1", "Sütun 2"]
    ] * 2
    assert [len(cell or "") for cell in column(records, "Sütun 2")] == [4, 10]
    assert (stats.rows_read, stats.truncated) == (2, Truncation.MAX_CELL_CHARS)


def test_empty_sheet(tmp_path: Path) -> None:
    path = _book(tmp_path / "empty.xlsx", {"Boş": [], "Başlık": [["Ad", "Soyad"]]})
    for sheet in _sheets(path):
        assert isinstance(sheet, XlsxSheet)
        records, stats = drain(sheet)
        assert records == []
        assert (stats.rows_read, stats.rows_sampled, stats.truncated) == (0, 0, None)


def test_guarded_files_are_skipped(tmp_path: Path) -> None:
    fake = tmp_path / "fake.xlsx"
    fake.write_bytes(b"not a zip")
    assert _sheets(fake) == [Skipped("fake.xlsx", SkipCode.NOT_XLSX, {})]

    book = _book(tmp_path / "book.xlsx", {"Sayfa": [["Ad"], ["Ayşe"]]})
    assert _sheets(book, Limits(max_zip_members=2)) == [
        Skipped("book.xlsx", SkipCode.ZIP_LIMITS, {"limit": "max_zip_members"})
    ]

    broken = tmp_path / "broken.xlsx"
    with zipfile.ZipFile(broken, "w") as archive:
        archive.writestr("[Content_Types].xml", b"<not-closed")
    [skipped] = _sheets(broken)
    assert isinstance(skipped, Skipped)
    assert skipped.code is SkipCode.READ_ERROR
    assert set(skipped.params) == {"error"}


def test_missing_file_is_skipped_with_its_code(tmp_path: Path) -> None:
    path = _book(tmp_path / "gone.xlsx", {"Sayfa": [["Ad"]]})
    found = _found(path)
    path.unlink()
    assert list(xlsx_sheets(found, Limits())) == [Skipped("gone.xlsx", SkipCode.NOT_FOUND, {})]


def test_entity_bomb_fails_fast(tmp_path: Path) -> None:
    good = _book(tmp_path / "good.xlsx", {"Sayfa": [["Ad"], ["Ayşe"]]})
    bomb = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(good) as source, zipfile.ZipFile(bomb, "w") as target:
        for info in source.infolist():
            data = source.read(info)
            if info.filename == "xl/worksheets/sheet1.xml":
                data = _BILLION_LAUGHS
            target.writestr(info, data)

    started = time.monotonic()
    # Loading reads each sheet's dimension, so the DTD is refused before any row:
    # defusedxml raises EntitiesForbidden, which openpyxl wraps in a ValueError.
    assert _sheets(bomb) == [Skipped("bomb.xlsx", SkipCode.READ_ERROR, {"error": "ValueError"})]
    assert time.monotonic() - started < 5


def test_missing_openpyxl_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _book(tmp_path / "a.xlsx", {"Sayfa": [["Ad"]]})
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    assert _sheets(path) == [Skipped("a.xlsx", SkipCode.MISSING_EXTRA, {"extra": "xlsx"})]


def test_openpyxl_without_defusedxml_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _book(tmp_path / "a.xlsx", {"Sayfa": [["Ad"]]})
    monkeypatch.setattr(openpyxl.xml, "DEFUSEDXML", False)
    assert _sheets(path) == [Skipped("a.xlsx", SkipCode.MISSING_EXTRA, {"extra": "xlsx"})]


def test_chart_sheets_are_not_containers(tmp_path: Path) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Veri"
    sheet.append(["Ad", "Yaş"])
    sheet.append(["Ali", 30])
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=2), titles_from_data=True)
    workbook.create_chartsheet("Grafik").add_chart(chart)
    path = tmp_path / "kitap.xlsx"
    workbook.save(path)
    found = FoundFile(LocalBlob(path), "kitap.xlsx", ContainerKind.XLSX_SHEET, path.stat().st_size)
    sheets = list(xlsx_sheets(found, Limits()))
    assert all(isinstance(item, XlsxSheet) for item in sheets)
    assert [item.name for item in sheets if isinstance(item, XlsxSheet)] == ["kitap.xlsx › Veri"]


def test_sheet_wider_than_max_fields_is_cut(tmp_path: Path) -> None:
    rows: list[list[object]] = [[f"a{index}" for index in range(10)], list(range(10))]
    path = _book(tmp_path / "genis.xlsx", {"Veri": rows})
    records, stats = drain(_only(path, Limits(max_fields=3)))
    assert [field.name for field, _ in records[0]] == ["a0", "a1", "a2"]
    assert stats.truncated is Truncation.MAX_FIELDS
