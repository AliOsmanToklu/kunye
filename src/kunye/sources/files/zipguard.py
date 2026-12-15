"""Checking a zip container (XLSX, later DOCX) before any parser sees it (design §8.2 T4).

Only the central directory is read. CPython's ``ZipExtFile`` never returns more than a
member's declared ``file_size``, so bounding the declared sizes here bounds what a parser
can receive.
"""

from __future__ import annotations

import io
import os
import zipfile

from kunye.limits import Limits
from kunye.models import SkipCode

_CONTENT_TYPES = "[Content_Types].xml"

Problem = tuple[SkipCode, dict[str, str | int]]


def _limit(name: str) -> Problem:
    return SkipCode.ZIP_LIMITS, {"limit": name}


def _members(archive: zipfile.ZipFile, limits: Limits) -> Problem | None:
    members = archive.infolist()
    if _CONTENT_TYPES not in {member.filename for member in members}:
        return SkipCode.NOT_XLSX, {}
    if len(members) > limits.max_zip_members:
        return _limit("max_zip_members")
    if sum(member.file_size for member in members) > limits.max_zip_uncompressed:
        return _limit("max_zip_uncompressed")
    for member in members:
        if (
            member.file_size > limits.zip_ratio_min_member
            and member.file_size > limits.max_zip_ratio * max(member.compress_size, 1)
        ):
            return _limit("max_zip_ratio")
    return None


def check_zip(file: io.BufferedIOBase, limits: Limits) -> Problem | None:
    """Why the open zip ``file`` must not be parsed, or None. The file is left at its
    start, so the parser reads the very bytes that were checked."""
    size = file.seek(0, os.SEEK_END)  # a memory buffer has no file descriptor
    file.seek(0)
    if size > limits.max_zip_bytes:
        return SkipCode.TOO_LARGE, {"limit": "max_zip_bytes"}
    try:
        with zipfile.ZipFile(file) as archive:
            return _members(archive, limits)
    except zipfile.BadZipFile:  # password-protected workbooks are OLE files, not zips
        return SkipCode.NOT_XLSX, {}
    finally:
        file.seek(0)
