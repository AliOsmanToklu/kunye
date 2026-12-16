import bisect
import random
from collections.abc import Callable, Sequence

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kunye import synthetic
from kunye.limits import Limits
from kunye.models import ContainerKind, ContainerResult, SkipCode, Truncation
from kunye.scan import ScanOptions, _Scan
from kunye.sources import FieldRef, ReadStats, Record, SkipError
from kunye.sources.tables import Row, TableContainer, key_starts, rows_by_key_ranges


def _after(keys: list[int]) -> Callable[[int, int], Sequence[tuple[int, Row]]]:
    """Rows with key >= start, in key order, as a dialect's key-range query gives them."""

    def after(start: int, limit: int) -> Sequence[tuple[int, Row]]:
        index = bisect.bisect_left(keys, start)
        return [(key, (key,)) for key in keys[index : index + limit]]

    return after


class _Reader:
    """A table held in a list. Every row starts with its integer key."""

    def __init__(
        self, rows: list[tuple[object, ...]], *, estimate: int | None, spreads: bool = True
    ) -> None:
        self.rows = rows
        self.estimated = estimate
        self.spreads = spreads
        self.calls: list[str] = []

    def estimate(self) -> int | None:
        self.calls.append("estimate")
        return self.estimated

    def head(self, limit: int) -> Sequence[Row]:
        self.calls.append("head")
        return self.rows[:limit]

    def spread(self, sample_size: int, estimate: int | None) -> Sequence[Row] | None:
        self.calls.append("spread")
        if not self.spreads:
            return None
        keys = [int(row[0]) for row in self.rows]  # type: ignore[call-overload]
        by_key = dict(zip(keys, self.rows, strict=True))
        after = _after(keys)
        taken = rows_by_key_ranges(
            lambda start, limit: [(key, by_key[key]) for key, _ in after(start, limit)],
            (keys[0], keys[-1]),
            sample_size,
            "t",
        )
        return taken


def _numbered(count: int, step: int = 1) -> list[tuple[object, ...]]:
    return [(index * step, f"v{index}") for index in range(count)]


def _read(container: TableContainer, sample_size: int) -> tuple[list[Record], ReadStats]:
    reader = container.read(sample_size)
    records: list[Record] = []
    while True:
        try:
            records.append(next(reader))
        except StopIteration as stop:
            return records, stop.value


def _table(
    reader: _Reader, columns: Sequence[str] = ("id", "ad"), **kwargs: object
) -> TableContainer:
    return TableContainer("public.t", columns, reader, Limits(), lambda error: None, **kwargs)  # type: ignore[arg-type]


def test_small_table_is_read_whole() -> None:
    reader = _Reader(_numbered(3), estimate=3)
    records, stats = _read(_table(reader), 10)
    assert stats == ReadStats(3, 3, 3, None, first_rows=False)
    assert len(records) == 3 and reader.calls == ["estimate", "head"]
    assert _table(reader).kind is ContainerKind.TABLE and _table(reader).name == "public.t"


def test_stale_statistics_fall_through_to_spread() -> None:
    reader = _Reader(_numbered(50), estimate=2)
    records, stats = _read(_table(reader), 10)
    assert reader.calls == ["estimate", "head", "spread"]
    # The statistics were wrong, so there is no estimate; the head showed more than ten.
    assert stats == ReadStats(11, 10, None, None, first_rows=False)
    assert len(records) == 10


def test_first_rows_when_nothing_spreads() -> None:
    reader = _Reader(_numbered(50), estimate=None, spreads=False)
    records, stats = _read(_table(reader), 10)
    assert reader.calls == ["estimate", "head", "spread"]  # the head is read once
    assert stats == ReadStats(11, 10, None, None, first_rows=True)
    assert [record[0][1] for record in records] == [str(index) for index in range(10)]

    reader = _Reader(_numbered(50), estimate=1000, spreads=False)
    records, stats = _read(_table(reader), 10)
    assert reader.calls == ["estimate", "spread", "head"]
    assert stats == ReadStats(1000, 10, 1000, None, first_rows=True)

    # Statistics that overstate a small table: the head holds it whole.
    reader = _Reader(_numbered(5), estimate=1000, spreads=False)
    _, stats = _read(_table(reader), 10)
    assert stats == ReadStats(5, 5, 5, None, first_rows=False)


