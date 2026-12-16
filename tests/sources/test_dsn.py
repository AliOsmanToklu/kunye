import ssl
import string
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kunye.limits import Limits
from kunye.models import SourceKind
from kunye.sources.dsn import DB_SCHEMES, DsnError, mask_dsn, mysql_params, parse_dsn

_PASSWORD_CHARS = string.ascii_letters + string.digits + "@:/%?#!"


@pytest.fixture(scope="module")
def ca_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A self-signed CA certificate, made for the test: `ssl-ca` must name a real file."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "kunye test CA")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    path = tmp_path_factory.mktemp("ca") / "ca.pem"
    path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return path


def test_schemes() -> None:
    assert DB_SCHEMES == {
        "postgres": SourceKind.POSTGRES,
        "postgresql": SourceKind.POSTGRES,
        "mysql": SourceKind.MYSQL,
        "mariadb": SourceKind.MYSQL,
    }
    assert parse_dsn("PostgreSQL://h/db").kind is SourceKind.POSTGRES
    assert parse_dsn("mariadb://h/db").kind is SourceKind.MYSQL


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        (
            "postgresql://kunye:s3cr%40t@db.example:5432/crm?sslmode=require&password=x",
            "postgresql://kunye:***@db.example:5432/crm",
        ),
        ("postgres://u:p@ss@[::1]:5432/db", "postgres://u:***@[::1]:5432/db"),
        ("mysql://root@127.0.0.1/", "mysql://root@127.0.0.1/"),
        ("postgresql:///crm?host=/var/run/postgresql", "postgresql:///crm"),
        ("mariadb://a:@h/x#frag", "mariadb://a:***@h/x"),
    ],
)
def test_masking(url: str, shown: str) -> None:
    assert mask_dsn(url) == shown
    assert parse_dsn(url).location == shown


def test_masking_text_that_does_not_parse() -> None:
    # The password holds "/", so the "@" after it falls outside the authority: nothing
    # but the scheme can be shown safely.
    assert mask_dsn("postgresql://u:1234/x@h/db") == "postgresql://***"
    assert mask_dsn("mysql://h:99999/db") == "mysql://***"
    assert mask_dsn("host=h password=x") == "***"


def test_the_connection_gets_the_password_as_written() -> None:
    # libpq splits user information at the first "@", Python at the last: the URL handed
    # to the driver carries the user name and password percent-encoded, so both agree.
    url = parse_dsn("postgres://u:p@ss@[::1]:5432/db?sslmode=disable").url
    parts = urlsplit(url)
    assert parts.netloc == "u:p%40ss@[::1]:5432"
    assert parts.query == "sslmode=disable" and parts.path == "/db"
    assert unquote(parts.password or "") == "p@ss"
    assert parse_dsn("postgresql://k%C3%BCnye:s3cr%40t@h/crm").url == (
        "postgresql://k%C3%BCnye:s3cr%40t@h/crm"
    )


@given(st.text(alphabet=_PASSWORD_CHARS, min_size=4))
def test_masking_never_shows_the_password(password: str) -> None:
    secret = "Zq" + password  # cannot occur by chance in the rest of the location
    url = f"postgresql://u:{quote(secret, safe='')}@h:5432/db"
    dsn = parse_dsn(url)
    assert secret not in dsn.location and secret not in repr(dsn)
    assert unquote(urlsplit(dsn.url).password or "") == secret


@given(st.text(alphabet=_PASSWORD_CHARS, min_size=1))
def test_an_unencoded_password_is_masked_or_refused(password: str) -> None:
    secret = "Zq" + password
    url = f"postgresql://u:{secret}@h:5432/db"
    try:
        dsn = parse_dsn(url)
    except DsnError as error:
        assert secret not in str(error)
        assert secret not in mask_dsn(url)
        return
    assert secret not in dsn.location and secret not in repr(dsn)
    assert unquote(urlsplit(dsn.url).password or "") == unquote(secret)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("host=h password=x", "not_a_url"),
        ("postgresql:h/db", "not_a_url"),
        ("s3://b/p", "unsupported_scheme"),
        ("postgresql://h:99999/db", "bad_url"),
        ("postgresql://h:x/db", "bad_url"),
        ("postgresql://[::1/db", "bad_url"),
        ("postgresql://u:1234/x@h/db", "bad_url"),
        ("postgresql://u:p?x@h/db", "bad_url"),
        ("mysql://h/db?charset=x", "bad_url"),
        ("mysql://h/db?ssl-mode=PREFERRED", "bad_url"),
        ("mysql://h/db?ssl-mode=x", "bad_url"),
        ("mysql://h/db?ssl-mode=REQUIRED&ssl-mode=DISABLED", "bad_url"),
        ("mysql://h/db?ssl-mode=DISABLED&ssl-ca=x", "bad_url"),
        ("mysql://h/db?ssl-ca=", "bad_url"),
        ("mysql://h/a/x", "bad_url"),
    ],
)
def test_refused_dsns(text: str, reason: str) -> None:
    with pytest.raises(DsnError) as caught:
        parse_dsn(text)
    assert caught.value.reason == reason
    assert str(caught.value) == reason  # nothing from the text: it can hold a password


def test_mysql_params(ca_file: Path) -> None:
    ca = quote(str(ca_file), safe="")
    dsn = parse_dsn(f"mysql://ay%C5%9Fe:p%40ss@h:3307/crm?ssl-mode=VERIFY_IDENTITY&ssl-ca={ca}")
    params = mysql_params(dsn, Limits())
    assert (params["user"], params["password"], params["host"], params["port"]) == (
        "ayşe",
        "p@ss",
        "h",
        3307,
    )
    assert params["database"] == "crm"
    assert params["connect_timeout"] == 10 and params["charset"] == "utf8mb4"
    assert params["read_timeout"] == params["write_timeout"] == 40  # statement + connect
    assert params["local_infile"] is False
    context = params["ssl"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode is ssl.CERT_REQUIRED and context.check_hostname


def test_mysql_defaults() -> None:
    params = mysql_params(parse_dsn("mariadb://[::1]"), Limits(statement_timeout_ms=1500))
    assert (params["user"], params["password"], params["host"], params["port"]) == (
        None,
        "",
        "::1",
        3306,
    )
    assert params["database"] is None and params["read_timeout"] == 12
    assert "ssl" not in params and "ssl_disabled" not in params
    assert mysql_params(parse_dsn("mysql:///"), Limits())["host"] == "localhost"


def test_mysql_tls_modes(ca_file: Path) -> None:
    ca = quote(str(ca_file), safe="")

    def tls(query: str) -> dict[str, object]:
        params = mysql_params(parse_dsn(f"mysql://h/db?{query}"), Limits())
        return {key: value for key, value in params.items() if key.startswith("ssl")}

    assert tls("ssl-mode=disabled") == {"ssl_disabled": True}
    for query, verify, hostname in [
        ("ssl-mode=REQUIRED", ssl.CERT_NONE, False),
        (f"ssl-mode=REQUIRED&ssl-ca={ca}", ssl.CERT_REQUIRED, False),
        (f"ssl-ca={ca}", ssl.CERT_REQUIRED, False),
        ("ssl-mode=VERIFY_CA", ssl.CERT_REQUIRED, False),
        (f"ssl-mode=VERIFY_CA&ssl-ca={ca}", ssl.CERT_REQUIRED, False),
        ("ssl-mode=VERIFY_IDENTITY", ssl.CERT_REQUIRED, True),
    ]:
        context = tls(query)["ssl"]
        assert isinstance(context, ssl.SSLContext), query
        assert context.verify_mode is verify and context.check_hostname is hostname, query
