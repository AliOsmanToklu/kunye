from pathlib import Path

import pytest

from kunye.cli import ExitCode, main
from kunye.i18n import t
from kunye.models import Confidence
from kunye.report import render_json
from tests.test_compare import _column, scanned


def _files(tmp_path: Path) -> tuple[str, str]:
    """An old report with one finding, and a new one that adds a high-confidence one."""
    old = tmp_path / "eski.json"
    new = tmp_path / "yeni.json"
    old.write_text(render_json(scanned(_column("a", Confidence.LOW))), encoding="utf-8")
    fields = (_column("a", Confidence.LOW), _column("b", Confidence.HIGH))
    new.write_text(render_json(scanned(*fields)), encoding="utf-8")
    return str(old), str(new)


def test_compare_to_stdout_and_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    old, new = _files(tmp_path)
    assert main(["compare", old, new]) == ExitCode.OK
    captured = capsys.readouterr()
    assert "YENİ BULGULAR" in captured.out
    output = tmp_path / "fark.json"
    args = ["compare", old, "--format", "json", new, "--output", str(output)]
    assert main(args) == ExitCode.OK
    assert output.read_bytes().startswith(b"{")
    assert t("cli.written", path=str(output)) in capsys.readouterr().err


def test_compare_exit_codes(tmp_path: Path) -> None:
    old, new = _files(tmp_path)
    assert main(["compare", old, new, "--fail-on", "high", "--quiet"]) == ExitCode.THRESHOLD
    assert main(["compare", new, old, "--fail-on", "low", "--quiet"]) == ExitCode.OK  # gone only
    assert main(["compare", new, new, "--fail-on", "low", "--quiet"]) == ExitCode.OK


def test_fail_on_counts_a_rise_but_not_a_fall(tmp_path: Path) -> None:
    low, high = tmp_path / "low.json", tmp_path / "high.json"
    low.write_text(render_json(scanned(_column("a", Confidence.LOW))), encoding="utf-8")
    high.write_text(render_json(scanned(_column("a", Confidence.HIGH))), encoding="utf-8")
    args = ["--fail-on", "medium", "--quiet"]
    assert main(["compare", str(low), str(high), *args]) == ExitCode.THRESHOLD
    assert main(["compare", str(high), str(low), *args]) == ExitCode.OK


@pytest.mark.parametrize("position", [1, 2])
def test_a_bad_report_is_named_by_position_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], position: int
) -> None:
    good, _ = _files(tmp_path)
    name_typed = "sifrem-gizli.json"
    pair = [good, good]
    pair[position - 1] = str(tmp_path / name_typed)
    assert main(["compare", *pair]) == ExitCode.USAGE
    error = capsys.readouterr().err
    problem = t("compare.problem.not_found")
    assert t("cli.compare.bad_report", position=position, problem=problem) in error
    assert name_typed not in error


def test_compare_usage_and_help_are_turkish(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["compare", "--help"]) == ExitCode.OK
    helped = capsys.readouterr().out
    assert helped.startswith("kullanım: kunye compare")
    assert "ESKİ" in helped
    assert main(["compare", "tek"]) == ExitCode.USAGE
    assert t("cli.bad_usage") in capsys.readouterr().err
