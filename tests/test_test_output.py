"""A failing test must not print a generated value: CI logs can be public, and a
checksum-valid number may belong to a real person (design §8, T11)."""

import random
import subprocess
import sys
from pathlib import Path

from kunye import synthetic

ROOT = Path(__file__).resolve().parents[1]

FAILING_TEST = """
import random
from kunye import synthetic

def test_fails() -> None:
    value = synthetic.tckn(random.Random(4242))
    assert [value] == []
"""


def test_failing_assertion_does_not_print_the_value(tmp_path: Path) -> None:
    probe = tmp_path / "test_probe.py"
    probe.write_text(FAILING_TEST, encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(ROOT / "pyproject.toml"),
            "--rootdir",
            str(tmp_path),
            "-p",
            "no:cacheprovider",
            "-q",
            str(probe),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    assert result.returncode == 1
    assert "test_fails" in result.stdout
    value = synthetic.tckn(random.Random(4242))
    leaked = value in result.stdout or value in result.stderr
    assert not leaked
