import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kunye import synthetic
from kunye.detectors import Validity, email


@pytest.fixture
def rng() -> random.Random:
    return random.Random(1234)


@given(st.integers())
def test_generated_email_valid(seed: int) -> None:
    value = synthetic.email(random.Random(seed))
    assert email.validate(value) is Validity.VALID
    assert [candidate.value for candidate in email.find(value)] == [value]


def test_find_in_sentence_and_trailing_dot(rng: random.Random) -> None:
    value = synthetic.email(rng)
    text = f"Mail: {value}."
    found = list(email.find(text))
    assert [candidate.value for candidate in found] == [value]
    assert text[found[0].end :] == "."


def test_find_in_angle_brackets_and_idn_tld() -> None:
    found = list(email.find("Ad Soyad <a.b@firma.xn--mgba3a4f16a>, dün"))
    assert [candidate.value for candidate in found] == ["a.b@firma.xn--mgba3a4f16a"]


def test_find_rejects_glued_and_bare_tld() -> None:
    assert list(email.find("ali@firma")) == []
    assert list(email.find("ali@firma.c")) == []
    assert [c.value for c in email.find("ali@firma.com-x")] == []


def test_domain_is_lowercased() -> None:
    assert [candidate.value for candidate in email.find("A.B@Firma.COM.TR")] == ["A.B@firma.com.tr"]


@pytest.mark.parametrize(
    "value",
    [
        "ali@example.com",
        "x@sub.example.org",
        "a@example.net",
        "a@b.test",
        "a@b.example",
        "a@b.invalid",
        "a@localhost.localhost",
    ],
)
def test_placeholders(value: str) -> None:
    assert email.validate(value) is Validity.PLACEHOLDER


@pytest.mark.parametrize(
    "value",
    [
        ".a@b.com",
        "a.@b.com",
        "a..b@c.com",
        "a@-b.com",
        "a@b-.com",
        "a@notexample.com.x",
        "no at sign",
        "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 63 + ".com",
    ],
)
def test_invalid_shapes(value: str) -> None:
    assert email.validate(value) is Validity.INVALID


def test_example_lookalike_is_not_a_placeholder() -> None:
    assert email.validate("a@notexample.com") is Validity.VALID


def test_mask_shape() -> None:
    assert email.mask("x.y@firma.com.tr") == "x***@***.tr"
    assert email.mask("x@firma.com") == "x***@***.com"


def test_mask_hides_a_last_label_that_is_not_a_known_tld() -> None:
    # find accepts any alphabetic last label; only real TLDs identify no one
    assert email.mask("x@firma.ozelalanadi") == "x***@***.***"
    assert email.mask("x@firma.xn--mgba3a4f16a") == "x***@***.***"


@pytest.mark.parametrize(
    "value", ["logo@2x.png", "hero@3x.jpg", "icon@3x.webp", "foo@bar.js", "a@b.css", "a@b.svg"]
)
def test_file_names_with_at_sign_are_not_addresses(value: str) -> None:
    assert email.validate(value) is Validity.INVALID


def test_url_credentials_are_not_addresses(rng: random.Random) -> None:
    secret = "".join(rng.choice("abcdefghijklmnop") for _ in range(12))
    for index, text in enumerate(
        (
            f"postgresql://kunye:{secret}@db.firma.com/crm",
            f"DSN=mysql://root:{secret}@10.0.0.5.nip.io:3306",
            "https://kullanici@site.com.tr/",
        )
    ):
        assert list(email.find(text)) == [], index


def test_address_inside_url_query_is_found(rng: random.Random) -> None:
    value = synthetic.email(rng)
    found = [c.value for c in email.find(f"https://site.com/iletisim?mail={value}&x=1")]
    assert found == [value]
    found = [c.value for c in email.find(f"Site: https://site.com {value}")]
    assert found == [value]


def test_detector_metadata() -> None:
    detector = email.DETECTOR
    assert (detector.id, detector.category, detector.strength) == ("email", "iletisim", "structure")
    assert detector.chance_pass is None
    assert detector.name_hints == ("eposta", "e posta", "email", "e mail", "mail")
    assert detector.context_words == ()
