"""PostgreSQL databases, read without changing them (design §12.2).

Needs the `postgres` extra (psycopg). Every query runs in a read-only transaction that
first sets its own statement and lock timeouts. Tables are listed from `pg_class`
(ordinary tables only: views, foreign tables and partitioned parents are not read;
their partitions are), with `reltuples` as the estimate. A table with statistics is
sampled with `TABLESAMPLE SYSTEM ... REPEATABLE`, one without from its first rows. The
block sample asks for about three times the sample and at least `_MIN_BLOCKS` blocks,
and the rows it returns are shuffled by their physical address before the limit, so the
sample spans the sampled blocks instead of being the first block's neighbours.

Values are cut in SQL (`left(col::text, N + 1)`), identifiers pass through
`sql.Identifier` only, and driver messages, which can quote the DSN or SQL, become
codes and are never shown.

A SQL_ASCII database (initdb's default under the C locale) stores bytes in no declared
encoding, and psycopg would encode queries as ASCII and return text as bytes. On such a
connection text is decoded as UTF-8 with invalid bytes replaced, and table queries are
sent as UTF-8 bytes, the encoding identifiers were most likely created in.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator, Sequence
from hashlib import blake2b
from types import TracebackType
from typing import Any

import psycopg
from psycopg import sql
from psycopg.adapt import Buffer, Loader

from kunye.limits import Limits
from kunye.models import ErrorCode, SkipCode, Skipped, SourceKind, Truncation
from kunye.sources import Container, SkipError, SourceError
from kunye.sources.dsn import Dsn
from kunye.sources.tables import Row, TableContainer

# Binary, spatial and large-object columns (arrays of them too: "_bytea").
_SKIPPED_TYPES = frozenset({"bytea", "geometry", "geography", "raster", "lo"})

_TABLES = """
SELECT n.nspname, c.relname, c.reltuples, c.relpages
FROM pg_catalog.pg_class AS c
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
WHERE c.relkind = 'r'
  AND n.nspname <> ALL (%s)
  AND n.nspname NOT LIKE %s
  AND n.nspname NOT LIKE %s
ORDER BY n.nspname, c.relname
LIMIT %s
"""
_SYSTEM_SCHEMAS = ["pg_catalog", "information_schema"]
_COLUMNS = """
SELECT table_schema, table_name, column_name, udt_name
FROM information_schema.columns
WHERE table_schema <> ALL (%s)
  AND table_schema NOT LIKE %s
  AND table_schema NOT LIKE %s
