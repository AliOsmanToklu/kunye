"""The scan report (design §9.1, ``format_version`` "1").

Frozen dataclasses with a hand-written JSON Schema (``schemas/report.v1.json``). A
report holds locations, counts, ratios, confidence levels, reason and skip codes with
numeric or identifier parameters, and masked samples: never a raw value. Display text
comes from the catalog when a report is rendered; JSON keys and enum values are stable
ASCII identifiers.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, ClassVar

from kunye import __version__
from kunye.detectors import DataType
from kunye.i18n import t
from kunye.kvkk import VerbisCategory
from kunye.limits import Limits

FORMAT_VERSION = "1"


class SourceKind(enum.StrEnum):
    FILES = "files"
    SQLITE = "sqlite"
    POSTGRES = "postgres"
    MYSQL = "mysql"
    S3 = "s3"


class SourceStatus(enum.StrEnum):
    OK = "ok"
    PARTIAL = "partial"  # something inside could not be read whole
    FAILED = "failed"  # the source itself could not be read


class ContainerKind(enum.StrEnum):
    CSV = "csv"
    XLSX_SHEET = "xlsx_sheet"
    JSON = "json"
    JSONL = "jsonl"
    TEXT = "text"
    TABLE = "table"


class FieldMode(enum.StrEnum):
    STRUCTURED = "structured"
    FREE_TEXT = "free_text"


class Confidence(enum.StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        return _RANKS[self]


_RANKS = {Confidence.HIGH: 3, Confidence.MEDIUM: 2, Confidence.LOW: 1}


class Truncation(enum.StrEnum):
    """Why a container was read only in part: a limit's name, or a parse error."""

    MAX_FILE_BYTES = "max_file_bytes"
    MAX_ROWS_READ = "max_rows_read"
    MAX_CELL_CHARS = "max_cell_chars"
    MAX_JSON_DEPTH = "max_json_depth"
    MAX_FIELDS = "max_fields"
    PARSE_ERROR = "parse_error"


class ReasonCode(enum.StrEnum):
    NAME_HINT = "name_hint"
    CHECKSUM_VALID = "checksum_valid"
    STRUCTURE_VALID = "structure_valid"
    FILLED_SHARE = "filled_share"
    FORMATTED_PHONES = "formatted_phones"
    HINT_UNVALIDATED = "hint_unvalidated"
    MIXED_COLUMN = "mixed_column"
    CONTRARY_NAME = "contrary_name"
    LOW_DIVERSITY = "low_diversity"
    PLACEHOLDERS = "placeholders"
    TEXT_CONFIRMED = "text_confirmed"
    TEXT_PROBABLE = "text_probable"
    TEXT_VALID_SHARE = "text_valid_share"
    SPECIAL_NAME_ONLY = "special_name_only"


# The parameters each reason carries; the catalog text may also use {label}, the data
# type's display name, which the renderer adds.
REASON_PARAMS: Mapping[ReasonCode, frozenset[str]] = {
    ReasonCode.NAME_HINT: frozenset(),
    ReasonCode.CHECKSUM_VALID: frozenset({"valid", "candidates", "percent"}),
    ReasonCode.STRUCTURE_VALID: frozenset({"valid", "candidates", "percent"}),
    ReasonCode.FILLED_SHARE: frozenset({"percent"}),
    ReasonCode.FORMATTED_PHONES: frozenset({"percent"}),
    ReasonCode.HINT_UNVALIDATED: frozenset(),
    ReasonCode.MIXED_COLUMN: frozenset({"valid"}),
    ReasonCode.CONTRARY_NAME: frozenset(),
    ReasonCode.LOW_DIVERSITY: frozenset({"percent"}),
    ReasonCode.PLACEHOLDERS: frozenset({"count"}),
    ReasonCode.TEXT_CONFIRMED: frozenset({"count"}),
    ReasonCode.TEXT_PROBABLE: frozenset({"count"}),
    ReasonCode.TEXT_VALID_SHARE: frozenset({"percent"}),
    ReasonCode.SPECIAL_NAME_ONLY: frozenset(),
}


class SkipCode(enum.StrEnum):
    UNSUPPORTED_TYPE = "unsupported_type"
    UNSUPPORTED_MORE = "unsupported_more"
    LINK = "link"
    NOT_REGULAR = "not_regular"
    OFFLINE_FILE = "offline_file"
    PERMISSION_DENIED = "permission_denied"
    NOT_FOUND = "not_found"
    TOO_LARGE = "too_large"
    ZIP_LIMITS = "zip_limits"
    NOT_XLSX = "not_xlsx"
    READ_ERROR = "read_error"
    TOO_DEEP = "too_deep"
    LIMIT_REACHED = "limit_reached"
    MISSING_EXTRA = "missing_extra"
    TIMEOUT = "timeout"  # a query ran past statement_timeout_ms or lock_timeout_ms
    UNSUPPORTED_COLUMN = "unsupported_column"  # binary, spatial or large-object column


