"""No checksum-valid identity, IBAN or card number, and no real-looking phone number,
may live in the repository.

Such a number may belong to a real person (design §8, T11). The check covers every file
git would commit: tracked files plus new files that are not ignored. Failures name the
file, line and type only, never the value.
"""

import random
import shutil
import subprocess
from pathlib import Path

import pytest

from kunye import synthetic
from kunye.detectors import DataType, Validity, get
from kunye.detectors._text import normalize

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 2 * 1024 * 1024
CHECKED = (DataType.TCKN, DataType.IBAN, DataType.CARD, DataType.PHONE)


def _valid_identifiers(text: str) -> list[tuple[int, str]]:
    """(line number, data type) of every valid value of a checked type in ``text``."""
    normalized = normalize(text)
    found = []
    for data_type in CHECKED:
        detector = get(data_type)
        for candidate in detector.find(normalized):
            if detector.validate(candidate.value) is Validity.VALID:
                line = normalized.count("\n", 0, candidate.start) + 1
                found.append((line, data_type.value))
    return found


def _repository_files() -> list[Path]:
    git = shutil.which("git")
    if git is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    listing = subprocess.run(
        [git, "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        capture_output=True,
        check=True,
    ).stdout
    return [ROOT / name for name in listing.decode("utf-8").split("\0") if name]


def test_scan_reports_location_and_type_only() -> None:
    value = synthetic.tckn(random.Random(11))
    found = _valid_identifiers(f"first line\nsecond {value} line\n")
    assert found == [(2, "tckn")]
    assert value not in repr(found)


def test_no_valid_identifiers_in_repository_files() -> None:
    problems: list[tuple[str, int, str]] = []
    for path in _repository_files():
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        relative = path.relative_to(ROOT).as_posix()
        problems.extend((relative, line, data_type) for line, data_type in _valid_identifiers(text))
    assert problems == []
