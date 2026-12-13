"""E-mail addresses.

A pragmatic pattern, not RFC 5322: the addresses people type into forms and
spreadsheets. Names reserved for documentation and testing (RFC 2606, RFC 6761) are
placeholders, not personal data.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from kunye.detectors._base import Candidate, DataType, Detector, Strength, Validity
from kunye.kvkk import VerbisCategory

_LOCAL = r"[A-Za-z0-9._%+-]{1,64}"
_DOMAIN = r"(?:[A-Za-z0-9-]{1,63}\.)+(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{1,59})"
_CANDIDATE = re.compile(rf"(?<![A-Za-z0-9._%+-]){_LOCAL}@{_DOMAIN}(?![A-Za-z0-9-])")
_SHAPE = re.compile(rf"{_LOCAL}@{_DOMAIN}")

_EXAMPLE_DOMAINS = ("example.com", "example.net", "example.org")
_RESERVED_TLDS = frozenset({"test", "example", "invalid", "localhost"})
# "logo@2x.png", "bundle@1.2.js": file names, not addresses. None is a country code.
_FILE_EXTENSIONS_TEXT = (
    "png jpg jpeg gif webp svg ico bmp tif tiff heic avif js mjs cjs css scss less json "
    "xml html htm txt csv log pdf doc docx xls xlsx ppt pptx wav avi mkv webm woff ttf "
    "otf eot map yml yaml toml ini lock"
)
_FILE_EXTENSIONS = frozenset(_FILE_EXTENSIONS_TEXT.split())
# Generic TLDs a mask may show. Two-letter country codes are always shown; any other
# last label could be a word that identifies someone, so the mask hides it.
_COMMON_TLDS_TEXT = (
    "com net org edu gov mil int info biz name pro mobi app dev online site store shop "
    "tech xyz cloud email live web"
)
_COMMON_TLDS = frozenset(_COMMON_TLDS_TEXT.split())
_MAX_LENGTH = 254
_URL_LOOKBACK = 256


def _in_url_authority(text: str, start: int) -> bool:
    """True when ``text[start:]`` sits between "scheme://" and the first "/" after it:
    the user (and password) part of a URL such as a database connection string."""
    before = text[max(0, start - _URL_LOOKBACK) : start]
    # the non-blank run that ends where the candidate starts
    token = "" if not before or before[-1].isspace() else before.split()[-1]
    scheme = token.rfind("://")
    return scheme != -1 and "/" not in token[scheme + 3 :]


def find(text: str) -> Iterator[Candidate]:
    for match in _CANDIDATE.finditer(text):
        if _in_url_authority(text, match.start()):
            continue
        local, _, domain = match.group().rpartition("@")
        yield Candidate(match.start(), match.end(), f"{local}@{domain.lower()}")


def validate(value: str) -> Validity:
    if len(value) > _MAX_LENGTH or not _SHAPE.fullmatch(value):
        return Validity.INVALID
    local, _, domain = value.rpartition("@")
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return Validity.INVALID
    labels = domain.lower().split(".")
    if any(label.startswith("-") or label.endswith("-") for label in labels):
        return Validity.INVALID
    domain = ".".join(labels)
    if labels[-1] in _FILE_EXTENSIONS:
        return Validity.INVALID
    if labels[-1] in _RESERVED_TLDS or any(
        domain == name or domain.endswith("." + name) for name in _EXAMPLE_DOMAINS
    ):
        return Validity.PLACEHOLDER
    return Validity.VALID


def mask(value: str) -> str:
    tld = value.rpartition(".")[2]
    shown = tld if len(tld) == 2 or tld.lower() in _COMMON_TLDS else "***"
    return value[0] + "***@***." + shown


DETECTOR = Detector(
    id=DataType.EMAIL,
    category=VerbisCategory.ILETISIM,
    strength=Strength.STRUCTURE,
    chance_pass=None,
    find=find,
    validate=validate,
    mask=mask,
    name_hints=("eposta", "e posta", "email", "e mail", "mail"),
    context_words=(),
)
