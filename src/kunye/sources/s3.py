"""An S3 bucket, or a prefix in it, as a source (design §12.3).

Only ``ListObjectsV2`` and ``GetObject`` are called, with boto3's default credential
chain and configured region. Objects go through the file parsers from memory, bounded by
the same limits as files. boto3 comes with the ``s3`` extra and is imported only when a
bucket is scanned. A container's name is the object's key.

SQLite objects are listed as unsupported: reading one would need the whole file on disk.
"""

from __future__ import annotations

import io
import math
import re
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from kunye.limits import Limits
from kunye.models import ContainerKind, ErrorCode, SkipCode, Skipped
from kunye.sources import Container, SkipError, SourceError
from kunye.sources.files._io import Opener
from kunye.sources.files.csv_ import CsvContainer
from kunye.sources.files.json_ import JsonContainer, JsonlContainer
from kunye.sources.files.text import TextContainer
from kunye.sources.files.walk import FoundFile, Unsupported, excluded, file_kind, is_vcs_folder
from kunye.sources.files.xlsx import xlsx_sheets

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

# S3's bucket naming rules; anything else (user info, a port) is refused.
_BUCKET = re.compile("[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_LIST_ERRORS = {
    "NoSuchBucket": ErrorCode.NOT_FOUND,
    "AccessDenied": ErrorCode.PERMISSION_DENIED,
    "AllAccessDisabled": ErrorCode.PERMISSION_DENIED,
    "InvalidAccessKeyId": ErrorCode.AUTH_FAILED,
    "SignatureDoesNotMatch": ErrorCode.AUTH_FAILED,
    "ExpiredToken": ErrorCode.AUTH_FAILED,
    "InvalidToken": ErrorCode.AUTH_FAILED,
}
_OBJECT_ERRORS = {
    "AccessDenied": SkipCode.PERMISSION_DENIED,
    "NoSuchKey": SkipCode.NOT_FOUND,
    "InvalidObjectState": SkipCode.OFFLINE_FILE,  # archived; reading it needs a restore
}
_CONTAINERS: dict[
    ContainerKind, type[CsvContainer | TextContainer | JsonContainer | JsonlContainer]
]
_CONTAINERS = {
    ContainerKind.CSV: CsvContainer,
    ContainerKind.TEXT: TextContainer,
    ContainerKind.JSON: JsonContainer,
    ContainerKind.JSONL: JsonlContainer,
}


class S3UrlError(ValueError):
    """Not an ``s3://bucket[/prefix]`` URL. The message never holds the URL."""


@dataclass(frozen=True, slots=True)
class S3Url:
    bucket: str
    prefix: str


def parse_s3_url(text: str) -> S3Url:
    scheme, separator, rest = text.partition("://")
    if scheme.lower() != "s3" or not separator or "?" in rest or "#" in rest:
        raise S3UrlError("not an s3 URL")
    bucket, _, prefix = rest.partition("/")
    if not _BUCKET.fullmatch(bucket):
        raise S3UrlError("not a bucket name")
    return S3Url(bucket, prefix)


def _error_code(error: Exception) -> str:
    response: dict[str, Any] = getattr(error, "response", {})
    return str(response.get("Error", {}).get("Code", ""))


class _Object:
    """One object as a blob: fetched when first opened inside a session, dropped when the
    outermost session ends."""

    local_path: Path | None = None

    def __init__(self, client: S3Client, bucket: str, key: str, size: int, limit: int) -> None:
        self._client = client
        self._bucket = bucket
        self._key = key
        self._size = size
        self._limit = limit
        self._data: bytes | None = None
        self._held = 0

    @property
    def suffix(self) -> str:
        return PurePosixPath(self._key).suffix

    @contextmanager
    def session(self) -> Iterator[Opener]:
        self._held += 1
        try:
            yield self._open
        finally:
            self._held -= 1
            if not self._held:
                self._data = None

    def _open(self) -> io.BytesIO:
        if self._data is None:
            self._data = self._fetch()
        return io.BytesIO(self._data)

    def _fetch(self) -> bytes:
        from botocore.exceptions import ClientError

        arguments: dict[str, str] = {}
        if self._size:  # a range on an empty object is an error
            # One byte past the limit shows the reader that there was more.
            arguments["Range"] = f"bytes=0-{self._limit}"
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=self._key, **arguments)  # type: ignore[arg-type]
            with closing(response["Body"]) as body:
                return body.read()
        except ClientError as error:
            code = _error_code(error)
            if code in _OBJECT_ERRORS:
                raise SkipError(_OBJECT_ERRORS[code]) from None
            raise SkipError(SkipCode.READ_ERROR, {"error": code}) from None
        except Exception as error:  # a broken or timed-out transfer
            raise SkipError(SkipCode.READ_ERROR, {"error": type(error).__name__}) from None


