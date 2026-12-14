"""Turkish phone numbers.

A 10-digit national number, optionally after ``+90``, ``0090``, ``90`` or the trunk
``0``, written with or without separators (space, ``-``, ``.``) and with the area code
optionally in parentheses. Validation checks the first digits against BTK's numbering
plan (:mod:`kunye.detectors._btk`); 8xx and 9xx numbers belong to businesses and are
reported as service numbers, not as personal data.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from kunye.detectors._base import Candidate, DataType, Detector, Strength, Validity
from kunye.detectors._btk import GEOGRAPHIC_AREA_CODES, MOBILE_PREFIXES
from kunye.detectors._text import few_distinct
from kunye.kvkk import VerbisCategory

_SEP = "[ .-]?"
_CANDIDATE = re.compile(
    r"(?<![0-9+])"
    rf"(?:(?:\+ ?90|0090|90|0){_SEP})?"  # country code or trunk prefix
    rf"(?:\(0?[0-9]{{3}}\)|[0-9]{{3}}){_SEP}"  # area code / operator prefix
    rf"[0-9]{{3}}{_SEP}[0-9]{{2}}{_SEP}[0-9]{{2}}"
    r"(?![0-9])"
)
_NSN = re.compile(r"[0-9]{10}")
_NON_DIGIT = re.compile(r"[^0-9]")
_DOTTED_QUAD = re.compile(r"([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})")


def _is_ipv4(raw: str) -> bool:
    """True for "aaa.bbb.cc.dd" without a prefix when all four groups are valid IPv4
    octets (area codes 212-252 fit): log files are full of these addresses. People who
    dot-separate a phone number write the trunk 0 or +90 in front of it."""
    match = _DOTTED_QUAD.fullmatch(raw)
    return match is not None and all(int(octet) <= 255 for octet in match.groups())


def find(text: str) -> Iterator[Candidate]:
    for match in _CANDIDATE.finditer(text):
        raw = match.group()
        if _is_ipv4(raw):
            continue
        national = _NON_DIGIT.sub("", raw)[-10:]
        yield Candidate(match.start(), match.end(), national, formatted=raw != national)


def validate(value: str) -> Validity:
    if not _NSN.fullmatch(value):
        return Validity.INVALID
    if value[0] in "89":
        return Validity.SERVICE
    if value[0] in "234":
        known = value[:3] in GEOGRAPHIC_AREA_CODES
    elif value[0] == "5":
        known = any(value.startswith(prefix) for prefix in MOBILE_PREFIXES)
    else:
        known = False
    if not known:
        return Validity.INVALID
    if few_distinct(value[3:]):
        return Validity.PLACEHOLDER
    return Validity.VALID


def mask(value: str) -> str:
    return f"+90 {value[0]}** *** ** {value[-2:]}"


DETECTOR = Detector(
    id=DataType.PHONE,
    category=VerbisCategory.ILETISIM,
    strength=Strength.STRUCTURE,
    chance_pass=None,
    find=find,
    validate=validate,
    mask=mask,
    name_hints=(
        "telefon",
        "tel",
        "gsm",
        "cep",
        "cep tel",
        "faks",
        "fax",
        "phone",
        "mobile",
        "msisdn",
    ),
    # Not "numara": "Sipariş numarası" would confirm an order number as a phone.
    context_words=("tel", "telefon", "gsm", "cep", "whatsapp", "faks"),
)
