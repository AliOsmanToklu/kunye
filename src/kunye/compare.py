"""What changed between two scans: two JSON reports compared (design §13, phase 3).

A detection is identified by its source, container, field and data type. A report read
from disk is untrusted: every field is checked against the model's types before it is
used, and every name is made safe to print.
"""

from __future__ import annotations

import collections.abc
import dataclasses
import enum
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from types import UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints

from kunye import __version__
from kunye.detectors import DataType
from kunye.kvkk import VerbisCategory
from kunye.limits import Limits
from kunye.models import FORMAT_VERSION, Confidence, ScanReport
from kunye.report._display import display
from kunye.sources.files._io import bom_encoding


class Change(enum.StrEnum):
    NEW = "new"  # only in the new report
    CHANGED = "changed"  # in both, at another confidence
    GONE = "gone"  # only in the old report


@dataclass(frozen=True, slots=True)
class DetectionKey:
    source: str
    container: str
    field: str
    data_type: DataType
    # Only for name-only special findings: one field can point at several categories.
    category: VerbisCategory | None = None


@dataclass(frozen=True, slots=True)
class Side:
    """A detection as one report has it."""

    confidence: Confidence
    category: VerbisCategory
    estimated_records: int


@dataclass(frozen=True, slots=True)
class Difference:
    change: Change
    key: DetectionKey
    old: Side | None
    new: Side | None


@dataclass(frozen=True, slots=True)
class Comparison:
    old_started_at: datetime
    new_started_at: datetime
    old_version: str
    new_version: str
    differences: tuple[Difference, ...]  # new, then changed, then gone
    unchanged: int

    def count(self, change: Change) -> int:
        return sum(difference.change is change for difference in self.differences)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format_version": FORMAT_VERSION,
            "tool": {"name": "kunye", "version": __version__},
            "old": _scan_dict(self.old_started_at, self.old_version),
            "new": _scan_dict(self.new_started_at, self.new_version),
            "summary": {
                **{change.value: self.count(change) for change in Change},
                "unchanged": self.unchanged,
            },
            "differences": [_difference_dict(difference) for difference in self.differences],
        }


def _scan_dict(started_at: datetime, version: str) -> dict[str, str]:
    moment = started_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"started_at": moment, "tool_version": version}


def _side_dict(side: Side | None) -> dict[str, str | int] | None:
    if side is None:
        return None
    return {
        "confidence": side.confidence.value,
        "category": side.category.value,
        "estimated_records": side.estimated_records,
    }


def _difference_dict(difference: Difference) -> dict[str, Any]:
    return {
        "change": difference.change.value,
        "source": difference.key.source,
        "container": difference.key.container,
        "field": difference.key.field,
        "data_type": difference.key.data_type.value,
        "old": _side_dict(difference.old),
        "new": _side_dict(difference.new),
    }


def _sides(report: ScanReport) -> dict[DetectionKey, Side]:
    """Each detection once, in report order; a repeated key keeps its highest confidence
    (two names can read the same once their values are masked)."""
    sides: dict[DetectionKey, Side] = {}
    for source in report.sources:
        for container in source.containers:
            for result in container.fields:
                for found in result.detections:
                    key = DetectionKey(
                        display(source.location),
                        display(container.name),
                        display(result.name),
                        found.data_type,
                        found.category if found.data_type is DataType.SPECIAL else None,
                    )
                    kept = sides.get(key)
                    if kept is None or found.confidence.rank > kept.confidence.rank:
                        sides[key] = Side(found.confidence, found.category, found.estimated_records)
    return sides


def compare(old: ScanReport, new: ScanReport) -> Comparison:
    before, after = _sides(old), _sides(new)
    added = [
        Difference(Change.NEW, key, None, side) for key, side in after.items() if key not in before
    ]
    changed = [
        Difference(Change.CHANGED, key, before[key], side)
        for key, side in after.items()
        if key in before and before[key].confidence is not side.confidence
    ]
    gone = [
        Difference(Change.GONE, key, side, None) for key, side in before.items() if key not in after
    ]
    unchanged = sum(
        key in before and before[key].confidence is side.confidence for key, side in after.items()
    )
    return Comparison(
        old_started_at=old.started_at,
        new_started_at=new.started_at,
        old_version=display(old.tool_version),
        new_version=display(new.tool_version),
        differences=(*added, *changed, *gone),
        unchanged=unchanged,
    )


class ReportProblem(enum.StrEnum):
    NOT_FOUND = "not_found"
    PERMISSION_DENIED = "permission_denied"
    TOO_LARGE = "too_large"
    NOT_A_REPORT = "not_a_report"


class ReportError(Exception):
    """A file that cannot be read as a report. The message is the code only."""

    def __init__(self, problem: ReportProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


def _conforms(value: object, hint: Any) -> bool:
    """Whether ``value`` has the type the model declares, all the way down."""
    origin = get_origin(hint)
    if origin in (Union, UnionType):
        return any(_conforms(value, option) for option in get_args(hint))
    if origin is tuple:
        item = get_args(hint)[0]
        return isinstance(value, tuple) and all(_conforms(each, item) for each in value)
    if origin is collections.abc.Mapping:
        key_type, item = get_args(hint)
        return isinstance(value, dict) and all(
            _conforms(key, key_type) and _conforms(each, item) for key, each in value.items()
        )
    if isinstance(hint, type) and dataclasses.is_dataclass(hint):
        if not isinstance(value, hint):
            return False
        hints = get_type_hints(hint)
        return all(
            _conforms(getattr(value, field.name), hints[field.name])
            for field in dataclasses.fields(hint)
        )
    if hint is int:
        return type(value) is int  # not a bool
    if hint is float:
        return type(value) in (int, float)
    return isinstance(value, hint)


def load_report(
    path: str | os.PathLike[str], max_bytes: int = Limits().max_file_bytes
) -> ScanReport:
    """A report as ``kunye scan --format json`` writes it."""
    try:
        with open(path, "rb") as file:
            data = file.read(max_bytes + 1)
    except FileNotFoundError:
        raise ReportError(ReportProblem.NOT_FOUND) from None
    except PermissionError:
        raise ReportError(ReportProblem.PERMISSION_DENIED) from None
    except OSError:
        raise ReportError(ReportProblem.NOT_A_REPORT) from None
    if len(data) > max_bytes:
        raise ReportError(ReportProblem.TOO_LARGE)
    try:
        document = json.loads(data.decode(bom_encoding(data) or "utf-8"))
        if document["format_version"] != FORMAT_VERSION or document["tool"]["name"] != "kunye":
            raise ReportError(ReportProblem.NOT_A_REPORT)
        report = ScanReport.from_dict(document)
        if not _conforms(report, ScanReport):
            raise ReportError(ReportProblem.NOT_A_REPORT)
    except (AttributeError, KeyError, RecursionError, TypeError, ValueError):
        raise ReportError(ReportProblem.NOT_A_REPORT) from None
    return report
