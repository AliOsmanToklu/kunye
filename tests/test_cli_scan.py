import json
import os
import random
import stat
from pathlib import Path

import jsonschema
import pytest

from kunye import synthetic
from kunye.cli import ExitCode, main, shown_argument

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "report.v1.json"


def _data(root: Path) -> Path:
    """A folder whose one file holds a high-confidence TCKN column."""
    folder = root / "veri"
    folder.mkdir()
    rng = random.Random(31)
    lines = ["TC Kimlik No"] + [synthetic.tckn(rng) for _ in range(30)]
    (folder / "musteri.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return folder


def test_scan_text_to_stdout(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _data(tmp_path)
    assert main(["scan", str(folder)]) == ExitCode.OK
    captured = capsys.readouterr()
    assert captured.out.startswith("Künye kişisel veri envanteri · ")
    assert "YÜKSEK GÜVEN" in captured.out
    assert f"Taranıyor: {folder}" in captured.err
    assert "Tarama bitti: 1 dosya/tablo, 1 alan, 1 bulgu." in captured.err
    assert "Rapor yazıldı" not in captured.err


def test_scan_json_to_file_is_private(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _data(tmp_path)
    output = tmp_path / "rapor.json"
    output.write_text("eski içerik, daha uzun bir metin " * 10, encoding="utf-8")
    assert main(["scan", str(folder), "--format", "json", "--output", str(output)]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"Rapor yazıldı: {output}" in captured.err
    raw = output.read_bytes()
    assert b"\r\n" not in raw
    data = json.loads(raw.decode("utf-8"))
    jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).validate(data)
    if os.name == "posix":
        assert stat.S_IMODE(output.stat().st_mode) == 0o600


def test_quiet_and_no_samples(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _data(tmp_path)
    assert main(["scan", str(folder), "--quiet", "--no-samples"]) == ExitCode.OK
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "Örnekler:" not in captured.out
    assert "Gerekçe:" in captured.out


def test_sample_size_reaches_the_scan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _data(tmp_path)
    assert main(["scan", str(folder), "--format", "json", "--sample-size", "7", "--quiet"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["settings"]["sample_size"] == 7
    assert data["sources"][0]["containers"][0]["rows_sampled"] == 7


def test_exclude_reaches_the_scan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _data(tmp_path)
    assert main(["scan", str(folder), "--exclude", "*.csv", "--exclude", "x", "--quiet"]) == 0
    assert "Kişisel veri bulunmadı." in capsys.readouterr().out


def test_fail_on_levels(tmp_path: Path) -> None:
    folder = _data(tmp_path)
    assert main(["scan", str(folder), "--fail-on", "high", "--quiet"]) == ExitCode.THRESHOLD
    assert main(["scan", str(folder), "--fail-on", "low", "--quiet"]) == ExitCode.THRESHOLD
    assert main(["scan", str(folder), "--quiet"]) == ExitCode.OK
    empty = tmp_path / "bos"
    empty.mkdir()
    assert main(["scan", str(empty), "--fail-on", "low", "--quiet"]) == ExitCode.OK


def test_failed_source_exit_code_beats_fail_on(tmp_path: Path) -> None:
    folder = _data(tmp_path)
    missing = tmp_path / "yok"
    args = ["scan", str(missing), str(folder), "--fail-on", "low", "--quiet"]
    assert main(args) == ExitCode.SOURCE_ERROR


def test_usage_errors_do_not_echo_values(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scan"]) == ExitCode.USAGE
    assert "Taranacak bir dosya ya da klasör belirtilmedi." in capsys.readouterr().err

    for value in ("abc", "0", "100001"):
        assert main(["scan", "x", "--sample-size", value]) == ExitCode.USAGE
        err = capsys.readouterr().err
        assert "--sample-size seçeneğinin değeri geçersiz ya da eksik." in err
        assert value not in err.replace("--sample-size", "")

    assert main(["scan", "x", "--format", "gizli"]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert "--format seçeneğinin" in err
    assert "gizli" not in err

    assert main(["scan", "--zzz=gizli", "x"]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert "Tanınmayan argüman: --zzz" in err
    assert "gizli" not in err

    assert main(["scan", "-pgizli", "x"]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert "Tanınmayan argüman: -p" in err
    assert "gizli" not in err

    assert main(["gizli"]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert "Komut anlaşılamadı." in err
    assert "gizli" not in err

    assert main(["scan", "postgresql://u:gizlisifre@h/db"]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert "Adres biçimindeki kaynaklar" in err
    assert "gizlisifre" not in err
    assert "Taranıyor" not in err


def test_unknown_arguments_show_their_option_name_only() -> None:
    assert shown_argument("--zzz=gizli") == "--zzz"
    assert shown_argument("-pgizli") == "-p"
    assert shown_argument("gizli") == "…"
    assert shown_argument("--a\x1bb") == "--a\ufffdb"


def test_sources_may_follow_options(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _data(tmp_path)
    other = tmp_path / "bos"
    other.mkdir()
    assert main(["scan", str(other), "--quiet", "--format", "json", str(folder)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [source["location"] for source in data["sources"]] == [str(other), str(folder)]


def test_scan_help_is_turkish(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scan", "--help"]) == ExitCode.OK
    out = capsys.readouterr().out
    assert "kullanım: kunye scan" in out
    assert "KAYNAK" in out
    assert "kaynaklar:" in out
    assert "positional arguments" not in out
    assert "usage:" not in out


def test_missing_output_dir_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _data(tmp_path)
    output = tmp_path / "yok" / "rapor.txt"
    assert main(["scan", str(folder), "--output", str(output)]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert "Rapor dosyasının klasörü bulunamadı." in err
    assert "Taranıyor" not in err
    assert not output.parent.exists()


def test_output_write_error_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _data(tmp_path)
    assert main(["scan", str(folder), "--output", str(tmp_path), "--quiet"]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert "Rapor yazılamadı (" in err
    assert str(tmp_path) not in err


def test_interrupt_exits_130(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupted(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("kunye.cli.scan", interrupted)
    output = tmp_path / "rapor.txt"
    assert main(["scan", str(tmp_path), "--output", str(output)]) == ExitCode.INTERRUPTED
    captured = capsys.readouterr()
    assert "Tarama durduruldu." in captured.err
    assert captured.out == ""
    assert not output.exists()


def test_internal_error_shows_type_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise ValueError("gizli değer")

    monkeypatch.setattr("kunye.cli.scan", broken)
    monkeypatch.delenv("KUNYE_DEBUG", raising=False)
    assert main(["scan", str(tmp_path)]) == ExitCode.SOURCE_ERROR
    err = capsys.readouterr().err
    assert "Beklenmeyen bir hata oluştu (ValueError)." in err
    assert "gizli" not in err
    assert "test_cli_scan.py" not in err

    monkeypatch.setenv("KUNYE_DEBUG", "1")
    assert main(["scan", str(tmp_path)]) == ExitCode.SOURCE_ERROR
    err = capsys.readouterr().err
    assert "gizli" not in err
    assert "test_cli_scan.py:" in err
    assert ", broken" in err


def test_a_report_that_cannot_be_encoded_leaves_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _data(tmp_path)
    output = tmp_path / "rapor.txt"
    output.write_text("eski rapor\n", encoding="utf-8")
    monkeypatch.setattr("kunye.cli.render_text", lambda report: "bozuk \ud800\n")
    assert main(["scan", str(folder), "--output", str(output), "--quiet"]) == 3
    assert "UnicodeEncodeError" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "eski rapor\n"
