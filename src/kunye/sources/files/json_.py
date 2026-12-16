"""JSON and JSONL files as containers (design §12.1).

Nested keys flatten to paths with array indexes collapsed: ``$.siparisler[].telefon``.
A field's name hint is the path's last key, so that path reads as a phone field and not
as a contrary "siparis" one. A top-level array gives one row per element, and so does
an object whose one member is an array (``{"data": [...]}``, paths unchanged); a JSONL
file gives one row per line, and so does a ".json" file holding one document per line;
any other document is one row.
"""

from __future__ import annotations

import json
from collections.abc import Generator, Iterable, Iterator, Sequence
from typing import NamedTuple

from kunye.limits import Limits
from kunye.models import ContainerKind, SkipCode, Truncation
from kunye.redact import is_value
from kunye.sources import FieldRef, ReadStats, Record, SkipError
from kunye.sources.cells import cell_text, clip
from kunye.sources.files._io import BoundedText, Opener, bom_encoding, open_text
from kunye.sources.files.walk import FoundFile
from kunye.sources.sampling import pick, take

Pair = tuple[FieldRef, str | None]


def _child(path: str, key: str) -> str:
    # Shorthand for identifiers (Unicode letters included, as RFC 9535 allows), quoted
    # otherwise: "ad soyad", "a.b", "1a" and "" need brackets to stay unambiguous. A key
    # that is itself a value (a map keyed by identity numbers) becomes ".*": the path
    # must not show it, and the map's entries are then one field, not one per key. A
    # key named "*" is quoted, so the two never meet.
    if is_value(key):
        return f"{path}.*"
    if key.isidentifier():
        return f"{path}.{key}"
    return f"{path}[{json.dumps(key, ensure_ascii=False)}]"


def flatten(
    document: object, *, max_depth: int, root: str = "$", hint: str = ""
) -> tuple[list[Pair], bool]:
    """``document``'s scalars as ``(field, cell)`` pairs in document order, and whether
    objects or arrays deeper than ``max_depth`` were left out. ``root`` and ``hint`` are
    the path and name hint of ``document`` itself."""
    pairs: list[Pair] = []
    cut = False

    def visit(node: object, path: str, hint: str, depth: int) -> None:
        nonlocal cut
        if isinstance(node, dict | list) and depth >= max_depth:
            cut = True
        elif isinstance(node, dict):
            for key, value in node.items():
                child = _child(path, key)
                visit(value, child, hint if child.endswith(".*") else key, depth + 1)
        elif isinstance(node, list):
            for value in node:
                visit(value, f"{path}[]", hint, depth + 1)
        else:
            pairs.append((FieldRef(path, hint), cell_text(node)))

    visit(document, root, hint, 0)
    return pairs, cut


class _Lines(Exception):
    """The file holds one JSON document per line, not one document."""


class _Rows(NamedTuple):
    items: Sequence[object]
    depth: int  # the depth left for each item
    root: str = "$"
    hint: str = ""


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

    def _load(self, opener: Opener) -> _Rows:
        """The document's rows."""
        limit = self._limits.max_file_bytes
        too_large = SkipError(SkipCode.TOO_LARGE, {"limit": "max_file_bytes"})
        if self._found.size > limit:
            raise too_large
        with opener() as file:
            data = file.read(limit + 1)
        if len(data) > limit:  # the file grew after the walk
            raise too_large
        text = data.decode(bom_encoding(data) or "utf-8-sig", errors="replace")
        if not text.strip():
            return _Rows([], 0)
        try:
            document = json.loads(text)
        except RecursionError:
            raise SkipError(SkipCode.TOO_DEEP) from None
        except json.JSONDecodeError as error:
            if error.msg == "Extra data":  # a first document, then more: JSON Lines
                raise _Lines from None
            raise
        depth = self._limits.max_json_depth
        if isinstance(document, list):
            return _Rows(document, depth - 1)
        if isinstance(document, dict) and len(document) == 1 and depth >= 2:
            [(key, value)] = document.items()
            if isinstance(value, list):
                root = _child("$", key)
                return _Rows(value, depth - 2, f"{root}[]", "" if root == "$.*" else key)
        if isinstance(document, dict) and not document:
            return _Rows([], depth)
        return _Rows([document], depth)

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        with self._found.blob.session() as opener:
            return (yield from self._read(opener, sample_size))

    def _read(self, opener: Opener, sample_size: int) -> Generator[Record, None, ReadStats]:
        try:
            rows = self._load(opener)
        except _Lines:
            # Nested in this read's session, so the blob is not taken twice.
            return (yield from JsonlContainer(self._found, self._limits).read(sample_size))
        count = min(len(rows.items), self._limits.max_rows_read)
        records = _Records(
            self._limits.max_cell_chars,
            Truncation.MAX_ROWS_READ if len(rows.items) > count else None,
        )
        for index in pick(count, sample_size, self._found.name):
            pairs, cut = flatten(
                rows.items[index], max_depth=rows.depth, root=rows.root, hint=rows.hint
            )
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

    def _open(self, opener: Opener) -> BoundedText:
        with opener() as file:
            encoding = bom_encoding(file.read(4)) or "utf-8-sig"
        return open_text(
            opener,
            max_bytes=self._limits.max_file_bytes,
            encoding=encoding,
            newline=None,
        )

    def _count(self, opener: Opener) -> tuple[int, Truncation | None]:
        count = 0
        with self._open(opener) as bounded:
            for _ in _filled(bounded.stream):
                if count == self._limits.max_rows_read:
                    return count, Truncation.MAX_ROWS_READ
                count += 1
            return count, Truncation.MAX_FILE_BYTES if bounded.truncated else None

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        with self._found.blob.session() as opener:
            return (yield from self._read(opener, sample_size))

    def _read(self, opener: Opener, sample_size: int) -> Generator[Record, None, ReadStats]:
        count, truncated = self._count(opener)
        records = _Records(self._limits.max_cell_chars, truncated)
        with self._open(opener) as bounded:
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
