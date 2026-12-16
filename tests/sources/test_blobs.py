"""File containers read whatever a blob holds, taking it once per read."""

import io
import json
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import openpyxl
import pytest

from kunye.limits import Limits
from kunye.models import ContainerKind, Skipped
from kunye.sources import Container
from kunye.sources.files._io import Opener
from kunye.sources.files.csv_ import CsvContainer
from kunye.sources.files.json_ import JsonContainer, JsonlContainer
from kunye.sources.files.text import TextContainer
from kunye.sources.files.walk import FoundFile
from kunye.sources.files.xlsx import xlsx_sheets
from kunye.sources.files.zipguard import check_zip


class CountingBlob:
    """A local file that counts how often it is taken, as a remote object would be
    downloaded: nested sessions share one."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.suffix = path.suffix
        self.local_path: Path | None = None
        self.taken = 0
        self.held = 0

    @contextmanager
    def session(self) -> Iterator[Opener]:
        if self.held == 0:
            self.taken += 1
        self.held += 1
        try:
            yield lambda: self.path.open("rb")
        finally:
            self.held -= 1


def _found(path: Path, kind: ContainerKind) -> tuple[FoundFile, CountingBlob]:
    blob = CountingBlob(path)
    return FoundFile(blob, path.name, kind, path.stat().st_size), blob


def _records(container: Container) -> int:
    return sum(1 for _ in container.read(1000))


@pytest.mark.parametrize(
    ("name", "text", "kind", "make"),
    [
        ("a.csv", "ad;soyad\nAli;Can\n", ContainerKind.CSV, CsvContainer),
        ("a.txt", "bir\niki\n", ContainerKind.TEXT, TextContainer),
        ("a.json", '[{"ad": "Ali"}]', ContainerKind.JSON, JsonContainer),
        ("a.json", '{"ad": "Ali"}\n{"ad": "Can"}\n', ContainerKind.JSON, JsonContainer),
        ("a.jsonl", '{"ad": "Ali"}\n', ContainerKind.JSONL, JsonlContainer),
    ],
)
def test_a_container_takes_its_blob_once_per_read(
    tmp_path: Path,
    name: str,
    text: str,
    kind: ContainerKind,
    make: type[CsvContainer] | type[TextContainer] | type[JsonContainer] | type[JsonlContainer],
) -> None:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    found, blob = _found(path, kind)
    container = make(found, Limits())
    assert blob.taken == 0  # not taken before it is read
    assert _records(container) >= 1
    assert (blob.taken, blob.held) == (1, 0)


def test_a_workbook_is_taken_once_for_all_its_sheets(tmp_path: Path) -> None:
    book = openpyxl.Workbook()
    first = book.active
    assert first is not None
    first.append(["Ad"])
    first.append(["Ali"])
    second = book.create_sheet("İki")
    second.append(["Ad"])
    second.append(["Can"])
    path = tmp_path / "k.xlsx"
    book.save(path)
    found, blob = _found(path, ContainerKind.XLSX_SHEET)
    counts = []
    for sheet in xlsx_sheets(found, Limits()):
        assert not isinstance(sheet, Skipped)
        counts.append(_records(sheet))
    assert counts == [1, 1]
    assert (blob.taken, blob.held) == (1, 0)


def test_zip_guard_reads_the_size_of_a_memory_file() -> None:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("[Content_Types].xml", json.dumps("x" * 100))
    assert check_zip(data, Limits()) is None
    assert data.tell() == 0
    assert check_zip(data, Limits(max_zip_bytes=10)) is not None
