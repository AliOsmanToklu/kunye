"""What the reports for people say, before it is laid out.

The text, HTML and PDF renderers print the same :class:`ReportView`, so they show the
same lines. Every name taken from data (file, sheet, column, JSON key) passes through
:func:`~kunye.report.display` here; renderers only escape for their own format. Numbers
use Turkish separators and percentages put the sign first; no suffix follows a number
placeholder.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from kunye.i18n import number, percent, t
from kunye.models import (
    Confidence,
    ContainerKind,
    ContainerResult,
    Detection,
    ErrorCode,
    FieldMode,
    FieldResult,
    ScanReport,
    Skipped,
    SourceKind,
    SourceResult,
    SourceStatus,
)
from kunye.report._display import display
from kunye.sources.files.text import TEXT_FIELD

# Errors an S3 source words its own way: a bucket is not a database.
_S3_ERRORS = frozenset(
    {
        ErrorCode.NOT_FOUND,
        ErrorCode.PERMISSION_DENIED,
        ErrorCode.AUTH_FAILED,
        ErrorCode.CONNECTION_FAILED,
        ErrorCode.READ_ERROR,
    }
)
_SECTION_KEYS = {
    Confidence.HIGH: "report.section.high",
    Confidence.MEDIUM: "report.section.medium",
    Confidence.LOW: "report.section.low",
}


@dataclass(frozen=True, slots=True)
class Entry:
    heading: str
    details: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Section:
    key: str  # high, medium, low, skipped, partial or failed
    title: str
    entries: tuple[Entry, ...]


@dataclass(frozen=True, slots=True)
class ReportView:
    title: str
    notices: tuple[str, ...]
    summary: tuple[str, ...]
    sections: tuple[Section, ...]  # only those with entries


def _params(params: Mapping[str, str | int]) -> dict[str, str]:
    """Message parameters as text: limits by their catalog name, percentages and counts
    the Turkish way, anything else (an extension, an error type) made safe to print."""
    text: dict[str, str] = {}
    for name, value in params.items():
        if name == "limit":
            text[name] = t(f"limit.{value}")
        elif isinstance(value, int):
            text[name] = percent(value) if name.endswith("percent") else number(value)
        else:
            text[name] = display(value)
    return text


def _count(stats: Mapping[str, int | float], name: str) -> str:
    return number(int(stats.get(name, 0)))


def field_label(container: ContainerResult, result: FieldResult) -> str:
    """A field's name as a report shows it."""
    # A text file's one field is "(text)" in the JSON form, a stable identifier.
    if container.kind is ContainerKind.TEXT and result.name == TEXT_FIELD.name:
        return t("field.text")
    return display(result.name)


def _detection(container: ContainerResult, result: FieldResult, found: Detection) -> Entry:
    label = t(f"data_type.{found.data_type.value}")
    location = t(
        "report.location",
        container=display(container.name),
        field=field_label(container, result),
    )
    records = number(found.estimated_records)
    if result.mode is FieldMode.FREE_TEXT:
        stats = t(
            "report.stats_free_text",
            confirmed=_count(found.stats, "confirmed"),
            probable=_count(found.stats, "probable"),
            records=records,
        )
    else:
        stats = t(
            "report.stats_structured",
            valid=_count(found.stats, "valid"),
            candidates=_count(found.stats, "candidates"),
            records=records,
        )
    reasons = " ".join(
        t(f"reason.{reason.code.value}", label=label, **_params(reason.params))
        for reason in found.reasons
    )
    details = [
        t("report.type_line", label=label, category=t(f"category.{found.category.value}")),
        stats,
        t("report.reasons", reasons=reasons),
    ]
    if container.first_rows:
        details.append(t("report.first_rows"))
    if found.samples:
        samples = ", ".join(display(sample) for sample in found.samples)
        details.append(t("report.samples", samples=samples))
    return Entry(location, tuple(details))


def _found(report: ScanReport, confidence: Confidence) -> list[Entry]:
    return [
        _detection(container, result, found)
        for source in report.sources
        for container in source.containers
        for result in container.fields
        for found in result.detections
        if found.confidence is confidence
    ]


def _item(item: str, reason: str) -> Entry:
    return Entry(t("report.item_line", item=display(item), reason=reason))


def _skipped(item: Skipped) -> Entry:
    return _item(item.item, t(f"skip.{item.code.value}", **_params(item.params)))


def _error(source: SourceResult) -> str:
    if source.error is ErrorCode.MISSING_EXTRA:
        return t("error.missing_extra", extra=source.kind.value)
    if source.kind is SourceKind.S3 and source.error in _S3_ERRORS:
        return t(f"error.s3.{source.error}")
    return t(f"error.{source.error}")


def _summary(report: ScanReport) -> tuple[str, ...]:
    summary = report.summary
    lines = [
        t(
            "report.summary",
            sources=number(summary.sources),
            containers=number(summary.containers),
            fields=number(summary.fields_scanned),
        )
    ]
    if summary.fields_with_detections:
        lines.append(
            t(
                "report.found",
                found=number(summary.fields_with_detections),
                high=number(summary.detections[Confidence.HIGH]),
                medium=number(summary.detections[Confidence.MEDIUM]),
                low=number(summary.detections[Confidence.LOW]),
            )
        )
    else:
        lines.append(t("report.nothing_found"))
    if summary.skipped:
        lines.append(t("report.skipped_count", skipped=number(summary.skipped)))
    return tuple(lines)


def _sections(report: ScanReport) -> tuple[Section, ...]:
    sections = [
        (confidence.value, key, _found(report, confidence))
        for confidence, key in _SECTION_KEYS.items()
    ]
    skipped = [_skipped(item) for source in report.sources for item in source.skipped]
    partial = [
        _item(container.name, t(f"limit.{container.truncated.value}"))
        for source in report.sources
        for container in source.containers
        if container.truncated is not None
    ]
    failed = [
        _item(source.location, _error(source))
        for source in report.sources
        if source.status is SourceStatus.FAILED and source.error is not None
    ]
    sections += [
        ("skipped", "report.section.skipped", skipped),
        ("partial", "report.section.partial", partial),
        ("failed", "report.section.failed", failed),
    ]
    return tuple(
        Section(name, t(title), tuple(entries)) for name, title, entries in sections if entries
    )


def report_view(report: ScanReport) -> ReportView:
    date = report.started_at.astimezone().strftime("%d.%m.%Y %H:%M")
    return ReportView(
        title=t("report.title", date=date),
        notices=(t("report.confidential"), t("report.not_legal_advice")),
        summary=_summary(report),
        sections=_sections(report),
    )
