"""Deciding per field whether it holds personal data (design §7).

A :class:`FieldAccumulator` streams a field's sampled values through the six detectors
and keeps only counters, keyed digests and masked samples: no raw value outlives
:meth:`FieldAccumulator.add`. Both views are counted for every value, the structured one
(values that are one candidate as a whole, §7.3) and the free-text one (every candidate
inside a value, judged with its surroundings, §7.4); the field's mode picks which rule
set decides at the end.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from hashlib import blake2b
from types import MappingProxyType

from kunye.detectors import DETECTORS, Candidate, DataType, Detector, Strength, Validity
from kunye.detectors._base import spans_whole
from kunye.detectors._text import normalize
from kunye.detectors.hints import CONTRARY_CONTEXT, context_near, is_free_text_name
from kunye.models import FieldMode
from kunye.sources import FieldRef

# Values that mean "empty", compared after strip().casefold().
NULL_MARKERS = frozenset({"null", "-", "n/a"})
CONTEXT_WINDOW = 40  # characters on each side of a free-text candidate (§7.4)
FREE_TEXT_SHARE = 0.30  # share of prose values, or of values containing a candidate
PROSE_MIN_LENGTH = 30  # average length of the prose values
MAX_SAMPLES = 3  # masked samples per list


class TextVerdict(enum.StrEnum):
    CONFIRMED = "confirmed"
    PROBABLE = "probable"
    IGNORED = "ignored"


@dataclass(slots=True)
class TypeStats:
    """What a field's values showed for one data type. No raw value is kept: digests are
    keyed with the scan's key and samples are masked."""

    # Structured view: values that are one candidate as a whole.
    candidates: int = 0
    valid: int = 0
    placeholders: int = 0
    service_numbers: int = 0
    formatted: int = 0  # valid phones written with a +90/0 prefix or separators
    # Free-text view: every candidate inside a value.
    text_candidates: int = 0
    text_valid: int = 0
    confirmed: int = 0
    probable: int = 0
    ignored: int = 0
    text_values: int = 0  # values with at least one confirmed or probable candidate
    distinct: set[bytes] = field(default_factory=set)  # digests of valid whole values
    samples: list[str] = field(default_factory=list)  # masked valid whole values
    text_samples: list[str] = field(default_factory=list)  # masked confirmed/probable ones


def _verdict(detector: Detector, text: str, candidate: Candidate) -> TextVerdict:
    """How a valid candidate counts in free text, from its surroundings (§7.4)."""
    if detector.id is DataType.EMAIL:
        return TextVerdict.CONFIRMED
    start, end = candidate.start, candidate.end
    if context_near(text, start, end, detector.context_words, CONTEXT_WINDOW):
        return TextVerdict.CONFIRMED
    if context_near(text, start, end, CONTRARY_CONTEXT, CONTEXT_WINDOW):
        return TextVerdict.IGNORED
    if detector.strength is Strength.CHECKSUM:
        return TextVerdict.PROBABLE
    if detector.id is DataType.PHONE and candidate.formatted:
        return TextVerdict.PROBABLE
    return TextVerdict.IGNORED


def judge(detector: Detector, text: str, candidate: Candidate) -> TextVerdict | None:
    """The free-text verdict on ``candidate`` found in the normalised ``text``; None
    unless it validates."""
    if detector.validate(candidate.value) is not Validity.VALID:
        return None
    return _verdict(detector, text, candidate)


class FieldAccumulator:
    __slots__ = (
        "_collect",
        "_contains",
        "_distinct_cap",
        "_key",
        "_non_empty",
        "_prose",
        "_prose_chars",
        "_stats",
        "field",
    )

    def __init__(
        self, field: FieldRef, *, key: bytes, distinct_cap: int, collect_samples: bool
    ) -> None:
        self.field = field
        self._key = key
        self._distinct_cap = distinct_cap
        self._collect = collect_samples
        self._non_empty = 0
        self._stats = {detector.id: TypeStats() for detector in DETECTORS}
        # Mode inputs, over values that are not one candidate as a whole.
        self._prose = 0  # values with whitespace inside
        self._prose_chars = 0
        self._contains = 0  # values that contain a candidate

    @property
    def non_empty(self) -> int:
        return self._non_empty

    @property
    def stats(self) -> Mapping[DataType, TypeStats]:
        return MappingProxyType(self._stats)

    def add(self, value: str | None) -> None:
        if value is None:
            return
        text = normalize(value)
        stripped = text.strip()
        if not stripped or stripped.casefold() in NULL_MARKERS:
            return
        self._non_empty += 1
        whole_somewhere = contains = False
        for detector in DETECTORS:
            found = list(detector.find(text))
            if not found:
                continue
            stats = self._stats[detector.id]
            whole = spans_whole(found, text)
            if whole is None:
                contains = True
            else:
                whole_somewhere = True
                self._add_whole(detector, stats, whole)
            self._add_found(detector, stats, text, found)
        # A value that is one candidate as a whole is data, not prose, even when it is
        # long and spaced (an IBAN in groups of four).
        if not whole_somewhere:
            self._contains += contains
            if len(stripped.split()) > 1:
                self._prose += 1
                self._prose_chars += len(stripped)

    def _add_whole(self, detector: Detector, stats: TypeStats, whole: Candidate) -> None:
        stats.candidates += 1
        validity = detector.validate(whole.value)
        if validity is Validity.PLACEHOLDER:
            stats.placeholders += 1
        elif validity is Validity.SERVICE:
            stats.service_numbers += 1
        elif validity is Validity.VALID:
            stats.valid += 1
            if detector.id is DataType.PHONE and whole.formatted:
                stats.formatted += 1
            if len(stats.distinct) < self._distinct_cap:
                stats.distinct.add(
                    blake2b(whole.value.encode(), digest_size=8, key=self._key).digest()
                )
            self._sample(stats.samples, detector, whole.value)

    def _add_found(
        self, detector: Detector, stats: TypeStats, text: str, found: Sequence[Candidate]
    ) -> None:
        counted = False
        for candidate in found:
            stats.text_candidates += 1
            verdict = judge(detector, text, candidate)
            if verdict is None:
                continue
            stats.text_valid += 1
            if verdict is TextVerdict.IGNORED:
                stats.ignored += 1
                continue
            if verdict is TextVerdict.CONFIRMED:
                stats.confirmed += 1
            else:
                stats.probable += 1
            counted = True
            self._sample(stats.text_samples, detector, candidate.value)
        stats.text_values += counted

    def _sample(self, samples: list[str], detector: Detector, value: str) -> None:
        """Keep the masked ``value`` while the list has room and does not show it yet."""
        if self._collect and len(samples) < MAX_SAMPLES:
            masked = detector.mask(value)
            if masked not in samples:
                samples.append(masked)

    def mode(self) -> FieldMode:
        if self.field.free_text or is_free_text_name(self.field.hint):
            return FieldMode.FREE_TEXT
        if self._non_empty:
            prose_share = self._prose / self._non_empty
            if prose_share >= FREE_TEXT_SHARE and (
                self._prose_chars / self._prose >= PROSE_MIN_LENGTH
            ):
                return FieldMode.FREE_TEXT
            if self._contains / self._non_empty >= FREE_TEXT_SHARE:
                return FieldMode.FREE_TEXT
        return FieldMode.STRUCTURED
