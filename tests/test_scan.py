import json
import random
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any

import openpyxl
import pytest

import kunye
from kunye import synthetic
from kunye.limits import Limits
from kunye.models import (
    Confidence,
    ContainerKind,
    ContainerResult,
    ErrorCode,
    ScanReport,
    SkipCode,
    Skipped,
    SourceKind,
    SourceStatus,
    Truncation,
)
from kunye.report import render_json, render_text
from kunye.scan import ScanOptions, _Scan, scan
from kunye.sources import FieldRef, ReadStats, Record
from kunye.sources.files import walk as walk_module
from kunye.sources.files.csv_ import CsvContainer
from kunye.sources.files.walk import FoundFile


def _write_people(root: Path, seed: int = 23, rows: int = 30) -> None:
    rng = random.Random(seed)
    lines = ["TC Kimlik No;Telefon"]
    for _ in range(rows):
        phone = synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced")
        lines.append(f"{synthetic.tckn(rng)};{phone}")
    (root / "musteri.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_every_format(root: Path) -> None:
    rng = random.Random(24)
    _write_people(root)
    records = [{"eposta": synthetic.email(rng), "yas": 30} for _ in range(30)]
    (root / "kayit.json").write_text(json.dumps(records), encoding="utf-8")
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Sayfa1"
    sheet.append(["Plaka", "Ad"])
    for index in range(30):
        sheet.append([synthetic.format_plate(synthetic.plate(rng)), f"Kişi {index}"])
    workbook.save(root / "personel.xlsx")
    lines = [f"Müşteri aradı, cep tel: {synthetic.mobile(rng)}" for _ in range(10)]
    (root / "notlar.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _findings(report: ScanReport) -> set[tuple[str, str, str, Confidence]]:
    return {
        (container.name, result.name, detection.data_type.value, detection.confidence)
        for source in report.sources
        for container in source.containers
        for result in container.fields
        for detection in result.detections
    }


def _containers(report: ScanReport) -> dict[str, ContainerResult]:
    return {container.name: container for container in report.sources[0].containers}


def test_scan_finds_personal_data_in_every_format(tmp_path: Path) -> None:
    _write_every_format(tmp_path)

    report = scan([tmp_path])

    assert _findings(report) == {
        ("musteri.csv", "TC Kimlik No", "tckn", Confidence.HIGH),
        ("musteri.csv", "Telefon", "phone", Confidence.HIGH),
        ("kayit.json", "$.eposta", "email", Confidence.HIGH),
        ("personel.xlsx › Sayfa1", "Plaka", "plate", Confidence.HIGH),
        ("notlar.txt", "(text)", "phone", Confidence.HIGH),
    }
    [source] = report.sources
    assert (source.kind, source.location, source.status) == (
        SourceKind.FILES,
        str(tmp_path),
        SourceStatus.OK,
    )
    assert source.error is None
    summary = report.summary
    assert (summary.sources, summary.containers, summary.fields_with_detections) == (1, 4, 5)
    assert summary.fields_scanned == 2 + 2 + 2 + 1
    assert summary.detections == {Confidence.HIGH: 5, Confidence.MEDIUM: 0, Confidence.LOW: 0}
    assert report.started_at.microsecond == 0
    assert report.started_at <= report.finished_at
    assert report.settings.sample_size == 1000
    assert _containers(report)["musteri.csv"].rows_read == 30


def test_public_api() -> None:
    assert set(kunye.__all__) == {"Limits", "ScanOptions", "ScanReport", "__version__", "scan"}
    assert kunye.scan is scan
    assert kunye.ScanOptions is ScanOptions


def test_unsupported_and_missing_sources(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(b"\x89PNG")
    missing = tmp_path / "yok"

    report = scan([tmp_path, missing])

    found, lost = report.sources
    assert found.skipped == (Skipped("a.png", SkipCode.UNSUPPORTED_TYPE, {"ext": ".png"}),)
    assert found.status is SourceStatus.OK
    assert (lost.status, lost.error, lost.location) == (
        SourceStatus.FAILED,
        ErrorCode.NOT_FOUND,
        str(missing),
    )
    assert (lost.containers, lost.skipped) == ((), ())


def test_url_source_is_refused_without_echoing_it() -> None:
    # Database URLs are sources (tests/test_scan_databases.py); other URLs are refused.
    report = scan(["s3://u:parola@b/k", "u:parola@h://x", "sqlite://k:s@h/d"])
    first, odd, sqlite = report.sources
    assert (first.kind, first.status, first.error, first.location) == (
        SourceKind.S3,  # a bad s3 URL: the user info is refused
        SourceStatus.FAILED,
        ErrorCode.UNSUPPORTED_SOURCE,
        "s3://***",
    )
    assert odd.location == "***://***"
    assert (sqlite.kind, sqlite.location) == (SourceKind.SQLITE, "sqlite://***")
    text = json.dumps(report.to_dict())
    assert "parola" not in text
    assert "k:s" not in text


def test_read_error_becomes_a_code(tmp_path: Path) -> None:
    (tmp_path / "bozuk.json").write_text('[{"a": ', encoding="utf-8")
    _write_people(tmp_path)

    [source] = scan([tmp_path]).sources

    assert source.skipped == (
        Skipped("bozuk.json", SkipCode.READ_ERROR, {"error": "JSONDecodeError"}),
    )
    assert source.status is SourceStatus.PARTIAL
    assert [container.name for container in source.containers] == ["musteri.csv"]


def test_skip_error_keeps_its_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def out_of_stack(text: str) -> object:
        raise RecursionError

    # A parser out of stack (where that happens depends on the interpreter: see
    # tests/sources/test_json.py::test_deep_json).
    monkeypatch.setattr(json, "loads", out_of_stack)
    (tmp_path / "derin.json").write_text("[[]]", encoding="utf-8")
    [source] = scan([tmp_path]).sources
    assert source.skipped == (Skipped("derin.json", SkipCode.TOO_DEEP, {}),)
    assert source.status is SourceStatus.PARTIAL


def test_file_vanishing_after_walk_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_people(tmp_path)
    (tmp_path / "silinecek.csv").write_text("Ad\nAyşe\n", encoding="utf-8")
    original = walk_module.walk

    def walk_then_delete(root: Path, **options: Any) -> Iterator[FoundFile | Skipped]:
        for item in original(root, **options):
            if isinstance(item, FoundFile) and item.name == "silinecek.csv":
                assert item.blob.local_path is not None
                item.blob.local_path.unlink()
            yield item

    monkeypatch.setattr(walk_module, "walk", walk_then_delete)
    [source] = scan([tmp_path]).sources

    assert source.skipped == (Skipped("silinecek.csv", SkipCode.NOT_FOUND, {}),)
    assert source.status is SourceStatus.PARTIAL
    assert [container.name for container in source.containers] == ["musteri.csv"]


def test_unreadable_file_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_people(tmp_path)

    def locked(self: CsvContainer, sample_size: int) -> Iterator[object]:
        raise PermissionError(13, "locked")
        yield  # pragma: no cover

    monkeypatch.setattr(CsvContainer, "read", locked)
    [source] = scan([tmp_path]).sources
    assert source.skipped == (Skipped("musteri.csv", SkipCode.PERMISSION_DENIED, {}),)
    assert source.containers == ()


def test_max_fields_truncates(tmp_path: Path) -> None:
    (tmp_path / "genis.csv").write_text("A,B,C,D,E\n1,2,3,4,5\n", encoding="utf-8")
    report = scan([tmp_path], ScanOptions(limits=Limits(max_fields=2)))
    container = _containers(report)["genis.csv"]
    assert (container.fields_scanned, container.truncated) == (2, Truncation.MAX_FIELDS)
    assert report.sources[0].status is SourceStatus.PARTIAL


def test_sampled_containers_scale_their_estimates(tmp_path: Path) -> None:
    _write_people(tmp_path, rows=200)
    report = scan([tmp_path], ScanOptions(sample_size=50))
    container = _containers(report)["musteri.csv"]
    assert (container.rows_read, container.rows_sampled) == (200, 50)
    for result in container.fields:
        assert result.detections[0].estimated_records == 200
    assert report.sources[0].status is SourceStatus.OK


def _without_times(report: ScanReport) -> dict[str, Any]:
    data = report.to_dict()
    del data["started_at"], data["finished_at"]
    return data


def test_scan_is_deterministic(tmp_path: Path) -> None:
    _write_every_format(tmp_path)
    assert _without_times(scan([tmp_path])) == _without_times(scan([tmp_path]))


def test_no_samples_option(tmp_path: Path) -> None:
    _write_every_format(tmp_path)
    report = scan([tmp_path], ScanOptions(include_samples=False))
    samples = [
        detection.samples
        for container in report.sources[0].containers
        for result in container.fields
        for detection in result.detections
    ]
    assert samples
    assert all(sample == () for sample in samples)
    assert report.settings.samples_included is False


def test_on_source_and_sample_size_validation(tmp_path: Path) -> None:
    seen: list[str] = []
    scan([tmp_path, "s3://u:parola@b/k"], ScanOptions(on_source=seen.append))
    assert seen == [str(tmp_path), "s3://***"]
    for size in (0, 100_001):
        with pytest.raises(ValueError):
            ScanOptions(sample_size=size)
    ScanOptions(sample_size=1)
    ScanOptions(sample_size=100_000)


def test_excludes_reach_the_walk(tmp_path: Path) -> None:
    _write_people(tmp_path)
    (tmp_path / "arsiv").mkdir()
    _write_people(tmp_path / "arsiv")
    report = scan([tmp_path], ScanOptions(exclude=("arsiv",)))
    assert list(_containers(report)) == ["musteri.csv"]


def test_jsonl_files_are_read(tmp_path: Path) -> None:
    (tmp_path / "olay.jsonl").write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")
    container = _containers(scan([tmp_path]))["olay.jsonl"]
    assert (container.kind.value, container.rows_read) == ("jsonl", 2)


def date_formatted_ids(root: Path) -> list[str]:
    """Identity numbers stored as numbers in cells formatted as dates: openpyxl warns
    about each one, quoting the value."""
    rng = random.Random(41)
    values = [synthetic.tckn(rng) for _ in range(10)]
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["TC Kimlik No"])
    for row, value in enumerate(values, start=2):
        sheet.cell(row=row, column=1, value=int(value)).number_format = "dd.mm.yyyy"
    workbook.save(root / "tarihli.xlsx")
    return values


def test_parser_warnings_never_escape(tmp_path: Path, recwarn: pytest.WarningsRecorder) -> None:
    date_formatted_ids(tmp_path)
    report = scan([tmp_path])
    assert [container.name for container in report.sources[0].containers] == [
        "tarihli.xlsx › Sheet"
    ]
    assert len(recwarn) == 0


def test_a_text_file_of_bare_values_is_judged_as_a_column(tmp_path: Path) -> None:
    # SMS and marketing lists are kept as one value per line in .txt files.
    rng = random.Random(44)
    tckns = "\n".join(synthetic.tckn(rng) for _ in range(200))
    (tmp_path / "liste.txt").write_text(tckns + "\n", encoding="utf-8")
    phones = "\n".join(synthetic.mobile(rng) for _ in range(200))
    (tmp_path / "telefon.txt").write_text(phones + "\n", encoding="utf-8")
    found = _findings(scan([tmp_path]))
    assert ("liste.txt", "(text)", "tckn", Confidence.HIGH) in found
    assert {item[:3] for item in found} >= {("telefon.txt", "(text)", "phone")}


def test_names_that_hold_values_are_masked(tmp_path: Path) -> None:
    # CVs saved under their owner's identity number, a folder, sheet and header named
    # after values, and a JSON map keyed by identity numbers (design §8.2 T1).
    rng = random.Random(46)
    ids = [synthetic.tckn(rng) for _ in range(20)]
    phone = synthetic.format_phone(synthetic.mobile(rng), "trunk")
    root = tmp_path / "veri"
    folder = root / ids[0]
    folder.mkdir(parents=True)
    for value in ids[1:3]:
        (root / f"{value}_ozgecmis.pdf").write_bytes(b"%PDF-1.4\n")
    (folder / "a.csv").write_text(f"Ad;Tel {phone}\nAli;yok\n", encoding="utf-8")
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = ids[3]
    sheet.append(["Ad"])
    sheet.append(["Ali"])
    workbook.save(root / "kitap.xlsx")
    people = {
        value: {"eposta": synthetic.email(rng), "tel": synthetic.mobile(rng)} for value in ids[4:19]
    }
    (root / "kisiler.json").write_text(json.dumps({"personel": people}), encoding="utf-8")

    report = scan([root, folder])

    rendered = json.dumps(report.to_dict(), ensure_ascii=False) + render_text(report)
    secrets = [*ids, phone]
    assert not any(value in rendered for value in secrets)
    assert ("kisiler.json", "$.personel.*.eposta", "email", Confidence.HIGH) in _findings(report)
    names = {result.name for result in _containers(report)["kisiler.json"].fields}
    assert names == {"$.personel.*.eposta", "$.personel.*.tel"}
    assert report.sources[1].location != str(folder)


def test_lone_surrogates_in_names_become_replacement_characters(tmp_path: Path) -> None:
    rng = random.Random(47)
    rows = ", ".join(f'{{"eposta\\ud83d": "{synthetic.email(rng)}"}}' for _ in range(10))
    (tmp_path / "bozuk.json").write_text(f"[{rows}]", encoding="utf-8")
    report = scan([tmp_path])
    [field] = _containers(report)["bozuk.json"].fields
    assert field.name == '$["eposta\ufffd"]'
    render_text(report).encode("utf-8")
    render_json(report).encode("utf-8")


def test_max_fields_counts_json_keys(tmp_path: Path) -> None:
    (tmp_path / "genis.json").write_text(json.dumps([{f"k{i}": i for i in range(5)}]), "utf-8")
    container = _containers(scan([tmp_path], ScanOptions(limits=Limits(max_fields=2))))[
        "genis.json"
    ]
    assert (container.fields_scanned, container.truncated) == (2, Truncation.MAX_FIELDS)


class _FirstRows:
    """A table read from its head: five identity numbers out of about a thousand rows."""

    name = "public.kisiler"
    kind = ContainerKind.TABLE

    def __init__(self, values: list[str]) -> None:
        self.values = values

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        ref = FieldRef("tc_kimlik", "tc_kimlik")
        for value in self.values:
            yield [(ref, value)]
        return ReadStats(5, 5, 1000, None, first_rows=True)


def test_a_first_rows_sample_is_never_exact() -> None:
    rng = random.Random(51)
    result = _Scan(ScanOptions()).container(_FirstRows([synthetic.tckn(rng) for _ in range(5)]))
    assert isinstance(result, ContainerResult)
    assert result.first_rows
    [field] = result.fields
    [found] = field.detections
    assert found.estimated_records == 1000  # scaled: five rows are not the whole table
