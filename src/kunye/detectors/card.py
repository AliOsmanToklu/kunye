"""Payment card numbers (PAN).

A candidate must pass the Luhn check *and* start with a known issuer prefix at one of
that issuer's lengths: Luhn alone passes one random number in ten, and IMEI or ICCID
numbers are Luhn-valid too.

Issuer table: Wikipedia, "Payment card number", IIN ranges (retrieved 2026-12-13).
Troy (Türkiye's domestic scheme) also from BKM's note to the W3C Payments WG,
https://lists.w3.org/Archives/Public/public-payments-wg/2019Nov/0036.html
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from kunye.detectors._base import Candidate, DataType, Detector, Strength, Validity
from kunye.detectors._text import few_distinct
from kunye.kvkk import VerbisCategory


@dataclass(frozen=True, slots=True)
class Issuer:
    name: str
    # Inclusive prefix ranges; a range's prefix length is the number of digits of its bounds.
    ranges: tuple[tuple[int, int], ...]
    lengths: frozenset[int]


def _span(low: int, high: int) -> frozenset[int]:
    return frozenset(range(low, high + 1))


ISSUERS: tuple[Issuer, ...] = (
    Issuer("visa", ((4, 4),), frozenset({13, 16, 19})),
    Issuer("mastercard", ((51, 55), (2221, 2720)), frozenset({16})),
    Issuer("amex", ((34, 34), (37, 37)), frozenset({15})),
    Issuer("troy", ((9792, 9792), (2205, 2205)), frozenset({16})),
    Issuer("discover", ((6011, 6011), (644, 649), (65, 65)), _span(16, 19)),
    Issuer("jcb", ((3528, 3589),), _span(16, 19)),
    Issuer("diners", ((30, 30), (36, 36), (38, 39)), _span(14, 19)),
    Issuer("unionpay", ((62, 62),), _span(16, 19)),
    Issuer(
        "maestro",
        (
            (5018, 5018),
            (5020, 5020),
            (5038, 5038),
            (5893, 5893),
            (6304, 6304),
            (6759, 6759),
            (6761, 6763),
            (676770, 676770),
            (676774, 676774),
        ),
        _span(13, 19),  # 12-digit Maestro exists but is below the candidate minimum
    ),
    Issuer("mir", ((2200, 2204),), _span(16, 19)),
)

_CANDIDATE = re.compile(
    r"(?<![0-9])(?:"
    r"[0-9]{13,19}"
    r"|[0-9]{4}(?P<sep>[ -])[0-9]{4}(?P=sep)[0-9]{4}(?P=sep)[0-9]{4}(?P<tail>(?P=sep)[0-9]{1,3})?"
    r"|[0-9]{4}(?P<sep2>[ -])[0-9]{6}(?P=sep2)[0-9]{5}"
    r")(?![0-9])"
)
_DIGITS = re.compile(r"[0-9]{13,19}")


def luhn_ok(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        digit = int(char)
        if index % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


def brand(value: str) -> str | None:
    """The first issuer whose prefix ranges and lengths fit ``value``, if any."""
    for issuer in ISSUERS:
        if len(value) not in issuer.lengths:
            continue
        for low, high in issuer.ranges:
            if low <= int(value[: len(str(low))]) <= high:
                return issuer.name
    return None


def find(text: str) -> Iterator[Candidate]:
    for match in _CANDIDATE.finditer(text):
        start, end = match.span()
        value = match.group().replace(" ", "").replace("-", "")
        if match.group("tail") is not None and validate(value) is Validity.INVALID:
            # Four groups then a short number is usually an expiry date or a CVV
            # ("<4 groups> 12/27"), not a 17-19 digit card: keep the four groups.
            end = match.start("tail")
            value = value[:16]
        yield Candidate(start, end, value, formatted=end - start > len(value))


def validate(value: str) -> Validity:
    if not _DIGITS.fullmatch(value) or brand(value) is None or not luhn_ok(value):
        return Validity.INVALID
    if few_distinct(value[6:-1]):
        return Validity.PLACEHOLDER
    return Validity.VALID


def mask(value: str) -> str:
    return "**** **** **** " + value[-4:]


DETECTOR = Detector(
    id=DataType.CARD,
    category=VerbisCategory.FINANS,
    strength=Strength.CHECKSUM,
    chance_pass=0.03,
    find=find,
    validate=validate,
    mask=mask,
    name_hints=(
        "kart no",
        "kart numara",
        "kredi karti",
        "kk no",
        "card number",
        "cc number",
        "pan",
    ),
    context_words=("kart", "kredi karti", "visa", "mastercard", "troy"),
)
