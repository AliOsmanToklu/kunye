"""Name-only special-category findings, end to end (design 2026-12-15-special-category-hints)."""

import json
from pathlib import Path

import jsonschema
import pytest

from kunye.cli import main

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "report.v1.json"
# Distinct made-up values: none looks like personal data, all must stay out of outputs.
VALUES = ("ZEBRA-KAN-1", "ZEBRA-KAN-2", "ZEBRA-HAST-3", "ZEBRA-HAST-4")


def _folder(tmp_path: Path) -> Path:
    folder = tmp_path / "veri"
    folder.mkdir()
    rows = ["id;kan_grubu;hastalik_adi;sehir"]
    rows += [f"{i};{VALUES[i % 2]};{VALUES[2 + i % 2]};Ankara" for i in range(10)]
    (folder / "hastalar.csv").write_text("\n".join(rows), encoding="utf-8")
    return folder


def test_a_scan_reports_the_names_and_no_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _folder(tmp_path)
    assert main(["scan", str(folder), "--format", "json", "--quiet"]) == 0
    output = capsys.readouterr().out
    assert not any(value in output for value in VALUES)
    document = json.loads(output)
    jsonschema.validate(document, json.loads(SCHEMA.read_text(encoding="utf-8")))
    fields = {
        field["name"]: field["detections"]
        for source in document["sources"]
        for container in source["containers"]
        for field in container["fields"]
    }
    assert set(fields) == {"kan_grubu", "hastalik_adi"}
    for detections in fields.values():
        [found] = detections
        assert found["data_type"] == "special"
        assert found["category"] == "saglik_bilgileri"
        assert found["special"] is True
        assert found["confidence"] == "low"
        assert found["samples"] == []
        assert found["estimated_records"] == 10


@pytest.mark.parametrize("form", ["text", "html", "csv"])
def test_every_report_form_shows_the_special_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], form: str
) -> None:
    assert main(["scan", str(_folder(tmp_path)), "--format", form, "--quiet"]) == 0
    output = capsys.readouterr().out
    assert "Sağlık Bilgileri" in output
    assert "kan_grubu" in output
    assert not any(value in output for value in VALUES)


def test_the_csv_inventory_marks_them_special_and_name_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["scan", str(_folder(tmp_path)), "--format", "csv", "--quiet"])
    rows = [line.split(";") for line in capsys.readouterr().out.splitlines()[1:]]
    assert len(rows) == 2
    assert all(row[4] == "Evet" and row[17] == "düşük (yalnızca alan adı)" for row in rows)