def test_spread_sample_stats() -> None:
    reader = _Reader(_numbered(10_000), estimate=10_000)
    records, stats = _read(_table(reader), 1000)
    assert stats == ReadStats(10_000, 1000, 10_000, None, first_rows=False)
    assert reader.calls == ["estimate", "spread"]
    assert len({record[0][1] for record in records}) == 1000


def test_an_underfilled_spread_checks_for_a_small_table() -> None:
    # Two rows whose keys are far apart: the key span overstates the table, and key
    # ranges may miss one of them. A short spread is followed by a look at the head.
    reader = _Reader([(1, "a"), (1_000_000, "b")], estimate=1_000_000)
    records, stats = _read(_table(reader), 10)
    assert reader.calls == ["estimate", "spread", "head"]
    assert stats == ReadStats(2, 2, 2, None, first_rows=False)
    assert len(records) == 2


def test_an_underfilled_spread_of_a_large_table_stays_a_sample() -> None:
    # A block sample over statistics that overstate the table (TABLESAMPLE with a stale
    # estimate) returns few rows; the head shows the table is larger than the sample.
    class Few(_Reader):
        def spread(self, sample_size: int, estimate: int | None) -> Sequence[Row] | None:
            self.calls.append("spread")
            return self.rows[:3]

    reader = Few(_numbered(100), estimate=10**9)
    _, stats = _read(_table(reader), 50)
    assert reader.calls == ["estimate", "spread", "head"]
    assert stats == ReadStats(10**9, 3, 10**9, None, first_rows=False)


@given(
    keys=st.lists(st.integers(-(2**63), 2**64), min_size=0, max_size=300, unique=True),
    sample_size=st.integers(1, 120),
)
def test_key_range_sampling_never_exceeds_and_never_repeats(
    keys: list[int], sample_size: int
) -> None:
    keys.sort()
    rows = rows_by_key_ranges(_after(keys), (keys[0], keys[-1]), sample_size, "t") if keys else []
    taken = [row[0] for row in rows or ()]  # None: mostly the head, sampled as such
    assert len(taken) <= sample_size and len(taken) == len(set(taken))
    assert set(taken) <= set(keys) and taken == sorted(taken)  # type: ignore[type-var]
    if keys:
        again = rows_by_key_ranges(_after(keys), (keys[0], keys[-1]), sample_size, "t")
        assert [row[0] for row in again or ()] == taken


def test_key_range_sampling_fills_the_sample_from_a_dense_table() -> None:
    keys = list(range(-500, 500))
    rows = rows_by_key_ranges(_after(keys), (-500, 499), 100, "public.t")
    assert rows is not None and len(rows) == 100


def test_key_starts_are_deterministic_and_spread() -> None:
    assert key_starts(1, 1_000_000, 10, "a.t") == key_starts(1, 1_000_000, 10, "a.t")
    assert key_starts(1, 1_000_000, 10, "a.t") != key_starts(1, 1_000_000, 10, "a.u")
    starts = key_starts(1, 1_000_000, 10, "a.t")
    assert list(starts) == sorted(starts) and starts[0] < 100_001 and starts[-1] > 900_000
    assert key_starts(5, 7, 10, "a.t") == (5, 6, 7)
    huge = key_starts(2**64 - 100, 2**64 - 1, 3, "a.t")
    assert all(2**64 - 100 <= start <= 2**64 - 1 for start in huge)


def test_degenerate_tables() -> None:
    scan = _Scan(ScanOptions())
    empty = scan.container(_table(_Reader([], estimate=0)))
    assert isinstance(empty, ContainerResult)
    assert (empty.rows_read, empty.rows_sampled, empty.fields) == (0, 0, ())

    nulls = _table(_Reader([(None, None)] * 3, estimate=None))
    records, stats = _read(nulls, 10)
    assert [[cell for _, cell in record] for record in records] == [[None, None]] * 3
    assert stats == ReadStats(3, 3, 3, None, first_rows=False)
    result = scan.container(nulls)
    assert isinstance(result, ContainerResult) and result.fields == ()

    no_columns = _table(_Reader([(), ()], estimate=2), columns=())
    records, _ = _read(no_columns, 10)
    assert records == [[], []]
    result = scan.container(no_columns)
    assert isinstance(result, ContainerResult) and result.fields_scanned == 0


