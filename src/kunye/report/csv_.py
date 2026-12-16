"""The inventory as CSV that Turkish Excel opens directly (design §9.2): ``;`` between
cells, a UTF-8 byte order mark, CRLF line ends, plain integers and ``dd.mm.yyyy`` dates."""

from __future__ import annotations

import csv
import io
from datetime import date

from kunye.models import Confidence, ScanReport
from kunye.report._display import defuse
from kunye.report.inventory import Cell, inventory_table

_BOM = "﻿"


def _text(cell: Cell) -> str:
    if isinstance(cell, date):
        return cell.strftime("%d.%m.%Y")
    return str(cell) if isinstance(cell, int) else defuse(cell)


def render_csv(report: ScanReport, minimum: Confidence = Confidence.MEDIUM) -> str:
    header, rows = inventory_table(report, minimum)
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows([_text(cell) for cell in row] for row in rows)
    return _BOM + output.getvalue()
