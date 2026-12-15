import importlib.util
import json
import os
import random
import stat
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import jsonschema
import pytest

from kunye import synthetic
from kunye.cli import ExitCode, main, shown_argument
from kunye.i18n import t
from tests.s3_fixtures import BUCKET, no_aws, put, s3

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

__all__ = ["no_aws", "s3"]  # the fixtures pytest finds here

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
    assert "Taranacak bir dosya, klasör ya da --db-env belirtilmedi." in capsys.readouterr().err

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
    assert "Veritabanı adresi komut satırına yazılamaz" in err
    assert "gizlisifre" not in err
    assert "Taranıyor" not in err

    assert main(["scan", "ftp://gizli-kova/anahtar"]) == ExitCode.USAGE
    err = capsys.readouterr().err
    assert t("cli.url_source") in err
    assert "gizli" not in err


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


def test_db_env_errors_never_echo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "postgresql://u:Zqgizli@h/db"  # noqa: S105 - made up, must never be echoed
    monkeypatch.delenv("KUNYE_YOK", raising=False)
    monkeypatch.setenv("KUNYE_BOS", "")
    monkeypatch.setenv("KUNYE_BOZUK", "Zqgizli")
    monkeypatch.setenv("KUNYE_S3", "s3://Zqgizli/anahtar")
    monkeypatch.setenv("KUNYE_IYI", secret)
    cases = [
        (["scan"], t("cli.no_sources")),
        (["scan", secret], t("cli.positional_dsn")),
        (["scan", "host=db user=kunye password=Zqgizli dbname=crm"], t("cli.positional_dsn")),
        (["scan", "Server=db;Uid=kunye;Pwd=Zqgizli"], t("cli.positional_dsn")),
        (["scan", "--db-env", secret], t("cli.db_env_bad_name", position=1)),
        (["scan", "--db-env", "1KUNYE"], t("cli.db_env_bad_name", position=1)),
        (["scan", "--db-env", "KUNYE_YOK"], t("cli.db_env_missing", position=1)),
        (
            ["scan", "--db-env", "KUNYE_IYI", "--db-env", "KUNYE_BOS"],
            t("cli.db_env_missing", position=2),
        ),
        (["scan", "--db-env", "KUNYE_BOZUK"], t("cli.db_env_bad_url", position=1)),
        (["scan", "--db-env", "KUNYE_S3"], t("cli.db_env_bad_url", position=1)),
    ]
    for args, message in cases:
        assert main(args) == ExitCode.USAGE, message
        err = capsys.readouterr().err
        assert t("cli.error", message=message) in err, message
        for hidden in ("Zqgizli", "KUNYE_YOK", "KUNYE_BOS", "KUNYE_BOZUK", "KUNYE_S3", "1KUNYE"):
            assert hidden not in err, message


