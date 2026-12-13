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
_MAX_LENGTH = 254


def find(text: str) -> Iterator[Candidate]:
    for match in _CANDIDATE.finditer(text):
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
    if labels[-1] in _RESERVED_TLDS or any(
        domain == name or domain.endswith("." + name) for name in _EXAMPLE_DOMAINS
    ):
        return Validity.PLACEHOLDER
    return Validity.VALID


def mask(value: str) -> str:
    return value[0] + "***@***." + value.rpartition(".")[2]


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
