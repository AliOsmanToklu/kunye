"""The labelled benchmark corpus of design §7.5.

Columns of generated values with the data types they truly hold, and free-text notes
with the values embedded in them. Everything is built in memory from a seed and is
never written or printed: identity numbers and IBANs here are check-digit valid. The
``repr()`` of a column or a note shows no value.

Shares are exact: a column of 20 rows with 15 % empty values has exactly 3, placed by
shuffling a list of the right length, never by drawing each row at random.
"""

from __future__ import annotations

import random
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from kunye import synthetic
from kunye.detectors import DETECTORS, DataType, get, whole_value
from kunye.detectors._text import normalize

POSITIVE, DECOY, FREE_TEXT = "positive", "decoy", "free_text"
SIZES = (20, 1000)
NOTES_PER_COLUMN = 30

# (empty share, malformed share) per noise level.
_NOISE = ((0.0, 0.0), (0.15, 0.10), (0.40, 0.20))
# The types a detector finds; DataType.SPECIAL has no values to generate.
_DETECTED = tuple(detector.id for detector in DETECTORS)

_HINT_NAMES = {
    DataType.TCKN: "tc_kimlik_no",
    DataType.IBAN: "iban",
    DataType.PHONE: "telefon",
    DataType.EMAIL: "eposta",
    DataType.PLATE: "plaka",
    DataType.CARD: "kart_no",
}
_CONTEXT = {
    DataType.TCKN: "T.C. kimlik no:",
    DataType.IBAN: "IBAN:",
    DataType.PHONE: "cep tel:",
    DataType.EMAIL: "e-posta:",
    DataType.PLATE: "plaka:",
    DataType.CARD: "kredi kartı:",
}
_STYLES: tuple[synthetic.PhoneStyle, ...] = (
    "e164_spaced",
    "e164",
    "intl00",
    "trunk_spaced",
    "trunk",
    "bare",
    "parens",
)
_ISSUERS = ("visa", "mastercard", "troy", "amex")


@dataclass(frozen=True, slots=True)
class LabelledColumn:
    name: str
    values: tuple[str | None, ...] = field(repr=False)
    truth: frozenset[DataType]
    group: str  # POSITIVE, DECOY or FREE_TEXT


@dataclass(frozen=True, slots=True)
class LabelledNote:
    text: str = field(repr=False)
    # (type, canonical value as the detector reports it) for each embedded value
    embedded: tuple[tuple[DataType, str], ...] = field(repr=False)


def _digits(rng: random.Random, count: int) -> str:
    return "".join(rng.choice("0123456789") for _ in range(count))


