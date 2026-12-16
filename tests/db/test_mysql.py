"""MySQL and MariaDB, against the servers named by KUNYE_TEST_MYSQL_URL and
KUNYE_TEST_MARIADB_URL (local only). Every test runs on both."""

from __future__ import annotations

import random
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import pymysql
import pytest

from kunye import synthetic
from kunye.detectors import DataType
from kunye.limits import Limits
from kunye.models import (
    Confidence,
    ContainerResult,
    ErrorCode,
    SkipCode,
    Skipped,
    SourceKind,
    SourceResult,
    SourceStatus,
    Truncation,
)
from kunye.scan import ScanOptions, scan
from kunye.sources import Container, ReadStats, Record
from kunye.sources.dsn import mysql_params, parse_dsn
from kunye.sources.mysql import MysqlSource, mysql_skip, quote_mysql

pytestmark = [
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1", "::1", "localhost"]),
]

_ARROW = "›"


@contextmanager
def _admin(url: str) -> Iterator[Any]:
    params: dict[str, Any] = mysql_params(parse_dsn(url), Limits())
    with pymysql.connect(**params, autocommit=True) as connection, connection.cursor() as cursor:
        yield cursor


def _in(url: str, schema: str) -> str:
    return url.rstrip("/") + "/" + schema


def _create(
    url: str, schema: str, table: str, columns: str, rows: Sequence[tuple[object, ...]] = ()
) -> None:
    name = f"{quote_mysql(schema)}.{quote_mysql(table)}"
    with _admin(url) as cursor:
        cursor.execute(f"CREATE TABLE {name} ({columns})")
        if rows:
            marks = ", ".join(["%s"] * len(rows[0]))
            cursor.executemany(f"INSERT INTO {name} VALUES ({marks})", rows)


def _scan(url: str, limits: Limits | None = None, sample_size: int = 1000) -> SourceResult:
    options = ScanOptions(limits=limits or Limits(), sample_size=sample_size)
    [source] = scan([url], options).sources
    return source


def _ours(source: SourceResult, schema: str) -> dict[str, ContainerResult]:
    return {item.name: item for item in source.containers if item.name.startswith(schema + ".")}


def _skips(source: SourceResult, schema: str) -> dict[str, Skipped]:
    return {item.item: item for item in source.skipped if item.item.startswith(schema + ".")}


def _drain(container: Container, sample_size: int) -> tuple[list[Record], ReadStats]:
    reader = container.read(sample_size)
    records: list[Record] = []
    while True:
        try:
            records.append(next(reader))
        except StopIteration as stop:
            return records, stop.value


def _read(
    url: str, name: str, sample_size: int = 1000, limits: Limits | None = None
) -> tuple[list[Record], ReadStats]:
    with MysqlSource(parse_dsn(url), limits or Limits()) as source:
        for item in source.items():
            if not isinstance(item, Skipped) and item.name == name:
                return _drain(item, sample_size)
    raise AssertionError("table not listed")


def test_quote_mysql() -> None:
    assert quote_mysql("a`b c") == "`a``b c`"


def test_mysql_findings(server: tuple[str, str]) -> None:
    url, schema = server
    rng = random.Random(9)
    rows = [
        (
            index,
            synthetic.tckn(rng),
            synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced"),
            synthetic.email(rng),
            synthetic.iban(rng),
        )
        for index in range(300)
    ]
    columns = (
        "id INT PRIMARY KEY, tc_kimlik VARCHAR(11), telefon VARCHAR(20),"
        " eposta VARCHAR(100), iban VARCHAR(34)"
    )
    _create(url, schema, "musteriler", columns, rows)
    source = _scan(_in(url, schema))
    assert (source.kind, source.status) == (SourceKind.MYSQL, SourceStatus.OK)
    [container] = source.containers
    assert container.name == f"{schema}.musteriler"
    assert (container.rows_read, container.rows_sampled) == (300, 300)
    high = {
        (field.name, found.data_type)
        for field in container.fields
        for found in field.detections
        if found.confidence is Confidence.HIGH
    }
    assert {
        ("tc_kimlik", DataType.TCKN),
        ("telefon", DataType.PHONE),
        ("eposta", DataType.EMAIL),
        ("iban", DataType.IBAN),
    } <= high


def test_wrong_password_is_auth_failed(server: tuple[str, str]) -> None:
    url, schema = server
    wrong = re.sub(r"(//[^:/@]*):[^@]*@", r"\1:Zq-yanlis@", url, count=1)
    assert wrong != url
    source = _scan(_in(wrong, schema))
    assert (source.status, source.error) == (SourceStatus.FAILED, ErrorCode.AUTH_FAILED)
    assert "Zq-yanlis" not in repr(source)


