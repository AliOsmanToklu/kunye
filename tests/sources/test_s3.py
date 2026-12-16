import io
import json
import os
import random
import sys
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import boto3
import openpyxl
import pytest
from botocore import exceptions as boto_errors
from botocore.exceptions import ClientError, EndpointConnectionError
from botocore.stub import Stubber

from kunye import synthetic
from kunye.limits import Limits
from kunye.models import (
    ErrorCode,
    SkipCode,
    Skipped,
    SourceKind,
    SourceResult,
    SourceStatus,
    Truncation,
)
from kunye.scan import ScanOptions, scan
from kunye.sources import SourceError
from kunye.sources.s3 import S3Source, S3Url, S3UrlError, parse_s3_url
from tests.s3_fixtures import BUCKET, put, s3
from tests.test_samples import make_samples

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

__all__ = ["s3"]  # the fixture pytest finds here


def _scan(url: str = f"s3://{BUCKET}", **options: Any) -> SourceResult:
    [source] = scan([url], ScanOptions(**options)).sources
    return source


def _people(seed: int = 5) -> str:
    rng = random.Random(seed)
    return "TC Kimlik No\n" + "".join(synthetic.tckn(rng) + "\n" for _ in range(20))


def _findings(source: SourceResult) -> set[tuple[str, str, str]]:
    return {
        (container.name, field.name, found.data_type.value)
        for container in source.containers
        for field in container.fields
        for found in field.detections
    }


@pytest.mark.parametrize(
    ("url", "bucket", "prefix"),
    [
        ("s3://bkt", "bkt", ""),
        ("S3://my.bucket-1/", "my.bucket-1", ""),
        ("s3://bkt/a/b c/", "bkt", "a/b c/"),
    ],
)
def test_parse_s3_url(url: str, bucket: str, prefix: str) -> None:
    assert parse_s3_url(url) == S3Url(bucket, prefix)


@pytest.mark.parametrize(
    "url",
    [
        "s3://Ab",
        "s3://ab",
        "s3://u:p@bucket",
        "s3://bkt:1/x",
        "s3://bkt?x",
        "s3://bkt/a#x",
        "s3://",
        "s3:bkt",
        "http://bkt/x",
        "s3://-bkt",
    ],
)
def test_parse_s3_url_refuses(url: str) -> None:
    with pytest.raises(S3UrlError):
        parse_s3_url(url)


def test_s3_objects_are_read_like_files(s3: "S3Client") -> None:
    rng = random.Random(9)
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["TC Kimlik No"])
    for _ in range(20):
        sheet.append([synthetic.tckn(rng)])
    data = io.BytesIO()
    book.save(data)
    mails = "".join(
        json.dumps({"eposta": f"kisi{index}@example.org"}) + "\n" for index in range(20)
    )
    put(s3, "veri/musteri.csv", _people())
    put(s3, "veri/kitap.xlsx", data.getvalue())
    put(s3, "veri/olaylar.jsonl", mails)
    put(s3, "veri/not.txt", f"TC kimlik: {synthetic.tckn(rng)}\n")

    source = _scan(f"s3://{BUCKET}/veri/")

    assert source.kind is SourceKind.S3
    assert source.location == f"s3://{BUCKET}/veri/"
    assert source.status is SourceStatus.OK
    assert _findings(source) == {
        ("veri/kitap.xlsx › Sheet", "TC Kimlik No", "tckn"),
        ("veri/musteri.csv", "TC Kimlik No", "tckn"),
        ("veri/not.txt", "(text)", "tckn"),
        ("veri/olaylar.jsonl", "$.eposta", "email"),
    }


def test_s3_samples_give_the_file_samples_findings(s3: "S3Client", tmp_path: Any) -> None:
    make_samples.build_samples(tmp_path, seed=2026)
    for path in sorted(tmp_path.rglob("*")):
        relative = path.relative_to(tmp_path).as_posix()
        if path.is_file() and relative != "crm.db":
            put(s3, relative, path.read_bytes())

    source = _scan()

    assert _findings(source) == {
        found for found in make_samples.FINDINGS if not found[0].startswith("crm.db")
    }
    assert [(item.item, item.code) for item in source.skipped] == [
        ("arsiv/eski.xls", SkipCode.UNSUPPORTED_TYPE)
    ]


