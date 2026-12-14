"""The JSON report: the model of design §9.1, as ``schemas/report.v1.json`` describes."""

from __future__ import annotations

import json

from kunye.models import ScanReport


def render_json(report: ScanReport) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"
