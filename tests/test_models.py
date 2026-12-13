import enum
import json
import string
from collections.abc import Mapping
from dataclasses import fields
from pathlib import Path
from typing import Any

import jsonschema

from kunye import i18n, models
from kunye.detectors import DataType
from kunye.kvkk import VerbisCategory
from kunye.limits import Limits
from kunye.models import (
    REASON_PARAMS,
    SKIP_PARAMS,
    Confidence,
    ErrorCode,
    ReasonCode,
    ScanReport,
    SkipCode,
    Truncation,
)
from tests.reports import build_report

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "report.v1.json"


def _schema() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return data


def _valid(data: object) -> bool:
    return jsonschema.Draft202012Validator(_schema()).is_valid(data)


def test_round_trip() -> None:
    report = build_report()
    assert ScanReport.from_dict(json.loads(json.dumps(report.to_dict()))) == report


def test_dict_shape() -> None:
    data = build_report().to_dict()
    assert data["format_version"] == "1"
    assert data["tool"] == {"name": "kunye", "version": build_report().tool_version}
    assert data["started_at"] == "2026-12-13T11:05:00Z"
    assert data["summary"]["detections"] == {"high": 1, "medium": 1, "low": 1}
    assert data["sources"][1]["error"] == {"code": "not_found"}
    assert data["sources"][0]["error"] is None
    assert data["sources"][0]["containers"][1]["truncated"] == "max_rows_read"


def test_dict_matches_schema() -> None:
    jsonschema.Draft202012Validator(_schema()).validate(build_report().to_dict())
    jsonschema.Draft202012Validator(_schema()).validate(build_report(samples=False).to_dict())


def test_schema_rejects_unmasked_samples_and_unknown_keys() -> None:
    data = build_report().to_dict()
    data["sources"][0]["containers"][0]["fields"][0]["detections"][0]["samples"] = ["1234567"]
    assert not _valid(data)
    data = build_report().to_dict()
    data["extra"] = 1
    assert not _valid(data)
    data = build_report().to_dict()
    data["sources"][0]["containers"][0]["fields"][0]["value"] = "x"
    assert not _valid(data)


def _enum_values(name: str) -> set[str]:
    return set(_schema()["$defs"][name]["enum"])


def test_schema_enums_match_python_enums() -> None:
    pairs: list[tuple[str, type[enum.StrEnum]]] = [
        ("data_type", DataType),
        ("category", VerbisCategory),
        ("confidence", Confidence),
        ("field_mode", models.FieldMode),
        ("container_kind", models.ContainerKind),
        ("source_kind", models.SourceKind),
        ("source_status", models.SourceStatus),
        ("error_code", ErrorCode),
        ("skip_code", SkipCode),
        ("truncation", Truncation),
        ("reason_code", ReasonCode),
    ]
    for name, python_enum in pairs:
        assert _enum_values(name) == {member.value for member in python_enum}, name


def test_summary_counts() -> None:
    summary = build_report().summary
    assert summary.sources == 2
    assert summary.containers == 2
    assert summary.fields_scanned == 13
    assert summary.fields_with_detections == 3
    assert summary.detections == {Confidence.HIGH: 1, Confidence.MEDIUM: 1, Confidence.LOW: 1}
    assert summary.skipped == 1 + 7  # the unsupported_more entry counts as its count


def test_confidence_rank_orders_levels() -> None:
    assert Confidence.HIGH.rank > Confidence.MEDIUM.rank > Confidence.LOW.rank


def test_limits_to_dict_has_every_field() -> None:
    limits = Limits()
    assert limits.to_dict() == {item.name: getattr(limits, item.name) for item in fields(Limits)}
    assert limits.max_file_bytes == 200 * 2**20 and limits.max_cell_chars == 10_000


def _placeholders(entry: str | Mapping[str, str]) -> set[str]:
    forms = list(entry.values()) if isinstance(entry, Mapping) else [entry]
    return {name for form in forms for _, name, _, _ in string.Formatter().parse(form) if name}


def test_every_code_has_a_message_with_matching_params() -> None:
    catalog = i18n.catalog()
    assert set(REASON_PARAMS) == set(ReasonCode)
    assert set(SKIP_PARAMS) == set(SkipCode)
    for reason in ReasonCode:
        assert _placeholders(catalog[f"reason.{reason}"]) <= REASON_PARAMS[reason] | {"label"}, (
            reason
        )
    for skip in SkipCode:
        assert _placeholders(catalog[f"skip.{skip}"]) == SKIP_PARAMS[skip], skip
    for error in ErrorCode:
        assert not _placeholders(catalog[f"error.{error}"]), error
    for name in [item.name for item in fields(Limits)] + [item.value for item in Truncation]:
        assert f"limit.{name}" in catalog, name
    for level in Confidence:
        assert f"confidence.{level}" in catalog, level
