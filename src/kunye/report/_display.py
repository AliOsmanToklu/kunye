"""Making attacker-controlled names safe to print (design §8.2 T6)."""

from __future__ import annotations

import re

# C0 controls and DEL, C1 controls, the bidi embeddings, overrides and isolates and the
# LRM, RLM and ALM marks that can make a name read differently from what it is ("Trojan
# Source"), the line and paragraph separators some editors break lines at (a forged
# report line), and lone surrogates, which cannot be written as UTF-8.
_UNSAFE = re.compile(
    "[\\x00-\\x1f\\x7f-\\x9f\\u061c\\u200e\\u200f\\u2028\\u2029\\u202a-\\u202e\\u2066-\\u2069"
    "\\ud800-\\udfff]"
)


def display(text: str) -> str:
    """``text`` with every control, bidi control, line separator or lone surrogate
    replaced by U+FFFD."""
    return _UNSAFE.sub("\ufffd", text)
