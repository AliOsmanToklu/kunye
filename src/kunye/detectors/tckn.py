"""T.C. Kimlik Numarası (TCKN) and Yabancı Kimlik Numarası (YKN).

Eleven digits, the first not 0. With d1..d11 the digits:
d10 = ((d1 + d3 + d5 + d7 + d9) * 7 - (d2 + d4 + d6 + d8)) mod 10 and
d11 = (d1 + ... + d10) mod 10. YKN, given to foreign residents, uses the same
rules and starts with 99.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from kunye.detectors._base import Candidate, DataType, Detector, Strength, Validity
from kunye.detectors._text import few_distinct
from kunye.kvkk import VerbisCategory

_CANDIDATE = re.compile(r"(?<![0-9])[0-9]{11}(?![0-9])")
_DIGITS = re.compile(r"[0-9]{11}")


def check_digits(first9: str) -> str:
    """The tenth and eleventh digits for nine ASCII digits."""
    digits = [int(char) for char in first9]
    tenth = (sum(digits[0:9:2]) * 7 - sum(digits[1:8:2])) % 10
    eleventh = (sum(digits) + tenth) % 10
    return f"{tenth}{eleventh}"


def find(text: str) -> Iterator[Candidate]:
    for match in _CANDIDATE.finditer(text):
        yield Candidate(match.start(), match.end(), match.group())


def validate(value: str) -> Validity:
    if not _DIGITS.fullmatch(value) or value[0] == "0":
        return Validity.INVALID
    if check_digits(value[:9]) != value[9:]:
        return Validity.INVALID
    if few_distinct(value[:9]):
        return Validity.PLACEHOLDER
    return Validity.VALID


def is_ykn(value: str) -> bool:
    return value.startswith("99")


def mask(value: str) -> str:
    return value[:2] + "*" * 7 + value[-2:]


DETECTOR = Detector(
    id=DataType.TCKN,
    category=VerbisCategory.KIMLIK,
    strength=Strength.CHECKSUM,
    chance_pass=0.01,
    find=find,
    validate=validate,
    mask=mask,
    name_hints=(
        "tc",
        "tckn",
        "tcno",
        "tckno",
        "tc kimlik",
        "kimlik no",
        "kimlik",
        "vatandaslik no",
        "ykn",
        "yabanci kimlik",
        "national id",
        "citizen id",
        "identity number",
        "id number",
    ),
    # "kimlig": "kimliği" folds to "kimligi", which "kimlik" does not start.
    context_words=("tc", "tckn", "kimlik", "kimlig", "vatandaslik", "ykn"),
)
