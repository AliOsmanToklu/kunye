"""Making attacker-controlled names safe to print (design §8.2 T6)."""

from __future__ import annotations

import re

# C0 controls and DEL, C1 controls, and the bidi embeddings, overrides and isolates that
# can make a name read differently from what it is ("Trojan Source").
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f‪-‮⁦-⁩]")


def display(text: str) -> str:
    """``text`` with every control or bidi control character replaced by U+FFFD."""
    return _UNSAFE.sub("�", text)