def test_cells_are_converted_and_clipped() -> None:
    long = "a" * 20_001
    reader = _Reader([(1, 5551110000.0), (2, long), (3, b"\x00\x01")], estimate=3)
    records, stats = _read(_table(reader), 10)
    cells = [record[1][1] for record in records]
    assert cells[0] == "5551110000" and cells[2] is None
    assert cells[1] == "a" * Limits().max_cell_chars
    assert stats.truncated is Truncation.MAX_CELL_CHARS
    assert records[0][0][0] == FieldRef("id", "id") and records[0][1][0] == FieldRef("ad", "ad")

    _, stats = _read(_table(reader, truncated=Truncation.MAX_FIELDS), 10)
    assert stats.truncated is Truncation.MAX_FIELDS


def test_rows_are_found_by_their_values() -> None:
    rng = random.Random(41)
    rows: list[tuple[object, ...]] = [(index, synthetic.tckn(rng)) for index in range(20)]
    result = _Scan(ScanOptions()).container(_table(_Reader(rows, estimate=20), ("id", "tc")))
    assert isinstance(result, ContainerResult)
    assert [field.name for field in result.fields] == ["tc"]


class _Busy(Exception):
    pass


class _Broken(Exception):
    pass


def test_mapped_errors_become_skips_and_others_propagate() -> None:
    def errors(error: Exception) -> SkipError | None:
        if isinstance(error, _Busy):
            return SkipError(SkipCode.TIMEOUT, {"limit": "lock_timeout_ms"})
        return None

    class Failing(_Reader):
        def __init__(self, error: Exception) -> None:
            super().__init__([], estimate=None)
            self.error = error

        def head(self, limit: int) -> Sequence[Row]:
            raise self.error

    busy = TableContainer("t", ("a",), Failing(_Busy("SELECT secret")), Limits(), errors)
    with pytest.raises(SkipError) as caught:
        _read(busy, 10)
    assert caught.value.code is SkipCode.TIMEOUT
    assert caught.value.params == {"limit": "lock_timeout_ms"}
    assert "secret" not in str(caught.value) and caught.value.__cause__ is None

    broken = TableContainer("t", ("a",), Failing(_Broken()), Limits(), errors)
    with pytest.raises(_Broken):
        _read(broken, 10)

    skip = SkipError(SkipCode.READ_ERROR, {"error": "x"})
    raising = TableContainer("t", ("a",), Failing(skip), Limits(), errors)
    with pytest.raises(SkipError) as caught:
        _read(raising, 10)
    assert caught.value is skip


@given(
    low=st.integers(-(2**63), 2**63),
    extra=st.integers(0, 400),
    sample_size=st.integers(1, 120),
    name=st.text(max_size=5),
)
def test_key_range_sampling_fills_the_sample_from_dense_keys(
    low: int, extra: int, sample_size: int, name: str
) -> None:
    keys = list(range(low, low + sample_size + extra))
    rows = rows_by_key_ranges(_after(keys), (keys[0], keys[-1]), sample_size, name)
    assert rows is not None  # dense keys always spread
    taken = [row[0] for row in rows]
    assert len(taken) == sample_size and taken == sorted(set(taken))  # type: ignore[type-var]


def test_a_spread_that_is_mostly_the_head_is_a_first_rows_sample() -> None:
    # One far-away key: the key ranges find only it, and topping the sample up from the
    # lowest keys would make the "spread" the table's head, unflagged.
    rows = [*_numbered(5000), (10**15, "uzak")]
    keys = [int(row[0]) for row in rows]  # type: ignore[call-overload]
    assert rows_by_key_ranges(_after(keys), (0, 10**15), 1000, "t") is None
    records, stats = _read(_table(_Reader(rows, estimate=5001)), 1000)
    assert stats == ReadStats(5001, 1000, 5001, None, first_rows=True)
    assert [record[0][1] for record in records] == [str(index * 1) for index in range(1000)]
