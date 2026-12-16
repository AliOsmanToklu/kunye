"""The report as a PDF (design §9.2); fpdf2 comes with the ``pdf`` extra.

DejaVu Sans is bundled (``fonts/LICENSE-DejaVu.txt``) because the built-in PDF fonts
cannot print ğ, ş, ı or İ. A character the font lacks is printed as "?".
"""

from __future__ import annotations

from importlib import resources
from typing import TYPE_CHECKING, cast

from kunye.i18n import number, t
from kunye.models import ScanReport
from kunye.report._view import ReportView, report_view

if TYPE_CHECKING:
    from fpdf import FPDF
    from fpdf.fonts import TTFFont

_FONT = "DejaVu"
_MARGIN = 18.0
_INDENT = 4.0
_COLOURS = {"high": (180, 35, 24), "medium": (161, 92, 7), "low": (23, 92, 211)}
_GREY = (102, 112, 133)
_BLACK = (16, 24, 40)


def _write(pdf: FPDF, text: str, *, height: float, indent: float = 0.0) -> None:
    """``text`` as a wrapped block, without the characters the current font lacks
    (fpdf2 would otherwise log them)."""
    covered = cast("TTFFont", pdf.current_font).cmap
    printable = "".join(character if ord(character) in covered else "?" for character in text)
    pdf.set_x(pdf.l_margin + indent)
    pdf.multi_cell(0, height, printable, align="L", new_x="LMARGIN", new_y="NEXT")


def _body(pdf: FPDF, view: ReportView) -> None:
    pdf.set_font(_FONT, "B", 14)
    _write(pdf, view.title, height=8)
    pdf.set_font(_FONT, "", 9)
    pdf.set_text_color(*_GREY)
    for notice in view.notices:
        _write(pdf, notice, height=5)
    pdf.set_text_color(*_BLACK)
    pdf.ln(3)
    pdf.set_font(_FONT, "", 10)
    for line in view.summary:
        _write(pdf, line, height=5.5)
    for section in view.sections:
        pdf.ln(4)
        pdf.set_font(_FONT, "B", 11)
        pdf.set_text_color(*_COLOURS.get(section.key, _BLACK))
        _write(pdf, section.title, height=7)
        pdf.set_text_color(*_BLACK)
        for entry in section.entries:
            pdf.set_font(_FONT, "B" if entry.details else "", 9.5)  # one-line items are plain
            _write(pdf, entry.heading, height=5)
            pdf.set_font(_FONT, "", 9)
            for detail in entry.details:
                _write(pdf, detail, height=4.5, indent=_INDENT)
            pdf.ln(1.5)


def render_pdf(report: ScanReport) -> bytes:
    from fpdf import FPDF

    class _Report(FPDF):
        def footer(self) -> None:
            self.set_y(-12)
            self.set_font(_FONT, "", 8)
            self.set_text_color(*_GREY)
            text = t("report.pdf_footer", page=number(self.page_no()))
            self.cell(0, 5, text, align="C")
            self.set_text_color(*_BLACK)

    view = report_view(report)
    pdf = _Report(format="A4")
    fonts = resources.files("kunye.report").joinpath("fonts")
    for style, name in (("", "DejaVuSans.ttf"), ("B", "DejaVuSans-Bold.ttf")):
        with resources.as_file(fonts / name) as path:
            pdf.add_font(_FONT, style, str(path))
    pdf.set_margins(_MARGIN, 16, _MARGIN)
    pdf.set_auto_page_break(True, margin=18)
    pdf.set_title(view.title)
    pdf.set_creator(f"kunye {report.tool_version}")
    pdf.set_creation_date(report.started_at)
    pdf.add_page()
    _body(pdf, view)
    return bytes(pdf.output())