def test_missing_driver_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util

    real = importlib.util.find_spec
    gone = {"psycopg", "pymysql"}

    def find_spec(name: str, package: str | None = None) -> object:
        return None if name in gone else real(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", find_spec)
    for variable, url, extra in [
        ("KUNYE_PG", "postgresql://u:Zqgizli@127.0.0.1/db", "postgres"),
        ("KUNYE_MY", "mariadb://u:Zqgizli@127.0.0.1/db", "mysql"),
    ]:
        monkeypatch.setenv(variable, url)
        assert main(["scan", "--db-env", variable]) == ExitCode.USAGE
        err = capsys.readouterr().err
        assert f'pip install "kunye[{extra}]"' in err
        assert "Zqgizli" not in err and variable not in err


def test_db_env_sources_follow_positional_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import kunye.cli
    from kunye import scan as real_scan
    from kunye.models import ScanReport
    from kunye.scan import ScanOptions

    seen: list[list[str]] = []

    def fake_scan(sources: list[str], options: ScanOptions) -> ScanReport:
        seen.append(list(sources))
        return real_scan([], options)

    monkeypatch.setattr(kunye.cli, "scan", fake_scan)
    monkeypatch.setenv("KUNYE_A", "postgresql://u:Zqgizli@127.0.0.1/a")
    monkeypatch.setenv("KUNYE_B", "mysql://u@127.0.0.1/b")
    args = ["scan", "--db-env", "KUNYE_A", str(tmp_path), "--db-env", "KUNYE_B", "--quiet"]
    assert main(args) == ExitCode.OK
    assert seen == [[str(tmp_path), "postgresql://u:Zqgizli@127.0.0.1/a", "mysql://u@127.0.0.1/b"]]
    assert "Zqgizli" not in "".join(capsys.readouterr())


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_failed_database_exits_3(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("KUNYE_KAPALI", "postgresql://u:Zqgizli@127.0.0.1:1/db?connect_timeout=2")
    assert main(["scan", "--db-env", "KUNYE_KAPALI", "--format", "json"]) == ExitCode.SOURCE_ERROR
    out, err = capsys.readouterr()
    [source] = json.loads(out)["sources"]
    assert (source["status"], source["error"]) == ("failed", {"code": "connection_failed"})
    assert source["location"] == "postgresql://u:***@127.0.0.1:1/db"
    assert "Zqgizli" not in out + err and "KUNYE_KAPALI" not in out + err
    assert "Taranıyor: postgresql://u:***@127.0.0.1:1/db" in err


_STARTS = {
    "text": "Künye".encode(),
    "json": b"{",
    "html": b"<!DOCTYPE html>",
    "pdf": b"%PDF-",
    "csv": "﻿Departman;".encode(),
    "xlsx": b"PK",
}


@pytest.mark.parametrize("form", sorted(_STARTS))
def test_every_format_is_written_to_a_file(tmp_path: Path, form: str) -> None:
    folder = _data(tmp_path)
    output = tmp_path / f"rapor.{form}"
    code = main(["scan", str(folder), "--format", form, "--output", str(output), "--quiet"])
    assert code == ExitCode.OK
    assert output.read_bytes().startswith(_STARTS[form])


def _no_scan(*args: object, **kwargs: object) -> None:
    raise AssertionError("nothing may be scanned")


@pytest.mark.parametrize("form", ["pdf", "xlsx"])
def test_binary_format_needs_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    form: str,
) -> None:
    monkeypatch.setattr("kunye.cli.scan", _no_scan)
    assert main(["scan", str(tmp_path), "--format", form]) == ExitCode.USAGE
    captured = capsys.readouterr()
    assert captured.out == ""
    assert t("cli.binary_needs_output", format=form) in captured.err


@pytest.mark.parametrize(
    ("form", "module", "extra"),
    [("html", "jinja2", "html"), ("pdf", "fpdf", "pdf"), ("xlsx", "openpyxl", "xlsx")],
)
def test_missing_report_extra_is_a_usage_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    form: str,
    module: str,
    extra: str,
) -> None:
    real = importlib.util.find_spec

    def find_spec(name: str, package: str | None = None) -> object:
        return None if name == module else real(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", find_spec)
    monkeypatch.setattr("kunye.cli.scan", _no_scan)
    output = tmp_path / "rapor"
    args = ["scan", str(tmp_path), "--format", form, "--output", str(output)]
    assert main(args) == ExitCode.USAGE
    assert t("cli.missing_extra", extra=extra) in capsys.readouterr().err
    assert not output.exists()


def test_csv_to_stdout_has_single_crlf(tmp_path: Path) -> None:
    # A real process: on Windows a text stream would turn each CRLF into CR CR LF.
    folder = _data(tmp_path)
    command = [sys.executable, "-m", "kunye", "scan", str(folder), "--format", "csv", "--quiet"]
    result = subprocess.run(command, capture_output=True, check=False)
    assert result.returncode == ExitCode.OK
    assert result.stdout.startswith(_STARTS["csv"])
    assert result.stdout.count(b"\r\n") == 2
    assert b"\r\r" not in result.stdout


def test_s3_source_is_scanned(s3: "S3Client", capsys: pytest.CaptureFixture[str]) -> None:
    rng = random.Random(3)
    put(s3, "kisiler.csv", "TC Kimlik No\n" + "\n".join(synthetic.tckn(rng) for _ in range(20)))
    assert main(["scan", f"s3://{BUCKET}", "--fail-on", "high"]) == ExitCode.THRESHOLD
    captured = capsys.readouterr()
    assert 'kisiler.csv › "TC Kimlik No"' in captured.out
    assert f"Taranıyor: s3://{BUCKET}/" in captured.err


def test_a_missing_s3_bucket_exits_3(s3: "S3Client", capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scan", "s3://kunye-yok", "--quiet"]) == ExitCode.SOURCE_ERROR
    assert f"s3://kunye-yok/: {t('error.s3.not_found')}" in capsys.readouterr().out


@pytest.mark.parametrize("url", ["s3://u:Zqgizli@kova/x", "s3://ZQGIZLI", "s3://kova?Zqgizli"])
def test_a_bad_s3_url_is_a_usage_error_without_echo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], url: str
) -> None:
    monkeypatch.setattr("kunye.cli.scan", _no_scan)
    assert main(["scan", url]) == ExitCode.USAGE
    error = capsys.readouterr().err
    assert t("cli.s3_bad_url") in error
    assert "zqgizli" not in error.lower()


def test_s3_without_boto3_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real = importlib.util.find_spec

    def find_spec(name: str, package: str | None = None) -> object:
        return None if name == "boto3" else real(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", find_spec)
    monkeypatch.setattr("kunye.cli.scan", _no_scan)
    assert main(["scan", "s3://kova"]) == ExitCode.USAGE
    assert t("cli.missing_extra", extra="s3") in capsys.readouterr().err
