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
from kunye.detectors.hints import (
    CONTRARY_CONTEXT,
    context_near,
    is_contrary,
    is_free_text_name,
    name_matches,
)
from kunye.detectors.special import special_categories
from kunye.models import Confidence, Detection, FieldMode, FieldResult, Reason, ReasonCode
from kunye.sources import FieldRef

# Values that mean "empty", compared after strip().casefold().
NULL_MARKERS = frozenset({"null", "-", "n/a"})
CONTEXT_WINDOW = 40  # characters on each side of a free-text candidate (§7.4)
FREE_TEXT_SHARE = 0.30  # share of prose values, or of values containing a candidate
PROSE_MIN_LENGTH = 30  # average length of the prose values
# A field that is free text by its source (a text file's lines) is judged as a column
# when at least this share of its values are each one candidate: a list saved as .txt.
VALUE_LIST_SHARE = 0.50
MAX_SAMPLES = 3  # masked samples per list

# The rule table of design §7.3 and §7.4. v = valid / candidates, r = valid / non_empty,
# d = distinct valid / valid. Changed only together with the design document.
MIN_VALID = 5
HIGH_VALIDITY = 0.90
MEDIUM_VALIDITY = 0.50
MIN_RATIO = 0.50
HINT_MIN_VALIDITY = 0.30
MIXED_MIN_VALID = 3
MIXED_FACTOR = 10
EMAIL_MEDIUM_RATIO = 0.20
PHONE_FORMATTED_SHARE = 0.50
PHONE_MEDIUM_VALIDITY = 0.80
PLATE_HIGH_VALIDITY = 0.80
PLATE_MEDIUM_VALIDITY = 0.80  # measured: 0.90 missed plate columns 40 % empty (§7.5)
PLATE_MIN_DIVERSITY = 0.50
LOW_DIVERSITY = 0.20
LOW_DIVERSITY_MIN_VALID = 20
TEXT_MIN_CONFIRMED = 3
TEXT_MIN_PROBABLE = 3
TEXT_MIN_VALID_SHARE = 0.50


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


class _Via(enum.Enum):
    """Which line of the table gave a level."""

    VALUES = enum.auto()  # the values' own evidence
    MIXED = enum.auto()  # a few valid values well above the chance rate (§7.3 low)
    HINT = enum.auto()  # the field name alone


_Level = tuple[Confidence | None, _Via]
_LOWER = {Confidence.HIGH: Confidence.MEDIUM, Confidence.MEDIUM: Confidence.LOW}


