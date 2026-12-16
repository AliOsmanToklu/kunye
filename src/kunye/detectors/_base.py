"""Types every detector shares.

A detector is a set of pure functions: ``find`` lists candidates in normalised text,
``validate`` checks one canonical value, ``mask`` hides all but a few characters of it.
None of them keeps state, logs, or writes anything.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field

from kunye.i18n import t
from kunye.kvkk import VerbisCategory


class DataType(enum.StrEnum):
    TCKN = "tckn"
    IBAN = "iban"
    PHONE = "phone"
    EMAIL = "email"
    PLATE = "plate"
    CARD = "card"
    # Not a detector: a field name that points at special-category data (§7.2 addendum).
    SPECIAL = "special"


class Strength(enum.StrEnum):
    """How much a valid match says on its own: a checksum rules out most accidents,
    a structure match (phone, e-mail, plate) does not."""

    CHECKSUM = "checksum"
    STRUCTURE = "structure"


class Validity(enum.StrEnum):
    VALID = "valid"
    INVALID = "invalid"
    PLACEHOLDER = "placeholder"  # passes the checks but is a known dummy value
    SERVICE = "service"  # phone only: a business service number, not a person's


@dataclass(frozen=True, slots=True)
class Candidate:
    start: int  # span in the normalised text
    end: int
    # Canonical form: what validate and mask receive. Left out of repr() so that a
    # candidate in a log line or a traceback never carries the value.
    value: str = field(repr=False)
    formatted: bool = False  # written with the usual separators (phones: "0555 111 00 00")


@dataclass(frozen=True, slots=True)
class Detector:
    id: DataType
    category: VerbisCategory
    strength: Strength
    chance_pass: float | None  # share of random candidates that validate; None: no checksum
    find: Callable[[str], Iterator[Candidate]]
    validate: Callable[[str], Validity]
    mask: Callable[[str], str]
    name_hints: tuple[str, ...]  # folded field-name tokens (design §7.2)
    context_words: tuple[str, ...]  # folded words that confirm a value in free text

    @property
    def label(self) -> str:
        return t(f"data_type.{self.id.value}")


def spans_whole(found: Sequence[Candidate], text: str) -> Candidate | None:
    """The one candidate of ``found`` that makes up all of ``text`` (surrounding space
    ignored), or None when ``found`` holds none, several, or one with other text around
    it. ``found`` is what a detector's ``find`` gave for ``text``."""
    stripped = text.strip()
    if not stripped or len(found) != 1:
        return None
    offset = len(text) - len(text.lstrip())
    candidate = found[0]
    if candidate.start == offset and candidate.end == offset + len(stripped):
        return candidate
    return None


def whole_value(detector: Detector, text: str) -> Candidate | None:
    """The candidate that makes up all of ``text`` (normalised, surrounding space
    ignored), or None when the text holds no candidate, several, or one with other text
    around it."""
    return spans_whole(list(detector.find(text)), text)
