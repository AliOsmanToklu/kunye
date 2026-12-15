"""The Turkish text report (design §9.2): the report view, one line per line."""

from __future__ import annotations

from kunye.models import ScanReport
from kunye.report._view import report_view

_INDENT, _DETAIL = "  ", "    "


def render_text(report: ScanReport) -> str:
    view = report_view(report)
    lines = [view.title, *view.notices, "", *view.summary]
    for section in view.sections:
        lines += ["", section.title]
        for entry in section.entries:
            lines.append(_INDENT + entry.heading)
            lines += [_DETAIL + detail for detail in entry.details]
    return "\n".join(lines) + "\n"
