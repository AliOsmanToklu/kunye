"""MySQL and MariaDB databases, read without changing them (design §12.2).

Needs the `mysql` extra (PyMySQL). The session limits every statement's time
(`max_execution_time` on MySQL, `max_statement_time` on MariaDB) and every lock wait,
and every query runs in a `START TRANSACTION READ ONLY` transaction. A table with a
single integer primary key is sampled by key ranges; any other table from its first
rows, flagged as such.

Values are cut in SQL (``LEFT(CAST(`c` AS CHAR), N + 1)``), identifiers pass through
`quote_mysql` only, and driver messages, which can quote the DSN or SQL, become codes
and are never shown.
"""

from __future__ import annotations

import contextlib
import math
import ssl
from collections.abc import Iterator, Sequence
from types import TracebackType
from typing import Any

import pymysql

from kunye.limits import Limits
from kunye.models import ErrorCode, SkipCode, Skipped, SourceKind, Truncation
from kunye.sources import Container, SkipError, SourceError
from kunye.sources.dsn import Dsn, mysql_params
from kunye.sources.tables import Row, TableContainer, rows_by_key_ranges

# ER_DBACCESS_DENIED_ERROR, ER_ACCESS_DENIED_ERROR
_AUTH_ERRORS = frozenset({1044, 1045})
_SYSTEM_SCHEMAS = ("mysql", "information_schema", "performance_schema", "sys")
# MariaDB lists a system-versioned table under its own type.
_TABLE_TYPES = ("BASE TABLE", "SYSTEM VERSIONED")
_SKIPPED_TYPES = frozenset(
    {
        "binary",
        "varbinary",
        "tinyblob",
        "blob",
        "mediumblob",
        "longblob",
        "geometry",
        "point",
        "linestring",
        "polygon",
        "multipoint",
        "multilinestring",
        "multipolygon",
        "geometrycollection",
        "geomcollection",
    }
)
_INTEGER_TYPES = frozenset({"tinyint", "smallint", "mediumint", "int", "bigint"})

_TABLES = (
    "SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_ROWS FROM information_schema.TABLES"
    " WHERE TABLE_TYPE IN %s AND TABLE_SCHEMA NOT IN %s{database}"
    " ORDER BY TABLE_SCHEMA, TABLE_NAME LIMIT %s"
)
_COLUMNS = (
    "SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_KEY"
    " FROM information_schema.COLUMNS WHERE TABLE_SCHEMA IN %s"
    " ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION"
)

_SKIPS = {
    3024: SkipError(SkipCode.TIMEOUT, {"limit": "statement_timeout_ms"}),  # MySQL
    1969: SkipError(SkipCode.TIMEOUT, {"limit": "statement_timeout_ms"}),  # MariaDB
    1205: SkipError(SkipCode.TIMEOUT, {"limit": "lock_timeout_ms"}),
    1142: SkipError(SkipCode.PERMISSION_DENIED),  # table
    1143: SkipError(SkipCode.PERMISSION_DENIED),  # column
    1146: SkipError(SkipCode.NOT_FOUND),  # dropped since the catalog was read
}


