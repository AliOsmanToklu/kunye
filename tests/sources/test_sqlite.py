import contextlib
import os
import random
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from kunye import synthetic
from kunye.cli import main
from kunye.detectors import DataType
from kunye.limits import Limits
from kunye.models import (
    Confidence,
    ContainerKind,
    ContainerResult,
    SkipCode,
    Skipped,
    SourceKind,
    SourceStatus,
    Truncation,
)
from kunye.scan import ScanOptions, _Scan, scan
from kunye.sources import Container, ReadStats, Record, SkipError
from kunye.sources.files._io import LocalBlob
from kunye.sources.files.walk import FoundFile
from kunye.sources.sqlite import (
    SQLITE_EXTENSIONS,
    SQLITE_HEADER,
    _uri,
    connect,
    is_sqlite,
    quote_sqlite,
    sqlite_tables,
)

_ARROW = "›"


def _db(
    path: Path, script: str, rows: dict[str, Sequence[tuple[object, ...]]] | None = None
) -> Path:
    with contextlib.closing(sqlite3.connect(path)) as connection:
        connection.executescript(script)
        for table, values in (rows or {}).items():
            marks = ", ".join("?" * len(values[0]))
            connection.executemany(f"INSERT INTO {quote_sqlite(table)} VALUES ({marks})", values)
        connection.commit()
    return path


def _crm(path: Path, count: int = 200) -> Path:
    rng = random.Random(7)
    rows = [
        (
            f"Ad {index}",
            synthetic.tckn(rng),
            synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced"),
        )
        for index in range(count)
    ]
    script = "CREATE TABLE musteriler (ad TEXT, tc_kimlik TEXT, telefon TEXT);"
    return _db(path, script, {"musteriler": rows})


def _found(path: Path) -> FoundFile:
    return FoundFile(LocalBlob(path), path.name, ContainerKind.TABLE, path.stat().st_size)


def _items(path: Path, limits: Limits | None = None) -> list[Container | Skipped]:
    """What the file yields, without reading the tables (the connection is closed)."""
    return list(sqlite_tables(_found(path), limits or Limits()))


def _drain(container: Container, sample_size: int = 1000) -> tuple[list[Record], ReadStats]:
    reader = container.read(sample_size)
    records: list[Record] = []
    while True:
        try:
            records.append(next(reader))
        except StopIteration as stop:
            return records, stop.value


@dataclass
class _Table:
    name: str
    records: list[Record]
    stats: ReadStats
    result: ContainerResult | Skipped


def _tables(
    path: Path, limits: Limits | None = None, sample_size: int = 1000
) -> list[_Table | Skipped]:
    """Each table read while the file is open, as scan reads them: its records, stats and
    the scan's result for it."""
    limits = limits or Limits()
    scan_one = _Scan(ScanOptions(sample_size=sample_size, limits=limits))
    items: list[_Table | Skipped] = []
    for item in sqlite_tables(_found(path), limits):
        if isinstance(item, Skipped):
            items.append(item)
            continue
        records, stats = _drain(item, sample_size)
        items.append(_Table(item.name, records, stats, scan_one.container(item)))
    return items


def _table(path: Path, limits: Limits | None = None, sample_size: int = 1000) -> _Table:
    [table] = [item for item in _tables(path, limits, sample_size) if isinstance(item, _Table)]
    return table


def _result(table: _Table) -> ContainerResult:
    assert isinstance(table.result, ContainerResult)
    return table.result


def test_constants_and_quoting() -> None:
    assert SQLITE_HEADER == b"SQLite format 3\x00"
    assert {".db", ".sqlite", ".sqlite3", ".db3", ".s3db", ".sl3"} == SQLITE_EXTENSIONS
    assert quote_sqlite('a "b" c') == '"a ""b"" c"'


def test_tables_are_read_with_findings(tmp_path: Path) -> None:
    _crm(tmp_path / "crm.db")
    [source] = scan([tmp_path], ScanOptions()).sources
    assert source.kind is SourceKind.FILES and source.status is SourceStatus.OK
    [container] = source.containers
    assert container.name == f"crm.db {_ARROW} musteriler"
    assert container.kind is ContainerKind.TABLE
    assert (container.rows_read, container.rows_sampled) == (200, 200)
    found = {
        (field.name, item.data_type, item.confidence)
        for field in container.fields
        for item in field.detections
    }
    assert ("tc_kimlik", DataType.TCKN, Confidence.HIGH) in found
    assert ("telefon", DataType.PHONE, Confidence.HIGH) in found


