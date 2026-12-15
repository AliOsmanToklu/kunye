"""The VERBİS-oriented inventory (design §11.2): one row per detection.

The columns are those of the Authority's sample inventory, in its order, then Künye's
technical ones. Columns only the organisation can fill are left empty.
"""

from __future__ import annotations

from datetime import date

from kunye.detectors import DataType
from kunye.i18n import t
from kunye.models import Confidence, ScanReport
from kunye.report._display import display
from kunye.report._view import field_label

Cell = str | int | date

COLUMNS = (
    "departman",
    "faaliyet",
    "veri_kategorisi",
    "kisisel_veri",
    "ozel_nitelikli",
    "isleme_amaci",
    "veri_konusu_kisi_grubu",
    "hukuki_sebebi",
    "saklama_suresi",
    "alicilar",
    "yurt_disi_aktarim",
    "idari_tedbirler",
    "teknik_tedbirler",
    "kaynak",
    "dosya_tablo",
    "alan",
    "tahmini_kayit",
    "guven",
    "tarama_tarihi",
)


def inventory_table(
    report: ScanReport, minimum: Confidence = Confidence.MEDIUM
) -> tuple[list[str], list[list[Cell]]]:
    """The header and the rows: detections at or above ``minimum``, in report order."""
    header = [t(f"inventory.column.{column}") for column in COLUMNS]
    scanned = report.started_at.astimezone().date()
    rows: list[list[Cell]] = []
    for source in report.sources:
        for container in source.containers:
            for result in container.fields:
                for found in result.detections:
                    name_only = found.data_type is DataType.SPECIAL
                    if found.confidence.rank < minimum.rank and not name_only:
                        continue
                    values: dict[str, Cell] = {
                        "veri_kategorisi": t(f"category.{found.category.value}"),
                        "kisisel_veri": found.label,
                        "ozel_nitelikli": t("inventory.yes" if found.special else "inventory.no"),
                        "kaynak": display(source.location),
                        "dosya_tablo": display(container.name),
                        "alan": field_label(container, result),
                        "tahmini_kayit": found.estimated_records,
                        "guven": t(
                            "inventory.name_only"
                            if name_only
                            else f"confidence.{found.confidence.value}"
                        ),
                        "tarama_tarihi": scanned,
                    }
                    rows.append([values.get(column, "") for column in COLUMNS])
    return header, rows
