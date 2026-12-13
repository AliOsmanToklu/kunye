"""Turkish IBAN.

``TR`` + two check digits + a 22-digit BBAN: a 5-digit bank code, the reserve digit
``0``, a 16-digit account number. The check digits follow ISO 13616 (mod 97 = 1 once
the first four characters move to the end and T, R become 29, 27).
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from kunye.detectors._base import Candidate, DataType, Detector, Strength, Validity
from kunye.detectors._text import few_distinct
from kunye.kvkk import VerbisCategory

# Not glued to a letter or digit on the left (``(?<![^\W_])``: no Unicode letter or
# digit), not followed by a further digit; single spaces allowed anywhere in the number.
_CANDIDATE = re.compile(r"(?<![^\W_])[Tt][Rr](?: ?[0-9]){24}(?![0-9])")
_SHAPE = re.compile(r"TR[0-9]{24}")


def find(text: str) -> Iterator[Candidate]:
    for match in _CANDIDATE.finditer(text):
        value = match.group().replace(" ", "").upper()
        yield Candidate(match.start(), match.end(), value, formatted=" " in match.group())


def validate(value: str) -> Validity:
    if not _SHAPE.fullmatch(value) or value[9] != "0":
        return Validity.INVALID
    if int(value[4:] + "2927" + value[2:4]) % 97 != 1:
        return Validity.INVALID
    if few_distinct(value[10:]):
        return Validity.PLACEHOLDER
    return Validity.VALID


def mask(value: str) -> str:
    return "TR** **** **** **** **** **** " + value[-2:]


DETECTOR = Detector(
    id=DataType.IBAN,
    category=VerbisCategory.FINANS,
    strength=Strength.CHECKSUM,
    chance_pass=0.001,
    find=find,
    validate=validate,
    mask=mask,
    name_hints=("iban", "bank account", "account number", "hesap no", "hesap numara"),
    context_words=("iban", "hesap", "hesab", "banka", "havale", "eft"),
)
