"""The report as one self-contained HTML page (design §9.2); jinja2 comes with the
``html`` extra.

Autoescaping is on and the page's content security policy allows nothing but its own
inline style: no script could run even if an escape were missed.
"""

from __future__ import annotations

from kunye.models import ScanReport
from kunye.report._view import report_view


def render_html(report: ScanReport) -> str:
    from jinja2 import Environment, PackageLoader, StrictUndefined

    environment = Environment(
        loader=PackageLoader("kunye.report", "templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    return environment.get_template("report.html.j2").render(view=report_view(report))
