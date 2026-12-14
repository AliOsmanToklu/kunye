"""Turning cells into text, the same way for every source."""

from __future__ import annotations

import datetime
import math
import re
from collections.abc import Sequence

from kunye.detectors import DETECTORS, whole_value
from kunye.detectors._text import normalize
from kunye.i18n import t
from kunye.sources import FieldRef, Record

# Integral floats up to this size are printed as integers: 5551110000.0 → "5551110000"
# (a phone stored as a number in Excel). Beyond it a float has lost digits anyway.
_INTEGRAL_FLOAT_LIMIT = 1e16
# "12", "12.5", "12,5", "1.234,56", "-3"
_NUMBER = re.compile(r"[+-]?[0-9]+(?:[.,][0-9]+)*")


def cell_text(value: object) -> str | None:
    """``value`` as the text a detector sees; None for empty, binary or not-a-number."""
    if value is None or isinstance(value, bytes | bytearray | memoryview):
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        if value.is_integer() and abs(value) < _INTEGRAL_FLOAT_LIMIT:
            return str(int(value))
        return repr(value)
    if isinstance(value, datetime.date | datetime.time):
        return value.isoformat()
    return str(value)


def clip(text: str, max_chars: int) -> tuple[str, bool]:
    """``text`` cut to ``max_chars``, and whether it was cut."""
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars], True


def looks_like_header(cells: Sequence[str | None]) -> bool:
    """True when a first row names fields rather than holding data: at least one cell
    has text, and no cell is a number or a value a detector recognises."""
    filled = [cell.strip() for cell in cells if cell is not None and cell.strip()]
    if not filled:
        return False
    for cell in filled:
        if _NUMBER.fullmatch(cell):
            return False
        text = normalize(cell)
        if any(whole_value(detector, text) is not None for detector in DETECTORS):
            return False
    return True


def field_names(header: Sequence[str | None], width: int) -> list[str]:
    """One distinct name per column: the header text, or "Sütun n" for a blank or
    missing one; a repeated name gets " (2)", " (3)", ..."""
    names: list[str] = []
    used: set[str] = set()
    for index in range(width):
        raw = header[index] if index < len(header) else None
        base = raw.strip() if raw is not None and raw.strip() else t("field.column", n=index + 1)
        name, number = base, 2
        while name in used:
            name = f"{base} ({number})"
            number += 1
        used.add(name)
        names.append(name)
    return names


class Columns:
    """The fields of a table read row by row (CSV, a sheet): named from the header,
    widened when a row is longer, every record as wide as the fields known so far, and
    never wider than ``max_fields``. Blank cells become None and the others are clipped
    to ``max_chars``."""

    def __init__(self, header: Sequence[str | None], max_chars: int, *, max_fields: int) -> None:
        self._header = list(header[:max_fields])
        self._max_chars = max_chars
        self._max_fields = max_fields
        self._fields: list[FieldRef] = []
        self.clipped = False  # whether any cell was cut
        self.too_wide = len(header) > max_fields  # whether any row had more fields

    def _widen(self, width: int) -> None:
        names = field_names(self._header, width)
        hints = [(cell or "").strip() for cell in self._header]
        hints += [""] * (width - len(hints))
        self._fields = [FieldRef(name, hint) for name, hint in zip(names, hints, strict=True)]

    def record(self, row: Sequence[str | None]) -> Record:
        if len(row) > self._max_fields:
            self.too_wide = True
            row = row[: self._max_fields]
        width = max(len(row), len(self._header))
        if width > len(self._fields):
            self._widen(width)
        record: list[tuple[FieldRef, str | None]] = []
        for index, field in enumerate(self._fields):
            cell = row[index] if index < len(row) else None
            if cell:
                cell, cut = clip(cell, self._max_chars)
                self.clipped = self.clipped or cut
            record.append((field, cell or None))
        return record
