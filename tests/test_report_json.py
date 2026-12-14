import json
from pathlib import Path

import jsonschema

from kunye.models import ScanReport
from kunye.report import render_json
from tests.reports import build_report

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "report.v1.json"


def test_json_report_validates_and_round_trips() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    for report in (build_report(), build_report(samples=False)):
        text = render_json(report)
        assert text.endswith("}\n")
        assert "\n  " in text  # indented by 2
        data = json.loads(text)
        jsonschema.Draft202012Validator(schema).validate(data)
        assert ScanReport.from_dict(data) == report


def test_json_report_keeps_turkish_letters() -> None:
    text = render_json(build_report())
    assert "Müşteriler" in text
    assert "\\u" not in text
