"""Design T1: no value read from the data reaches any output, whatever the options."""

import io
import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from kunye.cli import main
from kunye.detectors import DataType, Validity, get
from kunye.sources.sqlite import quote_sqlite
from tests.test_samples import make_samples
from tests.test_scan import date_formatted_ids


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--format", "json"],
        ["--no-samples"],
        ["--format", "json", "--no-samples"],
        ["--format", "html"],
        ["--format", "pdf"],
        ["--format", "csv"],
        ["--format", "xlsx"],
    ],
)
def test_no_generated_value_reaches_any_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    args: list[str],
) -> None:
    data = tmp_path / "data"
    samples = make_samples.build_samples(data, seed=99)
    first = next(iter(sorted(samples.values)))
    (data / "bozuk.json").write_text('{"tc": "' + first + '", ]', encoding="utf-8")
    # Names that hold values: a CV and a folder named after identity numbers, and a JSON
    # map keyed by them.
    tckn = get(DataType.TCKN)
    ids = sorted(v for v in samples.values if tckn.validate(v) is Validity.VALID)[:4]
    (data / f"{ids[0]}_ozgecmis.pdf").write_bytes(b"%PDF-1.4\n")
    (data / ids[1]).mkdir()
    (data / ids[1] / "not.txt").write_text("merhaba\n", encoding="utf-8")
    people = {value: {"ad": "Ali"} for value in ids[2:]}
    (data / "harita.json").write_text(json.dumps({"kisiler": people}), encoding="utf-8")
    # A SQLite file whose table is named after an identity number and whose column is
    # named after an e-mail address, with values in its cells.
    email = get(DataType.EMAIL)
    address = sorted(v for v in samples.values if email.validate(v) is Validity.VALID)[0]
    with closing(sqlite3.connect(data / "adlar.db")) as database:
        table, column = quote_sqlite(ids[0]), quote_sqlite(address)
        database.execute(f"CREATE TABLE {table} ({column} TEXT, telefon TEXT)")
        cells = [(value, value) for value in sorted(samples.values)[:50]]
        database.executemany(f"INSERT INTO {table} VALUES (?, ?)", cells)
        database.commit()
    out = tmp_path / "rapor"
    main(["scan", str(data), "--output", str(out), *args])
    main(["scan", str(data), *args])  # the stdout variant
    captured = capsys.readouterr()
    form = args[1] if args[:1] == ["--format"] else "text"
    haystack = captured.out + captured.err + _report_text(out, form) + caplog.text
    digits = {re.sub("[^0-9]", "", value) for value in samples.values}
    forms = set(samples.values) | {value for value in digits if len(value) >= 6}
    if form in ("csv", "xlsx"):  # the inventory lists detections only
        assert "crm.db" in haystack
    else:
        assert "bozuk.json" in haystack  # the broken file was reached and reported
        assert "adlar.db" in haystack  # and the database, by its masked table name
    if form == "pdf":  # extraction splits lines where the page wraps them
        haystack, forms = _squash(haystack), {_squash(value) for value in forms}
    assert not any(value in haystack for value in forms)  # no message: it would show the value


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _report_text(path: Path, form: str) -> str:
    """The report file as searchable text."""
    if form == "pdf":
        return "".join(page.extract_text() for page in PdfReader(path).pages)
    if form == "xlsx":
        with path.open("rb") as file:
            workbook = load_workbook(io.BytesIO(file.read()))
        return "\n".join(str(cell.value) for row in workbook["Envanter"].rows for cell in row)
    return path.read_text(encoding="utf-8")


def test_no_value_reaches_the_stderr_of_a_real_process(tmp_path: Path) -> None:
    # In a real process, warnings reach stderr; under pytest they are captured.
    values = date_formatted_ids(tmp_path)
    env = {key: value for key, value in os.environ.items() if key != "PYTHONWARNINGS"}
    result = subprocess.run(
        [sys.executable, "-m", "kunye", "scan", str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert result.returncode == 0
    assert not any(value in result.stdout + result.stderr for value in values)


@pytest.mark.parametrize("form", ["text", "json"])
def test_no_generated_value_reaches_a_comparison(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], form: str
) -> None:
    data, empty = tmp_path / "data", tmp_path / "bos"
    samples = make_samples.build_samples(data, seed=99)
    empty.mkdir()
    old, new = tmp_path / "eski.json", tmp_path / "yeni.json"
    main(["scan", str(empty), "--format", "json", "--output", str(old), "--quiet"])
    main(["scan", str(data), "--format", "json", "--output", str(new), "--quiet"])
    capsys.readouterr()
    main(["compare", str(old), str(new), "--format", form])  # every finding is new
    main(["compare", str(new), str(old), "--format", form])  # and then gone
    captured = capsys.readouterr()
    haystack = captured.out + captured.err
    digits = {re.sub("[^0-9]", "", value) for value in samples.values}
    forms = set(samples.values) | {value for value in digits if len(value) >= 6}
    assert "crm.db" in haystack
    assert not any(value in haystack for value in forms)
