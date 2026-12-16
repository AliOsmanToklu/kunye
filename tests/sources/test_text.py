import random
import tracemalloc
from pathlib import Path

from kunye import synthetic
from kunye.limits import Limits
from kunye.models import ContainerKind, Truncation
from kunye.sources.files._io import LocalBlob
from kunye.sources.files.text import TEXT_FIELD, TextContainer
from kunye.sources.files.walk import FoundFile
from tests.sources.records import column, drain


def _text(path: Path, limits: Limits | None = None) -> TextContainer:
    found = FoundFile(LocalBlob(path), path.name, ContainerKind.TEXT, path.stat().st_size)
    return TextContainer(found, limits or Limits())


def test_text_lines_are_rows_of_one_free_text_field(tmp_path: Path) -> None:
    rng = random.Random(4)
    lines = [f"Müşteri {synthetic.email(rng)} adresinden yazdı." for _ in range(6)]
    path = tmp_path / "app.log"
    path.write_bytes(("\r\n".join(lines[:3]) + "\r\n\r\n  \r\n" + "\n".join(lines[3:])).encode())
    container = _text(path)

    records, stats = drain(container)

    assert container.kind is ContainerKind.TEXT
    assert container.name == "app.log"
    assert TEXT_FIELD.free_text
    assert all(len(record) == 1 and record[0][0] == TEXT_FIELD for record in records)
    assert column(records, TEXT_FIELD.name) == lines
    assert (stats.rows_read, stats.rows_sampled, stats.row_estimate) == (6, 6, 6)
    assert stats.truncated is None


def test_text_sampling_and_limits(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("".join(f"satır {index}\n" for index in range(3000)), encoding="utf-8")

    records, stats = drain(_text(path), sample_size=100)
    assert (stats.rows_read, stats.rows_sampled) == (3000, 100)
    assert column(records, TEXT_FIELD.name) == column(drain(_text(path), 100)[0], TEXT_FIELD.name)

    _, stats = drain(_text(path, Limits(max_rows_read=1000)))
    assert (stats.rows_read, stats.truncated) == (1000, Truncation.MAX_ROWS_READ)

    _, stats = drain(_text(path, Limits(max_rows_read=3000)))
    assert (stats.rows_read, stats.truncated) == (3000, None)

    _, stats = drain(_text(path, Limits(max_file_bytes=1000)))
    assert stats.truncated is Truncation.MAX_FILE_BYTES
    assert 0 < stats.rows_read < 3000


def test_text_long_line_is_cut_without_reading_it_whole(tmp_path: Path) -> None:
    path = tmp_path / "long.txt"
    path.write_bytes(b"a" * 1_000_000 + b"\nsonraki satir\n" + b"b" * 10_001)
    container = _text(path, Limits(max_cell_chars=10_000))
    drain(container)  # one-time costs (codec lookup, first buffers) stay out of the measure

    tracemalloc.start()
    try:
        records, stats = drain(container)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    cells = column(records, TEXT_FIELD.name)
    assert [len(cell or "") for cell in cells] == [10_000, 13, 10_000]
    assert cells[1] == "sonraki satir"
    assert stats.truncated is Truncation.MAX_CELL_CHARS
    # The 1 MB line is never held whole: as one string it alone would take 1 MB. What is
    # measured is the read buffers (128 KiB each from Python 3.14) and 64 K-char chunks.
    assert peak < 1_000_000


def test_text_line_of_exactly_the_limit_is_not_cut(tmp_path: Path) -> None:
    path = tmp_path / "exact.txt"
    path.write_bytes(b"a" * 100 + b"\n" + b"b" * 100)
    records, stats = drain(_text(path, Limits(max_cell_chars=100)))
    assert [len(cell or "") for cell in column(records, TEXT_FIELD.name)] == [100, 100]
    assert stats.truncated is None


def test_utf16_text_is_read(tmp_path: Path) -> None:
    path = tmp_path / "notlar.txt"
    path.write_bytes("\ufeffbir satır\nikinci satır\n".encode("utf-16-le"))
    records, _ = drain(_text(path))
    assert [cell for record in records for _, cell in record] == ["bir satır", "ikinci satır"]
