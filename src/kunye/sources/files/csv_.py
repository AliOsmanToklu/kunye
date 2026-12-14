"""CSV and TSV files as containers (design §5.3, §12.1).

A file is read twice: the first pass counts its data rows (up to ``max_rows_read``),
the second passes on the sampled ones. ``csv.field_size_limit`` is never changed: it is
process-wide, so a field above its default of 131 072 characters ends the read with
``parse_error`` (design §8.2 T4).
"""

from __future__ import annotations

import csv
from collections.abc import Generator, Iterable, Iterator

from kunye.limits import Limits
from kunye.models import ContainerKind, Truncation
from kunye.sources import FieldRef, ReadStats, Record
from kunye.sources.cells import clip, field_names, looks_like_header
from kunye.sources.files._io import BoundedText, detect_encoding, open_text
from kunye.sources.files.walk import FoundFile
from kunye.sources.sampling import pick, take

_SNIFF_CHARS = 64 * 1024
_DELIMITERS = ",;\t|"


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

    def _open(self, encoding: str) -> BoundedText:
        return open_text(
            self._found.path,
            max_bytes=self._limits.max_file_bytes,
            encoding=encoding,
            newline="",
        )

    def _delimiter(self, encoding: str) -> str:
        if self._found.path.suffix.lower() == ".tsv":
            return "\t"
        with self._open(encoding) as bounded:
            sample = bounded.stream.read(_SNIFF_CHARS)
        try:
            return csv.Sniffer().sniff(sample, delimiters=_DELIMITERS).delimiter
        except csv.Error:
            return ","

    def _count(self, encoding: str, delimiter: str) -> tuple[bool, int, Truncation | None]:
        """First pass: whether the first row is a header, how many data rows follow (up
        to the row limit), and why the count stopped short of the end, if it did."""
        has_header, count = False, 0
        with self._open(encoding) as bounded:
            rows = _filled(csv.reader(bounded.stream, delimiter=delimiter))
            try:
                first = next(rows, None)
                if first is not None:
                    has_header = looks_like_header(first)
                    count = 0 if has_header else 1
                for _ in rows:
                    if count == self._limits.max_rows_read:
                        return has_header, count, Truncation.MAX_ROWS_READ
                    count += 1
            except csv.Error:
                return has_header, count, Truncation.PARSE_ERROR
            return has_header, count, Truncation.MAX_FILE_BYTES if bounded.truncated else None

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        encoding = detect_encoding(self._found.path)
        delimiter = self._delimiter(encoding)
        has_header, count, truncated = self._count(encoding, delimiter)
        header: list[str] = []
        fields: list[FieldRef] = []
        sampled, clipped = 0, False
        with self._open(encoding) as bounded:
            rows = _filled(csv.reader(bounded.stream, delimiter=delimiter))
            try:
                if has_header:
                    header = next(rows, [])
                for row in take(rows, pick(count, sample_size, self._found.name)):
                    if len(row) > len(fields):
                        fields = self._fields(header, len(row))
                    record: list[tuple[FieldRef, str | None]] = []
                    for index, field in enumerate(fields):
                        cell = row[index] if index < len(row) else ""
                        text, cut = clip(cell, self._limits.max_cell_chars)
                        clipped = clipped or cut
                        record.append((field, text or None))
                    sampled += 1
                    yield record
            except csv.Error:  # the file changed between the two passes
                truncated = truncated or Truncation.PARSE_ERROR
        if truncated is None and clipped:
            truncated = Truncation.MAX_CELL_CHARS
        return ReadStats(count, sampled, count, truncated)

    @staticmethod
    def _fields(header: list[str], width: int) -> list[FieldRef]:
        names = field_names(header, max(width, len(header)))
        hints = [cell.strip() for cell in header] + [""] * (len(names) - len(header))
        return [FieldRef(name, hint) for name, hint in zip(names, hints, strict=True)]
