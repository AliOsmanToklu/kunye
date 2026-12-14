"""The Turkish text report (design §9.2).

Every name taken from data (file, sheet, column, JSON key) passes through
:func:`~kunye.report.display` before it is printed. Numbers use Turkish separators and
percentages put the sign first; no suffix follows a number placeholder.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping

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
    SourceResult,
    SourceStatus,
)
from kunye.report._display import display
from kunye.sources.files.text import TEXT_FIELD

_SECTION_KEYS = {
    Confidence.HIGH: "report.section.high",
    Confidence.MEDIUM: "report.section.medium",
    Confidence.LOW: "report.section.low",
}
_INDENT, _DETAIL = "  ", "    "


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


def _field_name(container: ContainerResult, result: FieldResult) -> str:
    # A text file's one field is "(text)" in the JSON form, a stable identifier.
    if container.kind is ContainerKind.TEXT and result.name == TEXT_FIELD.name:
        return t("field.text")
    return display(result.name)


def _detection(container: ContainerResult, result: FieldResult, found: Detection) -> list[str]:
    label = t(f"data_type.{found.data_type.value}")
    location = t(
        "report.location", container=display(container.name), field=_field_name(container, result)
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
    lines = [
        _INDENT + location,
        _DETAIL
        + t("report.type_line", label=label, category=t(f"category.{found.category.value}")),
        _DETAIL + stats,
        _DETAIL + t("report.reasons", reasons=reasons),
    ]
    if container.first_rows:
        lines.append(_DETAIL + t("report.first_rows"))
    if found.samples:
        samples = ", ".join(display(sample) for sample in found.samples)
        lines.append(_DETAIL + t("report.samples", samples=samples))
    return lines


def _found(report: ScanReport, confidence: Confidence) -> Iterator[str]:
    for source in report.sources:
        for container in source.containers:
            for result in container.fields:
                for found in result.detections:
                    if found.confidence is confidence:
                        yield from _detection(container, result, found)


def _item(item: str, reason: str) -> str:
    return _INDENT + t("report.item_line", item=display(item), reason=reason)


def _skipped(item: Skipped) -> str:
    return _item(item.item, t(f"skip.{item.code.value}", **_params(item.params)))


def _error(source: SourceResult) -> str:
    if source.error is ErrorCode.MISSING_EXTRA:
        return t("error.missing_extra", extra=source.kind.value)
    return t(f"error.{source.error}")


def _section(title_key: str, lines: list[str]) -> list[str]:
    return ["", t(title_key), *lines] if lines else []


def render_text(report: ScanReport) -> str:
    summary = report.summary
    date = report.started_at.astimezone().strftime("%d.%m.%Y %H:%M")
    lines = [t("report.title", date=date), t("report.confidential"), t("report.not_legal_advice")]
    lines += [
        "",
        t(
            "report.summary",
            sources=number(summary.sources),
            containers=number(summary.containers),
            fields=number(summary.fields_scanned),
        ),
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

    for confidence, key in _SECTION_KEYS.items():
        lines += _section(key, list(_found(report, confidence)))
    skipped = [_skipped(item) for source in report.sources for item in source.skipped]
    lines += _section("report.section.skipped", skipped)
    partial = [
        _item(container.name, t(f"limit.{container.truncated.value}"))
        for source in report.sources
        for container in source.containers
        if container.truncated is not None
    ]
    lines += _section("report.section.partial", partial)
    failed = [
        _item(source.location, _error(source))
        for source in report.sources
        if source.status is SourceStatus.FAILED and source.error is not None
    ]
    lines += _section("report.section.failed", failed)
    return "\n".join(lines) + "\n"
