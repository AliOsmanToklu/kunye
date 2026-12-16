import dataclasses
from datetime import UTC, datetime

from kunye.limits import Limits
from kunye.models import (
    ContainerResult,
    ScanReport,
    Settings,
    SourceKind,
    SourceResult,
    SourceStatus,
)
from kunye.report import render_text
from kunye.report._view import report_view
from tests.reports import build_report


def test_view_sections_follow_confidence_then_skipped_partial_failed() -> None:
    view = report_view(build_report())
    assert [section.key for section in view.sections] == [
        "high",
        "medium",
        "low",
        "skipped",
        "partial",
        "failed",
    ]
    high = view.sections[0]
    assert high.entries[0].heading == 'musteriler.xlsx › Müşteriler › "TC Kimlik No"'
    assert high.entries[0].details[0].startswith("T.C. Kimlik Numarası")
    assert view.sections[-1].entries[0].heading == "yok: bulunamadı"
    assert view.sections[-1].entries[0].details == ()


def test_view_leaves_out_empty_sections() -> None:
    moment = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    empty = SourceResult(SourceKind.FILES, "bos", SourceStatus.OK, None, (), ())
    view = report_view(ScanReport(moment, moment, Settings(1000, True, Limits()), (empty,)))
    assert view.sections == ()
    assert len(view.notices) == 2
    assert view.summary


def test_view_strings_are_display_safe() -> None:
    report = build_report()
    files = report.sources[0]
    container: ContainerResult = dataclasses.replace(files.containers[0], name="a‮b")
    files = dataclasses.replace(files, containers=(container,))
    view = report_view(dataclasses.replace(report, sources=(files,)))
    assert view.sections[0].entries[0].heading.startswith("a�b › ")


def test_text_is_the_view_printed() -> None:
    report = build_report()
    view = report_view(report)
    lines = render_text(report).splitlines()
    assert lines[:3] == [view.title, *view.notices]
    assert lines[4 : 4 + len(view.summary)] == list(view.summary)
    for section in view.sections:
        at = lines.index(section.title)
        assert lines[at - 1] == ""
        assert lines[at + 1] == "  " + section.entries[0].heading