ORDER BY table_schema, table_name, ordinal_position
"""
_SYSTEM_PATTERNS = ("pg\\_toast%", "pg\\_temp%")  # LIKE patterns, "_" escaped
_TEXT_TYPES = ("text", "varchar", "bpchar", "name")
_MIN_BLOCKS = 10  # a block sample this small rarely comes back empty
_TIMEOUTS = "SELECT set_config('statement_timeout', %s, true), set_config('lock_timeout', %s, true)"

# libpq reports a failed login without its SQLSTATE (psycopg's `sqlstate` is None), so a
# refused login is recognised by libpq's own message or the server's English one. A
# server whose messages are translated is reported as `connection_failed`.
_AUTH_FAILED = re.compile(
    r'authentication failed|no pg_hba\.conf entry|role ".*" does not exist', re.DOTALL
)


def _connect_error(error: psycopg.Error) -> ErrorCode:
    if (error.sqlstate or "").startswith("28"):
        return ErrorCode.AUTH_FAILED
    pgconn = error.pgconn
    if pgconn is not None and pgconn.needs_password:
        return ErrorCode.AUTH_FAILED  # the server asked for a password the URL lacks
    if _AUTH_FAILED.search(str(error)):
        return ErrorCode.AUTH_FAILED
    return ErrorCode.CONNECTION_FAILED


class _LenientText(Loader):
    """Text from a SQL_ASCII database: UTF-8, with any byte that is not replaced."""

    def load(self, data: Buffer) -> str:
        return bytes(data).decode("utf-8", "replace")


def postgres_skip(error: Exception) -> SkipError | None:
    if isinstance(error, psycopg.errors.QueryCanceled):
        return SkipError(SkipCode.TIMEOUT, {"limit": "statement_timeout_ms"})
    if isinstance(error, psycopg.errors.LockNotAvailable):
        return SkipError(SkipCode.TIMEOUT, {"limit": "lock_timeout_ms"})
    if isinstance(error, psycopg.errors.InsufficientPrivilege):
        return SkipError(SkipCode.PERMISSION_DENIED)
    if isinstance(error, psycopg.errors.UndefinedTable):
        return SkipError(SkipCode.NOT_FOUND)  # dropped since the catalog was read
    return None


class PostgresSource:
    kind = SourceKind.POSTGRES

    def __init__(self, dsn: Dsn, limits: Limits) -> None:
        self.location = dsn.location
        self._dsn = dsn
        self._limits = limits
        self._connection: psycopg.Connection[Any] | None = None
        self.sql_ascii = False  # set on connecting

    def __enter__(self) -> PostgresSource:
        try:
            connection = psycopg.connect(
                self._dsn.url,
                connect_timeout=self._limits.connect_timeout_s,
                application_name="kunye",
            )
        except psycopg.Error as error:
            raise SourceError(_connect_error(error)) from None
        connection.read_only = True  # every transaction it begins is READ ONLY
        self.sql_ascii = connection.info.encoding == "ascii"
        if self.sql_ascii:
            for name in _TEXT_TYPES:
                connection.adapters.register_loader(name, _LenientText)
        self._connection = connection
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    @contextlib.contextmanager
    def transaction(self) -> Iterator[psycopg.Cursor[Any]]:
        """A read-only transaction whose timeouts are set before its first query."""
        connection = self._connection
        if connection is None:
            raise RuntimeError("the source is not connected")
        limits = self._limits
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute(
                _TIMEOUTS, (str(limits.statement_timeout_ms), str(limits.lock_timeout_ms))
            )
            yield cursor

    def items(self) -> Iterator[Container | Skipped]:
        limits = self._limits
        try:
            with self.transaction() as cursor:
                system = (_SYSTEM_SCHEMAS, *_SYSTEM_PATTERNS)
                cursor.execute(_TABLES, (*system, limits.max_tables + 1))
                tables = cursor.fetchall()
                cursor.execute(_COLUMNS, system)
                listed = cursor.fetchall()
        except psycopg.Error:
            raise SourceError(ErrorCode.READ_ERROR) from None
        columns: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for schema, table, column, udt in listed:
            columns.setdefault((schema, table), []).append((column, udt))
        for index, (schema, table, reltuples, pages) in enumerate(tables):
            if index == limits.max_tables:
                yield Skipped("*", SkipCode.LIMIT_REACHED, {"limit": "max_tables"})
                return
            name = f"{schema}.{table}"
            kept: list[str] = []
            for column, udt in columns.get((schema, table), []):
                if udt.lstrip("_") in _SKIPPED_TYPES:
                    yield Skipped(f"{name} › {column}", SkipCode.UNSUPPORTED_COLUMN, {"type": udt})
                else:
                    kept.append(column)
            truncated = None
            if len(kept) > limits.max_fields:
                kept, truncated = kept[: limits.max_fields], Truncation.MAX_FIELDS
            estimate = int(reltuples) if reltuples > 0 else None  # -1: never analysed
            identifier = sql.Identifier(schema, table)
            reader = _Reader(self, identifier, kept, (estimate, int(pages)), name, limits)
            yield TableContainer(name, kept, reader, limits, postgres_skip, truncated=truncated)


class _Reader:
    def __init__(
        self,
        source: PostgresSource,
        table: sql.Identifier,
        columns: Sequence[str],
        size: tuple[int | None, int],  # the estimate of rows, and the table's pages
        name: str,
        limits: Limits,
    ) -> None:
        cut = sql.Literal(limits.max_cell_chars + 1)  # one more, so a clipped value shows
        values = [
            sql.SQL("left({}::text, {})").format(sql.Identifier(column), cut) for column in columns
        ]
        self._source = source
        self._table = table
        self._select: sql.Composable = sql.SQL(", ").join(values) if values else sql.SQL("NULL")
        self._estimate, self._pages = size
        digest = blake2b(name.encode("utf-8", "surrogatepass"), digest_size=8).digest()
        self._seed = int.from_bytes(digest, "big") % 2**31  # the same sample every scan

    def estimate(self) -> int | None:
        return self._estimate

    def head(self, limit: int) -> Sequence[Row]:
        query = sql.SQL("SELECT {} FROM {} LIMIT %s").format(self._select, self._table)
        return self._fetch(query, (limit,))

    def spread(self, sample_size: int, estimate: int | None) -> Sequence[Row] | None:
        if estimate is None:
            return None  # a block sample needs the table's size to pick its share
        percent = 300.0 * sample_size / estimate
        if self._pages > 0:
            percent = max(percent, 100.0 * _MIN_BLOCKS / self._pages)
        query = sql.SQL(
            "SELECT {} FROM {} TABLESAMPLE SYSTEM (%s) REPEATABLE (%s)"
            " ORDER BY md5(ctid::text) LIMIT %s"
        ).format(self._select, self._table)
        percent = min(100.0, percent)
        return self._fetch(query, (percent, self._seed, sample_size))

    def _fetch(self, query: sql.Composed, params: tuple[object, ...]) -> list[Row]:
        with self._source.transaction() as cursor:
            # SQL_ASCII: UTF-8 bytes, which psycopg makes when given no connection.
            cursor.execute(query.as_bytes(None) if self._source.sql_ascii else query, params)
            rows: list[Row] = cursor.fetchall()
        return rows
