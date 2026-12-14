"""PostgreSQL, against the server named by KUNYE_TEST_POSTGRES_URL (local only)."""

from __future__ import annotations

import random
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, urlsplit

import psycopg
import pytest
from psycopg import sql

from kunye import synthetic
from kunye.cli import ExitCode, main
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
from kunye.report import render_json, render_text
from kunye.scan import ScanOptions, _Scan, scan
from kunye.sources import Container, ReadStats, Record
from kunye.sources.dsn import parse_dsn
from kunye.sources.postgres import PostgresSource, postgres_skip
from tests.db.conftest import schema_name

pytestmark = [
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1", "::1", "localhost"]),
]

_ARROW = "›"


@contextmanager
def _admin(url: str) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    with psycopg.connect(url, autocommit=True) as connection:
        yield connection


def _create(
    url: str,
    schema: str,
    table: str,
    columns: str,
    rows: Sequence[tuple[object, ...]] = (),
) -> None:
    name = sql.Identifier(schema, table)
    with _admin(url) as admin:
        admin.execute(sql.SQL("CREATE TABLE {} ({})").format(name, sql.SQL(columns)))
        if rows:
            marks = sql.SQL(", ").join([sql.Placeholder()] * len(rows[0]))
            insert = sql.SQL("INSERT INTO {} VALUES ({})").format(name, marks)
            with admin.cursor() as cursor:
                cursor.executemany(insert, rows)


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
    with PostgresSource(parse_dsn(url), limits or Limits()) as source:
        for item in source.items():
            if not isinstance(item, Skipped) and item.name == name:
                return _drain(item, sample_size)
    raise AssertionError("table not listed")


def _with_user(url: str, user: str, password: str) -> str:
    parts = urlsplit(url)
    host = parts.netloc.rpartition("@")[2]
    return f"postgresql://{user}:{quote(password, safe='')}@{host}{parts.path}"


@contextmanager
def _role(url: str, schema: str, password: str) -> Iterator[str]:
    role = f"{schema}_r"
    with _admin(url) as admin:
        admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(password)
            )
        )
        admin.execute(
            sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.Identifier(role)
            )
        )
    try:
        yield role
    finally:
        with _admin(url) as admin:
            admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


