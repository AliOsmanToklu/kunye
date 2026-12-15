"""The comparison of two reports, as Turkish text or as JSON (``compare.v1.json``).

The names in a :class:`~kunye.compare.Comparison` are already safe to print.
"""

from __future__ import annotations

import contextlib
import json
from datetime import datetime
from typing import cast

from kunye.compare import Change, Comparison, Difference, Side
from kunye.i18n import number, t
from kunye.sources.files.text import TEXT_FIELD

_SECTIONS = (
    (Change.NEW, "compare.section.new"),
    (Change.CHANGED, "compare.section.changed"),
    (Change.GONE, "compare.section.gone"),
)


def _date(moment: datetime) -> str:
    # A year the platform cannot convert to local time is printed as it is.
    with contextlib.suppress(OSError, OverflowError, ValueError):
        moment = moment.astimezone()
    return moment.strftime("%d.%m.%Y %H:%M")


def _location(difference: Difference) -> str:
    key = difference.key
    field = t("field.text") if key.field == TEXT_FIELD.name else key.field
    return t("compare.location", source=key.source, container=key.container, field=field)


def _detail(difference: Difference) -> str:
    key = difference.key
    side = difference.new or difference.old
    if key.category is not None and side is not None:
        label = t(f"category.{side.category.value}")
    else:
        label = t(f"data_type.{key.data_type.value}")
    old, new = difference.old, difference.new
    if old is not None and new is not None:
        return t(
            "compare.side_changed",
            label=label,
            old_confidence=t(f"confidence.{old.confidence.value}"),
            new_confidence=t(f"confidence.{new.confidence.value}"),
            old_records=number(old.estimated_records),
            new_records=number(new.estimated_records),
        )
    side = cast(Side, new or old)  # one of the two is always there
    return t(
        "compare.side",
        label=label,
        confidence=t(f"confidence.{side.confidence.value}"),
        records=number(side.estimated_records),
    )


def render_comparison_text(comparison: Comparison) -> str:
    lines = [
        t(
            "compare.title",
            old=_date(comparison.old_started_at),
            new=_date(comparison.new_started_at),
        ),
        t("report.confidential"),
        t("report.not_legal_advice"),
        "",
        t(
            "compare.summary",
            new=number(comparison.count(Change.NEW)),
            changed=number(comparison.count(Change.CHANGED)),
            gone=number(comparison.count(Change.GONE)),
            unchanged=number(comparison.unchanged),
        ),
    ]
    for change, title in _SECTIONS:
        differences = [item for item in comparison.differences if item.change is change]
        if not differences:
            continue
        lines += ["", t(title)]
        if change is Change.GONE:
            lines.append(t("compare.gone_note"))
        for difference in differences:
            lines.append("  " + _location(difference))
            lines.append("    " + _detail(difference))
    return "\n".join(lines) + "\n"


def render_comparison_json(comparison: Comparison) -> str:
    return json.dumps(comparison.to_dict(), indent=2, ensure_ascii=False) + "\n"