SKIP_PARAMS: Mapping[SkipCode, frozenset[str]] = {
    SkipCode.UNSUPPORTED_TYPE: frozenset({"ext"}),
    SkipCode.UNSUPPORTED_MORE: frozenset({"ext", "count"}),
    SkipCode.LINK: frozenset(),
    SkipCode.NOT_REGULAR: frozenset(),
    SkipCode.OFFLINE_FILE: frozenset(),
    SkipCode.PERMISSION_DENIED: frozenset(),
    SkipCode.NOT_FOUND: frozenset(),
    SkipCode.TOO_LARGE: frozenset({"limit"}),
    SkipCode.ZIP_LIMITS: frozenset({"limit"}),
    SkipCode.NOT_XLSX: frozenset(),
    SkipCode.READ_ERROR: frozenset({"error"}),  # an exception's type name, never its message
    SkipCode.TOO_DEEP: frozenset(),
    SkipCode.LIMIT_REACHED: frozenset({"limit"}),
    SkipCode.MISSING_EXTRA: frozenset({"extra"}),
    SkipCode.TIMEOUT: frozenset({"limit"}),
    SkipCode.UNSUPPORTED_COLUMN: frozenset({"type"}),  # the type name from the catalog
}


class ErrorCode(enum.StrEnum):
    """Why a whole source could not be read."""

    NOT_FOUND = "not_found"
    PERMISSION_DENIED = "permission_denied"
    LINK = "link"
    NOT_REGULAR = "not_regular"
    UNSUPPORTED_SOURCE = "unsupported_source"
    CONNECTION_FAILED = "connection_failed"
    AUTH_FAILED = "auth_failed"
    READ_ERROR = "read_error"  # connected, but the list of tables could not be read
    MISSING_EXTRA = "missing_extra"  # the database driver is not installed


# Error messages take no parameters from the report, except the extra to install, which
# the renderer derives from the source kind.
ERROR_PARAMS: Mapping[ErrorCode, frozenset[str]] = {
    code: frozenset({"extra"}) if code is ErrorCode.MISSING_EXTRA else frozenset()
    for code in ErrorCode
}


@dataclass(frozen=True, slots=True)
class Reason:
    code: ReasonCode
    params: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class Detection:
    data_type: DataType
    category: VerbisCategory
    special: bool
    confidence: Confidence
    reasons: tuple[Reason, ...]
    stats: Mapping[str, int | float]
    estimated_records: int
    samples: tuple[str, ...]  # masked; empty with --no-samples

    @property
    def label(self) -> str:
        """What the finding is called: the data type, or for a name-only special-category
        finding its category."""
        if self.data_type is DataType.SPECIAL:
            return t(f"category.{self.category.value}")
        return t(f"data_type.{self.data_type.value}")


@dataclass(frozen=True, slots=True)
class FieldResult:
    name: str  # column, JSON path or "(text)"
    mode: FieldMode
    non_empty: int
    detections: tuple[Detection, ...]


@dataclass(frozen=True, slots=True)
class ContainerResult:
    name: str  # relative path, "file › sheet", later "schema.table"
    kind: ContainerKind
    rows_read: int
    rows_sampled: int
    row_estimate: int | None
    truncated: Truncation | None
    fields_scanned: int
    fields: tuple[FieldResult, ...]  # only fields with a detection
    # The sample is the container's first rows and the container was not read whole: it
    # may not represent the rest (a table without a key or statistics to spread over).
    first_rows: bool = False