def test_postgres_findings(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    rng = random.Random(3)
    rows = [
        (
            synthetic.tckn(rng),
            synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced"),
            synthetic.email(rng),
            synthetic.iban(rng),
            None,
        )
        for _ in range(500)
    ]
    columns = "tc_kimlik text, telefon text, eposta text, iban text, notlar text"
    _create(url, schema, "musteriler", columns, rows)
    source = _scan(url)
    assert source.kind is SourceKind.POSTGRES and source.status is not SourceStatus.FAILED
    container = _ours(source, schema)[f"{schema}.musteriler"]
    assert (container.rows_read, container.rows_sampled) == (500, 500)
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


def test_the_session_cannot_write(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    _create(url, schema, "t", "a int")
    table = sql.Identifier(schema, "t")
    with PostgresSource(parse_dsn(url), Limits()) as source:
        for statement in (
            sql.SQL("INSERT INTO {} VALUES (1)").format(table),
            sql.SQL("CREATE TABLE {} (a int)").format(sql.Identifier(schema, "u")),
            sql.SQL("TRUNCATE {}").format(table),
        ):
            with (
                source.transaction() as cursor,
                pytest.raises(psycopg.errors.ReadOnlySqlTransaction),
            ):
                cursor.execute(statement)
        with source.transaction() as cursor:
            cursor.execute("SHOW statement_timeout")
            assert cursor.fetchone() == ("30s",)
            cursor.execute("SHOW lock_timeout")
            assert cursor.fetchone() == ("2s",)
            cursor.execute("SELECT current_setting('application_name')")
            assert cursor.fetchone() == ("kunye",)


def test_locked_table_times_out(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    _create(url, schema, "t", "a text", [("x",)] * 10)
    _create(url, schema, "u", "a text", [("y",)] * 10)
    holder = psycopg.connect(url)
    try:
        holder.execute(
            sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(sql.Identifier(schema, "t"))
        )
        for limits, limit in [
            (Limits(lock_timeout_ms=200), "lock_timeout_ms"),
            (Limits(lock_timeout_ms=10_000, statement_timeout_ms=200), "statement_timeout_ms"),
        ]:
            source = _scan(url, limits)
            assert _skips(source, schema)[f"{schema}.t"] == Skipped(
                f"{schema}.t", SkipCode.TIMEOUT, {"limit": limit}
            )
            assert f"{schema}.u" in _ours(source, schema)
            assert source.status is SourceStatus.PARTIAL
    finally:
        holder.rollback()
        holder.close()


def test_sample_never_exceeds_sample_size(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    _create(url, schema, "buyuk", "id int, ad text")
    with _admin(url) as admin:
        table = sql.Identifier(schema, "buyuk")
        admin.execute(
            sql.SQL("INSERT INTO {} SELECT g, 'ad ' || g FROM generate_series(1, 20000) g").format(
                table
            )
        )
        admin.execute(sql.SQL("ANALYZE {}").format(table))
    records, stats = _read(url, f"{schema}.buyuk", sample_size=50)
    assert stats.rows_sampled == len(records) == 50
    assert stats.row_estimate == 20000 and not stats.first_rows
    ids = sorted(int(str(record[0][1])) for record in records)
    assert len(set(ids)) == 50
    # Rows from several blocks, not one block's run of neighbours (about 180 rows each).
    assert ids[-1] - ids[0] > 2000
    assert _read(url, f"{schema}.buyuk", sample_size=50)[0] == records  # REPEATABLE


def test_table_without_statistics_is_a_first_rows_sample(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    rows = [(index,) for index in range(200)]
    _create(url, schema, "yeni", "id int) WITH (autovacuum_enabled = false", rows)
    _, stats = _read(url, f"{schema}.yeni", sample_size=50)
    assert stats == ReadStats(51, 50, None, None, first_rows=True)
    container = _ours(_scan(url, sample_size=50), schema)[f"{schema}.yeni"]
    assert container.first_rows


def test_permission_denied_table_is_skipped(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    _create(url, schema, "acik", "a text", [("x",)])
    _create(url, schema, "gizli", "a text", [("y",)])
    with _role(url, schema, "kunye-role") as role:
        with _admin(url) as admin:
            admin.execute(
                sql.SQL("GRANT SELECT ON {} TO {}").format(
                    sql.Identifier(schema, "acik"), sql.Identifier(role)
                )
            )
        source = _scan(_with_user(url, role, "kunye-role"))
    assert f"{schema}.acik" in _ours(source, schema)
    assert _skips(source, schema)[f"{schema}.gizli"] == Skipped(
        f"{schema}.gizli", SkipCode.PERMISSION_DENIED, {}
    )


def test_dropped_table_is_skipped(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    _create(url, schema, "t", "a text", [("x",)])
    _create(url, schema, "u", "a text", [("y",)])
    run = _Scan(ScanOptions())
    with PostgresSource(parse_dsn(url), Limits()) as source:
        listed = [
            item
            for item in source.items()
            if not isinstance(item, Skipped) and item.name.startswith(schema + ".")
        ]
        with _admin(url) as admin:
            admin.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(schema, "t")))
        results = {item.name: run.container(item) for item in listed}
    assert results[f"{schema}.t"] == Skipped(f"{schema}.t", SkipCode.NOT_FOUND, {})
    assert isinstance(results[f"{schema}.u"], ContainerResult)


def test_postgres_identifiers(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    rng = random.Random(5)
    tckn_name = synthetic.tckn(rng)
    table = 'Sipariş "Özel" tablo'
    names = ["order", "user name", "it's", 'Ad "Soyad"', tckn_name]
    columns = ", ".join(f"{sql.Identifier(name).as_string()} text" for name in names)
    rows = [
        (f"S{index}", synthetic.email(rng), "a'b", "Ayşe", synthetic.tckn(rng))
        for index in range(20)
    ]
    _create(url, schema, table, columns, rows)
    records, _ = _read(url, f"{schema}.{table}")
    assert [ref.name for ref, _ in records[0]] == names
    assert records[0][2][1] == "a'b" and records[0][3][1] == "Ayşe"
    container = _ours(_scan(url), schema)[f"{schema}.{table}"]
    shown = {field.name for field in container.fields}
    assert "user name" in shown and tckn_name not in shown
    assert any(name.count("*") >= 7 for name in shown)


def test_values_are_cut_in_sql_and_typed_values_read_as_text(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    _create(
        url,
        schema,
        "t",
        "uzun text, sayi bigint, gun date, bos text",
        [("x" * 50, 5551110000, "2026-12-14", None)],
    )
    records, stats = _read(url, f"{schema}.t", limits=Limits(max_cell_chars=10))
    assert [cell for _, cell in records[0]] == ["x" * 10, "5551110000", "2026-12-14", None]
    assert stats.truncated is Truncation.MAX_CELL_CHARS


def test_binary_and_partitioned_tables(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    _create(url, schema, "dosya", "ad text, icerik bytea, ekler bytea[]", [("a", b"\x00", None)])
    _create(url, schema, "olay", "id int, gun date) PARTITION BY RANGE (gun")
    with _admin(url) as admin:
        admin.execute(
            sql.SQL(
                "CREATE TABLE {} PARTITION OF {} FOR VALUES FROM ('2026-01-01') TO ('2027-01-01')"
            ).format(sql.Identifier(schema, "olay_2026"), sql.Identifier(schema, "olay"))
        )
        admin.execute(
            sql.SQL("INSERT INTO {} VALUES (1, '2026-05-01')").format(
                sql.Identifier(schema, "olay")
            )
        )
    source = _scan(url)
    containers = _ours(source, schema)
    assert f"{schema}.olay_2026" in containers and f"{schema}.olay" not in containers
    assert containers[f"{schema}.olay_2026"].rows_read == 1
    skipped = _skips(source, schema)
    assert skipped[f"{schema}.dosya {_ARROW} icerik"] == Skipped(
        f"{schema}.dosya {_ARROW} icerik", SkipCode.UNSUPPORTED_COLUMN, {"type": "bytea"}
    )
    assert skipped[f"{schema}.dosya {_ARROW} ekler"].params == {"type": "_bytea"}
    assert containers[f"{schema}.dosya"].fields_scanned == 1


def test_max_tables(pg_schema: tuple[str, str]) -> None:
    url, schema = pg_schema
    for name in ("a", "b", "c"):
        _create(url, schema, name, "x text")
    source = _scan(url, Limits(max_tables=1))
    assert len(source.containers) == 1
    assert source.skipped[-1] == Skipped("*", SkipCode.LIMIT_REACHED, {"limit": "max_tables"})


def test_password_never_reaches_any_output(
    pg_schema: tuple[str, str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    url, schema = pg_schema
    password = "Zq-p@ss:w/rd%41"  # noqa: S105 - a throwaway role's, made for this test
    _create(url, schema, "t", "a text", [("x",)])
    with _role(url, schema, password) as role:
        logins = [(role, password), (role, password + "x"), (role + "_yok", password)]
        reports = [scan([_with_user(url, user, secret)]) for user, secret in logins]
        # The command line, every format, to the screen and to a file.
        monkeypatch.setenv("KUNYE_TEST_PG_ROLE", _with_user(url, role, password))
        printed: list[str] = []
        for output in ("text", "json"):
            target = tmp_path / f"rapor.{output}"
            command = ["scan", "--db-env", "KUNYE_TEST_PG_ROLE", "--format", output]
            assert main(command) == ExitCode.OK
            assert main([*command, "--output", str(target)]) == ExitCode.OK
            if output == "json":  # the text report lists only sources with findings
                assert f"{role}:***@" in target.read_text(encoding="utf-8")
            printed += capsys.readouterr()
    good, bad, nobody = (report.sources[0] for report in reports)
    assert good.status is not SourceStatus.FAILED
    assert good.location.startswith(f"postgresql://{role}:***@")
    assert (bad.status, bad.error) == (SourceStatus.FAILED, ErrorCode.AUTH_FAILED)
    assert (nobody.status, nobody.error) == (SourceStatus.FAILED, ErrorCode.AUTH_FAILED)
    out = "".join(printed) + "".join(capsys.readouterr())
    out += "".join(render_text(item) + render_json(item) + repr(item) for item in reports)
    out += "".join(path.read_text(encoding="utf-8") for path in tmp_path.iterdir())
    for secret in (password, quote(password, safe=""), "p@ss"):
        assert secret not in out


def test_errors_map_to_skips() -> None:
    errors = psycopg.errors
    assert postgres_skip(errors.QueryCanceled()).params == {"limit": "statement_timeout_ms"}  # type: ignore[union-attr]
    assert postgres_skip(errors.LockNotAvailable()).params == {"limit": "lock_timeout_ms"}  # type: ignore[union-attr]
    skip = postgres_skip(errors.InsufficientPrivilege())
    assert skip is not None and skip.code is SkipCode.PERMISSION_DENIED
    skip = postgres_skip(errors.UndefinedTable())
    assert skip is not None and skip.code is SkipCode.NOT_FOUND
    assert postgres_skip(errors.DivisionByZero()) is None
    assert postgres_skip(ValueError()) is None


def test_catalog_failures_missing_password_and_wide_tables(
    pg_schema: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from kunye.sources import postgres as postgres_module

    url, schema = pg_schema
    columns = ", ".join(f"c{index} text" for index in range(3))
    _create(url, schema, "genis", columns, [("a", "b", "c")])
    records, stats = _read(url, f"{schema}.genis", limits=Limits(max_fields=2))
    assert [ref.name for ref, _ in records[0]] == ["c0", "c1"]
    assert stats.truncated is Truncation.MAX_FIELDS

    with _role(url, schema, "kunye-role") as role:
        host = urlsplit(url).netloc.rpartition("@")[2]
        no_password = _scan(f"postgresql://{role}@{host}{urlsplit(url).path}")
    assert no_password.error is ErrorCode.AUTH_FAILED

    monkeypatch.setattr(postgres_module, "_TABLES", "SELECT * FROM kunye_no_such_table")
    source = _scan(url)
    assert (source.status, source.error) == (SourceStatus.FAILED, ErrorCode.READ_ERROR)
    with pytest.raises(RuntimeError):
        PostgresSource(parse_dsn(url), Limits()).transaction().__enter__()


@pytest.fixture
def ascii_db(postgres_url: str) -> Iterator[str]:
    """A fresh SQL_ASCII database (initdb's default under the C locale), dropped after."""
    name = schema_name()
    with _admin(postgres_url) as admin:
        admin.execute(
            sql.SQL(
                "CREATE DATABASE {} ENCODING 'SQL_ASCII' LC_COLLATE 'C' LC_CTYPE 'C'"
                " TEMPLATE template0"
            ).format(sql.Identifier(name))
        )
    try:
        yield postgres_url.rsplit("/", 1)[0] + "/" + name
    finally:
        with _admin(postgres_url) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_a_sql_ascii_database_is_read(ascii_db: str) -> None:
    rng = random.Random(17)
    numbers = [(synthetic.tckn(rng),) for _ in range(50)]
    table = "m\u00fc\u015fteri"
    with _admin(ascii_db) as admin:
        # The server keeps bytes as they come; psycopg would encode this text as ASCII.
        admin.execute(f'CREATE TABLE "{table}" ("ad\u0131" text, tc_kimlik text)'.encode())
        with admin.cursor() as cursor:
            insert = f"INSERT INTO \"{table}\" VALUES (E'Ay\\xfee', %s)".encode()
            cursor.executemany(insert, numbers)
    source = _scan(ascii_db)
    assert (source.status, source.error) == (SourceStatus.OK, None)
    [container] = source.containers
    assert container.name == f"public.{table}"
    found = {
        (field.name, item.data_type) for field in container.fields for item in field.detections
    }
    assert ("tc_kimlik", DataType.TCKN) in found
    records, _ = _read(ascii_db, f"public.{table}")
    assert [ref.name for ref, _ in records[0]] == ["ad\u0131", "tc_kimlik"]
    assert records[0][0][1] == "Ay\ufffde"  # a byte that is not UTF-8 is replaced
