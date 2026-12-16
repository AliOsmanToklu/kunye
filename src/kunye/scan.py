"""Orchestration: sources → containers → field accumulators → a :class:`ScanReport`.

One random key per scan keys the digests that count distinct values; it lives only in
memory. A container that fails is skipped with a code and the scan goes on: an
exception's type name is the most that reaches the report, never its message.
"""

from __future__ import annotations

import dataclasses
import os
import re
import secrets
import warnings
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from kunye.classify import FieldAccumulator
from kunye.limits import Limits
from kunye.models import (
    ContainerResult,
    ErrorCode,
    ScanReport,
    Settings,
    SkipCode,
    Skipped,
    SourceKind,
    SourceResult,
    SourceStatus,
    Truncation,
)
from kunye.redact import clean_name
from kunye.sources import Container, FieldRef, SkipError, SourceError
from kunye.sources.databases import open_database
from kunye.sources.dsn import DB_SCHEMES, Dsn, DsnError, parse_dsn
from kunye.sources.files import FileSource
from kunye.sources.files.walk import check_root, is_sqlite_file
from kunye.sources.s3 import S3Source, S3Url, S3UrlError, parse_s3_url

MAX_SAMPLE_SIZE = 100_000
# Skips that are not a failure to read: the item was never meant to be read.
_HARMLESS_SKIPS = frozenset(
    {
        SkipCode.UNSUPPORTED_TYPE,
        SkipCode.UNSUPPORTED_MORE,
        SkipCode.LINK,
        SkipCode.NOT_REGULAR,
        SkipCode.OFFLINE_FILE,
        SkipCode.UNSUPPORTED_COLUMN,
    }
)
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*")
_SCHEME_KINDS = {
    "postgres": SourceKind.POSTGRES,
    "postgresql": SourceKind.POSTGRES,
    "mysql": SourceKind.MYSQL,
    "mariadb": SourceKind.MYSQL,
    "sqlite": SourceKind.SQLITE,
    "s3": SourceKind.S3,
}


@dataclass(frozen=True, slots=True)
class ScanOptions:
    sample_size: int = 1000
    include_samples: bool = True
    exclude: tuple[str, ...] = ()
    limits: Limits = field(default_factory=Limits)
    # Called with each source's display-safe location before it is scanned.
    on_source: Callable[[str], None] | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if not 1 <= self.sample_size <= MAX_SAMPLE_SIZE:
            raise ValueError("sample_size must be between 1 and 100000")


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _clean_skip(item: Skipped) -> Skipped:
    params = {
        key: clean_name(value) if isinstance(value, str) else value
        for key, value in item.params.items()
    }
    return Skipped(clean_name(item.item), item.code, params)


def _skip(name: str, error: Exception) -> Skipped:
    if isinstance(error, SkipError):
        return Skipped(name, error.code, error.params)
    if isinstance(error, FileNotFoundError):
        return Skipped(name, SkipCode.NOT_FOUND, {})
    if isinstance(error, PermissionError):
        return Skipped(name, SkipCode.PERMISSION_DENIED, {})
    return Skipped(name, SkipCode.READ_ERROR, {"error": type(error).__name__})


