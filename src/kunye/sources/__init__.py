"""What every data source gives the scanner (design §5.3).

A source lists containers (a file, a sheet, later a table); a container reads a sampled,
bounded stream of records. A record is a list of ``(field, cell)`` pairs: cells are
already text (see :mod:`kunye.sources.cells`), so detectors never see source-specific
types. A field may appear more than once in a record (the elements of a JSON array).
"""

from __future__ import annotations

from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from kunye.models import ContainerKind, ErrorCode, SkipCode, Truncation


@dataclass(frozen=True, slots=True)
class FieldRef:
    name: str  # what the report shows: column header, JSON path or "(text)"
    hint: str  # what field-name hints read: the header, or a JSON path's last key
    free_text: bool = False  # a field that is free text by nature (lines of a text file)


Record = Sequence[tuple[FieldRef, str | None]]


@dataclass(frozen=True, slots=True)
class ReadStats:
    rows_read: int  # rows the container holds (counted up to the row limit)
    rows_sampled: int  # rows that were passed on
    row_estimate: int | None
    truncated: Truncation | None
    # The sample is the container's first rows and the container was not read whole.
    first_rows: bool = False


class Container(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def kind(self) -> ContainerKind: ...

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        """The sampled records; the generator's return value says how many were read."""
        ...


class SkipError(Exception):
    """A container that cannot be read for a known reason. The message is the code
    only: exception text must never carry data."""

    def __init__(self, code: SkipCode, params: Mapping[str, str | int] | None = None) -> None:
        super().__init__(code.value)
        self.code = code
        self.params: dict[str, str | int] = dict(params or {})


class SourceError(Exception):
    """A whole source that cannot be read (a database that refuses the connection). The
    message is the code only: a driver's message can quote the DSN or SQL."""

    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code.value)
        self.code = code
