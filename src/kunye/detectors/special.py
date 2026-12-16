"""Field names that point at special-category personal data (KVKK art. 6).

Nothing here looks at values: a name is a pointer, never proof (design
``2026-12-15-special-category-hints``). Names are folded as in §7.2, and the ordinary
contrary hints (order numbers, codes) veto a match. Gender, nationality and marital
status are not special categories and are not listed.
"""

from __future__ import annotations

from kunye.detectors.hints import is_contrary, name_matches, tokens
from kunye.kvkk import VerbisCategory as C

# Folded hints per category. A hint of five letters or more also matches inside a joined
# name ("sendikauyeligi"), except those in _WHOLE_WORD, which must stand alone as a token
# ("hasta" would read "hastane" and "din" would read "dinlenme").
_HINTS: dict[C, tuple[str, ...]] = {
    C.IRK_VE_ETNIK_KOKEN: ("irk", "etnik", "etnik koken", "ethnicity", "race"),
    C.SIYASI_DUSUNCE: ("siyasi", "siyasi gorus", "parti uyeligi", "political"),
    C.FELSEFI_INANC_DIN_MEZHEP_VE_DIGER_INANCLAR: (
        "din",
        "dini",
        "mezhep",
        "inanc",
        "felsefi inanc",
        "religion",
        "faith",
        "philosophical",
    ),
    C.KILIK_VE_KIYAFET: ("kilik kiyafet", "dress code"),
    C.DERNEK_UYELIGI: ("dernek", "dernek uyeligi"),
    C.VAKIF_UYELIGI: ("vakif", "vakif uyeligi"),
    C.SENDIKA_UYELIGI: ("sendika", "union membership", "trade union"),
    C.SAGLIK_BILGILERI: (
        "saglik",
        "hastalik",
        "hastalig",
        "hasta",
        "teshis",
        "tani",
        "ilac",
        "kan grubu",
        "engelli",
        "engellilik",
        "ameliyat",
        "alerji",
        "health",
        "diagnosis",
        "disease",
        "medication",
        "blood type",
        "disability",
    ),
    C.CINSEL_HAYAT: ("cinsel", "cinsiyet kimligi", "sexual"),
    C.CEZA_MAHKUMIYETI_VE_GUVENLIK_TEDBIRLERI: (
        "sabika",
        "mahkumiyet",
        "adli sicil",
        "criminal record",
        "conviction",
    ),
    C.BIYOMETRIK_VERI: (
        "biyometrik",
        "parmak izi",
        "yuz tanima",
        "iris",
        "fingerprint",
        "biometric",
        "faceid",
    ),
    C.GENETIK_VERI: ("genetik", "dna", "genetic"),
}
_WHOLE_WORD = frozenset({"hasta", "dernek", "vakif", "etnik", "iris", "inanc", "dini"})


def _matches(name: str, hint: str) -> bool:
    if hint in _WHOLE_WORD:
        return hint in tokens(name)
    return name_matches(name, (hint,))


def special_categories(name: str) -> tuple[C, ...]:
    """The special categories a field name points at, in the order of
    :class:`~kunye.kvkk.VerbisCategory`; empty when none, or when the name reads like a
    code (an order or stock number)."""
    if not tokens(name) or is_contrary(name):
        return ()
    return tuple(
        category for category in C if any(_matches(name, hint) for hint in _HINTS.get(category, ()))
    )
