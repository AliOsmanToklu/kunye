"""Text and log files as containers: each non-blank line is a row of one free-text
field (design §5.3, §7.4).

A line is read at most ``max_cell_chars + 1`` characters at a time, so an endless line
is cut and skipped in chunks instead of being held whole.
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from typing import TextIO

from kunye.limits import Limits
from kunye.models import ContainerKind, Truncation
from kunye.sources import FieldRef, ReadStats, Record
from kunye.sources.files._io import BoundedText, Opener, detect_encoding, open_text
from kunye.sources.files.walk import FoundFile
from kunye.sources.sampling import pick, take

TEXT_FIELD = FieldRef("(text)", "", free_text=True)
_SKIP_CHARS = 64 * 1024


def _lines(stream: TextIO, max_chars: int) -> Iterator[tuple[str, bool]]:
    """Non-blank lines without their line end, each cut to ``max_chars``, and whether
    it was cut."""
    while line := stream.readline(max_chars + 1):
        if line.endswith("\n"):
            text, cut = line[:-1], False
        elif len(line) > max_chars:
            text, cut = line[:max_chars], True
            while rest := stream.readline(_SKIP_CHARS):
                if rest.endswith("\n"):
                    break
        else:  # the last line, without a line end
            text, cut = line, False
        if text.strip():
            yield text, cut


class TextContainer:
    kind = ContainerKind.TEXT

    def __init__(self, found: FoundFile, limits: Limits) -> None:
        self._found = found
        self._limits = limits

    @property
    def name(self) -> str:
        return self._found.name

    def _open(self, opener: Opener, encoding: str) -> BoundedText:
        return open_text(
            opener,
            max_bytes=self._limits.max_file_bytes,
            encoding=encoding,
            newline=None,
        )

    def _count(self, opener: Opener, encoding: str) -> tuple[int, Truncation | None]:
        count = 0
        with self._open(opener, encoding) as bounded:
            for _ in _lines(bounded.stream, self._limits.max_cell_chars):
                if count == self._limits.max_rows_read:
                    return count, Truncation.MAX_ROWS_READ
                count += 1
            return count, Truncation.MAX_FILE_BYTES if bounded.truncated else None

    def read(self, sample_size: int) -> Generator[Record, None, ReadStats]:
        with self._found.blob.session() as opener:
            return (yield from self._read(opener, sample_size))

    def _read(self, opener: Opener, sample_size: int) -> Generator[Record, None, ReadStats]:
        encoding = detect_encoding(opener)
        count, truncated = self._count(opener, encoding)
        sampled, clipped = 0, False
        with self._open(opener, encoding) as bounded:
            lines = _lines(bounded.stream, self._limits.max_cell_chars)
            for text, cut in take(lines, pick(count, sample_size, self._found.name)):
                clipped = clipped or cut
                sampled += 1
                yield [(TEXT_FIELD, text)]
        if truncated is None and clipped:
            truncated = Truncation.MAX_CELL_CHARS
        return ReadStats(count, sampled, count, truncated)
