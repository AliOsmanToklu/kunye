"""Finding the files under a source root (design §12.1).

Links (symlinks and Windows junctions) are never followed, only regular files are
taken, and offline cloud files are skipped because reading one would download it.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path, PurePath

from kunye.limits import Limits
from kunye.models import ContainerKind, ErrorCode, SkipCode, Skipped
from kunye.sources.files._io import Blob, LocalBlob
from kunye.sources.sqlite import SQLITE_EXTENSIONS, is_sqlite

_KINDS = {
    ".csv": ContainerKind.CSV,
    ".tsv": ContainerKind.CSV,
    ".txt": ContainerKind.TEXT,
    ".log": ContainerKind.TEXT,
    ".json": ContainerKind.JSON,
    ".jsonl": ContainerKind.JSONL,
    ".ndjson": ContainerKind.JSONL,
    ".xlsx": ContainerKind.XLSX_SHEET,
    ".xlsm": ContainerKind.XLSX_SHEET,
}
_VCS_DIRS = frozenset({".git", ".hg", ".svn"})
_LISTED_PER_EXTENSION = 50

# Windows reparse tags of name surrogates. stat.IO_REPARSE_TAG_* exists only on Windows.
_TAG_SYMLINK = 0xA000000C
_TAG_MOUNT_POINT = 0xA0000003  # junctions
# FILE_ATTRIBUTE_OFFLINE, _RECALL_ON_OPEN, _RECALL_ON_DATA_ACCESS
_OFFLINE_ATTRIBUTES = 0x1000 | 0x40000 | 0x400000


@dataclass(frozen=True, slots=True)
class FoundFile:
    blob: Blob
    name: str  # relative to the root with "/" separators; the base name for a file root
    kind: ContainerKind
    size: int


def file_kind(name: str) -> ContainerKind | None:
    return _KINDS.get(PurePath(name).suffix.lower())


def _may_be_sqlite(name: str) -> bool:
    """Only these files are opened to look for SQLite's header, so a tree of unrelated
    files is not read file by file (plan decision 7)."""
    suffix = PurePath(name).suffix.lower()
    return not suffix or suffix in SQLITE_EXTENSIONS


def is_sqlite_file(path: Path) -> bool:
    """Whether a source root is a SQLite file, by the walker's own rule. An error is
    left for the walk to report."""
    try:
        return path.is_file() and _may_be_sqlite(path.name) and is_sqlite(path)
    except OSError:
        return False


def _is_link(info: os.stat_result) -> bool:
    tag = getattr(info, "st_reparse_tag", 0)
    return stat.S_ISLNK(info.st_mode) or tag in (_TAG_SYMLINK, _TAG_MOUNT_POINT)


def _is_offline(attributes: int) -> bool:
    return bool(attributes & _OFFLINE_ATTRIBUTES)


def _error_skip(item: str, error: OSError) -> Skipped:
    if isinstance(error, FileNotFoundError):
        return Skipped(item, SkipCode.NOT_FOUND, {})
    if isinstance(error, PermissionError):
        return Skipped(item, SkipCode.PERMISSION_DENIED, {})
    return Skipped(item, SkipCode.READ_ERROR, {"error": type(error).__name__})


def check_root(root: Path) -> ErrorCode | None:
    try:
        info = os.stat(root, follow_symlinks=False)
    except FileNotFoundError:
        return ErrorCode.NOT_FOUND
    except PermissionError:
        return ErrorCode.PERMISSION_DENIED
    if _is_link(info):
        return ErrorCode.LINK
    if stat.S_ISDIR(info.st_mode):
        try:
            with os.scandir(root):
                pass
        except PermissionError:
            return ErrorCode.PERMISSION_DENIED
        return None
    if not stat.S_ISREG(info.st_mode):
        return ErrorCode.NOT_REGULAR
    if not os.access(root, os.R_OK):
        return ErrorCode.PERMISSION_DENIED
    return None


def excluded(name: str, relative: str, globs: Sequence[str]) -> bool:
    """Whether an ``--exclude`` pattern matches an entry's name or its relative path."""
    return any(fnmatch(name, glob) or fnmatch(relative, glob) for glob in globs)


