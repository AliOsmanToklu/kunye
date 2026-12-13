import io
import subprocess
import sys

import pytest

from kunye import __version__
from kunye.cli import ExitCode, main


def test_exit_codes_match_the_design() -> None:
    assert {code.name: code.value for code in ExitCode} == {
        "OK": 0,
        "THRESHOLD": 1,
        "USAGE": 2,
        "SOURCE_ERROR": 3,
        "INTERRUPTED": 130,
    }


def test_version_prints_name_and_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == ExitCode.OK
    assert capsys.readouterr().out == f"kunye {__version__}\n"


def test_help_is_turkish(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == ExitCode.OK
    out = capsys.readouterr().out
    assert "kullanım: " in out
    assert "Sürüm bilgisini gösterir" in out
    assert "usage:" not in out
    assert "show this help" not in out


def test_no_arguments_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert "kullanım: " in err
    assert "hata: " in err


def test_unknown_option_is_usage_error_with_turkish_prefix(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--nope"]) == ExitCode.USAGE
    assert "hata: " in capsys.readouterr().err


def test_help_survives_a_non_utf8_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    # English Windows pipes stdout as cp1252, which cannot encode "ı".
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)
    assert main(["--help"]) == ExitCode.OK
    stream.flush()
    assert "kullanım: " in raw.getvalue().decode("utf-8")


def test_module_entry_point() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "kunye", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == f"kunye {__version__}"
