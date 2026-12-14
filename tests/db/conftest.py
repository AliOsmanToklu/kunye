"""Database servers for the tests: local only, each test in a schema of its own.

The URLs come from KUNYE_TEST_POSTGRES_URL, KUNYE_TEST_MYSQL_URL and
KUNYE_TEST_MARIADB_URL. A test skips when its variable is unset and fails when the URL
names a host that is not this machine.
"""

from __future__ import annotations

import os
import secrets
import string
from collections.abc import Iterator
from typing import Any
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
    """A fresh name of letters only: a digit could make it look like a value (a hex
    "33bba548" is a plate, 33 BBA 548), and a report masks values in names."""
    return "kunye_t_" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(10))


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


@pytest.fixture(params=["KUNYE_TEST_MYSQL_URL", "KUNYE_TEST_MARIADB_URL"], ids=["mysql", "mariadb"])
def server(request: pytest.FixtureRequest) -> Iterator[tuple[str, str]]:
    """A fresh schema on the MySQL or the MariaDB server, dropped after the test. Yields
    the server's URL (without a database) and the schema's name."""
    import pymysql

    from kunye.limits import Limits
    from kunye.sources.dsn import mysql_params, parse_dsn
    from kunye.sources.mysql import quote_mysql

    url = local_url(request.param)
    schema = schema_name()

    def admin() -> Any:
        params: dict[str, Any] = mysql_params(parse_dsn(url), Limits())
        return pymysql.connect(**params, autocommit=True)

    with admin() as connection, connection.cursor() as cursor:
        cursor.execute(f"CREATE DATABASE {quote_mysql(schema)} CHARACTER SET utf8mb4")
    try:
        yield url, schema
    finally:
        with admin() as connection, connection.cursor() as cursor:
            cursor.execute(f"DROP DATABASE {quote_mysql(schema)}")
