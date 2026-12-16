"""Database URLs: which kind of database they name, how to show them, how to connect.

A DSN's password lives only in `Dsn.url`, which `repr()` leaves out. What a report or a
message shows is `Dsn.location` (design §9.1, plan decision 10): scheme, user, host, port
and database, the password as `***`, the query string and fragment dropped (a PostgreSQL
query string can carry `password=`). Errors carry a reason code and nothing from the text.

An unencoded password that holds `/`, `?` or `#` ends the URL's authority early, which
pushes the `@` before the host into the path, the query or the fragment; such a URL is
refused, because nothing can tell the password from the database name any more.
"""

from __future__ import annotations

import math
import re
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from urllib.parse import SplitResult, parse_qsl, quote, unquote, urlsplit

from kunye.limits import Limits
from kunye.models import SourceKind

DB_SCHEMES: Mapping[str, SourceKind] = MappingProxyType(
    {
        "postgres": SourceKind.POSTGRES,
        "postgresql": SourceKind.POSTGRES,
        "mysql": SourceKind.MYSQL,
        "mariadb": SourceKind.MYSQL,
    }
)

_URL = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*)://")

# The mysql client's TLS options, as URL query parameters (plan decision 9). PREFERRED
# is not offered: PyMySQL cannot fall back from TLS on request, and its own default
# differs between versions.
_MYSQL_OPTIONS = frozenset({"ssl-mode", "ssl-ca"})
_SSL_MODES = frozenset({"DISABLED", "REQUIRED", "VERIFY_CA", "VERIFY_IDENTITY"})
_MYSQL_PORT = 3306


class DsnError(ValueError):
    """A DSN that cannot be used. The message is the reason only: `not_a_url`,
    `unsupported_scheme` or `bad_url`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Dsn:
    kind: SourceKind
    location: str  # display-safe
    url: str = field(repr=False)  # what the driver receives, password included


def parse_dsn(text: str) -> Dsn:
    match = _URL.match(text)
    if match is None:
        raise DsnError("not_a_url")
    kind = DB_SCHEMES.get(match.group(1).lower())
    if kind is None:
        raise DsnError("unsupported_scheme")
    parts = _split(text)
    if kind is SourceKind.MYSQL:
        _mysql_options(parts)
    return Dsn(kind, _location(parts), _driver_url(parts))


def mask_dsn(text: str) -> str:
    """The location of any URL; only its scheme when it does not parse, and `***` for
    text that is not a URL at all."""
    match = _URL.match(text)
    if match is None:
        return "***"
    try:
        return _location(_split(text))
    except DsnError:
        return f"{match.group(1).lower()}://***"


def mysql_params(dsn: Dsn, limits: Limits) -> dict[str, object]:
    """PyMySQL's `connect()` keyword arguments. Reading the `ssl-ca` file can raise
    OSError or ssl.SSLError, which the caller reports as a failed connection."""
    parts = urlsplit(dsn.url)
    options = _mysql_options(parts)
    # A server that stops answering must not hold the scan: a socket read may wait for
    # one statement to run out its time, plus the connection allowance.
    io_timeout = math.ceil(limits.statement_timeout_ms / 1000) + limits.connect_timeout_s
    params: dict[str, object] = {
        "user": unquote(parts.username) if parts.username else None,
        "password": "" if parts.password is None else unquote(parts.password),
        "host": parts.hostname or "localhost",
        "port": parts.port or _MYSQL_PORT,
        "database": unquote(parts.path[1:]) or None,
        "connect_timeout": limits.connect_timeout_s,
        "read_timeout": io_timeout,
        "write_timeout": io_timeout,
        "charset": "utf8mb4",
        "local_infile": False,  # a server may never ask for a client file
    }
    params.update(_tls(options))
    return params


def _split(text: str) -> SplitResult:
    try:
        parts = urlsplit(text)
        parts.port  # noqa: B018 - raises ValueError for a port that is not a number
    except ValueError:
        raise DsnError("bad_url") from None
    if "@" in parts.path or "@" in parts.query or "@" in parts.fragment:
        raise DsnError("bad_url")
    return parts


def _location(parts: SplitResult) -> str:
    userinfo, at, hostinfo = parts.netloc.rpartition("@")
    shown = ""
    if at:
        user, colon, _ = userinfo.partition(":")
        shown = user + (":***" if colon else "") + "@"
    return f"{parts.scheme}://{shown}{hostinfo}{parts.path}"


def _driver_url(parts: SplitResult) -> str:
    """The URL with its user name and password percent-encoded. libpq splits user
    information at the first `@` and Python at the last; encoded, both read the same."""
    netloc = parts.netloc
    userinfo, at, hostinfo = netloc.rpartition("@")
    if at:
        user, colon, password = userinfo.partition(":")
        netloc = quote(unquote(user), safe="")
        if colon:
            netloc += ":" + quote(unquote(password), safe="")
        netloc += "@" + hostinfo
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.scheme}://{netloc}{parts.path}{query}"


def _mysql_options(parts: SplitResult) -> dict[str, str]:
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    options = dict(pairs)
    if len(options) != len(pairs) or not options.keys() <= _MYSQL_OPTIONS:
        raise DsnError("bad_url")
    if not all(options.values()) or "/" in parts.path[1:]:
        raise DsnError("bad_url")
    mode = options.get("ssl-mode")
    if mode is not None:
        mode = options["ssl-mode"] = mode.upper()
        if mode not in _SSL_MODES or (mode == "DISABLED" and "ssl-ca" in options):
            raise DsnError("bad_url")
    return options


def _tls(options: Mapping[str, str]) -> dict[str, object]:
    """TLS as the mysql client's `--ssl-mode` and `--ssl-ca` give it. A CA file always
    has the server certificate checked against it, so REQUIRED with a CA, or a CA with no
    mode, verifies the CA; VERIFY_* without a CA checks against the system's store."""
    mode = options.get("ssl-mode")
    ca = options.get("ssl-ca")
    if mode is None and ca is None:
        return {}  # PyMySQL's default
    if mode == "DISABLED":
        return {"ssl_disabled": True}
    context = ssl.create_default_context(cafile=ca)
    # MySQL's self-made certificates fail the strict checks Python 3.13 turns on.
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    if mode != "VERIFY_IDENTITY":
        context.check_hostname = False
        if mode == "REQUIRED" and ca is None:
            context.verify_mode = ssl.CERT_NONE
    return {"ssl": context}