class _Scan:
    def __init__(self, options: ScanOptions) -> None:
        self.options = options
        self.key = secrets.token_bytes(16)

    def container(self, container: Container) -> ContainerResult | Skipped:
        options = self.options
        accumulators: dict[FieldRef, FieldAccumulator] = {}
        too_many_fields = False
        reader = container.read(options.sample_size)
        try:
            while True:
                try:
                    record = next(reader)
                except StopIteration as stop:
                    stats = stop.value
                    break
                for ref, cell in record:
                    accumulator = accumulators.get(ref)
                    if accumulator is None:
                        if len(accumulators) >= options.limits.max_fields:
                            too_many_fields = True
                            continue
                        accumulator = accumulators[ref] = FieldAccumulator(
                            ref,
                            key=self.key,
                            distinct_cap=options.sample_size,
                            collect_samples=options.include_samples,
                        )
                    accumulator.add(cell)
        except Exception as error:  # the container is skipped; the scan goes on
            return _skip(container.name, error)
        finally:
            reader.close()
        truncated = stats.truncated
        if truncated is None and too_many_fields:
            truncated = Truncation.MAX_FIELDS
        # A head-of-table sample is never the whole container, even when as many rows
        # were read as were sampled.
        exact = stats.rows_sampled == stats.rows_read and truncated is None
        exact = exact and not stats.first_rows
        results = (
            accumulator.finish(
                rows_sampled=stats.rows_sampled, row_estimate=stats.row_estimate, exact=exact
            )
            for accumulator in accumulators.values()
        )
        # Names come from the data and can hold values (T1): they enter the model masked.
        return ContainerResult(
            name=clean_name(container.name),
            kind=container.kind,
            rows_read=stats.rows_read,
            rows_sampled=stats.rows_sampled,
            row_estimate=stats.row_estimate,
            truncated=truncated,
            fields_scanned=len(accumulators),
            fields=tuple(
                dataclasses.replace(result, name=clean_name(result.name))
                for result in results
                if result is not None
            ),
            first_rows=stats.first_rows,
        )

    def files(self, root: Path, location: str, kind: SourceKind) -> SourceResult:
        options = self.options
        source = FileSource(root, location, options.limits, options.exclude)
        return self.collect(kind, location, source.items())

    def bucket(self, url: S3Url, location: str) -> SourceResult:
        source = S3Source(url, self.options.limits, self.options.exclude)
        return self.collect(SourceKind.S3, location, source.items())

    def database(self, dsn: Dsn, location: str) -> SourceResult:
        try:
            with open_database(dsn, self.options.limits) as source:
                return self.collect(dsn.kind, location, source.items())
        except SourceError as error:  # the connection was refused or failed
            return _failed(dsn.kind, location, error.code)

    def collect(
        self, kind: SourceKind, location: str, items: Iterable[Container | Skipped]
    ) -> SourceResult:
        """One source's containers read in turn. A SourceError while listing them fails
        the source but keeps what was read before it."""
        containers: list[ContainerResult] = []
        skipped: list[Skipped] = []
        error: ErrorCode | None = None
        with warnings.catch_warnings():
            # A parser's warning can quote a cell (openpyxl: "the serial value <raw> is
            # outside the limits for dates") and would reach stderr (T1). "ignore" also
            # keeps the text out of the warning registry; other categories are left as
            # they are, so a ResourceWarning still surfaces.
            warnings.simplefilter("ignore", UserWarning)
            try:
                for item in items:
                    if isinstance(item, Skipped):
                        skipped.append(_clean_skip(item))
                        continue
                    result = self.container(item)
                    if isinstance(result, Skipped):
                        skipped.append(_clean_skip(result))
                    else:
                        containers.append(result)
            except SourceError as failure:
                error = failure.code
        partial = any(container.truncated for container in containers) or any(
            item.code not in _HARMLESS_SKIPS for item in skipped
        )
        if error is not None:
            status = SourceStatus.FAILED
        else:
            status = SourceStatus.PARTIAL if partial else SourceStatus.OK
        return SourceResult(
            kind=kind,
            location=location,
            status=status,
            error=error,
            containers=tuple(containers),
            skipped=tuple(skipped),
        )


def _failed(kind: SourceKind, location: str, error: ErrorCode) -> SourceResult:
    return SourceResult(kind, location, SourceStatus.FAILED, error, (), ())


def _url_location(text: str) -> tuple[SourceKind, str]:
    """A URL source's kind and a location that shows its scheme only: the rest may
    hold a password."""
    scheme = text.split("://", 1)[0]
    if not _SCHEME.fullmatch(scheme):
        return SourceKind.FILES, "***://***"
    return _SCHEME_KINDS.get(scheme.lower(), SourceKind.FILES), f"{scheme}://***"


def scan(
    sources: Sequence[str | os.PathLike[str]], options: ScanOptions | None = None
) -> ScanReport:
    """Scan each source in turn: files and folders, SQLite files, ``s3://`` buckets and
    databases named by a URL. Any other URL is reported as unsupported without echoing
    it."""
    options = options or ScanOptions()
    run = _Scan(options)
    started = _now()
    results: list[SourceResult] = []
    for spec in sources:
        text = os.fspath(spec)
        dsn: Dsn | None = None
        bucket: S3Url | None = None
        error_code = ErrorCode.UNSUPPORTED_SOURCE
        if "://" in text:
            kind, location = _url_location(text)
            if text.split("://", 1)[0].lower() in DB_SCHEMES:
                try:
                    dsn = parse_dsn(text)
                except DsnError:
                    error_code = ErrorCode.CONNECTION_FAILED  # a URL no driver can use
                else:
                    location = clean_name(dsn.location)
            elif kind is SourceKind.S3:
                try:
                    bucket = parse_s3_url(text)
                except S3UrlError:
                    pass  # reported as unsupported, at "s3://***"
                else:
                    location = clean_name(f"s3://{bucket.bucket}/{bucket.prefix}")
        else:
            kind, location = SourceKind.FILES, clean_name(text)
        if options.on_source is not None:
            options.on_source(location)
        if dsn is not None:
            results.append(run.database(dsn, location))
            continue
        if bucket is not None:
            results.append(run.bucket(bucket, location))
            continue
        if "://" in text:
            results.append(_failed(kind, location, error_code))
            continue
        root = Path(text)
        error = check_root(root)
        if error is not None:
            results.append(_failed(kind, location, error))
        else:
            # A SQLite file given directly is a database source of its own (plan
            # decision 6); one found in a folder belongs to the files source.
            kind = SourceKind.SQLITE if is_sqlite_file(root) else SourceKind.FILES
            results.append(run.files(root, location, kind))
    return ScanReport(
        started_at=started,
        finished_at=_now(),
        settings=Settings(options.sample_size, options.include_samples, options.limits),
        sources=tuple(results),
    )