def _share(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _percent(share: float) -> int:
    return round(share * 100)


def _checksum_level(detector: Detector, valid: int, v: float, r: float, hint: bool) -> _Level:
    if v >= HIGH_VALIDITY and r >= MIN_RATIO and valid >= MIN_VALID:
        return Confidence.HIGH, _Via.VALUES
    if (v >= MEDIUM_VALIDITY and valid >= MIN_VALID) or (
        hint and v >= HINT_MIN_VALIDITY and valid >= 1
    ):
        return Confidence.MEDIUM, _Via.VALUES
    if valid >= MIXED_MIN_VALID and v >= MIXED_FACTOR * (detector.chance_pass or 0.0):
        return Confidence.LOW, _Via.MIXED
    return (Confidence.LOW if hint else None), _Via.HINT


def _email_level(valid: int, v: float, r: float, hint: bool) -> _Level:
    if v >= HIGH_VALIDITY and r >= MIN_RATIO and valid >= MIN_VALID:
        return Confidence.HIGH, _Via.VALUES
    if r >= EMAIL_MEDIUM_RATIO and valid >= MIN_VALID:
        return Confidence.MEDIUM, _Via.VALUES
    if valid >= 1:
        return Confidence.LOW, _Via.VALUES
    return (Confidence.LOW if hint else None), _Via.HINT


def _phone_level(valid: int, v: float, r: float, formatted: float, hint: bool) -> _Level:
    enough = r >= MIN_RATIO and valid >= MIN_VALID
    if v >= HIGH_VALIDITY and enough and (hint or formatted >= PHONE_FORMATTED_SHARE):
        return Confidence.HIGH, _Via.VALUES
    if v >= PHONE_MEDIUM_VALIDITY and enough:
        return Confidence.MEDIUM, _Via.VALUES
    return (Confidence.LOW if hint else None), _Via.HINT


def _plate_level(valid: int, v: float, r: float, d: float, hint: bool) -> _Level:
    if hint and v >= PLATE_HIGH_VALIDITY and r >= MIN_RATIO:
        return Confidence.HIGH, _Via.VALUES
    if (
        v >= PLATE_MEDIUM_VALIDITY
        and r >= MIN_RATIO
        and valid >= MIN_VALID
        and d >= PLATE_MIN_DIVERSITY
    ):
        return Confidence.MEDIUM, _Via.VALUES
    return (Confidence.LOW if hint else None), _Via.HINT


def classify_structured(
    detector: Detector,
    stats: TypeStats,
    non_empty: int,
    *,
    hint: bool,
    contrary: bool,
    distinct_capped: bool = False,
) -> tuple[Confidence | None, tuple[Reason, ...]]:
    """The confidence that a structured field holds ``detector``'s type (§7.3), with
    the reasons in the documented order; (None, ()) below low. ``distinct_capped``: the
    distinct set reached its cap, so its share is only a lower bound and says nothing
    of low diversity."""
    valid = stats.valid
    v = _share(valid, stats.candidates)
    r = _share(valid, non_empty)
    d = 1.0 if distinct_capped else _share(len(stats.distinct), valid)
    formatted = _share(stats.formatted, valid)
    checksum = detector.strength is Strength.CHECKSUM
    if checksum:
        level, via = _checksum_level(detector, valid, v, r, hint)
    elif detector.id is DataType.EMAIL:
        level, via = _email_level(valid, v, r, hint)
    elif detector.id is DataType.PHONE:
        level, via = _phone_level(valid, v, r, formatted, hint)
    else:
        level, via = _plate_level(valid, v, r, d, hint)
    if level is None:
        return None, ()

    reasons: list[Reason] = []
    if hint:
        unvalidated = via is _Via.HINT and v < HINT_MIN_VALIDITY
        code = ReasonCode.HINT_UNVALIDATED if unvalidated else ReasonCode.NAME_HINT
        reasons.append(Reason(code, {}))
    if stats.candidates:
        code = ReasonCode.CHECKSUM_VALID if checksum else ReasonCode.STRUCTURE_VALID
        params = {"valid": valid, "candidates": stats.candidates, "percent": _percent(v)}
        reasons.append(Reason(code, params))
    if valid:
        reasons.append(Reason(ReasonCode.FILLED_SHARE, {"percent": _percent(r)}))
        if detector.id is DataType.PHONE:
            reasons.append(Reason(ReasonCode.FORMATTED_PHONES, {"percent": _percent(formatted)}))
    if via is _Via.MIXED:
        reasons.append(Reason(ReasonCode.MIXED_COLUMN, {"valid": valid}))
    if stats.placeholders:
        reasons.append(Reason(ReasonCode.PLACEHOLDERS, {"count": stats.placeholders}))
    # The adjustments lower a level by one and never remove a detection: below low the
    # reason would explain a level the report does not show. A contrary name lowers high
    # only: when at least half the values validate, a name cannot make them chance.
    if contrary and level is Confidence.HIGH:
        level = Confidence.MEDIUM
        reasons.append(Reason(ReasonCode.CONTRARY_NAME, {}))
    if not hint and d < LOW_DIVERSITY and valid >= LOW_DIVERSITY_MIN_VALID and level in _LOWER:
        level = _LOWER[level]
        reasons.append(Reason(ReasonCode.LOW_DIVERSITY, {"percent": _percent(d)}))
    return level, tuple(reasons)


def classify_free_text(
    detector: Detector, stats: TypeStats
) -> tuple[Confidence | None, tuple[Reason, ...]]:
    """The confidence that a free-text field holds ``detector``'s type (§7.4). The rule
    is the same for every type: the verdicts already weighed each candidate."""
    del detector  # one rule for every type; kept for symmetry with classify_structured
    share = _share(stats.text_valid, stats.text_candidates)
    if stats.confirmed >= TEXT_MIN_CONFIRMED:
        level = Confidence.HIGH
    elif stats.confirmed >= 1 or (
        stats.probable >= TEXT_MIN_PROBABLE and share >= TEXT_MIN_VALID_SHARE
    ):
        level = Confidence.MEDIUM
    elif stats.probable >= 1:
        level = Confidence.LOW
    else:
        return None, ()
    reasons: list[Reason] = []
    if stats.confirmed:
        reasons.append(Reason(ReasonCode.TEXT_CONFIRMED, {"count": stats.confirmed}))
    if stats.probable:
        reasons.append(Reason(ReasonCode.TEXT_PROBABLE, {"count": stats.probable}))
        reasons.append(Reason(ReasonCode.TEXT_VALID_SHARE, {"percent": _percent(share)}))
    return level, tuple(reasons)


def _round(share: float) -> float:
    return round(share, 4)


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
        "_whole",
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
        self._whole = 0  # values that are one candidate as a whole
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
        self._whole += whole_somewhere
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
        if self.field.free_text:
            if self._non_empty and self._whole / self._non_empty >= VALUE_LIST_SHARE:
                return FieldMode.STRUCTURED
            return FieldMode.FREE_TEXT
        if is_free_text_name(self.field.hint):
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

    def _detection(
        self, detector: Detector, *, rows_sampled: int, row_estimate: int | None, exact: bool
    ) -> Detection | None:
        stats = self._stats[detector.id]
        figures: dict[str, int | float]
        if self.mode() is FieldMode.FREE_TEXT:
            confidence, reasons = classify_free_text(detector, stats)
            figures = {
                "candidates": stats.text_candidates,
                "valid": stats.text_valid,
                "confirmed": stats.confirmed,
                "probable": stats.probable,
                "ignored": stats.ignored,
            }
            count, samples = stats.text_values, stats.text_samples
        else:
            hint = self.field.hint
            capped = len(stats.distinct) >= self._distinct_cap
            confidence, reasons = classify_structured(
                detector,
                stats,
                self._non_empty,
                hint=name_matches(hint, detector.name_hints),
                contrary=is_contrary(hint),
                distinct_capped=capped,
            )
            figures = {
                "candidates": stats.candidates,
                "valid": stats.valid,
                "placeholders": stats.placeholders,
                "validity": _round(_share(stats.valid, stats.candidates)),
                "ratio": _round(_share(stats.valid, self._non_empty)),
            }
            if not capped:  # a full set gives only a lower bound
                figures["distinct_ratio"] = _round(_share(len(stats.distinct), stats.valid))
            if detector.id is DataType.PHONE:
                figures["formatted"] = stats.formatted
                figures["service_numbers"] = stats.service_numbers
            count, samples = stats.valid, stats.samples
        if confidence is None:
            return None
        if not exact and row_estimate is not None and rows_sampled:
            count = round(count * row_estimate / rows_sampled)
        return Detection(
            data_type=detector.id,
            category=detector.category,
            special=detector.category.special,
            confidence=confidence,
            reasons=reasons,
            stats=figures,
            estimated_records=count,
            samples=tuple(samples),
        )

    def _special(
        self, *, rows_sampled: int, row_estimate: int | None, exact: bool
    ) -> tuple[Detection, ...]:
        """Name-only findings for special categories: structured fields with values, at
        low confidence, and never a sample, not even a masked one."""
        if not self._non_empty or self.mode() is not FieldMode.STRUCTURED:
            return ()
        count = self._non_empty
        if not exact and row_estimate is not None and rows_sampled:
            count = round(count * row_estimate / rows_sampled)
        return tuple(
            Detection(
                data_type=DataType.SPECIAL,
                category=category,
                special=True,
                confidence=Confidence.LOW,
                reasons=(Reason(ReasonCode.SPECIAL_NAME_ONLY, {}),),
                stats={"non_empty": self._non_empty},
                estimated_records=count,
                samples=(),
            )
            for category in special_categories(self.field.hint)
        )

    def finish(
        self, *, rows_sampled: int, row_estimate: int | None, exact: bool
    ) -> FieldResult | None:
        """The field's result: every type that reaches low, in detector order; None
        when none does. Sampled counts are scaled to ``row_estimate``."""
        detections = tuple(
            detection
            for detector in DETECTORS
            if (
                detection := self._detection(
                    detector, rows_sampled=rows_sampled, row_estimate=row_estimate, exact=exact
                )
            )
            is not None
        ) + self._special(rows_sampled=rows_sampled, row_estimate=row_estimate, exact=exact)
        if not detections:
            return None
        return FieldResult(self.field.name, self.mode(), self._non_empty, detections)