def test_a_text_object_over_the_limit_is_read_in_part(s3: "S3Client") -> None:
    put(s3, "buyuk.txt", "bir satır\n" * 100)
    put(s3, "bos.txt", b"")
    source = _scan(limits=Limits(max_file_bytes=50))
    contents = {item.name: (item.rows_read, item.truncated) for item in source.containers}
    assert contents == {"bos.txt": (0, None), "buyuk.txt": (5, Truncation.MAX_FILE_BYTES)}


def test_objects_over_their_limit_are_skipped_unread(s3: "S3Client") -> None:
    put(s3, "buyuk.json", "[" + "1," * 100 + "1]")
    put(s3, "buyuk.xlsx", b"x" * 100)
    source = _scan(limits=Limits(max_file_bytes=50, max_zip_bytes=50))
    assert source.skipped == (
        Skipped("buyuk.json", SkipCode.TOO_LARGE, {"limit": "max_file_bytes"}),
        Skipped("buyuk.xlsx", SkipCode.TOO_LARGE, {"limit": "max_zip_bytes"}),
    )


def test_folder_markers_vcs_and_excluded_keys_are_not_read(s3: "S3Client") -> None:
    for key in ("a/", "a/.git/config.txt", "a/eski/kayit.txt", "a/deneme.log", "a/musteri.csv"):
        put(s3, key, _people())
    source = _scan(f"s3://{BUCKET}/a/", exclude=("eski", "*.log"))
    assert [item.name for item in source.containers] == ["a/musteri.csv"]
    assert source.skipped == ()


def test_max_files_stops_the_listing(s3: "S3Client") -> None:
    for name in ("a.txt", "b.txt", "c.txt"):
        put(s3, name, "merhaba\n")
    source = _scan(limits=Limits(max_files=2))
    assert [item.name for item in source.containers] == ["a.txt", "b.txt"]
    assert source.skipped == (Skipped("c.txt", SkipCode.LIMIT_REACHED, {"limit": "max_files"}),)


def test_unsupported_objects_are_tallied(s3: "S3Client") -> None:
    for index in range(53):
        put(s3, f"{index:02}.bin", b"x")
    put(s3, "veri.db", b"SQLite format 3\x00")
    source = _scan()
    codes = [item.code for item in source.skipped]
    assert codes.count(SkipCode.UNSUPPORTED_TYPE) == 51  # 50 .bin and the .db
    assert source.skipped[-1] == Skipped(
        "*.bin", SkipCode.UNSUPPORTED_MORE, {"ext": ".bin", "count": 3}
    )
    assert source.status is SourceStatus.OK


def test_a_missing_bucket_is_not_found(s3: "S3Client") -> None:
    source = _scan("s3://kunye-yok")
    assert (source.status, source.error) == (SourceStatus.FAILED, ErrorCode.NOT_FOUND)


def test_no_credentials_is_auth_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    source = _scan()
    assert source.error is ErrorCode.AUTH_FAILED


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("NoSuchBucket", ErrorCode.NOT_FOUND),
        ("AccessDenied", ErrorCode.PERMISSION_DENIED),
        ("InvalidAccessKeyId", ErrorCode.AUTH_FAILED),
        ("SignatureDoesNotMatch", ErrorCode.AUTH_FAILED),
        ("ExpiredToken", ErrorCode.AUTH_FAILED),
        ("InternalError", ErrorCode.READ_ERROR),
    ],
)
def test_listing_errors_map_to_codes(code: str, expected: ErrorCode) -> None:
    client = boto3.session.Session().client(
        "s3",
        region_name="eu-central-1",
        aws_access_key_id="a",
        aws_secret_access_key="b",  # noqa: S106
    )
    with Stubber(client) as stub:
        stub.add_client_error("list_objects_v2", service_error_code=code)
        source = S3Source(S3Url(BUCKET, ""), Limits(), (), client=client)
        with pytest.raises(SourceError) as error:
            list(source.items())
    assert error.value.code is expected


