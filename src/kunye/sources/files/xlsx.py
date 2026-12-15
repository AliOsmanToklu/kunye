"""XLSX workbooks: one container per sheet (design §12.1).

openpyxl comes with the ``xlsx`` extra and is imported only when a workbook is found.
It is used only together with defusedxml, which refuses XML entity tricks. Every workbook
passes the zip guard first, and is read ``read_only=True, data_only=True``: cached
values, no formula evaluation. Each pass opens the blob once, so the guard and the parser
see the same bytes.
"""

from __future__ import annotations

from collections.abc import Generator, Iterable, Iterator
from contextlib import closing, contextmanager
from typing import TYPE_CHECKING

from kunye.limits import Limits
from kunye.models import ContainerKind, SkipCode, Skipped, Truncation
from kunye.sources import ReadStats, Record, SkipError
from kunye.sources.cells import Columns, cell_text, looks_like_header
from kunye.sources.files._io import Opener
from kunye.sources.files.walk import FoundFile, _error_skip
from kunye.sources.files.zipguard import check_zip
from kunye.sources.sampling import pick, take

if TYPE_CHECKING:
    from openpyxl.workbook.workbook import Workbook

_MISSING_EXTRA = {"extra": "xlsx"}

Row = tuple[object, ...]


def _openpyxl_ready() -> bool:
    try:
        import openpyxl.xml
    except ImportError:
        return False
    return openpyxl.xml.DEFUSEDXML is True


@contextmanager
def _workbook(opener: Opener, limits: Limits) -> Iterator[Workbook]:
    import openpyxl

    with opener() as file:
        problem = check_zip(file, limits)
        if problem is not None:
            raise SkipError(*problem)
        workbook = openpyxl.load_workbook(file, read_only=True, data_only=True)
        try:
            yield workbook
        finally:
            workbook.close()


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _texts(row: Row) -> list[str | None]:
    """The row as text, without the blank cells at its end."""
    end = len(row)
    while end and _blank(row[end - 1]):
        end -= 1
    return [cell_text(value) for value in row[:end]]


def _filled(rows: Iterable[Row]) -> Generator[Row, None, None]:
    return (row for row in rows if not all(_blank(value) for value in row))


class XlsxSheet:
    kind = ContainerKind.XLSX_SHEET

    def __init__(self, found: FoundFile, sheet: str, limits: Limits) -> None:
        self._found = found
        self._sheet = sheet
        self._limits = limits

    @property
    def name(self) -> str:
        return f"{self._found.name} › {self._sheet}"

    @contextmanager
    def _rows(self) -> Iterator[Generator[Row, None, None]]:
        with self._found.blob.session() as opener, _workbook(opener, self._limits) as workbook:
            sheet = workbook[self._sheet]
            # The stored dimension may claim columns up to XFD: without it, rows are as
            # wide as their last written cell.
            sheet.reset_dimensions()
            with closing(_filled(sheet.iter_rows(values_only=True))) as rows:
                yield rows

    def _count(self) -> tuple[bool, int, Truncation | None]:
        with self._rows() as rows:
            first = next(rows, None)
            if first is None:
                return False, 0, None
            has_header = looks_like_header(_texts(first[: self._limits.max_fields]))
            count = 0 if has_header else 1
            for _ in rows:
                if count == self._limits.max_rows_read:
                    return has_header, count, Truncation.MAX_ROWS_READ
                count += 1
            return has_header, count, None

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        with self._found.blob.session():  # both passes share what was fetched
            return (yield from self._read(sample_size))

    def _read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        has_header, count, truncated = self._count()
        limits = self._limits
        columns = Columns([], limits.max_cell_chars, max_fields=limits.max_fields)
        sampled = 0
        with self._rows() as rows:
            if has_header:
                header = _texts(next(rows))
                columns = Columns(header, limits.max_cell_chars, max_fields=limits.max_fields)
            for row in take(rows, pick(count, sample_size, self.name)):
                sampled += 1
                yield columns.record(_texts(row))
        if truncated is None and columns.too_wide:
            truncated = Truncation.MAX_FIELDS
        if truncated is None and columns.clipped:
            truncated = Truncation.MAX_CELL_CHARS
        return ReadStats(count, sampled, count, truncated)


def xlsx_sheets(found: FoundFile, limits: Limits) -> Iterator[XlsxSheet | Skipped]:
    """A container per sheet of the workbook, or why it cannot be read."""
    if not _openpyxl_ready():
        yield Skipped(found.name, SkipCode.MISSING_EXTRA, _MISSING_EXTRA)
        return
    # The session stays open while the sheets are read, so a remote workbook is fetched
    # once however many sheets it has.
    with found.blob.session() as opener:
        try:
            with _workbook(opener, limits) as workbook:
                # Chart sheets hold no cells: only worksheets are containers.
                names = [sheet.title for sheet in workbook.worksheets]
        except SkipError as error:
            yield Skipped(found.name, error.code, error.params)
            return
        except OSError as error:
            yield _error_skip(found.name, error)
            return
        except Exception as error:  # a broken workbook is skipped; the scan goes on
            yield Skipped(found.name, SkipCode.READ_ERROR, {"error": type(error).__name__})
            return
        for name in names:
            yield XlsxSheet(found, name, limits)
