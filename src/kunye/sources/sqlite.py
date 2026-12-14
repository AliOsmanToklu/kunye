"""SQLite files, read without changing them (design §12.2).

A file is opened through a `mode=ro` URI with `PRAGMA query_only`, so no statement can
write and no journal appears beside it. Each statement has a deadline: a progress
handler aborts it once `statement_timeout_ms` has passed, and a lock held by a writer is
waited for `lock_timeout_ms` at most. Reads run outside a transaction, so a writer is
never blocked for longer than one statement.

Tables are listed from `sqlite_master`; virtual tables are not scanned (their module may
be missing, and their shadow tables hold the data). A table is sampled by rowid ranges;
a `WITHOUT ROWID` table gives a first-rows sample. Declared BLOB columns are listed as
skipped, and a binary value in any other column is read as empty.

SQL text is built only from identifiers passed through `quote_sqlite`, the rowid
aliases and integers from `Limits`; every value is a bound parameter (hence the S608
exemptions below).
"""

from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable, Generator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kunye.limits import Limits
from kunye.models import SkipCode, Skipped, Truncation
from kunye.sources import Container, SkipError
from kunye.sources.tables import Row, TableContainer, rows_by_key_ranges

if TYPE_CHECKING:
    from kunye.sources.files.walk import FoundFile

SQLITE_HEADER = b"SQLite format 3\x00"
SQLITE_EXTENSIONS = frozenset({".db", ".sqlite", ".sqlite3", ".db3", ".s3db", ".sl3"})

_PROGRESS_STEPS = 1000  # virtual machine instructions between deadline checks
_ROWID_ALIASES = ("rowid", "_rowid_", "oid")  # a column of the same name hides each one

_TABLES = (
    "SELECT name FROM sqlite_master WHERE type = 'table'"
    " AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\'"
    " AND coalesce(sql, '') NOT LIKE 'CREATE VIRTUAL TABLE%'"
    " ORDER BY name LIMIT ?"
)
_COLUMNS = "SELECT name, type FROM pragma_table_info(?) ORDER BY cid"


def is_sqlite(path: Path) -> bool:
    """Whether the file starts with SQLite's header. Reads 16 bytes; OSError propagates."""
    with path.open("rb") as handle:
        return handle.read(len(SQLITE_HEADER)) == SQLITE_HEADER


