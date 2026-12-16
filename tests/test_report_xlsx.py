import io
import zipfile
from datetime import date, datetime

from openpyxl import load_workbook

from kunye.report.inventory import inventory_table
from kunye.report.xlsx import render_xlsx
from tests.test_inventory import noon_report
from tests.test_report_csv import named


def _values(data: bytes) -> list[list[object]]:
    workbook = load_workbook(io.BytesIO(data))
    assert workbook.sheetnames == ["Envanter"]
    sheet = workbook["Envanter"]
    return [["" if cell.value is None else cell.value for cell in row] for row in sheet.rows]


def test_xlsx_holds_the_inventory_table() -> None:
    report = noon_report()
    header, rows = inventory_table(report)
    read = _values(render_xlsx(report))
    assert read[0] == header
    assert [row[:-1] for row in read[1:]] == [row[:-1] for row in rows]


def test_xlsx_date_is_a_date_cell() -> None:
    data = render_xlsx(noon_report())
    sheet = load_workbook(io.BytesIO(data))["Envanter"]
    cell = sheet.cell(row=2, column=19)
    assert isinstance(cell.value, datetime)
    assert cell.value.date() == date(2026, 12, 13)
    assert cell.number_format == "DD.MM.YYYY"
    assert sheet.freeze_panes == "A2"


def test_xlsx_never_holds_a_formula() -> None:
    names = ['=HYPERLINK("x")', "+1", "-1", "@SUM(A1)", "＝1", "#N/A"]
    data = render_xlsx(named(names))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "<f>" not in xml
    assert "<f " not in xml
    sheet = load_workbook(io.BytesIO(data))["Envanter"]
    assert all(
        cell.data_type == "s" for row in sheet.rows for cell in row if isinstance(cell.value, str)
    )
    assert [row[14] for row in _values(data)[1:]][::2] == names  # kept as typed, no prefix


def test_xlsx_opens_when_a_name_holds_characters_xml_refuses() -> None:
    read = _values(render_xlsx(named(["a\x00b", "c￿d￾e"])))
    assert [row[14] for row in read[1:]][::2] == ["a�b", "c�d�e"]
