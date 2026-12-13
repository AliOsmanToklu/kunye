"""Synthetic personal data for tests, benchmarks and the sample script.

Every value here is generated at run time from a seeded ``random.Random``. Check-digit
valid identity numbers and IBANs may belong to real people, so none is ever written
into the repository: tests generate them, and the sample folder the script fills is
git-ignored. Nothing here is cryptographic; that is not its purpose.
"""

from __future__ import annotations

import random

from kunye.detectors import tckn as _tckn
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
        bank = "".join(rng.choice("0123456789") for _ in range(5))
        account = "".join(rng.choice("0123456789") for _ in range(16))
        if few_distinct(account):
            continue
        bban = bank + "0" + account
        return f"TR{98 - int(bban + '292700') % 97:02d}{bban}"


def format_iban(value: str) -> str:
    """``value`` in groups of four, the way banks print it."""
    return " ".join(value[start : start + 4] for start in range(0, len(value), 4))
