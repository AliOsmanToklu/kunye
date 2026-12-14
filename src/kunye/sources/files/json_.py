"""JSON and JSONL files as containers (design §12.1).

Nested keys flatten to paths with array indexes collapsed: ``$.siparisler[].telefon``.
A field's name hint is the path's last key, so that path reads as a phone field and not
as a contrary "siparis" one. A top-level array gives one row per element; a JSONL file
gives one row per line; any other document is one row.
"""

from __future__ import annotations

import json
from collections.abc import Generator, Iterable, Iterator, Sequence

from kunye.limits import Limits
from kunye.models import ContainerKind, SkipCode, Truncation
from kunye.sources import FieldRef, ReadStats, Record, SkipError
from kunye.sources.cells import cell_text, clip
from kunye.sources.files._io import BoundedText, bom_encoding, open_text
from kunye.sources.files.walk import FoundFile
from kunye.sources.sampling import pick, take

Pair = tuple[FieldRef, str | None]


def _child(path: str, key: str) -> str:
    # Shorthand for identifiers (Unicode letters included, as RFC 9535 allows), quoted
    # otherwise: "ad soyad", "a.b", "1a" and "" need brackets to stay unambiguous.
    if key.isidentifier():
        return f"{path}.{key}"
    return f"{path}[{json.dumps(key, ensure_ascii=False)}]"


def flatten(document: object, *, max_depth: int) -> tuple[list[Pair], bool]:
    """``document``'s scalars as ``(field, cell)`` pairs in document order, and whether
    objects or arrays deeper than ``max_depth`` were left out."""
    pairs: list[Pair] = []
    cut = False

    def visit(node: object, path: str, hint: str, depth: int) -> None:
        nonlocal cut
        if isinstance(node, dict | list) and depth >= max_depth:
            cut = True
        elif isinstance(node, dict):
            for key, value in node.items():
                visit(value, _child(path, key), key, depth + 1)
        elif isinstance(node, list):
            for value in node:
                visit(value, f"{path}[]", hint, depth + 1)
        else:
            pairs.append((FieldRef(path, hint), cell_text(node)))

    visit(document, "$", "", 0)
    return pairs, cut


class _Records:
    """Turns pairs into clipped records and keeps what a read reports."""

    def __init__(self, max_chars: int, truncated: Truncation | None) -> None:
        self._max_chars = max_chars
        self._clipped = False
        self.truncated = truncated
        self.sampled = 0

    def note(self, reason: Truncation) -> None:
        """Keep the first reason the read fell short."""
        if self.truncated is None:
            self.truncated = reason

    def record(self, pairs: Iterable[Pair]) -> Record:
        record: list[Pair] = []
        for field, cell in pairs:
            if cell is not None:
                cell, cut = clip(cell, self._max_chars)
                self._clipped = self._clipped or cut
            record.append((field, cell))
        self.sampled += 1
        return record

    def stats(self, count: int) -> ReadStats:
        if self._clipped:
            self.note(Truncation.MAX_CELL_CHARS)
        return ReadStats(count, self.sampled, count, self.truncated)


class JsonContainer:
    kind = ContainerKind.JSON

    def __init__(self, found: FoundFile, limits: Limits) -> None:
        self._found = found
        self._limits = limits

    @property
    def name(self) -> str:
        return self._found.name

    def _load(self) -> tuple[Sequence[object], int]:
        """The document's rows, and the depth left for each row."""
        limit = self._limits.max_file_bytes
        too_large = SkipError(SkipCode.TOO_LARGE, {"limit": "max_file_bytes"})
        if self._found.size > limit:
            raise too_large
        with self._found.path.open("rb") as file:
            data = file.read(limit + 1)
        if len(data) > limit:  # the file grew after the walk
            raise too_large
        text = data.decode(bom_encoding(data) or "utf-8-sig", errors="replace")
        if not text.strip():
            return [], 0
        try:
            document = json.loads(text)
        except RecursionError:
            raise SkipError(SkipCode.TOO_DEEP) from None
        depth = self._limits.max_json_depth
        if isinstance(document, list):
            return document, depth - 1
        if isinstance(document, dict) and not document:
            return [], depth
        return [document], depth

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        rows, depth = self._load()
        count = min(len(rows), self._limits.max_rows_read)
        records = _Records(
            self._limits.max_cell_chars,
            Truncation.MAX_ROWS_READ if len(rows) > count else None,
        )
        for index in pick(count, sample_size, self._found.name):
            pairs, cut = flatten(rows[index], max_depth=depth)
            if cut:
                records.note(Truncation.MAX_JSON_DEPTH)
            yield records.record(pairs)
        return records.stats(count)


def _filled(lines: Iterable[str]) -> Iterator[str]:
    return (line for line in lines if line.strip())


class JsonlContainer:
    kind = ContainerKind.JSONL

    def __init__(self, found: FoundFile, limits: Limits) -> None:
        self._found = found
        self._limits = limits

    @property
    def name(self) -> str:
        return self._found.name

    def _open(self) -> BoundedText:
        with self._found.path.open("rb") as file:
            encoding = bom_encoding(file.read(4)) or "utf-8-sig"
        return open_text(
            self._found.path,
            max_bytes=self._limits.max_file_bytes,
            encoding=encoding,
            newline=None,
        )

    def _count(self) -> tuple[int, Truncation | None]:
        count = 0
        with self._open() as bounded:
            for _ in _filled(bounded.stream):
                if count == self._limits.max_rows_read:
                    return count, Truncation.MAX_ROWS_READ
                count += 1
            return count, Truncation.MAX_FILE_BYTES if bounded.truncated else None

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        count, truncated = self._count()
        records = _Records(self._limits.max_cell_chars, truncated)
        with self._open() as bounded:
            lines = _filled(bounded.stream)
            for line in take(lines, pick(count, sample_size, self._found.name)):
                try:
                    document = json.loads(line)
                except RecursionError:
                    records.note(Truncation.MAX_JSON_DEPTH)
                    continue
                except ValueError:
                    records.note(Truncation.PARSE_ERROR)
                    continue
                pairs, cut = flatten(document, max_depth=self._limits.max_json_depth)
                if cut:
                    records.note(Truncation.MAX_JSON_DEPTH)
                yield records.record(pairs)
        return records.stats(count)
