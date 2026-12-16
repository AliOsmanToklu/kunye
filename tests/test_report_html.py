import dataclasses
from html.parser import HTMLParser

from kunye.models import ScanReport
from kunye.report._view import report_view
from kunye.report.html import render_html
from tests.reports import build_report

_VOID = frozenset({"meta", "br", "hr"})


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []
        self.tags: list[str] = []
        self.texts: list[str] = []
        self.mismatched = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        if tag not in _VOID:
            self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.open or self.open.pop() != tag:
            self.mismatched = True

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.texts.append(data.strip())


def _parse(page: str) -> _Page:
    parser = _Page()
    parser.feed(page)
    parser.close()
    return parser


def _renamed(name: str) -> ScanReport:
    report = build_report()
    files = report.sources[0]
    container = dataclasses.replace(files.containers[0], name=name)
    files = dataclasses.replace(files, containers=(container,))
    return dataclasses.replace(report, sources=(files,))


def test_html_is_self_contained() -> None:
    page = render_html(build_report())
    assert page.startswith("<!DOCTYPE html>")
    assert '<html lang="tr">' in page
    assert "default-src 'none'; style-src 'unsafe-inline'" in page
    for marker in ("<script", "http://", "https://", "src=", "href=", "url(", "@import"):
        assert marker not in page


def test_html_is_well_formed() -> None:
    page = _parse(render_html(build_report()))
    assert not page.mismatched
    assert page.open == []


def test_html_shows_every_line_of_the_view() -> None:
    report = build_report()
    view = report_view(report)
    texts = _parse(render_html(report)).texts
    expected = [view.title, *view.notices, *view.summary]
    for section in view.sections:
        expected.append(section.title)
        for entry in section.entries:
            expected += [entry.heading, *entry.details]
    assert [line for line in expected if line not in texts] == []


def test_html_escapes_names() -> None:
    page = render_html(_renamed("<img src=x onerror=alert(1)>\"'&"))
    assert "<img" not in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page
    assert _parse(page).tags.count("img") == 0
