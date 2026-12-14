import random
import zipfile
from pathlib import Path

from kunye.limits import Limits
from kunye.models import SkipCode
from kunye.sources.files.zipguard import check_zip

_MB = 1_000_000
_TYPES = "[Content_Types].xml"


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def _check(path: Path, limits: Limits | None = None) -> object:
    with path.open("rb") as file:
        return check_zip(file, limits or Limits())


def test_zip_guard_limits(tmp_path: Path) -> None:
    many = _zip(tmp_path / "many.xlsx", {_TYPES: b"<x/>"} | {f"m{i}": b"x" for i in range(9)})
    assert _check(many) is None
    assert _check(many, Limits(max_zip_members=5)) == (
        SkipCode.ZIP_LIMITS,
        {"limit": "max_zip_members"},
    )

    noise = random.Random(7).randbytes(5 * _MB)
    total = _zip(tmp_path / "total.xlsx", {_TYPES: b"<x/>", "big": noise[: 2 * _MB]})
    assert _check(total, Limits(max_zip_uncompressed=_MB)) == (
        SkipCode.ZIP_LIMITS,
        {"limit": "max_zip_uncompressed"},
    )

    bomb = _zip(tmp_path / "bomb.xlsx", {_TYPES: b"<x/>", "zeros": bytes(5 * _MB)})
    assert _check(bomb) == (SkipCode.ZIP_LIMITS, {"limit": "max_zip_ratio"})
    assert _check(_zip(tmp_path / "noise.xlsx", {_TYPES: b"<x/>", "noise": noise})) is None

    # Members at or below zip_ratio_min_member are not ratio-checked: tiny XML parts
    # compress far better than 100:1 in ordinary workbooks.
    small = _zip(tmp_path / "small.xlsx", {_TYPES: b"<x/>", "zeros": bytes(_MB)})
    assert _check(small) is None

    assert _check(many, Limits(max_zip_bytes=100)) == (
        SkipCode.TOO_LARGE,
        {"limit": "max_zip_bytes"},
    )


def test_not_a_zip_or_no_content_types(tmp_path: Path) -> None:
    text = tmp_path / "text.xlsx"
    text.write_bytes(b"not a zip")
    assert _check(text) == (SkipCode.NOT_XLSX, {})

    plain = _zip(tmp_path / "plain.xlsx", {"readme.txt": b"hello"})
    assert _check(plain) == (SkipCode.NOT_XLSX, {})


def test_check_zip_leaves_the_file_at_its_start(tmp_path: Path) -> None:
    path = _zip(tmp_path / "ok.xlsx", {_TYPES: b"<x/>"})
    with path.open("rb") as file:
        file.seek(5)
        assert check_zip(file, Limits()) is None
        assert file.tell() == 0
