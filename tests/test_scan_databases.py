import importlib
import socket
import subprocess
import sys
from collections.abc import Generator, Iterator
from types import TracebackType

import pytest

from kunye.limits import Limits
from kunye.models import (
    ContainerKind,
    ErrorCode,
    SkipCode,
    Skipped,
    SourceKind,
    SourceStatus,
)
from kunye.report import render_json, render_text
from kunye.scan import ScanOptions, scan
from kunye.sources import Container, FieldRef, ReadStats, Record, SourceError
from kunye.sources.dsn import Dsn

# The module: the package exports a function of the same name.
scan_module = importlib.import_module("kunye.scan")


def _closed_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port


@pytest.mark.parametrize(
    ("url", "driver", "module", "kind"),
    [
        ("postgresql://u:Zqgizli@127.0.0.1:1/db", "psycopg", "postgres", SourceKind.POSTGRES),
        ("mariadb://u:Zqgizli@127.0.0.1:1/db", "pymysql", "mysql", SourceKind.MYSQL),
    ],
)
def test_missing_driver_is_a_failed_source(
    url: str, driver: str, module: str, kind: SourceKind, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, driver, None)  # import fails
    monkeypatch.delitem(sys.modules, f"kunye.sources.{module}", raising=False)
    [source] = scan([url]).sources
    assert (source.kind, source.status, source.error) == (
        kind,
        SourceStatus.FAILED,
        ErrorCode.MISSING_EXTRA,
    )
    assert source.location == url.replace("Zqgizli", "***")
    assert f'pip install "kunye[{kind.value}]"' in render_text(scan([url]))


@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
@pytest.mark.parametrize("scheme", ["postgresql", "mysql"])
def test_refused_connection_fails_the_source_without_its_password(
    scheme: str, capsys: pytest.CaptureFixture[str]
) -> None:
    port = _closed_local_port()
    options = ScanOptions(limits=Limits(connect_timeout_s=3))
    report = scan([f"{scheme}://u:Zqgizli@127.0.0.1:{port}/db"], options)
    [source] = report.sources
    assert (source.status, source.error) == (SourceStatus.FAILED, ErrorCode.CONNECTION_FAILED)
    assert source.location == f"{scheme}://u:***@127.0.0.1:{port}/db"
    out = render_text(report) + render_json(report) + "".join(capsys.readouterr())
    assert "Zqgizli" not in out


def test_core_import_loads_no_driver() -> None:
    code = (
        "import sys, kunye, kunye.scan, kunye.cli, kunye.sources.databases;"
        "print('psycopg' in sys.modules or 'pymysql' in sys.modules)"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "False"


def test_other_urls_stay_unsupported_and_bad_database_urls_fail() -> None:
    report = scan(["s3://u:Zqgizli@b/k", "postgresql://u:Zqgizli@h:99999/db"])
    s3, bad = report.sources
    assert (s3.status, s3.error, s3.location) == (
        SourceStatus.FAILED,
        ErrorCode.UNSUPPORTED_SOURCE,
        "s3://***",
    )
    assert (bad.kind, bad.error, bad.location) == (
        SourceKind.POSTGRES,
        ErrorCode.CONNECTION_FAILED,
        "postgresql://***",
    )
    assert "Zqgizli" not in render_json(report)


class _Table:
    kind = ContainerKind.TABLE
    name = "public.kisiler"

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        yield [(FieldRef("ad", "ad"), "Ay")]
        return ReadStats(1, 1, 1, None)


class _FakeSource:
    kind = SourceKind.POSTGRES

    def __init__(self, dsn: Dsn, items: list[Container | Skipped | SourceError]) -> None:
        self.location = dsn.location
        self._items = items
        self.closed = False

    def __enter__(self) -> "_FakeSource":
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.closed = True

    def items(self) -> Iterator[Container | Skipped]:
        for item in self._items:
            if isinstance(item, SourceError):
                raise item
            yield item


def test_database_sources_are_collected_like_folders(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[_FakeSource] = []
    skipped = Skipped("public.t › foto", SkipCode.UNSUPPORTED_COLUMN, {"type": "bytea"})

    def open_database(dsn: Dsn, limits: Limits) -> _FakeSource:
        source = _FakeSource(dsn, [skipped, _Table()])
        opened.append(source)
        return source

    monkeypatch.setattr(scan_module, "open_database", open_database)
    seen: list[str] = []
    report = scan(["postgresql://u:Zqgizli@db.local/crm"], ScanOptions(on_source=seen.append))
    [source] = report.sources
    assert seen == ["postgresql://u:***@db.local/crm"]
    assert (source.kind, source.status, source.error) == (
        SourceKind.POSTGRES,
        SourceStatus.OK,  # a skipped binary column is harmless
        None,
    )
    assert [container.name for container in source.containers] == ["public.kisiler"]
    assert source.skipped == (skipped,)
    assert opened[0].closed


def test_a_source_error_keeps_what_was_collected(monkeypatch: pytest.MonkeyPatch) -> None:
    def open_database(dsn: Dsn, limits: Limits) -> _FakeSource:
        return _FakeSource(dsn, [_Table(), SourceError(ErrorCode.READ_ERROR)])

    monkeypatch.setattr(scan_module, "open_database", open_database)
    [source] = scan(["mysql://u@h/crm"]).sources
    assert (source.status, source.error) == (SourceStatus.FAILED, ErrorCode.READ_ERROR)
    assert [container.name for container in source.containers] == ["public.kisiler"]

    def refused(dsn: Dsn, limits: Limits) -> _FakeSource:
        raise SourceError(ErrorCode.AUTH_FAILED)

    monkeypatch.setattr(scan_module, "open_database", refused)
    [source] = scan(["mysql://u@h/crm"]).sources
    assert (source.status, source.error, source.containers) == (
        SourceStatus.FAILED,
        ErrorCode.AUTH_FAILED,
        (),
    )
