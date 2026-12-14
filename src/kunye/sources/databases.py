"""Database servers as sources (design §12.2).

A dialect module is imported only when a URL names it, so `import kunye` loads no driver
and a missing driver fails that one source with `missing_extra`.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import TracebackType
from typing import Protocol

from kunye.limits import Limits
from kunye.models import ErrorCode, Skipped, SourceKind
from kunye.sources import Container, SourceError
from kunye.sources.dsn import Dsn


class DatabaseSource(Protocol):
    @property
    def kind(self) -> SourceKind: ...

    @property
    def location(self) -> str: ...

    def __enter__(self) -> DatabaseSource:
        """Connect; a refused connection raises SourceError."""
        ...

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None: ...

    def items(self) -> Iterator[Container | Skipped]:
        """The tables as containers and what was skipped. The catalog is read first; a
        catalog that cannot be read raises SourceError(READ_ERROR)."""
        ...


def open_database(dsn: Dsn, limits: Limits) -> DatabaseSource:
    try:
        if dsn.kind is SourceKind.POSTGRES:
            from kunye.sources.postgres import PostgresSource

            return PostgresSource(dsn, limits)
        from kunye.sources.mysql import MysqlSource

        return MysqlSource(dsn, limits)
    except ImportError:
        raise SourceError(ErrorCode.MISSING_EXTRA) from None
