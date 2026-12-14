"""User-facing text.

Every Turkish string the user can see lives in ``locale/tr.json`` under a stable key
(``cli.version_help``, ``category.kimlik``, ...), so the code holds no Turkish prose and
adding English later means adding ``en.json``. Parameters are named (``{field}``); an
entry may be ``{"one": ..., "other": ...}`` for count-dependent wording, chosen by the
``n`` parameter.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import cache
from importlib import resources

CatalogEntry = str | Mapping[str, str]


@cache
def catalog() -> Mapping[str, CatalogEntry]:
    text = resources.files("kunye").joinpath("locale/tr.json").read_text(encoding="utf-8")
    data: dict[str, CatalogEntry] = json.loads(text)
    return data


def t(key: str, /, **params: object) -> str:
    """The message ``key`` with ``params`` filled in. An unknown key raises ``KeyError``."""
    entry = catalog()[key]
    if not isinstance(entry, str):
        entry = entry["one" if params.get("n") == 1 else "other"]
    return entry.format(**params) if params else entry


def number(n: int) -> str:
    """``n`` with Turkish thousands separators: 41230 → "41.230"."""
    return f"{n:,}".replace(",", ".")


def percent(value: int) -> str:
    """A whole percentage the Turkish way, the sign first: 98 → "%98"."""
    return f"%{value}"
