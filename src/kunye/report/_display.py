"""Making attacker-controlled names safe to print (design §8.2 T6)."""

from __future__ import annotations

import re

# C0 controls and DEL, C1 controls, the bidi embeddings, overrides and isolates and the
# LRM, RLM and ALM marks that can make a name read differently from what it is ("Trojan
# Source"), the line and paragraph separators some editors break lines at (a forged
# report line), lone surrogates, which cannot be written as UTF-8, and U+FFFE and U+FFFF,
# which XML refuses (they would corrupt a workbook).
_UNSAFE = re.compile(
    "[\\x00-\\x1f\\x7f-\\x9f\\u061c\\u200e\\u200f\\u2028\\u2029\\u202a-\\u202e\\u2066-\\u2069"
    "\\ud800-\\udfff\\ufffe\\uffff]"
)


def display(text: str) -> str:
    """``text`` with every control, bidi control, line separator, lone surrogate or
    XML non-character replaced by U+FFFD."""
    return _UNSAFE.sub("\ufffd", text)


# What a spreadsheet may read as the start of a formula, half and full width. A leading tab
# or carriage return is one too; display() has already replaced those.
_FORMULA_STARTS = ("=", "+", "-", "@", "＝", "＋", "－", "＠")


def defuse(text: str) -> str:
    """``text`` as a CSV cell no spreadsheet runs as a formula (design §8.2 T6)."""
    return "'" + text if text.startswith(_FORMULA_STARTS) else text
