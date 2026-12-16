import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

import kunye

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "make_samples.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("make_samples", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up by name
    spec.loader.exec_module(module)
    return module


make_samples = _load()


def test_samples_give_exactly_the_expected_findings(tmp_path: Path) -> None:
    samples = make_samples.build_samples(tmp_path, seed=2026)
    report = kunye.scan([tmp_path])
    found = {
        (container.name, result.name, detection.data_type.value, detection.confidence.value)
        for source in report.sources
        for container in source.containers
        for result in container.fields
        for detection in result.detections
    }
    expected = {tuple(item.values()) for item in samples.expected["findings"]}
    assert found == expected
    skipped = {(item.item, item.code.value) for item in report.sources[0].skipped}
    assert skipped == {tuple(item.values()) for item in samples.expected["skipped"]}
    assert all(container.truncated is None for container in report.sources[0].containers)


def test_findings_list_their_keys_in_order(tmp_path: Path) -> None:
    samples = make_samples.build_samples(tmp_path, seed=2026)
    for item in samples.expected["findings"]:
        assert list(item) == ["container", "field", "data_type", "confidence"]
    for item in samples.expected["skipped"]:
        assert list(item) == ["item", "code"]


def test_another_seed_gives_the_same_findings(tmp_path: Path) -> None:
    samples = make_samples.build_samples(tmp_path, seed=7)
    report = kunye.scan([tmp_path])
    found = {
        (container.name, result.name, detection.data_type.value, detection.confidence.value)
        for source in report.sources
        for container in source.containers
        for result in container.fields
        for detection in result.detections
    }
    assert found == {tuple(item.values()) for item in samples.expected["findings"]}


def test_values_hold_what_was_written(tmp_path: Path) -> None:
    samples = make_samples.build_samples(tmp_path, seed=2026)
    text = (tmp_path / "notlar.txt").read_text(encoding="utf-8")
    numbers = set(re.findall("(?<![0-9])[0-9]{11}(?![0-9])", text))
    assert numbers
    assert numbers <= samples.values
    assert all(value.strip() == value and value for value in samples.values)


def test_main_writes_files_and_manifest(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "ornek"
    assert make_samples.main(["--seed", "5", "--out", str(out)]) == 0
    manifest = json.loads((out / "expected.json").read_text(encoding="utf-8"))
    assert manifest["seed"] == 5
    assert {"findings", "skipped"} <= set(manifest)
    written = sorted(path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file())
    assert written == [
        "arsiv/eski.xls",
        "crm.db",
        "expected.json",
        "musteriler.csv",
        "notlar.txt",
        "olaylar.jsonl",
        "personel.xlsx",
        "siparisler.json",
    ]
    stdout = capsys.readouterr().out
    assert stdout == "wrote 8 files\n"
    samples = make_samples.build_samples(tmp_path / "again", seed=5)
    assert not any(value in stdout for value in samples.values)
    assert (out / "musteriler.csv").read_bytes() == (
        tmp_path / "again" / "musteriler.csv"
    ).read_bytes()


def test_samples_hold_a_sqlite_database(tmp_path: Path) -> None:
    samples = make_samples.build_samples(tmp_path, seed=2026)
    findings = {tuple(item.values()) for item in samples.expected["findings"]}
    arrow = "\u203a"
    assert {
        (f"crm.db {arrow} musteriler", "tc_kimlik", "tckn", "high"),
        (f"crm.db {arrow} musteriler", "telefon", "phone", "high"),
        (f"crm.db {arrow} musteriler", "eposta", "email", "high"),
        (f"crm.db {arrow} musteriler", "iban", "iban", "high"),
        (f"crm.db {arrow} siparisler", "plaka", "plate", "high"),
    } <= findings
    skipped = {tuple(item.values()) for item in samples.expected["skipped"]}
    assert (f"crm.db {arrow} musteriler {arrow} foto", "unsupported_column") in skipped
    report = kunye.scan([tmp_path])
    tables = {
        container.name: container
        for container in report.sources[0].containers
        if container.name.startswith("crm.db")
    }
    assert set(tables) == {f"crm.db {arrow} musteriler", f"crm.db {arrow} siparisler"}
    assert report.sources[0].status.value == "ok"
