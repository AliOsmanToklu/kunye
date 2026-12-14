"""Reading a database table as a container, the same way for every dialect.

A dialect supplies a `TableReader`: the table's size by statistics, its first rows, and
a sample spread over it when the dialect can spread one. `TableContainer` decides which
to use (design §12.2) and turns the rows into records:

1. A table the statistics call small, or one without statistics, is read from its head,
   one row more than the sample: when that row is missing, the table was read whole.
2. Otherwise a spread sample is taken. A short one may mean the statistics overstate a
   small table (SQLite's key span counts deleted rows), so the head is checked as in 1.
3. A table that cannot be spread is sampled from its first rows and flagged
   `first_rows`: they may not represent the rest.

A sample counts as exact only when the whole table was read; otherwise `rows_read` is
the estimate, or at least one more than the sample when there is none.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Generator, Sequence
from typing import Protocol

from kunye.limits import Limits
from kunye.models import ContainerKind, Truncation
from kunye.sources import FieldRef, ReadStats, Record, SkipError
from kunye.sources.cells import cell_text, clip
from kunye.sources.sampling import pick

Row = Sequence[object]

_MAX_PARTS = 10  # key ranges per spread sample


class TableReader(Protocol):
    def estimate(self) -> int | None:
        """Rows in the table by statistics; None when unknown."""
        ...

    def head(self, limit: int) -> Sequence[Row]:
        """The first ``limit`` rows."""
        ...

    def spread(self, sample_size: int, estimate: int | None) -> Sequence[Row] | None:
        """At most ``sample_size`` rows spread over the table; None when this table
        cannot be spread."""
        ...


def key_starts(low: int, high: int, parts: int, name: str) -> tuple[int, ...]:
    """Ascending start keys in [low, high], evenly spaced from an offset derived from
    ``name``: the same table always gives the same starts."""
    return tuple(low + index for index in pick(high - low + 1, parts, name))


def rows_by_key_ranges(
    after: Callable[[int, int], Sequence[tuple[int, Row]]],
    bounds: tuple[int, int],
    sample_size: int,
    name: str,
) -> list[Row] | None:
    """A sample of up to ``sample_size`` rows read in chunks that start at keys spread
    over ``bounds``. ``after(start, limit)`` gives at most ``limit`` (key, row) pairs with
    key >= start, in key order. A chunk never starts before the previous one ended, so
    no row is taken twice, and the rows come in key order.

    The last chunk starts early enough to fill up before the highest key, and a sample
    still short is completed from the keys before the first chunk: densely keyed tables
    always fill the sample. When that completion would be most of the sample (the keys
    cluster at the low end, past a few far-away ones), the sample is really the table's
    head: None, so that it is taken, and flagged, as one."""
    low, high = bounds
    parts = min(_MAX_PARTS, sample_size)
    chunk = math.ceil(sample_size / parts)
    rows: list[Row] = []
    first: int | None = None
    last: int | None = None
    for start in key_starts(low, max(low, high - chunk + 1), parts, name):
        if last is not None:
            start = max(start, last + 1)
        limit = min(chunk, sample_size - len(rows))
        if start > high or limit <= 0:
            break  # past the last key (a start beyond it may not fit the key's type)
        found = after(start, limit)[:limit]
        if not found:
            break  # no key at or after this start, nor after the next ones
        for key, row in found:
            rows.append(row)
            first = key if first is None else first
            last = key
    if first is not None and first > low and len(rows) < sample_size:
        found = after(low, sample_size - len(rows))[: sample_size - len(rows)]
        before = [row for key, row in found if key < first]
        if 2 * len(before) > len(rows) + len(before):
            return None
        rows[:0] = before
    return rows


class TableContainer:
    kind = ContainerKind.TABLE

    def __init__(
        self,
        name: str,
        columns: Sequence[str],
        reader: TableReader,
        limits: Limits,
        errors: Callable[[Exception], SkipError | None],
        *,
        truncated: Truncation | None = None,
    ) -> None:
        self._name = name
        self._fields = [FieldRef(column, column) for column in columns]
        self._reader = reader
        self._limits = limits
        self._errors = errors
        self._truncated = truncated

    @property
    def name(self) -> str:
        return self._name

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        try:
            rows, rows_read, estimate, first_rows = self._sample(sample_size)
        except SkipError:
            raise
        except Exception as error:
            skip = self._errors(error)
            if skip is None:
                raise
            # A driver's message can quote SQL or the DSN: only the code goes on.
            raise skip from None
        clipped = False
        for row in rows:
            record: list[tuple[FieldRef, str | None]] = []
            for ref, value in zip(self._fields, row, strict=False):
                text = cell_text(value)
                if text is not None:
                    text, cut = clip(text, self._limits.max_cell_chars)
                    clipped = clipped or cut
                record.append((ref, text))
            yield record
        truncated = self._truncated
        if truncated is None and clipped:
            truncated = Truncation.MAX_CELL_CHARS
        return ReadStats(rows_read, len(rows), estimate, truncated, first_rows=first_rows)

    def _sample(self, size: int) -> tuple[Sequence[Row], int, int | None, bool]:
        """The rows, the rows the table holds, the estimate, and whether the rows are a
        head-of-table sample."""
        reader = self._reader
        estimate = reader.estimate()
        head: Sequence[Row] | None = None
        if estimate is None or estimate <= size:
            head = reader.head(size + 1)
            if len(head) <= size:
                return head, len(head), len(head), False
            estimate = None  # stale or missing statistics: all that is known is "more"
        rows = reader.spread(size, estimate)
        if rows is not None:
            rows = rows[:size]
            if len(rows) < size and head is None:
                head = reader.head(size + 1)
                if len(head) <= size:
                    return head, len(head), len(head), False
            return rows, max(estimate or 0, size + 1), estimate, False
        if head is None:
            head = reader.head(size + 1)
            if len(head) <= size:
                return head, len(head), len(head), False
        return head[:size], max(estimate or 0, size + 1), estimate, True
