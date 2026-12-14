"""Database servers for the tests: local only, each test in a schema of its own.

The URLs come from KUNYE_TEST_POSTGRES_URL, KUNYE_TEST_MYSQL_URL and
KUNYE_TEST_MARIADB_URL. A test skips when its variable is unset and fails when the URL
names a host that is not this machine.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from urllib.parse import urlsplit

import pytest

LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def local_url(variable: str) -> str:
    url = os.environ.get(variable)
    if not url:
        pytest.skip(f"{variable} is not set")
    if urlsplit(url).hostname not in LOCAL_HOSTS:
        pytest.fail(f"{variable} must name a server on this machine")
    return url


def schema_name() -> str:
    return f"kunye_t_{secrets.token_hex(4)}"


@pytest.fixture
def postgres_url() -> str:
    return local_url("KUNYE_TEST_POSTGRES_URL")


@pytest.fixture
def pg_schema(postgres_url: str) -> Iterator[tuple[str, str]]:
    """A fresh schema, dropped with everything in it after the test."""
    import psycopg
    from psycopg import sql

    schema = schema_name()
    with psycopg.connect(postgres_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        yield postgres_url, schema
    finally:
        with psycopg.connect(postgres_url, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