def test_the_session_cannot_write(tmp_path: Path) -> None:
    path = _db(tmp_path / "t.db", "CREATE TABLE t (x);")
    connection = connect(path, Limits())
    try:
        for statement in ("INSERT INTO t VALUES (1)", "CREATE TABLE u (x)", "DELETE FROM t"):
            with pytest.raises(sqlite3.OperationalError) as caught:
                connection.execute(statement)
            assert caught.value.sqlite_errorname == "SQLITE_READONLY"
    finally:
        connection.close()


def test_scanning_leaves_the_file_and_folder_untouched(tmp_path: Path) -> None:
    path = _crm(tmp_path / "crm.db")
    before = (path.read_bytes(), path.stat().st_mtime_ns, sorted(os.listdir(tmp_path)))
    scan([tmp_path], ScanOptions())
    scan([path], ScanOptions())
    assert (path.read_bytes(), path.stat().st_mtime_ns, sorted(os.listdir(tmp_path))) == before


class _Clock:
    """0.0 until switched on, then 100 seconds later at every reading."""

    def __init__(self) -> None:
        self.on = False
        self.now = 0.0

    def __call__(self) -> float:
        if self.on:
            self.now += 100.0
        return self.now


def test_slow_query_times_out(tmp_path: Path) -> None:
    rows = [(index, "x" * 50, "y" * 50) for index in range(5000)]
    path = _db(tmp_path / "big.db", "CREATE TABLE t (id INTEGER PRIMARY KEY, a, b);", {"t": rows})
    clock = _Clock()
    tables = sqlite_tables(_found(path), Limits(), clock=clock)
    try:
        container = next(tables)  # the catalog is read before the clock runs
        assert not isinstance(container, Skipped)
        clock.on = True
        with pytest.raises(SkipError) as caught:
            _drain(container)
        assert caught.value.code is SkipCode.TIMEOUT
        assert caught.value.params == {"limit": "statement_timeout_ms"}
    finally:
        tables.close()


@contextlib.contextmanager
def _locked(path: Path) -> Iterator[None]:
    """Another program's writer: an exclusive lock on a rollback-journal database."""
    holder = sqlite3.connect(path, isolation_level=None)
    try:
        holder.execute("BEGIN EXCLUSIVE")
        yield
        holder.execute("ROLLBACK")
    finally:
        holder.close()


def test_locked_sqlite_file_times_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _crm(tmp_path / "crm.db")
    limits = Limits(lock_timeout_ms=50)
    timeout = Skipped("crm.db", SkipCode.TIMEOUT, {"limit": "lock_timeout_ms"})
    with _locked(path):
        assert _items(path, limits) == [timeout]
        report = scan([tmp_path], ScanOptions(limits=limits))
        assert main(["scan", str(tmp_path), "--format", "json"]) == 0
    capsys.readouterr()
    [source] = report.sources
    assert source.status is SourceStatus.PARTIAL and source.containers == ()
    assert source.skipped == (timeout,)

    tables = sqlite_tables(_found(path), limits)
    try:
        container = next(tables)  # the catalog was read; then a writer takes the file
        assert not isinstance(container, Skipped)
        with _locked(path), pytest.raises(SkipError) as caught:
            _drain(container)
        assert caught.value.params == {"limit": "lock_timeout_ms"}
    finally:
        tables.close()


def test_sample_never_exceeds_sample_size(tmp_path: Path) -> None:
    path = _crm(tmp_path / "crm.db", count=5000)
    table = _table(path, sample_size=100)
    stats = table.stats
    assert len(table.records) == stats.rows_sampled == 100
    assert stats.rows_read == stats.row_estimate == 5000 and not stats.first_rows
    assert len({record[0][1] for record in table.records}) == 100
    assert _table(path, sample_size=100).records == table.records  # the same sample again


def test_the_largest_rowid_is_sampled_without_overflow(tmp_path: Path) -> None:
    rows = [(2**63 - 1 - index, "x") for index in range(300)]
    path = _db(tmp_path / "max.db", "CREATE TABLE t (id INTEGER PRIMARY KEY, a);", {"t": rows})
    stats = _table(path, sample_size=100).stats
    assert 0 < stats.rows_sampled <= 100 and stats.row_estimate == 300


def test_without_rowid_table_is_a_first_rows_sample(tmp_path: Path) -> None:
    rows = [(f"k{index:03}", "deger") for index in range(50)]
    script = "CREATE TABLE t (k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID;"
    path = _db(tmp_path / "w.db", script, {"t": rows})
    table = _table(path, sample_size=10)
    assert table.stats == ReadStats(50, 10, 50, None, first_rows=True)  # counted
    assert [record[0][1] for record in table.records] == [f"k{index:03}" for index in range(10)]
    assert _result(table).first_rows
    assert _table(path, sample_size=50).stats == ReadStats(50, 50, 50, None, first_rows=False)


