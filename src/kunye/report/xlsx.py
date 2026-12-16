"""The inventory as an XLSX workbook (design §9.2); openpyxl comes with the ``xlsx``
extra. Text cells are inline strings, which a spreadsheet never evaluates."""

from __future__ import annotations

import io
from datetime import date

from kunye.i18n import t
from kunye.models import Confidence, ScanReport
from kunye.report.inventory import Cell, inventory_table

_WIDTHS = 24
_DATE_FORMAT = "DD.MM.YYYY"


def render_xlsx(report: ScanReport, minimum: Confidence = Confidence.MEDIUM) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    header, rows = inventory_table(report, minimum)
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(t("inventory.sheet"))
    # A write-only sheet writes its view and columns with the first row.
    sheet.freeze_panes = "A2"
    for column in range(1, len(header) + 1):
        sheet.column_dimensions[get_column_letter(column)].width = _WIDTHS

    def cell(value: Cell, *, bold: bool = False) -> object:
        if value == "":
            return None
        written = WriteOnlyCell(sheet)
        written.value = value
        if isinstance(value, str):
            written.data_type = "s"  # "=…" stays text, not a formula
        elif isinstance(value, date):
            written.number_format = _DATE_FORMAT
        if bold:
            written.font = Font(bold=True)
        return written

    sheet.append([cell(name, bold=True) for name in header])
    for row in rows:
        sheet.append([cell(value) for value in row])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()