def is_vcs_folder(name: str) -> bool:
    return name in _VCS_DIRS


class Unsupported:
    """Files of types that are not read: the first of each extension are listed, the
    rest counted."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    def add(self, name: str) -> Skipped | None:
        ext = PurePath(name).suffix.lower()
        count = self._counts[ext] = self._counts.get(ext, 0) + 1
        if count > _LISTED_PER_EXTENSION:
            return None
        return Skipped(name, SkipCode.UNSUPPORTED_TYPE, {"ext": ext})

    def summaries(self) -> Iterator[Skipped]:
        for ext, count in sorted(self._counts.items()):
            if count > _LISTED_PER_EXTENSION:
                more = count - _LISTED_PER_EXTENSION
                yield Skipped(f"*{ext}", SkipCode.UNSUPPORTED_MORE, {"ext": ext, "count": more})


class _Walk:
    def __init__(self, limits: Limits, exclude: Sequence[str]) -> None:
        self.limits = limits
        self.exclude = tuple(exclude)
        self.files_seen = 0
        self.unsupported = Unsupported()

    def file(self, path: Path, name: str, info: os.stat_result) -> Iterator[FoundFile | Skipped]:
        if not stat.S_ISREG(info.st_mode):
            yield Skipped(name, SkipCode.NOT_REGULAR, {})
            return
        if _is_offline(getattr(info, "st_file_attributes", 0)):
            yield Skipped(name, SkipCode.OFFLINE_FILE, {})
            return
        kind = file_kind(name)
        if kind is None and _may_be_sqlite(name):
            try:
                if is_sqlite(path):
                    kind = ContainerKind.TABLE
            except OSError as error:
                yield _error_skip(name, error)
                return
        if kind is None:
            if (skipped := self.unsupported.add(name)) is not None:
                yield skipped
            return
        yield FoundFile(LocalBlob(path), name, kind, info.st_size)

    def listing(self, path: Path, relative: str) -> tuple[list[os.DirEntry[str]], Skipped | None]:
        try:
            with os.scandir(path) as entries:
                return sorted(entries, key=lambda entry: entry.name), None
        except OSError as error:
            return [], _error_skip(relative or ".", error)

    def tree(self, root: Path) -> Iterator[FoundFile | Skipped]:
        entries, problem = self.listing(root, "")
        if problem is not None:
            yield problem
        stack = [("", 0, iter(entries))]
        while stack:
            parent, depth, pending = stack[-1]
            entry = next(pending, None)
            if entry is None:
                stack.pop()
                continue
            relative = f"{parent}/{entry.name}" if parent else entry.name
            if is_vcs_folder(entry.name) or excluded(entry.name, relative, self.exclude):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as error:
                yield _error_skip(relative, error)
                continue
            if _is_link(info):
                yield Skipped(relative, SkipCode.LINK, {})
            elif stat.S_ISDIR(info.st_mode):
                if depth + 1 > self.limits.max_depth:
                    yield Skipped(relative, SkipCode.LIMIT_REACHED, {"limit": "max_depth"})
                    continue
                children, problem = self.listing(Path(entry.path), relative)
                if problem is not None:
                    yield problem
                stack.append((relative, depth + 1, iter(children)))
            else:
                if stat.S_ISREG(info.st_mode):
                    if self.files_seen == self.limits.max_files:
                        yield Skipped(relative, SkipCode.LIMIT_REACHED, {"limit": "max_files"})
                        return
                    self.files_seen += 1
                yield from self.file(Path(entry.path), relative, info)


def walk(root: Path, *, limits: Limits, exclude: Sequence[str]) -> Iterator[FoundFile | Skipped]:
    """Supported files under ``root`` in a stable order, and what was skipped. Call
    :func:`check_root` first: a root that is missing or a link is not walked."""
    state = _Walk(limits, exclude)
    try:
        info = os.stat(root, follow_symlinks=False)
    except OSError as error:
        yield _error_skip(root.name or ".", error)
        return
    if stat.S_ISDIR(info.st_mode) and not _is_link(info):
        yield from state.tree(root)
    else:
        yield from state.file(root, root.name, info)
    yield from state.unsupported.summaries()
