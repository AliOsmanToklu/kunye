"""Turkish vehicle registration plates.

``TR_PLATE_RE`` is the grammar of the ``plate`` project: a city code 01–81, then one
of the letter/digit groups of Karayolları Trafik Yönetmeliği art. 55 as amended in the
Resmî Gazete of 19.02.2014 (two letters + three digits, one letter + four digits,
three letters + two digits, two letters + four digits, one letter + five digits,
three letters + three digits). The letters themselves are assigned from Emniyet Genel
Müdürlüğü lists that the regulation does not publish, so ``[A-Z]`` is kept as in
``plate``. The project's OCR letter→digit corrections are deliberately not used:
Künye reads typed text, and "repairing" it would turn non-plates into plates.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from kunye.detectors._base import Candidate, DataType, Detector, Strength, Validity
from kunye.kvkk import VerbisCategory

TR_PLATE_RE = re.compile(
    r"(0[1-9]|[1-7][0-9]|8[01])([A-Z][0-9]{4,5}|[A-Z]{2}[0-9]{3,4}|[A-Z]{3}[0-9]{2,3})"
)

# Same-length upper-casing, so spans in the copy are spans in the text. str.upper()
# is not: it turns "ß" into "SS". Turkish dotless and dotted i both become "I".
_UPPER = str.maketrans(
    "abcdefghijklmnopqrstuvwxyzıİ",
    "ABCDEFGHIJKLMNOPQRSTUVWXYZII",
)
# Not glued to a letter or digit of any script on either side.
_CANDIDATE = re.compile(
    r"(?<![^\W_])(?:TR[ -]?)?(?P<plate>[0-9]{2}[ -]?[A-Z]{1,3}[ -]?[0-9]{2,5})(?![^\W_])"
)


def find(text: str) -> Iterator[Candidate]:
    for match in _CANDIDATE.finditer(text.translate(_UPPER)):
        value = match.group("plate").replace(" ", "").replace("-", "")
        yield Candidate(match.start(), match.end(), value)


def validate(value: str) -> Validity:
    return Validity.VALID if TR_PLATE_RE.fullmatch(value) else Validity.INVALID


def mask(value: str) -> str:
    return value[:2] + " *****"


DETECTOR = Detector(
    id=DataType.PLATE,
    # Inference (design §11.1): the KVKK sources do not list plates; a plate identifies
    # a vehicle and through it its keeper, like other identifiers under "Kimlik".
    category=VerbisCategory.KIMLIK,
    strength=Strength.STRUCTURE,
    chance_pass=None,
    find=find,
    validate=validate,
    mask=mask,
    name_hints=(
        "plaka",
        "arac plaka",
        "plate",
        "license plate",
        "licence plate",
        "vehicle plate",
    ),
    context_words=("plaka", "arac", "araba", "otopark"),
)
