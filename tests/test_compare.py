import dataclasses
import json
from pathlib import Path

import jsonschema
import pytest

from kunye.compare import Change, ReportError, ReportProblem, compare, load_report
from kunye.detectors import DataType
from kunye.kvkk import VerbisCategory
from kunye.models import Confidence, ContainerResult, FieldMode, FieldResult, ScanReport
from kunye.report import render_json
from kunye.report.compare import render_comparison_json, render_comparison_text
from tests.reports import build_report, detection

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "compare.v1.json"


def _column(name: str, *levels: Confidence) -> FieldResult:
    found = tuple(detection(confidence=level) for level in levels)
    return FieldResult(name, FieldMode.STRUCTURED, 10, found)


def scanned(*fields: FieldResult) -> ScanReport:
    """The sample report with its first source holding one table of ``fields``."""
    report = build_report()
    files = report.sources[0]
    table: ContainerResult = dataclasses.replace(files.containers[0], name="t", fields=fields)
    files = dataclasses.replace(files, containers=(table,))
    return dataclasses.replace(report, sources=(files,))


def test_new_gone_and_changed_by_location_field_and_type() -> None:
    old = scanned(
        _column("a", Confidence.LOW), _column("b", Confidence.HIGH), _column("c", Confidence.HIGH)
    )
    new = scanned(
        _column("a", Confidence.HIGH),
        _column("c", Confidence.HIGH),
        _column("d", Confidence.MEDIUM),
    )
    result = compare(old, new)
    assert [(d.change, d.key.field) for d in result.differences] == [
        (Change.NEW, "d"),
        (Change.CHANGED, "a"),
        (Change.GONE, "b"),
    ]
    assert result.unchanged == 1
    new_d, changed, gone = result.differences
    assert (new_d.old, gone.new) == (None, None)
    assert changed.old is not None
    assert changed.new is not None
    assert (changed.old.confidence, changed.new.confidence) == (Confidence.LOW, Confidence.HIGH)
    assert changed.key.source == "veri"
    assert changed.key.container == "t"
    assert changed.key.data_type is DataType.TCKN


def test_a_report_compared_with_itself_has_no_differences() -> None:
    report = build_report()
    result = compare(report, report)
    assert result.differences == ()
    assert result.unchanged == 3


def test_a_repeated_key_keeps_its_highest_confidence() -> None:
    old = scanned(_column("a", Confidence.LOW), _column("a", Confidence.HIGH))
    result = compare(old, scanned(_column("a", Confidence.HIGH)))
    assert result.differences == ()
    assert result.unchanged == 1


def _saved(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _document() -> dict[str, object]:
    document: dict[str, object] = json.loads(render_json(build_report()))
    return document


def _with(change: str) -> str:
    document = json.loads(render_json(build_report()))
    source = document["sources"][0]
    detection_ = source["containers"][0]["fields"][0]["detections"][0]
    if change == "number_for_string":
        source["location"] = 123
    elif change == "string_for_bool":
        detection_["special"] = "no"
    elif change == "number_for_sample":
        detection_["samples"] = [1]
    elif change == "text_for_count":
        detection_["estimated_records"] = "many"
    elif change == "other_version":
        document["format_version"] = "2"
    elif change == "other_tool":
        document["tool"]["name"] = "other"
    elif change == "unknown_code":
        detection_["data_type"] = "passport"
    elif change == "missing_key":
        del source["containers"]
    return json.dumps(document)


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        "{}",
        "null",
        "[" * 100_000 + "]" * 100_000,
        *(
            _with(change)
            for change in (
                "number_for_string",
                "string_for_bool",
                "number_for_sample",
                "text_for_count",
                "other_version",
                "other_tool",
                "unknown_code",
                "missing_key",
            )
        ),
    ],
)
def test_load_report_refuses_what_is_not_a_report(tmp_path: Path, text: str) -> None:
    with pytest.raises(ReportError) as error:
        load_report(_saved(tmp_path / "r.json", text))
    assert error.value.problem is ReportProblem.NOT_A_REPORT


def test_load_report_bounds_and_missing_files(tmp_path: Path) -> None:
    path = _saved(tmp_path / "r.json", render_json(build_report()))
    with pytest.raises(ReportError) as too_large:
        load_report(path, max_bytes=100)
    assert too_large.value.problem is ReportProblem.TOO_LARGE
    with pytest.raises(ReportError) as missing:
        load_report(tmp_path / "yok.json")
    assert missing.value.problem is ReportProblem.NOT_FOUND


