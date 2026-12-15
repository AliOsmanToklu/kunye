import dataclasses
import io
import logging
import re

import pytest
from pypdf import PdfReader

from kunye.report._view import report_view
from kunye.report.pdf import render_pdf
from tests.reports import build_report
from tests.test_report_csv import named


def _squash(text: str) -> str:
    """Text without whitespace: extraction splits lines where the page wraps them."""
    return re.sub(r"\s+", "", text)


def _text(data: bytes) -> str:
    return _squash("".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages))


def test_pdf_text_is_the_view() -> None:
    report = build_report()
    view = report_view(report)
    data = render_pdf(report)
    assert data.startswith(b"%PDF-")
    text = _text(data)
    expected = [view.title, *view.notices, *view.summary]
    for section in view.sections:
        expected.append(section.title)
        for entry in section.entries:
            expected += [entry.heading, *entry.details]
    assert [line for line in expected if _squash(line) not in text] == []
    assert all(letter in text for letter in "ğşıİ")


def test_pdf_replaces_missing_glyphs_silently(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    with caplog.at_level(logging.WARNING):
        data = render_pdf(named(["ad 漢字 son"]))
    assert "ad??son" in _text(data)
    assert [record for record in caplog.records if record.levelno >= logging.WARNING] == []
    assert capsys.readouterr() == ("", "")


def test_pdf_wraps_long_names_and_adds_pages() -> None:
    long = "x" * 500
    data = render_pdf(named([long, *(f"tablo{index}" for index in range(150))]))
    assert len(PdfReader(io.BytesIO(data)).pages) > 5
    assert long in _text(data)


def test_pdf_metadata_holds_the_scan_time_only() -> None:
    report = build_report()
    report = dataclasses.replace(report, tool_version="9.9.9")
    metadata = PdfReader(io.BytesIO(render_pdf(report))).metadata
    assert metadata is not None
    assert metadata.creation_date == report.started_at
    assert metadata.modification_date is None
    assert metadata.creator == "kunye 9.9.9"