def test_the_session_cannot_write(server: tuple[str, str]) -> None:
    url, schema = server
    _create(url, schema, "t", "a INT")
    with MysqlSource(parse_dsn(_in(url, schema)), Limits()) as source:
        with source.transaction() as cursor, pytest.raises(pymysql.MySQLError) as caught:
            cursor.execute(f"INSERT INTO {quote_mysql(schema)}.t VALUES (1)")
        assert caught.value.args[0] == 1792  # cannot execute in a READ ONLY transaction
        with source.transaction() as cursor:
            cursor.execute("SELECT VERSION()")
            version: Any = cursor.fetchone()
            mariadb = "MariaDB" in version[0]
            limit = "@@max_statement_time" if mariadb else "@@max_execution_time"
            cursor.execute(f"SELECT {limit}, @@innodb_lock_wait_timeout, @@lock_wait_timeout")
            values: Any = cursor.fetchone()
            statement, innodb, metadata = values
    assert float(statement) == (30.0 if mariadb else 30000.0)
    assert (int(innodb), int(metadata)) == (2, 2)


def test_locked_table_times_out(server: tuple[str, str]) -> None:
    url, schema = server
    _create(url, schema, "t", "a VARCHAR(10)", [("x",)] * 10)
    _create(url, schema, "u", "a VARCHAR(10)", [("y",)] * 10)
    params: dict[str, Any] = mysql_params(parse_dsn(url), Limits())
    holder = pymysql.connect(**params, autocommit=True)
    cases = [
        (Limits(lock_timeout_ms=1000), "lock_timeout_ms"),
        (Limits(lock_timeout_ms=20_000, statement_timeout_ms=500), "statement_timeout_ms"),
    ]
    try:
        with holder.cursor() as cursor:
            cursor.execute(f"LOCK TABLES {quote_mysql(schema)}.t WRITE")
        sources = [(_scan(_in(url, schema), limits), limit) for limits, limit in cases]
    finally:
        with holder.cursor() as cursor:
            cursor.execute("UNLOCK TABLES")
        holder.close()
    for source, limit in sources:
        assert _skips(source, schema)[f"{schema}.t"] == Skipped(
            f"{schema}.t", SkipCode.TIMEOUT, {"limit": limit}
        ), limit
        assert f"{schema}.u" in _ours(source, schema)
        assert source.status is SourceStatus.PARTIAL


def test_mysql_sampling(server: tuple[str, str]) -> None:
    url, schema = server
    sparse = [(0, "a"), *((index * 1000, "x") for index in range(1, 5001))]
    _create(url, schema, "seyrek", "id INT PRIMARY KEY, a VARCHAR(5)", sparse)
    _create(
        url,
        schema,
        "uuid",
        "id CHAR(36) PRIMARY KEY, a VARCHAR(5)",
        [(f"{index:08x}-0000-0000-0000-000000000000", "u") for index in range(300)],
    )
    _create(url, schema, "anahtarsiz", "a VARCHAR(5)", [("k",)] * 300)
    huge = [(2**64 - 1 - index * 7, "h") for index in range(300)]
    _create(url, schema, "dev", "id BIGINT UNSIGNED PRIMARY KEY, a VARCHAR(5)", huge)
    db = _in(url, schema)

    records, stats = _read(db, f"{schema}.seyrek", sample_size=100)
    keys = [record[0][1] for record in records]
    assert 0 < len(keys) <= 100 and len(set(keys)) == len(keys) and not stats.first_rows
    assert _read(db, f"{schema}.seyrek", sample_size=100)[0] == records  # the same sample

    for table in ("uuid", "anahtarsiz"):
        _, stats = _read(db, f"{schema}.{table}", sample_size=50)
        assert stats.first_rows and stats.rows_sampled == 50, table

    records, stats = _read(db, f"{schema}.dev", sample_size=50)
    assert stats.rows_sampled == 50 and not stats.first_rows
    assert all(int(str(record[0][1])) > 2**63 for record in records)


def test_mysql_identifiers(server: tuple[str, str]) -> None:
    url, schema = server
    rng = random.Random(13)
    tckn_name = synthetic.tckn(rng)
    table = "Sipariş `özel` 'tablo'"
    names = ["order", "user name", 'it"s', "Ad`Soyad", tckn_name]
    columns = ", ".join(f"{quote_mysql(name)} VARCHAR(100)" for name in names)
    rows = [
        (f"S{index}", synthetic.email(rng), "a'b", "Ayşe", synthetic.tckn(rng))
        for index in range(20)
    ]
    _create(url, schema, table, columns, rows)
    records, _ = _read(_in(url, schema), f"{schema}.{table}")
    assert [ref.name for ref, _ in records[0]] == names
    assert records[0][2][1] == "a'b" and records[0][3][1] == "Ayşe"
    container = _ours(_scan(_in(url, schema)), schema)[f"{schema}.{table}"]
    shown = {field.name for field in container.fields}
    assert "user name" in shown and tckn_name not in shown
    assert any(name.count("*") >= 7 for name in shown)