def quote_sqlite(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class _Connection(sqlite3.Connection):
    """A connection whose every statement must finish before its own deadline."""

    clock: Callable[[], float] = time.monotonic
    seconds = math.inf
    deadline = math.inf

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        self.deadline = self.clock() + self.seconds
        return super().execute(sql, parameters)

    def expired(self) -> int:
        return int(self.clock() > self.deadline)


def _text(data: bytes) -> str:
    return data.decode("utf-8", "replace")


def connect(
    path: Path, limits: Limits, clock: Callable[[], float] = time.monotonic
) -> sqlite3.Connection:
    connection = sqlite3.connect(
        path.absolute().as_uri() + "?mode=ro",
        timeout=limits.lock_timeout_ms / 1000,
        isolation_level=None,
        uri=True,
        factory=_Connection,
    )
    try:
        connection.clock = clock
        connection.seconds = limits.statement_timeout_ms / 1000
        connection.text_factory = _text
        connection.set_progress_handler(connection.expired, _PROGRESS_STEPS)
        connection.execute("PRAGMA query_only = ON")
    except BaseException:
        connection.close()
        raise
    return connection


def _mapped(error: Exception) -> SkipError | None:
    name = str(getattr(error, "sqlite_errorname", None) or "")
    if name == "SQLITE_INTERRUPT":
        return SkipError(SkipCode.TIMEOUT, {"limit": "statement_timeout_ms"})
    if name.startswith(("SQLITE_BUSY", "SQLITE_LOCKED")):
        return SkipError(SkipCode.TIMEOUT, {"limit": "lock_timeout_ms"})
    return None


def _skip(item: str, error: sqlite3.Error) -> Skipped:
    mapped = _mapped(error)
    if mapped is not None:
        return Skipped(item, mapped.code, mapped.params)
    return Skipped(item, SkipCode.READ_ERROR, {"error": type(error).__name__})


def _rowid(connection: sqlite3.Connection, table: str, columns: set[str]) -> str | None:
    """The first rowid alias no column hides; None for a WITHOUT ROWID table, or when
    columns hide every alias."""
    for alias in _ROWID_ALIASES:
        if alias in columns:
            continue
        try:
            connection.execute(f"SELECT {alias} FROM {quote_sqlite(table)} LIMIT 0")  # noqa: S608 - quoted identifiers
        except sqlite3.OperationalError as error:
            if _mapped(error) is not None:
                raise
            return None  # "no such column": the table has no rowid
        return alias
    return None


class _Reader:
    def __init__(
        self,
        connection: sqlite3.Connection,
        table: str,
        columns: Sequence[str],
        rowid: str | None,
        limits: Limits,
        name: str,
    ) -> None:
        cut = int(limits.max_cell_chars) + 1  # one more, so a clipped value is noticed
        values = [
            f"CASE WHEN typeof({column}) = 'text' THEN substr({column}, 1, {cut})"
            f" WHEN typeof({column}) = 'blob' THEN NULL ELSE {column} END"
            for column in map(quote_sqlite, columns)
        ]
        self._connection = connection
        self._from = quote_sqlite(table)
        self._select = ", ".join(values) or "NULL"
        self._rowid = rowid
        self._name = name
        self._bounds: tuple[int, int] | None = None

    def estimate(self) -> int | None:
        if self._rowid is None:
            return None
        low, high = self._connection.execute(
            f"SELECT min({self._rowid}), max({self._rowid}) FROM {self._from}"  # noqa: S608 - quoted identifiers
        ).fetchone()
        if low is None:
            return 0
        self._bounds = (low, high)
        return int(high - low + 1)

    def head(self, limit: int) -> Sequence[Row]:
        order = f" ORDER BY {self._rowid}" if self._rowid else ""
        query = f"SELECT {self._select} FROM {self._from}{order} LIMIT ?"  # noqa: S608 - quoted identifiers
        rows: list[Row] = self._connection.execute(query, (limit,)).fetchall()
        return rows

    def spread(self, sample_size: int, estimate: int | None) -> Sequence[Row] | None:
        rowid = self._rowid
        if rowid is None or self._bounds is None:
            return None
        query = (
            f"SELECT {rowid}, {self._select} FROM {self._from}"  # noqa: S608 - quoted identifiers
            f" WHERE {rowid} >= ? ORDER BY {rowid} LIMIT ?"
        )

        def after(start: int, limit: int) -> list[tuple[int, Row]]:
            rows = self._connection.execute(query, (start, limit)).fetchall()
            return [(row[0], row[1:]) for row in rows]

        return rows_by_key_ranges(after, self._bounds, sample_size, self._name)


def sqlite_tables(
    found: FoundFile, limits: Limits, *, clock: Callable[[], float] = time.monotonic
) -> Generator[Container | Skipped, None, None]:
    """The tables of one SQLite file as containers, with the columns and tables that
    were skipped. The connection stays open while the containers are read and closes
    when the iterator is exhausted or closed."""
    try:
        connection = connect(found.path, limits, clock)
    except sqlite3.Error as error:
        yield _skip(found.name, error)
        return
    try:
        try:
            tables = [row[0] for row in connection.execute(_TABLES, (limits.max_tables + 1,))]
        except sqlite3.Error as error:
            yield _skip(found.name, error)
            return
        for index, table in enumerate(tables):
            if index == limits.max_tables:
                yield Skipped(f"{found.name} › *", SkipCode.LIMIT_REACHED, {"limit": "max_tables"})
                return
            name = f"{found.name} › {table}"
            try:
                columns = connection.execute(_COLUMNS, (table,)).fetchall()
                rowid = _rowid(connection, table, {str(column).lower() for column, _ in columns})
            except sqlite3.Error as error:
                yield _skip(name, error)
                continue
            kept: list[str] = []
            for column, declared in columns:
                if "BLOB" in (declared or "").upper():
                    yield Skipped(
                        f"{name} › {column}", SkipCode.UNSUPPORTED_COLUMN, {"type": declared}
                    )
                else:
                    kept.append(column)
            truncated = None
            if len(kept) > limits.max_fields:
                kept, truncated = kept[: limits.max_fields], Truncation.MAX_FIELDS
            reader = _Reader(connection, table, kept, rowid, limits, name)
            yield TableContainer(name, kept, reader, limits, _mapped, truncated=truncated)
    finally:
        connection.close()
