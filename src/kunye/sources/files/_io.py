"""The bytes of a file or object, and reading them as text with a byte limit and a
forgiving decoder."""

from __future__ import annotations

import codecs
import io
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Protocol, Self, TextIO

if TYPE_CHECKING:
    from _typeshed import WriteableBuffer

_SNIFF_BYTES = 64 * 1024

# Opens the bytes from their start; each call is a new, independent stream.
Opener = Callable[[], io.BufferedIOBase]


class Blob(Protocol):
    """One file or object to be parsed. ``session()`` may be nested: a remote blob
    fetches its bytes when the outermost session starts and drops them when it ends."""

    @property
    def suffix(self) -> str:
        """The name's extension, with its dot."""
        ...

    @property
    def local_path(self) -> Path | None:
        """The file on this machine, for the parsers that need one (SQLite)."""
        ...

    def session(self) -> AbstractContextManager[Opener]: ...


@dataclass(frozen=True, slots=True)
class LocalBlob:
    path: Path

    @property
    def suffix(self) -> str:
        return self.path.suffix

    @property
    def local_path(self) -> Path:
        return self.path

    @contextmanager
    def session(self) -> Iterator[Opener]:
        yield lambda: self.path.open("rb")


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


def detect_encoding(opener: Opener) -> str:
    """The encoding a byte order mark names; else "utf-8-sig" when the start of the
    file is UTF-8, otherwise "cp1254", the encoding of files Turkish Windows and Excel
    export."""
    with opener() as file:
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

    def __init__(self, raw: io.BufferedIOBase, limit: int) -> None:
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

    def __init__(
        self, opener: Opener, *, max_bytes: int, encoding: str, newline: str | None
    ) -> None:
        raw = opener()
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


def open_text(opener: Opener, *, max_bytes: int, encoding: str, newline: str | None) -> BoundedText:
    return BoundedText(opener, max_bytes=max_bytes, encoding=encoding, newline=newline)