def test_a_column_named_rowid_does_not_hide_the_key(tmp_path: Path) -> None:
    rows = [(f"r{index}", index) for index in range(300)]
    path = _db(tmp_path / "r.db", "CREATE TABLE t (rowid TEXT, oid INTEGER);", {"t": rows})
    stats = _table(path, sample_size=100).stats
    assert stats.rows_sampled == 100 and stats.row_estimate == 300 and not stats.first_rows

    script = 'CREATE TABLE t (rowid TEXT, oid TEXT, "_ROWID_" TEXT);'
    path = _db(tmp_path / "h.db", script, {"t": [("a", "b", "c")] * 20})
    stats = _table(path, sample_size=10).stats
    assert stats.first_rows and stats.rows_sampled == 10  # every alias hidden


def test_identifiers_are_quoted(tmp_path: Path) -> None:
    rng = random.Random(11)
    tckn_name = synthetic.tckn(rng)
    table = 'sipariş "özel" tablo'
    script = (
        f'CREATE TABLE {quote_sqlite(table)} ("order" TEXT, "user name" TEXT, "it\'s" TEXT, '
        f'{quote_sqlite(tckn_name)} TEXT, "Seleçt" INTEGER);'
    )
    rows = [
        (f"S{index}", synthetic.email(rng), "a'b", synthetic.tckn(rng), index)
        for index in range(30)
    ]
    path = _db(tmp_path / "q.db", script, {table: rows})
    read = _table(path)
    assert read.name == f"q.db {_ARROW} {table}"
    columns = [ref.name for ref, _ in read.records[0]]
    assert columns == ["order", "user name", "it's", tckn_name, "Seleçt"]
    assert read.records[0][2][1] == "a'b" and read.records[29][4][1] == "29"
    names = {field.name for field in _result(read).fields}
    assert "user name" in names and tckn_name not in names
    assert any(name.count("*") >= 7 for name in names)  # the TCKN-named column, masked


def test_blob_columns_and_values_are_skipped(tmp_path: Path) -> None:
    script = "CREATE TABLE musteriler (ad TEXT, foto BLOB, notlar);"
    rows = [("Ay", b"\x89PNG", b"\x00\x01"), ("Can", None, "metin")]
    path = _db(tmp_path / "crm.db", script, {"musteriler": rows})
    skipped, table = _tables(path)
    assert skipped == Skipped(
        f"crm.db {_ARROW} musteriler {_ARROW} foto", SkipCode.UNSUPPORTED_COLUMN, {"type": "BLOB"}
    )
    assert isinstance(table, _Table)
    assert [[(ref.name, cell) for ref, cell in record] for record in table.records] == [
        [("ad", "Ay"), ("notlar", None)],
        [("ad", "Can"), ("notlar", "metin")],
    ]


def test_every_column_binary_and_too_many_columns(tmp_path: Path) -> None:
    path = _db(tmp_path / "b.db", "CREATE TABLE t (a BLOB, b blob);", {"t": [(b"1", b"2")]})
    skipped = [item.code for item in _tables(path) if isinstance(item, Skipped)]
    assert skipped == [SkipCode.UNSUPPORTED_COLUMN] * 2
    table = _table(path)
    assert table.records == [[]] and table.stats.rows_sampled == 1
    assert _result(table).fields_scanned == 0

    columns = ", ".join(f"c{index} TEXT" for index in range(6))
    path = _db(tmp_path / "w.db", f"CREATE TABLE t ({columns});", {"t": [tuple("abcdef")]})
    table = _table(path, Limits(max_fields=4))
    assert [ref.name for ref, _ in table.records[0]] == ["c0", "c1", "c2", "c3"]
    assert table.stats.truncated is Truncation.MAX_FIELDS


def test_long_text_is_cut_in_sql(tmp_path: Path) -> None:
    path = _db(tmp_path / "l.db", "CREATE TABLE t (a TEXT);", {"t": [("x" * 50,)]})
    table = _table(path, Limits(max_cell_chars=10))
    assert table.records[0][0][1] == "x" * 10
    assert table.stats.truncated is Truncation.MAX_CELL_CHARS


