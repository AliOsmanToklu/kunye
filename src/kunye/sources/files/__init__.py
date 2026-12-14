"""Files and folders as a source (design §12.1)."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path

from kunye.limits import Limits
from kunye.models import ContainerKind, Skipped, SourceKind
from kunye.sources import Container
from kunye.sources.files import walk as _walk
from kunye.sources.files.csv_ import CsvContainer
from kunye.sources.files.json_ import JsonContainer, JsonlContainer
from kunye.sources.files.text import TextContainer
from kunye.sources.files.xlsx import xlsx_sheets
from kunye.sources.sqlite import sqlite_tables

# The module, not its function, is kept: kunye.sources.files.walk stays the module.
__all__ = ["FileSource"]


class FileSource:
    """The supported files under ``root``, as containers, and what was skipped."""

    kind = SourceKind.FILES

    def __init__(self, root: Path, location: str, limits: Limits, exclude: Sequence[str]) -> None:
        self.root = root
        self.location = location
        self._limits = limits
        self._exclude = tuple(exclude)

    def items(self) -> Iterator[Container | Skipped]:
        limits = self._limits
        for item in _walk.walk(self.root, limits=limits, exclude=self._exclude):
            if isinstance(item, Skipped):
                yield item
            elif item.kind is ContainerKind.CSV:
                yield CsvContainer(item, limits)
            elif item.kind is ContainerKind.TEXT:
                yield TextContainer(item, limits)
            elif item.kind is ContainerKind.JSON:
                yield JsonContainer(item, limits)
            elif item.kind is ContainerKind.JSONL:
                yield JsonlContainer(item, limits)
            elif item.kind is ContainerKind.TABLE:
                yield from sqlite_tables(item, limits)
            else:
                yield from xlsx_sheets(item, limits)
