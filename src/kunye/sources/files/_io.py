"""Reading text files with a byte limit and a forgiving decoder."""

from __future__ import annotations

import codecs
import io
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Self, TextIO

if TYPE_CHECKING:
    from _typeshed import WriteableBuffer

_SNIFF_BYTES = 64 * 1024


# UTF-32 LE first: its byte order mark starts with UTF-16 LE's.
_BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def bom_encoding(head: bytes) -> str | None:
    """The encoding a byte order mark at the start of ``head`` names, if there is one.
    Windows PowerShell 5.1's ">" and Notepad's "Unicode" write UTF-16 LE with one."""
    for bom, encoding in _BOMS:
        if head.startswith(bom):
            return encoding
    return None


def detect_encoding(path: Path) -> str:
    """The encoding a byte order mark names; else "utf-8-sig" when the start of the
    file is UTF-8, otherwise "cp1254", the encoding of files Turkish Windows and Excel
    export."""
    with path.open("rb") as file:
        head = file.read(_SNIFF_BYTES)
    bom = bom_encoding(head)
    if bom is not None:
        return bom
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head, final=False)
    except UnicodeDecodeError:
        return "cp1254"
    return "utf-8-sig"


class _Limited(io.RawIOBase):
    """A binary reader that ends after ``limit`` bytes and remembers whether the file
    had more."""

    def __init__(self, raw: io.BufferedReader, limit: int) -> None:
        super().__init__()
        self._raw = raw
        self._left = limit
        self.truncated = False

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: WriteableBuffer, /) -> int:
        if self._left <= 0:
            if not self.truncated and self._raw.read(1):
                self.truncated = True
            return 0
        with memoryview(buffer) as view:
            count = self._raw.readinto(view[: self._left])
        self._left -= count
        return count

    def close(self) -> None:
        try:
            self._raw.close()
        finally:
            super().close()


class BoundedText:
    """A text stream over at most ``max_bytes`` bytes of a file. Undecodable bytes
    become U+FFFD instead of stopping the read."""

    def __init__(self, path: Path, *, max_bytes: int, encoding: str, newline: str | None) -> None:
        raw = path.open("rb")
        try:
            self._limited = _Limited(raw, max_bytes)
            self.stream: TextIO = io.TextIOWrapper(
                io.BufferedReader(self._limited),
                encoding=encoding,
                errors="replace",
                newline=newline,
            )
        except BaseException:
            raw.close()
            raise

    @property
    def truncated(self) -> bool:
        return self._limited.truncated

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.stream.close()


def open_text(path: Path, *, max_bytes: int, encoding: str, newline: str | None) -> BoundedText:
    return BoundedText(path, max_bytes=max_bytes, encoding=encoding, newline=newline)
