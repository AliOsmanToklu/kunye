"""Design T1: no value read from the data reaches any output, whatever the options."""

import re
from pathlib import Path

import pytest

from kunye.cli import main
from tests.test_samples import make_samples


@pytest.mark.parametrize(
    "args",
    [[], ["--format", "json"], ["--no-samples"], ["--format", "json", "--no-samples"]],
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
    out = tmp_path / "rapor.txt"
    main(["scan", str(data), "--output", str(out), *args])
    main(["scan", str(data), *args])  # the stdout variant
    captured = capsys.readouterr()
    haystack = captured.out + captured.err + out.read_text(encoding="utf-8") + caplog.text
    digits = {re.sub("[^0-9]", "", value) for value in samples.values}
    forms = set(samples.values) | {form for form in digits if len(form) >= 6}
    assert "bozuk.json" in haystack  # the broken file was reached and reported
    assert not any(form in haystack for form in forms)  # no message: it would show the value
