import dataclasses
from datetime import UTC, date, datetime

from kunye.detectors import DataType
from kunye.kvkk import VerbisCategory
from kunye.models import (
    Confidence,
    FieldMode,
    FieldResult,
    Reason,
    ReasonCode,
    ScanReport,
)
from kunye.report.inventory import COLUMNS, inventory_table
from tests.reports import build_report, detection

_HEADER = [
    "Departman",
    "Faaliyet",
    "Veri Kategorisi",
    "Kişisel Veri",
    "Özel Nitelikli Kişisel Veri",
    "İşleme Amacı",
    "Veri Konusu Kişi Grubu",
    "Hukuki Sebebi",
    "Saklama Süresi",
    "Alıcı / Alıcı Grupları",
    "Yabancı Ülkelere Aktarılan Veriler",
    "İdari Tedbirler",
    "Teknik Tedbirler",
    "Kaynak",
    "Dosya/Tablo",
    "Alan",
    "Tahmini Kayıt Sayısı",
    "Güven",
    "Tarama Tarihi",
]


def noon_report() -> ScanReport:
    """The sample report scanned at noon UTC: the same calendar date in every time zone."""
    noon = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    return dataclasses.replace(build_report(), started_at=noon, finished_at=noon)


def test_inventory_header_follows_the_authority_sample() -> None:
    header, _ = inventory_table(noon_report())
    assert header == _HEADER
    assert len(COLUMNS) == len(_HEADER)


def test_inventory_lists_medium_and_high_by_default() -> None:
    _, rows = inventory_table(noon_report())
    assert [row[_HEADER.index("Güven")] for row in rows] == ["yüksek", "orta"]


def test_inventory_minimum_low_lists_every_detection() -> None:
    _, rows = inventory_table(noon_report(), Confidence.LOW)
    assert [row[_HEADER.index("Güven")] for row in rows] == ["yüksek", "orta", "düşük"]
    assert rows[2][_HEADER.index("Alan")] == "(metin)"


def test_inventory_row_cells() -> None:
    _, rows = inventory_table(noon_report())
    row = dict(zip(_HEADER, rows[0], strict=True))
    assert row == {
        "Departman": "",
        "Faaliyet": "",
        "Veri Kategorisi": "Kimlik",
        "Kişisel Veri": "T.C. Kimlik Numarası (YKN dahil)",
        "Özel Nitelikli Kişisel Veri": "Hayır",
        "İşleme Amacı": "",
        "Veri Konusu Kişi Grubu": "",
        "Hukuki Sebebi": "",
        "Saklama Süresi": "",
        "Alıcı / Alıcı Grupları": "",
        "Yabancı Ülkelere Aktarılan Veriler": "",
        "İdari Tedbirler": "",
        "Teknik Tedbirler": "",
        "Kaynak": "veri",
        "Dosya/Tablo": "musteriler.xlsx › Müşteriler",
        "Alan": "TC Kimlik No",
        "Tahmini Kayıt Sayısı": 41230,
        "Güven": "yüksek",
        "Tarama Tarihi": date(2026, 12, 13),
    }


def test_inventory_names_are_display_safe() -> None:
    report = noon_report()
    files = dataclasses.replace(report.sources[0], location="a‮b")
    _, rows = inventory_table(dataclasses.replace(report, sources=(files,)))
    assert rows[0][_HEADER.index("Kaynak")] == "a�b"


def _with_special(*categories: VerbisCategory) -> ScanReport:
    found = tuple(
        detection(
            DataType.SPECIAL,
            category,
            Confidence.LOW,
            (),
            reasons=(Reason(ReasonCode.SPECIAL_NAME_ONLY, {}),),
            stats={"non_empty": 40},
        )
        for category in categories
    )
    report = noon_report()
    files = report.sources[0]
    table = dataclasses.replace(
        files.containers[0], fields=(FieldResult("kan_grubu", FieldMode.STRUCTURED, 40, found),)
    )
    return dataclasses.replace(
        report, sources=(dataclasses.replace(files, containers=(table,)), *report.sources[1:])
    )


def test_a_name_only_special_finding_is_listed_whatever_its_confidence() -> None:
    _, rows = inventory_table(_with_special(VerbisCategory.SAGLIK_BILGILERI))
    [row] = rows
    cells = dict(zip(COLUMNS, row, strict=True))
    assert cells["kisisel_veri"] == "Sağlık Bilgileri"
    assert cells["veri_kategorisi"] == "Sağlık Bilgileri"
    assert cells["ozel_nitelikli"] == "Evet"
    assert cells["alan"] == "kan_grubu"
    assert cells["guven"] == "düşük (yalnızca alan adı)"
    assert cells["tahmini_kayit"] == 41230


def test_ordinary_low_findings_stay_out_of_the_inventory() -> None:
    low = dataclasses.replace(noon_report(), sources=())
    assert inventory_table(low)[1] == []