def test_binary_columns_are_skipped(server: tuple[str, str]) -> None:
    url, schema = server
    columns = "ad VARCHAR(10), foto BLOB, ham VARBINARY(10), konum GEOMETRY, sayi BIGINT, gun DATE"
    with _admin(url) as cursor:
        cursor.execute(f"CREATE TABLE {quote_mysql(schema)}.dosya ({columns})")
        cursor.execute(
            f"INSERT INTO {quote_mysql(schema)}.dosya VALUES"
            " ('a', 'b', 'c', ST_GeomFromText('POINT(1 1)'), 5551110000, '2026-12-14')"
        )
    source = _scan(_in(url, schema), Limits(max_cell_chars=10))
    skipped = _skips(source, schema)
    for column, kind in (("foto", "blob"), ("ham", "varbinary"), ("konum", "geometry")):
        item = f"{schema}.dosya {_ARROW} {column}"
        assert skipped[item] == Skipped(item, SkipCode.UNSUPPORTED_COLUMN, {"type": kind})
    assert source.status is SourceStatus.OK
    records, _ = _read(_in(url, schema), f"{schema}.dosya")
    assert [cell for _, cell in records[0]] == ["a", "5551110000", "2026-12-14"]


def test_values_are_cut_in_sql(server: tuple[str, str]) -> None:
    url, schema = server
    _create(url, schema, "t", "uzun TEXT, bos TEXT", [("x" * 50, None)])
    records, stats = _read(_in(url, schema), f"{schema}.t", limits=Limits(max_cell_chars=10))
    assert [cell for _, cell in records[0]] == ["x" * 10, None]
    assert stats.truncated is Truncation.MAX_CELL_CHARS


def test_database_less_dsn_scans_every_user_schema(server: tuple[str, str]) -> None:
    url, schema = server
    _create(url, schema, "t", "a VARCHAR(5)", [("x",)])
    source = _scan(url)
    names = [container.name for container in source.containers]
    assert f"{schema}.t" in names
    system = ("mysql.", "sys.", "information_schema.", "performance_schema.")
    assert not any(name.startswith(system) for name in names)


def test_max_tables(server: tuple[str, str]) -> None:
    url, schema = server
    for name in ("a", "b", "c"):
        _create(url, schema, name, "x INT")
    source = _scan(_in(url, schema), Limits(max_tables=2))
    assert [container.name for container in source.containers] == [f"{schema}.a", f"{schema}.b"]
    assert source.skipped == (Skipped("*", SkipCode.LIMIT_REACHED, {"limit": "max_tables"}),)


def test_errors_map_to_skips() -> None:
    def code(number: int) -> tuple[SkipCode, dict[str, str | int]] | None:
        skip = mysql_skip(pymysql.err.OperationalError(number, "message"))
        return None if skip is None else (skip.code, skip.params)

    assert code(3024) == code(1969) == (SkipCode.TIMEOUT, {"limit": "statement_timeout_ms"})
    assert code(1205) == (SkipCode.TIMEOUT, {"limit": "lock_timeout_ms"})
    assert code(1142) == code(1143) == (SkipCode.PERMISSION_DENIED, {})
    assert code(1146) == (SkipCode.NOT_FOUND, {})
    assert code(1064) is None
    assert mysql_skip(ValueError()) is None


def test_catalog_failures_missing_ca_and_wide_tables(
    server: tuple[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from urllib.parse import quote

    from kunye.sources import mysql as mysql_module

    url, schema = server
    _create(url, schema, "genis", "c0 TEXT, c1 TEXT, c2 TEXT", [("a", "b", "c")])
    records, stats = _read(_in(url, schema), f"{schema}.genis", limits=Limits(max_fields=2))
    assert [ref.name for ref, _ in records[0]] == ["c0", "c1"]
    assert stats.truncated is Truncation.MAX_FIELDS

    missing = quote(str(tmp_path / "yok.pem"), safe="")
    source = _scan(f"{_in(url, schema)}?ssl-mode=VERIFY_CA&ssl-ca={missing}")
    assert (source.status, source.error) == (SourceStatus.FAILED, ErrorCode.CONNECTION_FAILED)

    monkeypatch.setattr(mysql_module, "_TABLES", "SELECT * FROM kunye_no_such_table{database}")
    source = _scan(_in(url, schema))
    assert (source.status, source.error) == (SourceStatus.FAILED, ErrorCode.READ_ERROR)