def quote_mysql(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def mysql_skip(error: Exception) -> SkipError | None:
    if not isinstance(error, pymysql.MySQLError) or not error.args:
        return None
    known = _SKIPS.get(error.args[0])
    return None if known is None else SkipError(known.code, known.params)


def _text(value: object) -> str:
    """information_schema text, which some servers hand back as bytes."""
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


class MysqlSource:
    kind = SourceKind.MYSQL

    def __init__(self, dsn: Dsn, limits: Limits) -> None:
        self.location = dsn.location
        self._dsn = dsn
        self._limits = limits
        self._connection: pymysql.connections.Connection[Any] | None = None
        self._database: str | None = None

    def __enter__(self) -> MysqlSource:
        try:
            params: dict[str, Any] = mysql_params(self._dsn, self._limits)
            self._database = params["database"]
            connection = pymysql.connect(**params, autocommit=True)
        except pymysql.MySQLError as error:
            number = error.args[0] if error.args else None
            code = ErrorCode.AUTH_FAILED if number in _AUTH_ERRORS else ErrorCode.CONNECTION_FAILED
            raise SourceError(code) from None
        except (OSError, ssl.SSLError):  # the ssl-ca file could not be read
            raise SourceError(ErrorCode.CONNECTION_FAILED) from None
        self._connection = connection
        try:
            self._limit_the_session(connection)
        except pymysql.MySQLError:
            self.__exit__(None, None, None)
            raise SourceError(ErrorCode.CONNECTION_FAILED) from None
        return self

    def _limit_the_session(self, connection: pymysql.connections.Connection[Any]) -> None:
        limits = self._limits
        lock_seconds = max(1, math.ceil(limits.lock_timeout_ms / 1000))
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            row = cursor.fetchone()
            if "MariaDB" in _text(row[0] if row else ""):
                cursor.execute(
                    "SET SESSION max_statement_time = %s", (limits.statement_timeout_ms / 1000,)
                )
            else:
                cursor.execute(
                    "SET SESSION max_execution_time = %s", (limits.statement_timeout_ms,)
                )
            cursor.execute(
                "SET SESSION innodb_lock_wait_timeout = %s, lock_wait_timeout = %s",
                (lock_seconds, lock_seconds),
            )

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._connection is not None:
            with contextlib.suppress(pymysql.MySQLError):
                self._connection.close()
            self._connection = None

    @contextlib.contextmanager
    def transaction(self) -> Iterator[pymysql.cursors.Cursor]:
        connection = self._connection
        if connection is None:
            raise RuntimeError("the source is not connected")
        with connection.cursor() as cursor:
            cursor.execute("START TRANSACTION READ ONLY")
            try:
                yield cursor
            except BaseException:
                with contextlib.suppress(pymysql.MySQLError):
                    connection.rollback()
                raise
            connection.commit()

    def items(self) -> Iterator[Container | Skipped]:
        limits = self._limits
        try:
            with self.transaction() as cursor:
                where = " AND TABLE_SCHEMA = %s" if self._database else ""
                params: list[object] = [_TABLE_TYPES, _SYSTEM_SCHEMAS]
                params += [self._database] if self._database else []
                cursor.execute(_TABLES.format(database=where), (*params, limits.max_tables + 1))
                tables = [(_text(s), _text(t), rows) for s, t, rows in cursor.fetchall()]
                listed: Sequence[tuple[Any, ...]] = ()
                if tables:
                    cursor.execute(_COLUMNS, (tuple(sorted({row[0] for row in tables})),))
                    listed = cursor.fetchall()
        except pymysql.MySQLError:
            raise SourceError(ErrorCode.READ_ERROR) from None
        columns: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
        for schema, table, column, data_type, key in listed:
            entry = (_text(column), _text(data_type).lower(), _text(key))
            columns.setdefault((_text(schema), _text(table)), []).append(entry)
        for index, (schema, table, rows) in enumerate(tables):
            if index == limits.max_tables:
                yield Skipped("*", SkipCode.LIMIT_REACHED, {"limit": "max_tables"})
                return
            name = f"{schema}.{table}"
            described = columns.get((schema, table), [])
            keys = [column for column, _, key in described if key == "PRI"]
            integer = [c for c, kind, key in described if key == "PRI" and kind in _INTEGER_TYPES]
            kept: list[str] = []
            for column, data_type, _ in described:
                if data_type in _SKIPPED_TYPES:
                    yield Skipped(
                        f"{name} › {column}",
                        SkipCode.UNSUPPORTED_COLUMN,
                        {"type": data_type},
                    )
                else:
                    kept.append(column)
            truncated = None
            if len(kept) > limits.max_fields:
                kept, truncated = kept[: limits.max_fields], Truncation.MAX_FIELDS
            key = integer[0] if len(keys) == 1 and integer else None
            estimate = None if rows is None else int(rows)
            table_sql = f"{quote_mysql(schema)}.{quote_mysql(table)}"
            reader = _Reader(self, table_sql, kept, key, estimate, name, limits)
            yield TableContainer(name, kept, reader, limits, mysql_skip, truncated=truncated)


class _Reader:
    def __init__(
        self,
        source: MysqlSource,
        table: str,
        columns: Sequence[str],
        key: str | None,
        estimate: int | None,
        name: str,
        limits: Limits,
    ) -> None:
        cut = int(limits.max_cell_chars) + 1  # one more, so a clipped value is noticed
        values = [f"LEFT(CAST({quote_mysql(column)} AS CHAR), {cut})" for column in columns]
        self._source = source
        self._table = table
        self._select = ", ".join(values) or "NULL"
        self._key = None if key is None else quote_mysql(key)
        self._estimate = estimate
        self._name = name

    def estimate(self) -> int | None:
        return self._estimate

    def head(self, limit: int) -> Sequence[Row]:
        order = f" ORDER BY {self._key}" if self._key else ""
        query = f"SELECT {self._select} FROM {self._table}{order} LIMIT %s"  # noqa: S608 - quoted identifiers
        with self._source.transaction() as cursor:
            cursor.execute(query, (limit,))
            return list(cursor.fetchall())

    def spread(self, sample_size: int, estimate: int | None) -> Sequence[Row] | None:
        key = self._key
        if key is None:
            return None  # no integer key to spread over: the first rows, flagged
        bounds_query = f"SELECT MIN({key}), MAX({key}) FROM {self._table}"  # noqa: S608 - quoted identifiers
        query = (
            f"SELECT {key}, {self._select} FROM {self._table}"  # noqa: S608 - quoted identifiers
            f" WHERE {key} >= %s ORDER BY {key} LIMIT %s"
        )
        with self._source.transaction() as cursor:
            cursor.execute(bounds_query)
            low, high = cursor.fetchone() or (None, None)
            if low is None:
                return []

            def after(start: int, limit: int) -> list[tuple[int, Row]]:
                cursor.execute(query, (start, limit))
                return [(int(row[0]), row[1:]) for row in cursor.fetchall()]

            return rows_by_key_ranges(after, (int(low), int(high)), sample_size, self._name)