class _Unreachable:
    def get_paginator(self, name: str) -> "_Unreachable":
        return self

    def paginate(self, **kwargs: object) -> Iterator[object]:
        raise EndpointConnectionError(endpoint_url="https://s3.invalid")
        yield  # pragma: no cover


def test_an_unreachable_endpoint_is_connection_failed() -> None:
    source = S3Source(S3Url(BUCKET, ""), Limits(), (), client=_Unreachable())
    with pytest.raises(SourceError) as error:
        list(source.items())
    assert error.value.code is ErrorCode.CONNECTION_FAILED


class _Raising(_Unreachable):
    def __init__(self, name: str) -> None:
        # Built without __init__: each class wants different message arguments.
        kind = getattr(boto_errors, name)
        self._error = kind.__new__(kind)

    def paginate(self, **kwargs: object) -> Iterator[object]:
        raise self._error
        yield  # pragma: no cover


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("LoginRefreshRequired", ErrorCode.AUTH_FAILED),  # an expired "aws login"
        ("LoginTokenLoadError", ErrorCode.AUTH_FAILED),
        ("NoAuthTokenError", ErrorCode.AUTH_FAILED),
        ("UnknownCredentialError", ErrorCode.AUTH_FAILED),
        ("RefreshWithMFAUnsupportedError", ErrorCode.AUTH_FAILED),
        ("ConfigParseError", ErrorCode.AUTH_FAILED),
        ("ConfigNotFound", ErrorCode.AUTH_FAILED),
        ("InvalidConfigError", ErrorCode.AUTH_FAILED),
        ("ConnectTimeoutError", ErrorCode.CONNECTION_FAILED),
        ("ReadTimeoutError", ErrorCode.CONNECTION_FAILED),
        ("ProxyConnectionError", ErrorCode.CONNECTION_FAILED),
        ("SSLError", ErrorCode.CONNECTION_FAILED),
        ("ConnectionClosedError", ErrorCode.CONNECTION_FAILED),
        ("ParamValidationError", ErrorCode.READ_ERROR),
        ("ChecksumError", ErrorCode.READ_ERROR),
    ],
)
def test_a_client_side_error_maps_to_a_code(name: str, expected: ErrorCode) -> None:
    source = S3Source(S3Url(BUCKET, ""), Limits(), (), client=_Raising(name))
    with pytest.raises(SourceError) as error:
        list(source.items())
    assert error.value.code is expected


def test_no_test_needs_to_ask_to_be_cut_off_from_aws() -> None:
    assert os.environ.get("AWS_EC2_METADATA_DISABLED") == "true"
    assert os.environ.get("AWS_CONFIG_FILE") == os.devnull
    assert os.environ.get("AWS_SHARED_CREDENTIALS_FILE") == os.devnull


class _OneLocked:
    """moto's client, refusing one key."""

    def __init__(self, client: "S3Client") -> None:
        self._client = client

    def get_paginator(self, name: str) -> Any:
        return self._client.get_paginator("list_objects_v2")

    def get_object(self, **kwargs: Any) -> Any:
        if kwargs["Key"] == "kilitli.txt":
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": "secret"}}, "GetObject")
        return self._client.get_object(**kwargs)


def test_a_failing_object_skips_only_itself(s3: "S3Client") -> None:
    put(s3, "kilitli.txt", "merhaba\n")
    put(s3, "musteri.csv", _people())
    from kunye.scan import _Scan

    source = S3Source(S3Url(BUCKET, ""), Limits(), (), client=_OneLocked(s3))
    result = _Scan(ScanOptions()).collect(SourceKind.S3, "s3://x", source.items())
    assert [item.name for item in result.containers] == ["musteri.csv"]
    assert result.skipped == (Skipped("kilitli.txt", SkipCode.PERMISSION_DENIED, {}),)
    assert result.status is SourceStatus.PARTIAL


def test_missing_boto3_is_missing_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "boto3", None)
    source = _scan()
    assert (source.status, source.error) == (SourceStatus.FAILED, ErrorCode.MISSING_EXTRA)
