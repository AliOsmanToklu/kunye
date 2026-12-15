"""Moto's S3 for the tests; ``no_aws`` in conftest keeps every test off real AWS."""

from collections.abc import Iterator
from typing import TYPE_CHECKING, Final

import boto3
import pytest
from moto import mock_aws

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

REGION: Final = "eu-central-1"
BUCKET = "kunye-test"


@pytest.fixture
def s3(no_aws: None, monkeypatch: pytest.MonkeyPatch) -> Iterator["S3Client"]:
    """An empty bucket in moto's in-memory S3, with made-up credentials."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    with mock_aws():
        client = boto3.session.Session().client("s3")
        client.create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION}
        )
        yield client


def put(client: "S3Client", key: str, body: bytes | str) -> None:
    data = body.encode("utf-8") if isinstance(body, str) else body
    client.put_object(Bucket=BUCKET, Key=key, Body=data)
