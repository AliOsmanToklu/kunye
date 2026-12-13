"""Field-name hints and context words (design §7.2, §7.4).

Names and text are compared after folding: Turkish letters become their ASCII base
letter and everything is case-folded, so "MÜŞTERİ_TELEFONU", "musteriTelefonu" and
"müşteri telefonu" look alike.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_TURKISH = str.maketrans("çÇğĞıIİöÖşŞüÜ", "ccggiiioossuu")
_SEPARATORS = re.compile(r"[\W_]+")
# Single letters joined by dots ("T.C.", "T.C"): one word once the dots go.
_ABBREVIATION = re.compile(r"(?<![^\W_])[^\W\d_](?:\.[^\W\d_])+(?![^\W_])")
_MIN_SUBSTRING_LETTERS = 5
# Context words this short must stand alone: "tc" is not the start of "TCDD", nor "tel"
# of "televizyon". Longer words stay left-anchored so that suffixes match ("telefonu").
_MAX_SHORT_WORD = 3
_LEADING_PART = re.compile(r"^[^\W_]+")
_TRAILING_PART = re.compile(r"[^\W_]+$")


def fold(text: str) -> str:
    # NFC first: a name typed on macOS arrives decomposed ("u" + combining diaeresis).
    return unicodedata.normalize("NFC", text).translate(_TURKISH).casefold()


def _split_case_and_digits(chunk: str) -> list[str]:
    """Split "TCKimlikNo" → TC, Kimlik, No; "cepTel" → cep, Tel; "TELEFON2" → TELEFON, 2."""
    parts: list[str] = []
    start = 0
    for index in range(1, len(chunk)):
        previous, current = chunk[index - 1], chunk[index]
        following = chunk[index + 1 : index + 2]
        if (
            previous.isdigit() != current.isdigit()
            or (previous.islower() and current.isupper())
            or (previous.isupper() and current.isupper() and following.islower())
        ):
            parts.append(chunk[start:index])
            start = index
    parts.append(chunk[start:])
    return parts


def tokens(name: str) -> tuple[str, ...]:
    """The words of a field name, folded."""
    name = unicodedata.normalize("NFC", name)
    name = _ABBREVIATION.sub(lambda match: match.group().replace(".", ""), name)
    return tuple(
        fold(part)
        for chunk in _SEPARATORS.split(name)
        if chunk
        for part in _split_case_and_digits(chunk)
    )


def name_matches(name: str, hints: Iterable[str]) -> bool:
    """True when a hint's words appear as consecutive tokens of ``name``, or when a hint
    of at least five letters appears anywhere in the joined name ("musteritelefon")."""
    words = tokens(name)
    joined = "".join(words)
    for hint in hints:
        parts = tuple(hint.split())
        size = len(parts)
        if any(words[index : index + size] == parts for index in range(len(words) - size + 1)):
            return True
        letters = "".join(parts)
        if len(letters) >= _MIN_SUBSTRING_LETTERS and letters in joined:
            return True
    return False


CONTRARY_HINTS: tuple[str, ...] = (
    "siparis",
    "order",
    "fatura",
    "invoice",
    "ref",
    "referans",
    "takip",
    "tracking",
    "kargo",
    "barkod",
    "barcode",
    "sku",
    "stok",
    "urun",
    "product",
    "seri",
    "serial",
    "imei",
    "iccid",
    "hash",
    "uuid",
    "guid",
    "token",
)

FREE_TEXT_HINTS: tuple[str, ...] = (
    "not",
    "notlar",
    "aciklama",
    "yorum",
    "mesaj",
    "icerik",
    "metin",
    "comment",
    "description",
    "note",
    "notes",
    "remarks",
    "body",
    "text",
)

CONTRARY_CONTEXT: tuple[str, ...] = (
    "siparis",
    "fatura",
    "order",
    "ref",
    "takip",
    "kargo",
    "barkod",
    "seri no",
    "imei",
)


def is_contrary(name: str) -> bool:
    """True when the field name says its values are codes, not personal data."""
    return name_matches(name, CONTRARY_HINTS)


def is_free_text_name(name: str) -> bool:
    return name_matches(name, FREE_TEXT_HINTS)


def context_near(text: str, start: int, end: int, words: Iterable[str], window: int = 40) -> bool:
    """True when one of ``words`` starts within ``window`` characters before or after
    ``text[start:end]``. Only the left edge of a word is anchored, so Turkish suffixes
    still match ("telefonu", "kartı"); words of up to three letters must end there too.
    Dots are dropped so "T.C." reads as "tc". A word cut by the window's edge is not a
    word: "Otel" cut to "tel" must not count."""
    left = max(0, start - window)
    before = text[left:start]
    if left > 0 and text[left - 1].isalnum():
        before = _LEADING_PART.sub("", before)
    right = end + window
    after = text[end:right]
    if right < len(text) and text[right].isalnum():
        after = _TRAILING_PART.sub("", after)
    around = fold(before + " " + after).replace(".", "")
    for word in words:
        pattern = rf"(?<![a-z0-9]){re.escape(word)}"
        if len(word) <= _MAX_SHORT_WORD:
            pattern += r"(?![a-z0-9])"
        if re.search(pattern, around):
            return True
    return False
