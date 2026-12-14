"""MySQL and MariaDB databases, read without changing them (design §12.2).

Needs the `mysql` extra (PyMySQL). Driver messages can quote the DSN or SQL: they
become codes and are never shown.
"""

from __future__ import annotations

import ssl
from collections.abc import Iterator
from types import TracebackType
from typing import Any

import pymysql

from kunye.limits import Limits
from kunye.models import ErrorCode, Skipped, SourceKind
from kunye.sources import Container, SourceError
from kunye.sources.dsn import Dsn, mysql_params

# ER_DBACCESS_DENIED_ERROR, ER_ACCESS_DENIED_ERROR
_AUTH_ERRORS = frozenset({1044, 1045})


class MysqlSource:
    kind = SourceKind.MYSQL

    def __init__(self, dsn: Dsn, limits: Limits) -> None:
        self.location = dsn.location
        self._dsn = dsn
        self._limits = limits
        self._connection: pymysql.connections.Connection[Any] | None = None

    def __enter__(self) -> MysqlSource:
        try:
            params: dict[str, Any] = mysql_params(self._dsn, self._limits)
            self._connection = pymysql.connect(**params, autocommit=True)
        except pymysql.Error as error:
            number = error.args[0] if error.args else None
            code = ErrorCode.AUTH_FAILED if number in _AUTH_ERRORS else ErrorCode.CONNECTION_FAILED
            raise SourceError(code) from None
        except (OSError, ssl.SSLError):  # the ssl-ca file could not be read
            raise SourceError(ErrorCode.CONNECTION_FAILED) from None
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