def test_load_report_reads_what_scan_writes(tmp_path: Path) -> None:
    text = render_json(build_report())
    assert load_report(_saved(tmp_path / "r.json", text)) == build_report()
    # With the byte order mark an editor may add.
    assert load_report(_saved(tmp_path / "b.json", "﻿" + text)) == build_report()


@pytest.mark.parametrize("encoding", ["utf-16", "utf-32"])
def test_load_report_reads_what_powershell_redirects(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "r.json"
    path.write_bytes(render_json(build_report()).encode(encoding))  # both start with a BOM
    assert load_report(path) == build_report()


def test_a_0_1_0_report_loads(tmp_path: Path) -> None:
    document = json.loads(render_json(build_report()))
    document["tool"]["version"] = "0.1.0"
    for source in document["sources"]:
        for container in source["containers"]:
            del container["first_rows"]
    for limit in ("statement_timeout_ms", "lock_timeout_ms", "connect_timeout_s", "max_tables"):
        del document["settings"]["limits"][limit]
    report = load_report(_saved(tmp_path / "r.json", json.dumps(document)))
    assert report.tool_version == "0.1.0"
    assert compare(report, build_report()).differences == ()


def test_comparison_json_matches_its_schema() -> None:
    old = scanned(_column("a", Confidence.LOW), _column("b", Confidence.HIGH))
    new = scanned(_column("a", Confidence.HIGH), _column("d", Confidence.MEDIUM))
    text = render_comparison_json(compare(old, new))
    data = json.loads(text)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(data)
    assert data["summary"] == {"new": 1, "changed": 1, "gone": 1, "unchanged": 0}
    assert data["differences"][0]["old"] is None
    assert text.endswith("}\n")


def test_comparison_text_layout() -> None:
    old = scanned(_column("a", Confidence.LOW), _column("b", Confidence.HIGH))
    new = scanned(_column("a", Confidence.HIGH), _column("d", Confidence.MEDIUM))
    lines = render_comparison_text(compare(old, new)).splitlines()
    assert lines[0].startswith("Künye rapor karşılaştırması · ")
    assert (
        "Özet: 1 yeni, 1 güven seviyesi değişen, 1 artık görülmeyen bulgu; 0 bulgu aynı." in lines
    )
    order = [
        lines.index(title)
        for title in ("YENİ BULGULAR", "GÜVEN SEVİYESİ DEĞİŞENLER", "ARTIK GÖRÜLMEYEN BULGULAR")
    ]
    assert order == sorted(order)
    assert lines[order[0] + 1] == '  veri › t › "d"'
    assert lines[order[1] + 2] == (
        "    T.C. Kimlik Numarası (YKN dahil) · güven: düşük → yüksek · "
        "tahmini 41.230 → 41.230 kayıt"
    )


def test_a_scan_time_the_platform_cannot_convert_still_renders(tmp_path: Path) -> None:
    document = json.loads(render_json(build_report()))
    document["started_at"] = "0001-01-01T00:00:00Z"
    report = load_report(_saved(tmp_path / "r.json", json.dumps(document)))
    assert "01.01." in render_comparison_text(compare(report, build_report()))


def test_comparison_names_are_display_safe() -> None:
    old = scanned()
    new = scanned(_column("a‮b\ud800", Confidence.HIGH))
    result = compare(old, new)
    for text in (render_comparison_text(result), render_comparison_json(result)):
        assert "a�b�" in text
        assert "‮" not in text
        text.encode("utf-8")


def _special(*categories: VerbisCategory) -> FieldResult:
    found = tuple(
        detection(DataType.SPECIAL, category, Confidence.LOW, ()) for category in categories
    )
    return FieldResult("saglik_ve_din", FieldMode.STRUCTURED, 10, found)


def test_special_findings_on_one_field_are_told_apart_by_category() -> None:
    old = scanned(_special(VerbisCategory.SAGLIK_BILGILERI))
    new = scanned(_special(VerbisCategory.SAGLIK_BILGILERI, VerbisCategory.SENDIKA_UYELIGI))
    result = compare(old, new)
    [added] = result.differences
    assert added.change is Change.NEW
    assert added.new is not None
    assert added.new.category is VerbisCategory.SENDIKA_UYELIGI
    assert result.unchanged == 1
    assert "Sendika Üyeliği" in render_comparison_text(result)
    assert "Özel nitelikli kişisel veri" not in render_comparison_text(result)