def test_invalid_utf8_text_is_replaced(tmp_path: Path) -> None:
    path = _db(tmp_path / "u.db", "CREATE TABLE t (a TEXT);")
    with contextlib.closing(sqlite3.connect(path)) as connection:
        connection.execute("INSERT INTO t VALUES (CAST(X'61FF62' AS TEXT))")
        connection.commit()
    assert _table(path).records[0][0][1] == "a�b"


def test_max_tables(tmp_path: Path) -> None:
    path = _db(tmp_path / "m.db", "".join(f"CREATE TABLE t{index} (a);" for index in range(4)))
    items = _items(path, Limits(max_tables=2))
    assert [item.name for item in items if not isinstance(item, Skipped)] == [
        f"m.db {_ARROW} t0",
        f"m.db {_ARROW} t1",
    ]
    assert items[-1] == Skipped(f"m.db {_ARROW} *", SkipCode.LIMIT_REACHED, {"limit": "max_tables"})


def test_degenerate_sqlite_files(tmp_path: Path) -> None:
    assert _items(_db(tmp_path / "empty.db", "")) == []

    script = "CREATE TABLE bos (a); CREATE TABLE nul (a, b);"
    path = _db(tmp_path / "d.db", script, {"nul": [(None, None)] * 3})
    bos, nul = _tables(path)
    assert isinstance(bos, _Table) and isinstance(nul, _Table)
    assert _result(bos).rows_read == 0
    assert _result(nul).rows_read == 3 and _result(nul).fields == ()

    (tmp_path / "notlar.db").write_bytes(b"not a database at all")
    good = _crm(tmp_path / "kirik.db").read_bytes()
    (tmp_path / "kirik.db").write_bytes(good[:600])
    report = scan([tmp_path], ScanOptions())
    skipped = {item.item: (item.code, dict(item.params)) for item in report.sources[0].skipped}
    assert skipped["notlar.db"] == (SkipCode.UNSUPPORTED_TYPE, {"ext": ".db"})
    assert skipped["kirik.db"] == (SkipCode.READ_ERROR, {"error": "DatabaseError"})


def test_virtual_tables_are_not_scanned(tmp_path: Path) -> None:
    try:
        path = _db(tmp_path / "v.db", "CREATE VIRTUAL TABLE belgeler USING fts5(metin);")
    except sqlite3.OperationalError:
        pytest.skip("this SQLite has no fts5")
    names = [item.item if isinstance(item, Skipped) else item.name for item in _items(path)]
    assert f"v.db {_ARROW} belgeler" not in names


def test_a_file_that_cannot_be_opened_is_a_read_error(tmp_path: Path) -> None:
    missing = FoundFile(LocalBlob(tmp_path / "yok.db"), "yok.db", ContainerKind.TABLE, 0)
    [item] = list(sqlite_tables(missing, Limits()))
    assert isinstance(item, Skipped) and item.code is SkipCode.READ_ERROR


def test_sqlite_file_root_is_a_sqlite_source(tmp_path: Path) -> None:
    path = _crm(tmp_path / "crm.db")
    [source] = scan([path], ScanOptions()).sources
    assert source.kind is SourceKind.SQLITE
    assert source.containers[0].name == f"crm.db {_ARROW} musteriler"
    assert scan([tmp_path], ScanOptions()).sources[0].kind is SourceKind.FILES
    (tmp_path / "liste.txt").write_text("a\n", encoding="utf-8")
    assert scan([tmp_path / "liste.txt"], ScanOptions()).sources[0].kind is SourceKind.FILES


def test_is_sqlite(tmp_path: Path) -> None:
    (tmp_path / "a").write_bytes(SQLITE_HEADER + b"rest")
    (tmp_path / "b").write_bytes(SQLITE_HEADER[:10])
    assert is_sqlite(tmp_path / "a") and not is_sqlite(tmp_path / "b")
    with pytest.raises(OSError):
        is_sqlite(tmp_path / "c")


def _busy(sql: str) -> sqlite3.OperationalError:
    error = sqlite3.OperationalError("database is locked")
    error.sqlite_errorname = "SQLITE_BUSY"
    return error