def _halves(rng: random.Random, count: int) -> list[bool]:
    """``count`` flags, exactly half of them (rounded down) True, in random order."""
    flags = [index < count // 2 for index in range(count)]
    rng.shuffle(flags)
    return flags


def _group(value: str, sizes: tuple[int, ...]) -> str:
    parts, start = [], 0
    for size in sizes:
        parts.append(value[start : start + size])
        start += size
    return " ".join(part for part in parts if part)


def _card(rng: random.Random, grouped: bool) -> str:
    issuer = rng.choice(_ISSUERS)
    value = synthetic.card(rng, issuer)
    if issuer == "amex" and grouped:
        return _group(value, (4, 6, 5))
    # A 13-digit Visa has no printed grouping: it stays plain.
    if grouped and len(value) != 13:
        return _group(value, (4,) * 5)
    return value


def _valid_values(rng: random.Random, data_type: DataType, count: int) -> list[str]:
    match data_type:
        case DataType.TCKN:
            ykn = [index < round(count * 0.05) for index in range(count)]
            rng.shuffle(ykn)
            return [synthetic.tckn(rng, ykn=flag) for flag in ykn]
        case DataType.IBAN:
            return [
                synthetic.format_iban(value) if spaced else value
                for spaced, value in ((flag, synthetic.iban(rng)) for flag in _halves(rng, count))
            ]
        case DataType.PHONE:
            return [
                synthetic.format_phone(
                    synthetic.mobile(rng) if mobile else synthetic.landline(rng),
                    rng.choice(_STYLES),
                )
                for mobile in _halves(rng, count)
            ]
        case DataType.EMAIL:
            return [synthetic.email(rng) for _ in range(count)]
        case DataType.PLATE:
            return [synthetic.format_plate(synthetic.plate(rng)) for _ in range(count)]
        case DataType.CARD:
            return [_card(rng, grouped) for grouped in _halves(rng, count)]
        case DataType.SPECIAL:  # a field name, there are no values to make
            raise ValueError(data_type.value)


def _near_miss(rng: random.Random, data_type: DataType, value: str) -> str:
    """A malformed value that is still a candidate of its type."""
    match data_type:
        case DataType.TCKN | DataType.IBAN | DataType.CARD:
            return synthetic.mutate_digit(rng, value)
        case DataType.PHONE:
            return synthetic.format_phone("599" + _digits(rng, 7), rng.choice(_STYLES))
        case DataType.PLATE:
            return "00" + value[2:]
        case DataType.EMAIL:
            return value.replace("@", "", 1)
        case DataType.SPECIAL:
            raise ValueError(data_type.value)


def _broken(data_type: DataType, value: str) -> str:
    """A malformed value that is no candidate of its type."""
    match data_type:
        case DataType.PLATE:
            return "".join(char for char in value if not char.isalpha())
        case DataType.EMAIL:
            return value.replace("@", "", 1)
        case _:
            middle = len(value) // 2
            return value[:middle] + "X" + value[middle + 1 :]


def _positive(
    rng: random.Random, data_type: DataType, name: str, noise: tuple[float, float], size: int
) -> LabelledColumn:
    empty = round(size * noise[0])
    malformed = round(size * noise[1])
    valid = _valid_values(rng, data_type, size - empty)
    near = malformed // 2
    values: list[str | None] = [
        *valid[malformed:],
        *(_near_miss(rng, data_type, value) for value in valid[:near]),
        *(_broken(data_type, value) for value in valid[near:malformed]),
    ]
    values += [None] * empty
    rng.shuffle(values)
    return LabelledColumn(name, tuple(values), frozenset({data_type}), POSITIVE)


def _positives(rng: random.Random) -> list[LabelledColumn]:
    columns: list[LabelledColumn] = []
    for data_type in _DETECTED:
        for naming in ("hint", "neutral", "contrary"):
            for noise in _NOISE:
                for size in SIZES:
                    index = len(columns)
                    name = {
                        "hint": _HINT_NAMES[data_type],
                        "neutral": f"alan_{index}",
                        "contrary": f"ref_{index}",
                    }[naming]
                    columns.append(_positive(rng, data_type, name, noise, size))
    return columns


def _amount(rng: random.Random) -> str:
    whole = f"{rng.randint(0, 999_999):,}".replace(",", ".")
    return f"{whole},{rng.randint(0, 99):02d}"


_Make = Callable[[random.Random], str]

# (natural name, value maker, whether the kind also comes under a neutral name)
_DECOYS: tuple[tuple[str, _Make, bool], ...] = (
    ("siparis_no", lambda rng: str(rng.randint(1, 9)) + _digits(rng, 10), True),
    ("tc_no", lambda rng: str(rng.randint(1, 9)) + _digits(rng, 10), False),
    ("hesap_kodu", lambda rng: "TR" + _digits(rng, 24), True),
    ("takip_no", lambda rng: _digits(rng, 16), True),
    ("musteri_kodu", lambda rng: "5" + _digits(rng, 9), True),
    ("urun_kodu", lambda rng: "PRD-" + _digits(rng, 5), True),
    ("imei", synthetic.imei, True),
    ("iccid", synthetic.iccid, True),
    ("zaman", lambda rng: str(rng.randint(1_600_000_000_000, 1_800_000_000_000)), True),
    ("uuid", lambda rng: str(uuid.UUID(int=rng.getrandbits(128), version=4)), True),
    ("tutar", _amount, True),
    ("posta_kodu", lambda rng: f"{rng.randint(1000, 81999):05d}", True),
    (
        "eposta",
        lambda rng: f"{_digits(rng, 3)}kisi@example.{rng.choice(['com', 'net', 'org'])}",
        False,
    ),
    ("tc", lambda rng: synthetic.complete_tckn(str(rng.randint(1, 9)) * 9), False),
)


def _decoys(rng: random.Random, start: int) -> list[LabelledColumn]:
    columns: list[LabelledColumn] = []
    for natural, make, neutral in _DECOYS:
        names = [natural, f"alan_{start + len(columns)}"] if neutral else [natural]
        for name in names:
            for size in SIZES:
                values = tuple(make(rng) for _ in range(size))
                columns.append(LabelledColumn(name, values, frozenset(), DECOY))
    return columns


def _canonical(data_type: DataType, value: str) -> str:
    whole = whole_value(get(data_type), normalize(value))
    if whole is None:  # pragma: no cover - every generated value is a whole candidate
        raise ValueError(data_type.value)
    return whole.value


_NOTE_DECOYS: tuple[Callable[[random.Random], str], ...] = (
    lambda rng: f"Sipariş no {rng.randint(1, 9)}{_digits(rng, 10)} kargoya verildi.",
    lambda rng: f"Kargo takip numarası {_digits(rng, 16)}.",
    lambda rng: f"Sipariş numarası 5{_digits(rng, 9)} için fatura kesildi.",
)


def _notes(rng: random.Random) -> list[list[LabelledNote]]:
    """The notes of each free-text column, in column order."""
    columns: list[list[LabelledNote]] = []
    for with_context in (True, False):
        for data_type in _DETECTED:
            notes = []
            for value in _valid_values(rng, data_type, NOTES_PER_COLUMN):
                if with_context:
                    text = f"Müşteri bilgisi {_CONTEXT[data_type]} {value} olarak girildi."
                else:
                    text = f"Kayıt {value} güncellendi."
                notes.append(LabelledNote(text, ((data_type, _canonical(data_type, value)),)))
            columns.append(notes)
    for make in _NOTE_DECOYS:
        columns.append([LabelledNote(make(rng), ()) for _ in range(NOTES_PER_COLUMN)])
    return columns


def _free_text_columns(notes: list[list[LabelledNote]]) -> list[LabelledColumn]:
    columns = []
    for column in notes:
        truth = frozenset(data_type for note in column for data_type, _ in note.embedded)
        columns.append(
            LabelledColumn("notlar", tuple(note.text for note in column), truth, FREE_TEXT)
        )
    return columns


def benchmark_columns(seed: int = 2026) -> list[LabelledColumn]:
    """Positive, decoy and free-text columns, the same for the same seed."""
    rng = random.Random(seed)
    positives = _positives(rng)
    decoys = _decoys(rng, len(positives))
    notes = _notes(random.Random(seed + 1))
    return positives + decoys + _free_text_columns(notes)


def benchmark_notes(seed: int = 2026) -> list[LabelledNote]:
    """The free-text columns' notes with the values embedded in each."""
    return [note for column in _notes(random.Random(seed + 1)) for note in column]
