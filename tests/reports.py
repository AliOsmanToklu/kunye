"""A hand-built scan report for model and rendering tests.

Samples are already-masked strings; no value here is a real or valid number.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from kunye.detectors import DataType
from kunye.kvkk import VerbisCategory
from kunye.limits import Limits
from kunye.models import (
    Confidence,
    ContainerKind,
    ContainerResult,
    Detection,
    ErrorCode,
    FieldMode,
    FieldResult,
    Reason,
    ReasonCode,
    ScanReport,
    Settings,
    SkipCode,
    Skipped,
    SourceKind,
    SourceResult,
    SourceStatus,
    Truncation,
)

STRUCTURED_STATS = {"candidates": 1000, "valid": 982, "validity": 0.982, "ratio": 0.982}
FREE_TEXT_STATS = {"candidates": 30, "valid": 25, "confirmed": 20, "probable": 2, "ignored": 3}
FREE_TEXT_REASONS = (
    Reason(ReasonCode.TEXT_CONFIRMED, {"count": 20}),
    Reason(ReasonCode.TEXT_PROBABLE, {"count": 2}),
    Reason(ReasonCode.TEXT_VALID_SHARE, {"percent": 83}),
)


def detection(
    data_type: DataType = DataType.TCKN,
    category: VerbisCategory = VerbisCategory.KIMLIK,
    confidence: Confidence = Confidence.HIGH,
    samples: tuple[str, ...] = ("12*******90", "45*******13"),
    *,
    reasons: tuple[Reason, ...] | None = None,
    stats: Mapping[str, int | float] | None = None,
) -> Detection:
    return Detection(
        data_type=data_type,
        category=category,
        special=category.special,
        confidence=confidence,
        reasons=reasons
        or (
            Reason(ReasonCode.NAME_HINT, {}),
            Reason(ReasonCode.CHECKSUM_VALID, {"valid": 982, "candidates": 1000, "percent": 98}),
        ),
        stats=stats or STRUCTURED_STATS,
        estimated_records=41230,
        samples=samples,
    )


def build_report(*, samples: bool = True) -> ScanReport:
    def masked(values: tuple[str, ...]) -> tuple[str, ...]:
        return values if samples else ()

    customers = ContainerResult(
        name="musteriler.xlsx › Müşteriler",
        kind=ContainerKind.XLSX_SHEET,
        rows_read=41230,
        rows_sampled=1000,
        row_estimate=41230,
        truncated=None,
        fields_scanned=12,
        fields=(
            FieldResult(
                name="TC Kimlik No",
                mode=FieldMode.STRUCTURED,
                non_empty=1000,
                detections=(detection(samples=masked(("12*******90", "45*******13"))),),
            ),
            FieldResult(
                name="Telefon",
                mode=FieldMode.STRUCTURED,
                non_empty=990,
                detections=(
                    detection(
                        DataType.PHONE,
                        VerbisCategory.ILETISIM,
                        Confidence.MEDIUM,
                        masked(("+90 5** *** ** 67",)),
                    ),
                ),
            ),
        ),
    )
    notes = ContainerResult(
        name="notlar.txt",
        kind=ContainerKind.TEXT,
        rows_read=2_000_000,
        rows_sampled=1000,
        row_estimate=1_000_000,
        truncated=Truncation.MAX_ROWS_READ,
        fields_scanned=1,
        fields=(
            FieldResult(
                name="(text)",
                mode=FieldMode.FREE_TEXT,
                non_empty=980,
                detections=(
                    detection(
                        DataType.EMAIL,
                        VerbisCategory.ILETISIM,
                        Confidence.LOW,
                        masked(("a***@***.com",)),
                        reasons=FREE_TEXT_REASONS,
                        stats=FREE_TEXT_STATS,
                    ),
                ),
            ),
        ),
    )
    files = SourceResult(
        kind=SourceKind.FILES,
        location="veri",
        status=SourceStatus.PARTIAL,
        error=None,
        containers=(customers, notes),
        skipped=(
            Skipped("arsiv/eski.xls", SkipCode.UNSUPPORTED_TYPE, {"ext": ".xls"}),
            Skipped("*.png", SkipCode.UNSUPPORTED_MORE, {"ext": ".png", "count": 7}),
        ),
    )
    missing = SourceResult(
        kind=SourceKind.FILES,
        location="yok",
        status=SourceStatus.FAILED,
        error=ErrorCode.NOT_FOUND,
        containers=(),
        skipped=(),
    )
    return ScanReport(
        started_at=datetime(2026, 12, 13, 11, 5, 0, tzinfo=UTC),
        finished_at=datetime(2026, 12, 13, 11, 6, 30, tzinfo=UTC),
        settings=Settings(sample_size=1000, samples_included=samples, limits=Limits()),
        sources=(files, missing),
    )
