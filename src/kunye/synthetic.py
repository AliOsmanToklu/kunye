"""Synthetic personal data for tests, benchmarks and the sample script.

Every value here is generated at run time from a seeded ``random.Random``. Check-digit
valid identity numbers and IBANs may belong to real people, so none is ever written
into the repository: tests generate them, and the sample folder the script fills is
git-ignored. Nothing here is cryptographic; that is not its purpose.
"""

from __future__ import annotations

import random
from typing import Literal

from kunye.detectors import card as _card
from kunye.detectors import tckn as _tckn
from kunye.detectors._btk import GEOGRAPHIC_AREA_CODES, MOBILE_PREFIXES
from kunye.detectors._text import few_distinct


def complete_tckn(first9: str) -> str:
    """``first9`` followed by its two TCKN check digits."""
    return first9 + _tckn.check_digits(first9)


def tckn(rng: random.Random, *, ykn: bool = False) -> str:
    """A check-digit valid TCKN (or YKN, starting with 99) that is not a placeholder."""
    while True:
        if ykn:
            first9 = "99" + "".join(rng.choice("0123456789") for _ in range(7))
        else:
            first9 = str(rng.randint(1, 9)) + "".join(rng.choice("0123456789") for _ in range(8))
            if first9.startswith("99"):
                continue
        if not few_distinct(first9):
            return complete_tckn(first9)


def mutate_digit(rng: random.Random, value: str) -> str:
    """``value`` with one of its ASCII digits changed to a different digit."""
    positions = [index for index, char in enumerate(value) if char in "0123456789"]
    position = rng.choice(positions)
    digit = rng.choice([char for char in "0123456789" if char != value[position]])
    return value[:position] + digit + value[position + 1 :]


def iban(rng: random.Random) -> str:
    """A valid Turkish IBAN (canonical form) whose account part is not a placeholder."""
    while True:
        # Turkish bank codes start with 00 (00010 Ziraat, 00064 İş, ...); random ones
        # would let spaced synthetic IBANs contain card-shaped digit runs.
        bank = "00" + "".join(rng.choice("0123456789") for _ in range(3))
        account = "".join(rng.choice("0123456789") for _ in range(16))
        if few_distinct(account):
            continue
        bban = bank + "0" + account
        return f"TR{98 - int(bban + '292700') % 97:02d}{bban}"


def format_iban(value: str) -> str:
    """``value`` in groups of four, the way banks print it."""
    return " ".join(value[start : start + 4] for start in range(0, len(value), 4))


def _digits(rng: random.Random, count: int) -> str:
    return "".join(rng.choice("0123456789") for _ in range(count))


def luhn_complete(body: str) -> str:
    """``body`` followed by the digit that makes the whole Luhn-valid."""
    return next(body + digit for digit in "0123456789" if _card.luhn_ok(body + digit))


def card(rng: random.Random, issuer: str = "visa") -> str:
    """A valid card number of ``issuer`` (a name from ``card.ISSUERS``), not a placeholder."""
    entry = next(item for item in _card.ISSUERS if item.name == issuer)
    while True:
        low, high = rng.choice(entry.ranges)
        prefix = str(rng.randint(low, high))
        length = rng.choice(sorted(entry.lengths))
        value = luhn_complete(prefix + _digits(rng, length - len(prefix) - 1))
        if not few_distinct(value[6:-1]):
            return value


def imei(rng: random.Random) -> str:
    """A Luhn-valid 15-digit IMEI-like number: a card-shaped decoy."""
    return luhn_complete("35" + _digits(rng, 12))


def iccid(rng: random.Random) -> str:
    """A Luhn-valid 19-digit SIM serial (ICCID) starting with 89: a card-shaped decoy."""
    return luhn_complete("89" + _digits(rng, 16))


PhoneStyle = Literal["e164_spaced", "e164", "intl00", "trunk_spaced", "trunk", "bare", "parens"]

_MOBILE_3 = sorted(prefix for prefix in MOBILE_PREFIXES if len(prefix) == 3)
_AREA_CODES = sorted(GEOGRAPHIC_AREA_CODES)


def _national(rng: random.Random, prefixes: list[str]) -> str:
    while True:
        subscriber = _digits(rng, 7)
        if not few_distinct(subscriber):
            return rng.choice(prefixes) + subscriber


def mobile(rng: random.Random) -> str:
    """A 10-digit national mobile number in an allocated block, not a placeholder."""
    return _national(rng, _MOBILE_3)


def landline(rng: random.Random) -> str:
    """A 10-digit national landline number with a real area code, not a placeholder."""
    return _national(rng, _AREA_CODES)


def format_phone(nsn: str, style: PhoneStyle) -> str:
    """``nsn`` (10 digits) written the way people write phone numbers."""
    spaced = f"{nsn[:3]} {nsn[3:6]} {nsn[6:8]} {nsn[8:]}"
    match style:
        case "e164_spaced":
            return f"+90 {spaced}"
        case "e164":
            return f"+90{nsn}"
        case "intl00":
            return f"0090 {spaced}"
        case "trunk_spaced":
            return f"0{spaced}"
        case "trunk":
            return f"0{nsn}"
        case "bare":
            return nsn
        case "parens":
            return f"(0{nsn[:3]}) {nsn[3:6]}-{nsn[6:8]}-{nsn[8:]}"


_LETTERS = "abcdefghijklmnopqrstuvwxyz"


def email(rng: random.Random) -> str:
    """A plausible address on a made-up domain under a common Turkish suffix."""
    local = "".join(rng.choice(_LETTERS) for _ in range(rng.randint(5, 12)))
    if rng.random() < 0.5:
        cut = rng.randint(1, len(local) - 1)
        local = f"{local[:cut]}.{local[cut:]}"
    label = "".join(rng.choice(_LETTERS) for _ in range(rng.randint(6, 10)))
    return f"{local}@{label}.{rng.choice(['com', 'net', 'com.tr', 'org.tr'])}"


_UPPER_LETTERS = _LETTERS.upper()
_PLATE_SHAPES = ((1, 4), (1, 5), (2, 3), (2, 4), (3, 2), (3, 3))  # (letters, digits)


def plate(rng: random.Random) -> str:
    """A well-formed plate: city code 01–81, then one of the six letter/digit groups."""
    letters, digits = rng.choice(_PLATE_SHAPES)
    return (
        f"{rng.randint(1, 81):02d}"
        + "".join(rng.choice(_UPPER_LETTERS) for _ in range(letters))
        + _digits(rng, digits)
    )


def format_plate(value: str, sep: str = " ") -> str:
    """``value`` as city code, letters and digits joined by ``sep`` ("34 ABC 123")."""
    letters = "".join(char for char in value[2:] if char.isalpha())
    return sep.join((value[:2], letters, value[2 + len(letters) :]))
