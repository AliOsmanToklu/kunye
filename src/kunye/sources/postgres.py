"""PostgreSQL databases, read without changing them (design §12.2).

Needs the `postgres` extra (psycopg). Driver messages can quote the DSN or SQL: they
become codes and are never shown.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from types import TracebackType
from typing import Any

import psycopg

from kunye.limits import Limits
from kunye.models import ErrorCode, Skipped, SourceKind
from kunye.sources import Container, SourceError
from kunye.sources.dsn import Dsn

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


class PostgresSource:
    kind = SourceKind.POSTGRES

    def __init__(self, dsn: Dsn, limits: Limits) -> None:
        self.location = dsn.location
        self._dsn = dsn
        self._limits = limits
        self._connection: psycopg.Connection[Any] | None = None

    def __enter__(self) -> PostgresSource:
        try:
            self._connection = psycopg.connect(
                self._dsn.url,
                connect_timeout=self._limits.connect_timeout_s,
                application_name="kunye",
            )
        except psycopg.Error as error:
            raise SourceError(_connect_error(error)) from None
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

    def items(self) -> Iterator[Container | Skipped]:
        return iter(())
