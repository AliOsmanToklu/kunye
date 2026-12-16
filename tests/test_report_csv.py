import csv
import dataclasses
import io

from kunye.models import ScanReport
from kunye.report.csv_ import render_csv
from kunye.report.inventory import inventory_table
from tests.test_inventory import noon_report


def _rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text.removeprefix("﻿"), newline=""), delimiter=";"))


def named(names: list[str]) -> ScanReport:
    """One container per name, each holding the sample report's first detection."""
    report = noon_report()
    files = report.sources[0]
    first = files.containers[0]
    containers = tuple(dataclasses.replace(first, name=name) for name in names)
    files = dataclasses.replace(files, containers=containers)
    return dataclasses.replace(report, sources=(files,))


def test_csv_is_bom_semicolon_crlf_and_plain_integers() -> None:
    text = render_csv(noon_report())
    assert text.startswith("﻿Departman;Faaliyet;Veri Kategorisi;")
    assert text.endswith("\r\n")
    assert text.count("\r\n") == 3  # the header and two detections
    assert "\n" not in text.replace("\r\n", "")
    assert ";41230;" in text
    assert text.splitlines()[1].endswith(";13.12.2026")


def test_csv_reads_back_with_the_csv_module() -> None:
    report = named(['a;b "c"', "d\ne"])
    header, rows = inventory_table(report)
    read = _rows(render_csv(report))
    assert read[0] == header
    assert len(read) == 1 + len(rows)
    assert [row[14] for row in read[1:]] == ['a;b "c"', 'a;b "c"', "d�e", "d�e"]


def test_csv_injection_is_defused() -> None:
    names = ['=HYPERLINK("x")', "+1", "-1", "@SUM(A1)", "＝1", "＋1", "－1", "＠1"]
    read = _rows(render_csv(named([*names, "\t=1", "a=1"])))
    cells = [row[14] for row in read[1:]][::2]  # two detections per container
    assert cells == ["'" + name for name in names] + ["�=1", "a=1"]
    for row in read:
        assert not any(cell[:1] in tuple("=+-@\t\r") for cell in row)
