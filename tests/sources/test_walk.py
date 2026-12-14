import os
import sys
from pathlib import Path

import pytest

from kunye.limits import Limits
from kunye.models import ContainerKind, ErrorCode, SkipCode, Skipped
from kunye.sources.files.walk import FoundFile, _is_offline, check_root, walk


def _touch(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x\n")


def _walk(root: Path, *, limits: Limits | None = None, exclude: tuple[str, ...] = ()) -> list:  # type: ignore[type-arg]
    return list(walk(root, limits=limits or Limits(), exclude=exclude))


def _found(items: list) -> list[str]:  # type: ignore[type-arg]
    return [item.name for item in items if isinstance(item, FoundFile)]


def _skipped(items: list) -> list[Skipped]:  # type: ignore[type-arg]
    return [item for item in items if isinstance(item, Skipped)]


def test_walk_finds_supported_files_with_relative_names(tmp_path: Path) -> None:
    _touch(tmp_path, "b.json", "a/b/c.csv", "a/z.TXT", "d.jsonl", "e.xlsx", "f.tsv")
    items = _walk(tmp_path)
    assert _found(items) == ["a/b/c.csv", "a/z.TXT", "b.json", "d.jsonl", "e.xlsx", "f.tsv"]
    kinds = {item.name: item.kind for item in items if isinstance(item, FoundFile)}
    assert kinds["a/b/c.csv"] is ContainerKind.CSV
    assert kinds["a/z.TXT"] is ContainerKind.TEXT
    assert kinds["e.xlsx"] is ContainerKind.XLSX_SHEET
    assert all(item.size == 2 for item in items if isinstance(item, FoundFile))


def test_single_file_root_uses_its_base_name(tmp_path: Path) -> None:
    _touch(tmp_path, "sub/kisiler.csv", "sub/resim.png")
    assert _found(_walk(tmp_path / "sub" / "kisiler.csv")) == ["kisiler.csv"]
    assert _walk(tmp_path / "sub" / "resim.png") == [
        Skipped("resim.png", SkipCode.UNSUPPORTED_TYPE, {"ext": ".png"})
    ]


def test_vcs_dirs_and_excludes_are_pruned(tmp_path: Path) -> None:
    _touch(
        tmp_path, ".git/x.csv", "node_modules/y.csv", "app.log", "keep.csv", "x/node_modules/z.csv"
    )
    items = _walk(tmp_path, exclude=("node_modules", "*.log"))
    assert _found(items) == ["keep.csv"]
    assert _skipped(items) == []
    assert _found(_walk(tmp_path, exclude=("x/*",))) == [
        "app.log",
        "keep.csv",
        "node_modules/y.csv",
    ]


def test_unsupported_files_are_summarised_per_extension(tmp_path: Path) -> None:
    _touch(tmp_path, "a.xls", *(f"img{index:02}.png" for index in range(53)))
    skipped = _skipped(_walk(tmp_path))
    assert skipped[0] == Skipped("a.xls", SkipCode.UNSUPPORTED_TYPE, {"ext": ".xls"})
    pngs = [item for item in skipped if item.params.get("ext") == ".png"]
    assert len(pngs) == 51
    assert all(item.code is SkipCode.UNSUPPORTED_TYPE for item in pngs[:50])
    assert pngs[-1] == Skipped("*.png", SkipCode.UNSUPPORTED_MORE, {"ext": ".png", "count": 3})


def test_max_files_and_max_depth(tmp_path: Path) -> None:
    _touch(tmp_path, "1.csv", "2.csv", "3.csv", "4.csv", "5.csv")
    items = _walk(tmp_path, limits=Limits(max_files=3))
    assert _found(items) == ["1.csv", "2.csv", "3.csv"]
    assert _skipped(items) == [Skipped("4.csv", SkipCode.LIMIT_REACHED, {"limit": "max_files"})]

    deep = tmp_path / "deep"
    _touch(deep, "x.csv", "a/y.csv", "a/b/c.csv")
    items = _walk(deep, limits=Limits(max_depth=1))
    assert _found(items) == ["a/y.csv", "x.csv"]
    assert _skipped(items) == [Skipped("a/b", SkipCode.LIMIT_REACHED, {"limit": "max_depth"})]


def test_symlink_is_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _touch(outside, "secret.csv")
    root = tmp_path / "root"
    _touch(root, "own.csv")
    try:
        (root / "link").symlink_to(outside, target_is_directory=True)
        (root / "file.csv").symlink_to(outside / "secret.csv")
    except OSError:
        pytest.skip("creating symlinks needs a privilege here")
    items = _walk(root)
    assert _found(items) == ["own.csv"]
    assert _skipped(items) == [
        Skipped("file.csv", SkipCode.LINK, {}),
        Skipped("link", SkipCode.LINK, {}),
    ]
    assert check_root(root / "link") is ErrorCode.LINK


def test_junction_is_not_followed(tmp_path: Path) -> None:
    if sys.platform != "win32":  # also tells mypy on other platforms to skip the rest
        pytest.skip("junctions are Windows-only")
    import _winapi

    outside = tmp_path / "outside"
    _touch(outside, "secret.csv")
    root = tmp_path / "root"
    _touch(root, "own.csv")
    _winapi.CreateJunction(str(outside), str(root / "junction"))
    items = _walk(root)
    assert _found(items) == ["own.csv"]
    assert _skipped(items) == [Skipped("junction", SkipCode.LINK, {})]
    assert check_root(root / "junction") is ErrorCode.LINK


@pytest.mark.skipif(sys.platform == "win32", reason="no FIFOs")
def test_fifo_is_skipped(tmp_path: Path) -> None:
    if sys.platform != "win32":
        os.mkfifo(tmp_path / "pipe.csv")
        assert _walk(tmp_path) == [Skipped("pipe.csv", SkipCode.NOT_REGULAR, {})]


def test_offline_attributes_are_recognised() -> None:
    assert _is_offline(0x1000)
    assert _is_offline(0x40000)
    assert _is_offline(0x400000 | 0x20)
    assert not _is_offline(0x20)


def test_check_root(tmp_path: Path) -> None:
    _touch(tmp_path, "a.csv")
    assert check_root(tmp_path / "yok") is ErrorCode.NOT_FOUND
    assert check_root(tmp_path) is None
    assert check_root(tmp_path / "a.csv") is None


def test_sqlite_found_by_header_not_extension(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kunye.sources import sqlite
    from kunye.sources.files import walk as walk_module

    header = sqlite.SQLITE_HEADER + b"\x10\x00"
    (tmp_path / "veri.db").write_bytes(header)
    (tmp_path / "veri").write_bytes(header)
    (tmp_path / "notlar.db").write_bytes(b"not a database")
    (tmp_path / "resim.png").write_bytes(header)
    (tmp_path / "kilitli.sqlite").write_bytes(header)
    checked: list[str] = []

    def is_sqlite(path: Path) -> bool:
        checked.append(path.name)
        if path.name == "kilitli.sqlite":
            raise PermissionError
        return sqlite.is_sqlite(path)

    monkeypatch.setattr(walk_module, "is_sqlite", is_sqlite)
    items = _walk(tmp_path)
    tables = [item for item in items if isinstance(item, FoundFile)]
    assert [(item.name, item.kind) for item in tables] == [
        ("veri", ContainerKind.TABLE),
        ("veri.db", ContainerKind.TABLE),
    ]
    assert _skipped(items) == [
        Skipped("kilitli.sqlite", SkipCode.PERMISSION_DENIED, {}),
        Skipped("notlar.db", SkipCode.UNSUPPORTED_TYPE, {"ext": ".db"}),
        Skipped("resim.png", SkipCode.UNSUPPORTED_TYPE, {"ext": ".png"}),
    ]
    assert "resim.png" not in checked  # an unrelated file is never opened


def test_a_root_that_cannot_be_checked_is_not_sqlite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kunye.sources.files import walk as walk_module

    (tmp_path / "veri.db").write_bytes(b"SQLite format 3\x00")
    assert walk_module.is_sqlite_file(tmp_path / "veri.db")
    assert not walk_module.is_sqlite_file(tmp_path)

    def denied(path: Path) -> bool:
        raise PermissionError

    monkeypatch.setattr(walk_module, "is_sqlite", denied)
    assert not walk_module.is_sqlite_file(tmp_path / "veri.db")
