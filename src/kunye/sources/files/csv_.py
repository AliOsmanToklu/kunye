"""CSV and TSV files as containers (design §5.3, §12.1).

A file is read twice: the first pass counts its data rows (up to ``max_rows_read``),
the second passes on the sampled ones. ``csv.field_size_limit`` is never changed: it is
process-wide, so a field above its default of 131 072 characters ends the read with
``parse_error`` (design §8.2 T4).
"""

from __future__ import annotations

import csv
import io
import itertools
from collections import Counter
from collections.abc import Generator, Iterable, Iterator
from typing import TextIO

from kunye.limits import Limits
from kunye.models import ContainerKind, Truncation
from kunye.sources import ReadStats, Record
from kunye.sources.cells import Columns, looks_like_header
from kunye.sources.files._io import BoundedText, Opener, detect_encoding, open_text
from kunye.sources.files.walk import FoundFile
from kunye.sources.sampling import pick, take

_SNIFF_CHARS = 64 * 1024
_SNIFF_ROWS = 20
# In this order on ties: Turkish Excel writes ";", and a decimal comma then splits every
# row evenly too.
_DELIMITERS = (";", ",", "\t", "|")


def sniff_delimiter(sample: str) -> str:
    """The delimiter that splits the most of the sample's first rows to one width above
    one; ties go to the wider split, then to the order of ``_DELIMITERS``. Rows are
    parsed with quoting, so a quoted delimiter does not count. ``csv.Sniffer`` is not
    used: it prefers "," on ties, and its quote regex is quadratic on some inputs."""
    best: tuple[int, int, int] | None = None
    choice = ","
    for order, delimiter in enumerate(_DELIMITERS):
        # newline="": a carriage return alone ends a row too. Never raises: csv.Error
        # needs a field above 131 072 characters, longer than the sample.
        reader = csv.reader(io.StringIO(sample, newline=""), delimiter=delimiter)
        rows = (row for row in reader if row)  # a row of bare separators counts
        widths = [len(row) for row in itertools.islice(rows, _SNIFF_ROWS)]
        width, count = Counter(widths).most_common(1)[0] if widths else (0, 0)
        if width < 2:
            continue
        score = (count, width, -order)
        if best is None or score > best:
            best, choice = score, delimiter
    return choice


class _LineTooLong(csv.Error):
    """A physical line longer than any row within the limits can be."""


def _lines(stream: TextIO, limits: Limits) -> Iterator[str]:
    """The stream's lines, read with a bound: a row holds at most ``max_fields`` cells
    of ``max_cell_chars`` each, so a longer line is not read whole (design §8.2 T4)."""
    bound = limits.max_fields * (limits.max_cell_chars + 1)
    while line := stream.readline(bound + 1):
        if len(line) > bound:
            raise _LineTooLong
        yield line


def _filled(rows: Iterable[list[str]]) -> Iterator[list[str]]:
    """Rows with at least one non-blank cell: blank lines and rows of bare separators
    hold nothing."""
    for row in rows:
        if any(cell.strip() for cell in row):
            yield row


class CsvContainer:
    kind = ContainerKind.CSV

    def __init__(self, found: FoundFile, limits: Limits) -> None:
        self._found = found
        self._limits = limits

    @property
    def name(self) -> str:
        return self._found.name

    def _open(self, opener: Opener, encoding: str) -> BoundedText:
        return open_text(
            opener,
            max_bytes=self._limits.max_file_bytes,
            encoding=encoding,
            newline="",
        )

    def _delimiter(self, opener: Opener, encoding: str) -> str:
        if self._found.blob.suffix.lower() == ".tsv":
            return "\t"
        with self._open(opener, encoding) as bounded:
            sample = bounded.stream.read(_SNIFF_CHARS)
        return sniff_delimiter(sample)

    def _count(
        self, opener: Opener, encoding: str, delimiter: str
    ) -> tuple[bool, int, Truncation | None]:
        """First pass: whether the first row is a header, how many data rows follow (up
        to the row limit), and why the count stopped short of the end, if it did."""
        has_header, count = False, 0
        with self._open(opener, encoding) as bounded:
            rows = _filled(csv.reader(_lines(bounded.stream, self._limits), delimiter=delimiter))
            try:
                first = next(rows, None)
                if first is not None:
                    has_header = looks_like_header(first[: self._limits.max_fields])
                    count = 0 if has_header else 1
                for _ in rows:
                    if count == self._limits.max_rows_read:
                        return has_header, count, Truncation.MAX_ROWS_READ
                    count += 1
            except csv.Error:
                return has_header, count, Truncation.PARSE_ERROR
            return has_header, count, Truncation.MAX_FILE_BYTES if bounded.truncated else None

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        with self._found.blob.session() as opener:
            return (yield from self._read(opener, sample_size))

    def _read(self, opener: Opener, sample_size: int) -> Generator[Record, None, ReadStats]:
        encoding = detect_encoding(opener)
        delimiter = self._delimiter(opener, encoding)
        has_header, count, truncated = self._count(opener, encoding, delimiter)
        sampled = 0
        limits = self._limits
        columns = Columns([], limits.max_cell_chars, max_fields=limits.max_fields)
        with self._open(opener, encoding) as bounded:
            rows = _filled(csv.reader(_lines(bounded.stream, limits), delimiter=delimiter))
            try:
                if has_header:
                    header = next(rows, [])
                    columns = Columns(header, limits.max_cell_chars, max_fields=limits.max_fields)
                for row in take(rows, pick(count, sample_size, self._found.name)):
                    sampled += 1
                    yield columns.record(row)
            except csv.Error:  # the file changed between the two passes
                truncated = truncated or Truncation.PARSE_ERROR
        if truncated is None and columns.too_wide:
            truncated = Truncation.MAX_FIELDS
        if truncated is None and columns.clipped:
            truncated = Truncation.MAX_CELL_CHARS
        return ReadStats(count, sampled, count, truncated)