@dataclass(frozen=True, slots=True)
class Skipped:
    item: str
    code: SkipCode
    params: Mapping[str, str | int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SourceResult:
    kind: SourceKind
    location: str  # display-safe: as given, or with any password replaced
    status: SourceStatus
    error: ErrorCode | None
    containers: tuple[ContainerResult, ...]
    skipped: tuple[Skipped, ...]


@dataclass(frozen=True, slots=True)
class Summary:
    sources: int
    containers: int
    fields_scanned: int
    fields_with_detections: int
    detections: Mapping[Confidence, int]
    skipped: int


@dataclass(frozen=True, slots=True)
class Settings:
    sample_size: int
    samples_included: bool
    limits: Limits


def summarize(sources: Sequence[SourceResult]) -> Summary:
    detections = dict.fromkeys(Confidence, 0)
    fields_with_detections = 0
    for source in sources:
        for container in source.containers:
            for result in container.fields:
                if result.detections:
                    fields_with_detections += 1
                for detection in result.detections:
                    detections[detection.confidence] += 1
    skipped = sum(
        int(item.params["count"]) if item.code is SkipCode.UNSUPPORTED_MORE else 1
        for source in sources
        for item in source.skipped
    )
    return Summary(
        sources=len(sources),
        containers=sum(len(source.containers) for source in sources),
        fields_scanned=sum(
            container.fields_scanned for source in sources for container in source.containers
        ),
        fields_with_detections=fields_with_detections,
        detections=detections,
        skipped=skipped,
    )


def _timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_timestamp(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class ScanReport:
    """Times are whole seconds in UTC, which is what the JSON form keeps."""

    format_version: ClassVar[str] = FORMAT_VERSION

    started_at: datetime
    finished_at: datetime
    settings: Settings
    sources: tuple[SourceResult, ...]
    tool_version: str = __version__

    @property
    def summary(self) -> Summary:
        return summarize(self.sources)

    def to_dict(self) -> dict[str, Any]:
        summary = self.summary
        return {
            "format_version": FORMAT_VERSION,
            "tool": {"name": "kunye", "version": self.tool_version},
            "started_at": _timestamp(self.started_at),
            "finished_at": _timestamp(self.finished_at),
            "settings": {
                "sample_size": self.settings.sample_size,
                "samples_included": self.settings.samples_included,
                "limits": self.settings.limits.to_dict(),
            },
            "summary": {
                "sources": summary.sources,
                "containers": summary.containers,
                "fields_scanned": summary.fields_scanned,
                "fields_with_detections": summary.fields_with_detections,
                "detections": {level.value: count for level, count in summary.detections.items()},
                "skipped": summary.skipped,
            },
            "sources": [_source_dict(source) for source in self.sources],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ScanReport:
        settings = data["settings"]
        return cls(
            started_at=_parse_timestamp(data["started_at"]),
            finished_at=_parse_timestamp(data["finished_at"]),
            settings=Settings(
                sample_size=settings["sample_size"],
                samples_included=settings["samples_included"],
                limits=Limits(**settings["limits"]),
            ),
            sources=tuple(_source_from(source) for source in data["sources"]),
            tool_version=data["tool"]["version"],
        )


def _source_dict(source: SourceResult) -> dict[str, Any]:
    return {
        "kind": source.kind.value,
        "location": source.location,
        "status": source.status.value,
        "error": None if source.error is None else {"code": source.error.value},
        "containers": [_container_dict(container) for container in source.containers],
        "skipped": [
            {"item": item.item, "code": item.code.value, "params": dict(item.params)}
            for item in source.skipped
        ],
    }


def _container_dict(container: ContainerResult) -> dict[str, Any]:
    return {
        "name": container.name,
        "kind": container.kind.value,
        "rows_read": container.rows_read,
        "rows_sampled": container.rows_sampled,
        "row_estimate": container.row_estimate,
        "truncated": None if container.truncated is None else container.truncated.value,
        "fields_scanned": container.fields_scanned,
        "first_rows": container.first_rows,
        "fields": [
            {
                "name": result.name,
                "mode": result.mode.value,
                "non_empty": result.non_empty,
                "detections": [_detection_dict(item) for item in result.detections],
            }
            for result in container.fields
        ],
    }


def _detection_dict(detection: Detection) -> dict[str, Any]:
    return {
        "data_type": detection.data_type.value,
        "category": detection.category.value,
        "special": detection.special,
        "confidence": detection.confidence.value,
        "reasons": [
            {"code": reason.code.value, "params": dict(reason.params)}
            for reason in detection.reasons
        ],
        "stats": dict(detection.stats),
        "estimated_records": detection.estimated_records,
        "samples": list(detection.samples),
    }


def _source_from(data: Mapping[str, Any]) -> SourceResult:
    error = data["error"]
    return SourceResult(
        kind=SourceKind(data["kind"]),
        location=data["location"],
        status=SourceStatus(data["status"]),
        error=None if error is None else ErrorCode(error["code"]),
        containers=tuple(_container_from(item) for item in data["containers"]),
        skipped=tuple(
            Skipped(item["item"], SkipCode(item["code"]), dict(item["params"]))
            for item in data["skipped"]
        ),
    )


def _container_from(data: Mapping[str, Any]) -> ContainerResult:
    truncated = data["truncated"]
    return ContainerResult(
        name=data["name"],
        kind=ContainerKind(data["kind"]),
        rows_read=data["rows_read"],
        rows_sampled=data["rows_sampled"],
        row_estimate=data["row_estimate"],
        truncated=None if truncated is None else Truncation(truncated),
        fields_scanned=data["fields_scanned"],
        fields=tuple(
            FieldResult(
                name=item["name"],
                mode=FieldMode(item["mode"]),
                non_empty=item["non_empty"],
                detections=tuple(_detection_from(entry) for entry in item["detections"]),
            )
            for item in data["fields"]
        ),
        first_rows=data.get("first_rows", False),  # absent in 0.1.0 reports
    )


def _detection_from(data: Mapping[str, Any]) -> Detection:
    return Detection(
        data_type=DataType(data["data_type"]),
        category=VerbisCategory(data["category"]),
        special=data["special"],
        confidence=Confidence(data["confidence"]),
        reasons=tuple(
            Reason(ReasonCode(item["code"]), dict(item["params"])) for item in data["reasons"]
        ),
        stats=dict(data["stats"]),
        estimated_records=data["estimated_records"],
        samples=tuple(data["samples"]),
    )