def test_catalog_errors_skip_the_table_or_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kunye.sources import sqlite as sqlite_module

    path = _crm(tmp_path / "crm.db")
    table = f"crm.db {_ARROW} musteriler"
    original = sqlite_module._Connection.execute

    def failing(marker: str, error: Callable[[str], Exception]) -> None:
        def execute(self: sqlite3.Connection, sql: str, parameters: object = (), /) -> object:
            if marker in sql:
                raise error(sql)
            return original(self, sql, parameters)  # type: ignore[arg-type]

        monkeypatch.setattr(sqlite_module._Connection, "execute", execute)

    failing("LIMIT 0", _busy)  # the rowid probe meets a writer's lock
    assert _items(path) == [Skipped(table, SkipCode.TIMEOUT, {"limit": "lock_timeout_ms"})]
    failing("pragma_table_info", lambda sql: sqlite3.OperationalError(sql))
    assert _items(path) == [Skipped(table, SkipCode.READ_ERROR, {"error": "OperationalError"})]
    failing("query_only", lambda sql: sqlite3.OperationalError(sql))
    assert _items(path) == [Skipped("crm.db", SkipCode.READ_ERROR, {"error": "OperationalError"})]
    with pytest.raises(sqlite3.OperationalError):
        connect(path, Limits())  # closed before the error goes on: no ResourceWarning


def test_scanning_a_wal_file_leaves_the_folder_untouched(tmp_path: Path) -> None:
    folder = tmp_path / "wal"
    folder.mkdir()
    path = _crm(folder / "crm.db")
    with contextlib.closing(sqlite3.connect(path)) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    before = (path.read_bytes(), path.stat().st_mtime_ns, sorted(os.listdir(folder)))
    assert before[2] == ["crm.db"]
    report = scan([folder], ScanOptions())
    scan([path], ScanOptions())
    assert (path.read_bytes(), path.stat().st_mtime_ns, sorted(os.listdir(folder))) == before
    assert [container.rows_read for container in report.sources[0].containers] == [200]


def test_a_wal_with_a_live_writer_is_read_with_its_commits(tmp_path: Path) -> None:
    path = _db(tmp_path / "canli.db", "PRAGMA journal_mode=WAL; CREATE TABLE t (a TEXT);")
    with contextlib.closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.executemany("INSERT INTO t VALUES (?)", [("x",)] * 7)
        writer.commit()
        assert (tmp_path / "canli.db-wal").exists()
        assert _table(path).stats.rows_read == 7


def test_sparse_rowids_are_counted_not_spanned(tmp_path: Path) -> None:
    rng = random.Random(11)
    rows = [(key, synthetic.tckn(rng)) for key in rng.sample(range(1, 2**62), 3000)]
    script = "CREATE TABLE t (id INTEGER PRIMARY KEY, tc_kimlik TEXT);"
    table = _table(_db(tmp_path / "seyrek.db", script, {"t": rows}))
    assert (table.stats.rows_read, table.stats.row_estimate) == (3000, 3000)
    [field] = _result(table).fields
    assert [found.estimated_records for found in field.detections] == [3000]

    sentinel = [*((key, "x") for key in range(1, 5001)), (10**15, "y")]
    script = "CREATE TABLE t (id INTEGER PRIMARY KEY, a TEXT);"
    table = _table(_db(tmp_path / "uc.db", script, {"t": sentinel}))
    assert table.stats.row_estimate == 5001
    assert table.stats.first_rows  # the key ranges would only find the head


def test_a_table_past_the_count_limit_is_estimated_from_its_first_keys(tmp_path: Path) -> None:
    rows = [(index * 10, "x") for index in range(3000)]
    script = "CREATE TABLE t (id INTEGER PRIMARY KEY, a TEXT);"
    path = _db(tmp_path / "buyuk.db", script, {"t": rows})
    table = _table(path, Limits(max_rows_read=1000), sample_size=100)
    assert table.stats.row_estimate is not None
    assert 2900 <= table.stats.row_estimate <= 3100
    assert not table.stats.first_rows and table.stats.rows_sampled == 100


def test_sqlite_uris() -> None:
    share = "file://sunucu/ortak/a%20b.db"  # what Path.as_uri() gives for \\sunucu\ortak
    assert _uri(share, immutable=False) == "file:////sunucu/ortak/a%20b.db?mode=ro"
    windows = "file:///C:/veri/crm.db"
    assert _uri(windows, immutable=True) == "file:///C:/veri/crm.db?mode=ro&immutable=1"
    assert _uri("file:///srv/veri.db", immutable=False) == "file:///srv/veri.db?mode=ro"


@pytest.mark.skipif(os.name != "nt", reason="UNC paths are Windows paths")
def test_a_sqlite_file_on_a_share_is_read(tmp_path: Path) -> None:
    path = _crm(tmp_path / "crm.db").absolute()
    share = Path(rf"\\localhost\{path.drive[0]}$" + str(path)[2:])
    if not share.exists():
        pytest.skip("the administrative share is not reachable here")
    [table] = [item for item in _tables(share) if isinstance(item, _Table)]
    assert table.stats.rows_read == 200
