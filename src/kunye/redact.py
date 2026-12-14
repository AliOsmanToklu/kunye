"""Keeping values out of names (design §8.2 T1).

File, folder, sheet and column names and JSON keys come from the data, and so can hold
values: a CV saved as "<identity number>_ozgecmis.pdf", a JSON map keyed by identity
numbers. A report shows names, so every valid candidate in a name is masked as a
sample would be, and a JSON key that is itself a value becomes a wildcard. A lone
surrogate (a JSON escape, or a Linux file name that is not UTF-8) cannot be written as
UTF-8 and becomes U+FFFD.
"""

from __future__ import annotations

import re

from kunye.detectors import DETECTORS, Validity, whole_value
from kunye.detectors._text import normalize

_SURROGATES = re.compile("[\ud800-\udfff]")
_DIGITS = re.compile("[0-9]+")
_UUID = re.compile("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def clean_name(name: str) -> str:
    """``name`` with every valid candidate masked and lone surrogates replaced. A name
    without a candidate comes back unchanged; one with a candidate comes back
    normalised (NFKC), the form the candidates' spans refer to."""
    text = _SURROGATES.sub("\ufffd", name)
    normal = normalize(text)
    # By start, the longer first: of two overlapping values the outer one is masked (an
    # e-mail address whose local part is a phone number).
    spans = sorted(
        (
            (candidate.start, -candidate.end, detector.mask(candidate.value))
            for detector in DETECTORS
            for candidate in detector.find(normal)
            if detector.validate(candidate.value) is Validity.VALID
        ),
    )
    if not spans:
        return text
    parts: list[str] = []
    position = 0
    for start, negative_end, masked in spans:
        if start < position:  # inside or across a value already masked
            continue
        parts += [normal[position:start], masked]
        position = -negative_end
    parts.append(normal[position:])
    return "".join(parts)


def is_value(key: str) -> bool:
    """Whether a JSON key is data rather than a name: digits only, a UUID, or one valid
    candidate as a whole (an identity number, an e-mail address)."""
    if _DIGITS.fullmatch(key) or _UUID.fullmatch(key):
        return True
    if not any(char in "0123456789@" for char in key):  # every detector needs one
        return False
    text = normalize(key)
    for detector in DETECTORS:
        candidate = whole_value(detector, text)
        if candidate is not None and detector.validate(candidate.value) is Validity.VALID:
            return True
    return False
