"""Text normalisation shared by every detector."""

from __future__ import annotations

import unicodedata

_DASHES = "‐‑‒–—―−﹘﹣－"

# Unicode category Zs other than the ASCII space. NFKC already maps all but U+1680 to
# " "; they are listed anyway so the table does not lean on that. The test suite checks
# the list against the running interpreter's Unicode tables.
_SPACES = (
    "\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u202f\u205f\u3000"
)
_TRANSLATE = str.maketrans(dict.fromkeys(_DASHES, "-") | dict.fromkeys(_SPACES, " "))


def normalize(text: str) -> str:
    """NFKC, with every dash variant turned into "-" and every Unicode space separator
    (no-break space included) into " ". Full-width digits become ASCII under NFKC;
    other scripts' digits (Arabic-Indic, ...) stay as they are, and the detectors'
    ``[0-9]`` patterns then ignore them. Idempotent."""
    return unicodedata.normalize("NFKC", text).translate(_TRANSLATE)


def few_distinct(digits: str, limit: int = 2) -> bool:
    """True when ``digits`` uses at most ``limit`` different characters: "11111111110"
    passes a checksum but is a placeholder, not an identity number."""
    return len(set(digits)) <= limit