class S3Source:
    """The supported objects under a bucket prefix, as containers, and what was skipped."""

    def __init__(
        self,
        url: S3Url,
        limits: Limits,
        exclude: Sequence[str],
        client: object | None = None,
    ) -> None:
        self._url = url
        self._limits = limits
        self._exclude = tuple(exclude)
        self._given = client

    def _client(self) -> S3Client:
        if self._given is not None:
            return self._given  # type: ignore[return-value]
        import boto3
        from botocore.config import Config

        config = Config(
            connect_timeout=self._limits.connect_timeout_s,
            read_timeout=math.ceil(self._limits.statement_timeout_ms / 1000),
            retries={"max_attempts": 3, "mode": "standard"},
        )
        return boto3.session.Session().client("s3", config=config)

    def _objects(self) -> Iterator[tuple[S3Client, str, int]]:
        """The client, key and size of every object under the prefix."""
        try:
            from botocore import exceptions as boto
        except ImportError:
            raise SourceError(ErrorCode.MISSING_EXTRA) from None
        unreachable = (boto.ConnectionError, boto.HTTPClientError)
        # Signing in: credentials, tokens, profiles and the config file they come from.
        credentials = (
            boto.ConfigNotFound,
            boto.ConfigParseError,
            boto.CredentialRetrievalError,
            boto.InvalidConfigError,
            boto.NoAuthTokenError,
            boto.NoCredentialsError,
            boto.PartialCredentialsError,
            boto.ProfileNotFound,
            boto.RefreshWithMFAUnsupportedError,
            boto.SSOError,
            boto.TokenRetrievalError,
            boto.UnknownCredentialError,
            # "aws login" sessions; botocore before 1.41 or so does not have them.
            getattr(boto, "LoginError", boto.NoCredentialsError),
        )
        try:
            client = self._client()
            pages = iter(
                client.get_paginator("list_objects_v2").paginate(
                    Bucket=self._url.bucket, Prefix=self._url.prefix
                )
            )
            while (page := next(pages, None)) is not None:
                for entry in page.get("Contents", []):
                    yield client, entry["Key"], entry["Size"]
        except ImportError:
            raise SourceError(ErrorCode.MISSING_EXTRA) from None
        except boto.ClientError as error:
            code = _LIST_ERRORS.get(_error_code(error), ErrorCode.READ_ERROR)
            raise SourceError(code) from None
        except credentials:
            raise SourceError(ErrorCode.AUTH_FAILED) from None
        except unreachable:
            raise SourceError(ErrorCode.CONNECTION_FAILED) from None
        except boto.BotoCoreError:
            raise SourceError(ErrorCode.READ_ERROR) from None

    def _passed_over(self, key: str) -> bool:
        """Whether a folder on the key's path, or its name, is excluded, as the file
        walker prunes folders."""
        folder = self._url.prefix[: self._url.prefix.rfind("/") + 1]
        parts = key.removeprefix(folder).split("/")
        return any(
            is_vcs_folder(part) or excluded(part, "/".join(parts[: index + 1]), self._exclude)
            for index, part in enumerate(parts)
        )

    def items(self) -> Iterator[Container | Skipped]:
        limits = self._limits
        unsupported = Unsupported()
        seen = 0
        for client, key, size in self._objects():
            if key.endswith("/") or self._passed_over(key):  # a folder marker, or excluded
                continue
            if seen == limits.max_files:
                yield Skipped(key, SkipCode.LIMIT_REACHED, {"limit": "max_files"})
                break
            seen += 1
            kind = file_kind(key)
            if kind is None:
                if (skipped := unsupported.add(key)) is not None:
                    yield skipped
                continue
            workbook = kind is ContainerKind.XLSX_SHEET
            limit = limits.max_zip_bytes if workbook else limits.max_file_bytes
            if workbook and size > limit:
                yield Skipped(key, SkipCode.TOO_LARGE, {"limit": "max_zip_bytes"})
                continue
            blob = _Object(client, self._url.bucket, key, size, limit)
            found = FoundFile(blob, key, kind, size)
            if workbook:
                yield from xlsx_sheets(found, limits)
            else:
                yield _CONTAINERS[kind](found, limits)
        yield from unsupported.summaries()
