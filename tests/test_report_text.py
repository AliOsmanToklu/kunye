import dataclasses
from datetime import UTC, datetime

from kunye.detectors import DataType
from kunye.i18n import t
from kunye.kvkk import VerbisCategory
from kunye.limits import Limits
from kunye.models import (
    REASON_PARAMS,
    SKIP_PARAMS,
    Confidence,
    ContainerKind,
    ContainerResult,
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
from kunye.report import display, render_text
from tests.reports import build_report, detection

_SAMPLE_PARAMS: dict[str, str | int] = {
    "ext": ".xls",
    "count": 7,
    "limit": "max_rows_read",
    "error": "ValueError",
    "type": "bytea",
    "extra": "xlsx",
}


def test_text_report_layout() -> None:
    report = build_report()
    lines = render_text(report).splitlines()
    date = report.started_at.astimezone().strftime("%d.%m.%Y %H:%M")

    assert lines[:4] == [
        f"Künye kişisel veri envanteri · {date}",
        "Bu rapor gizlidir: kişisel verinin nerede olduğunu gösterir, ham değer içermez.",
        "Hukuki tavsiye değildir.",
        "",
    ]
    assert lines[4:8] == [
        "Özet: 2 kaynak, 2 dosya/tablo, 13 alan tarandı.",
        "3 alanda kişisel veri bulundu: 1 yüksek, 1 orta, 1 düşük güvenli bulgu.",
        "Atlanan öğe: 8.",
        "",
    ]
    high = lines.index("YÜKSEK GÜVEN")
    assert lines[high + 1 : high + 6] == [
        '  musteriler.xlsx › Müşteriler › "TC Kimlik No"',
        "    T.C. Kimlik Numarası (YKN dahil) · VERBİS kategorisi: Kimlik",
        "    Geçerli değer: 982 / 1.000 aday · tahmini 41.230 kayıt",
        "    Gerekçe: Alan adı T.C. Kimlik Numarası (YKN dahil) içerdiğine işaret ediyor. "
        "Adaylardan 982 / 1.000 tanesi kontrol hanesi doğrulamasından geçti (%98).",
        "    Örnekler: 12*******90, 45*******13",
    ]
    low = lines.index("DÜŞÜK GÜVEN")
    assert lines[low + 1 : low + 4] == [
        '  notlar.txt › "(metin)"',  # the stable "(text)" of the JSON form, in Turkish
        "    E-Posta Adresi · VERBİS kategorisi: İletişim",
        "    Serbest metin: 20 doğrulanmış, 2 olası değer · tahmini 41.230 kayıt",
    ]
    order = [
        lines.index(title)
        for title in (
            "YÜKSEK GÜVEN",
            "ORTA GÜVEN",
            "DÜŞÜK GÜVEN",
            "ATLANANLAR",
            "KISMEN TARANANLAR",
            "OKUNAMAYAN KAYNAKLAR",
        )
    ]
    assert order == sorted(order)
    assert "  arsiv/eski.xls: desteklenmeyen dosya türü (.xls)" in lines
    assert "  *.png: desteklenmeyen 7 dosya daha (.png)" in lines
    assert "  notlar.txt: en fazla okunacak satır" in lines
    assert "  yok: bulunamadı" in lines
    assert render_text(report).endswith("\n")


def test_text_report_without_samples_has_no_sample_line() -> None:
    text = render_text(build_report(samples=False))
    assert "Örnekler:" not in text
    assert "Gerekçe:" in text


def test_text_report_sanitises_names() -> None:
    report = build_report()
    files = report.sources[0]
    container = dataclasses.replace(
        files.containers[0],
        name="a\x1b[31m.csv",
        fields=(dataclasses.replace(files.containers[0].fields[0], name="x\u202ey\ny"),),
    )
    skipped = (Skipped("b\u2066.xls", SkipCode.UNSUPPORTED_TYPE, {"ext": ".x\x07ls"}),)
    files = dataclasses.replace(files, containers=(container,), skipped=skipped)
    text = render_text(dataclasses.replace(report, sources=(files,)))
    for bad in ("\x1b", "\u202e", "\u2066", "\x07"):
        assert bad not in text
    assert '  a�[31m.csv › "x�y�y"' in text.splitlines()


def test_display() -> None:
    assert display("ok \u203a \u015f") == "ok \u203a \u015f"
    unsafe: tuple[str, ...] = (
        "\x00",
        "\x1f",
        "\x7f",
        "\x80",
        "\x9f",
        "\u202a",
        "\u202e",
        "\u2066",
        "\u2069",
    )
    # Line and paragraph separators break lines in some editors (a forged report line);
    # LRM, RLM and ALM reorder text; a lone surrogate cannot be written as UTF-8.
    unsafe += ("\u2028", "\u2029", "\u200e", "\u200f", "\u061c", "\ud800", "\udfff")
    for char in unsafe:
        assert display(f"a{char}b") == "a\ufffdb"


def _everything() -> ScanReport:
    reasons = tuple(
        Reason(code, {name: 1 for name in sorted(REASON_PARAMS[code])}) for code in ReasonCode
    )
    container = ContainerResult(
        name="a.csv",
        kind=ContainerKind.CSV,
        rows_read=1,
        rows_sampled=1,
        row_estimate=1,
        truncated=None,
        fields_scanned=1,
        fields=(FieldResult("x", FieldMode.STRUCTURED, 1, (detection(reasons=reasons),)),),
    )
    truncated = [
        dataclasses.replace(container, name=f"t{index}.csv", truncated=reason, fields=())
        for index, reason in enumerate(Truncation)
    ]
    skipped = tuple(
        Skipped(f"s{index}", code, {name: _SAMPLE_PARAMS[name] for name in SKIP_PARAMS[code]})
        for index, code in enumerate(SkipCode)
    )
    files = SourceResult(
        SourceKind.FILES, "veri", SourceStatus.PARTIAL, None, (container, *truncated), skipped
    )
    failed = tuple(
        SourceResult(SourceKind.FILES, f"f{index}", SourceStatus.FAILED, code, (), ())
        for index, code in enumerate(ErrorCode)
    )
    moment = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    return ScanReport(moment, moment, Settings(1000, True, Limits()), (files, *failed))


def test_every_reason_and_skip_renders() -> None:
    lines = render_text(_everything()).splitlines()
    [reasons] = [line for line in lines if line.startswith("    Gerekçe:")]
    assert reasons.count(".") >= len(ReasonCode)
    assert "{" not in "\n".join(lines)
    assert sum(line.startswith("  s") for line in lines) == len(SkipCode)
    assert sum(line.startswith("  t") for line in lines) == len(Truncation)
    assert sum(line.startswith("  f") for line in lines) == len(ErrorCode)
    assert "  s0: desteklenmeyen dosya türü (.xls)" in lines
    assert any("en fazla okunacak satır" in line for line in lines if line.startswith("  s"))


def test_nothing_found_report() -> None:
    moment = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    empty = SourceResult(SourceKind.FILES, "bos", SourceStatus.OK, None, (), ())
    text = render_text(ScanReport(moment, moment, Settings(1000, True, Limits()), (empty,)))
    lines = text.splitlines()
    assert lines[4:6] == [
        "Özet: 1 kaynak, 0 dosya/tablo, 0 alan tarandı.",
        "Kişisel veri bulunmadı.",
    ]
    assert "GÜVEN" not in text
    assert "ATLANANLAR" not in text
    assert "Atlanan öğe" not in text


def test_reasons_render_numbers_and_labels() -> None:
    report = build_report()
    files = report.sources[0]
    found = detection(
        DataType.PHONE,
        VerbisCategory.ILETISIM,
        Confidence.HIGH,
        reasons=(
            Reason(ReasonCode.MIXED_COLUMN, {"valid": 12345}),
            Reason(ReasonCode.FILLED_SHARE, {"percent": 7}),
        ),
    )
    field = FieldResult("Tel", FieldMode.STRUCTURED, 1, (found,))
    container = dataclasses.replace(files.containers[0], fields=(field,))
    files = dataclasses.replace(files, containers=(container,))
    text = render_text(dataclasses.replace(report, sources=(files,)))
    assert "(12.345 değer)" in text
    assert "payı: %7." in text


def test_first_rows_note_and_new_codes_are_rendered() -> None:
    report = build_report()
    first = report.sources[0]
    container = dataclasses.replace(first.containers[0], first_rows=True)
    skipped = (
        Skipped("public.t", SkipCode.TIMEOUT, {"limit": "lock_timeout_ms"}),
        Skipped("public.t \u203a foto", SkipCode.UNSUPPORTED_COLUMN, {"type": "bytea"}),
    )
    first = dataclasses.replace(
        first, containers=(container, *first.containers[1:]), skipped=first.skipped + skipped
    )
    failed = tuple(
        SourceResult(kind, f"{kind.value}://u:***@h/db", SourceStatus.FAILED, code, (), ())
        for kind, code in (
            (SourceKind.POSTGRES, ErrorCode.CONNECTION_FAILED),
            (SourceKind.MYSQL, ErrorCode.AUTH_FAILED),
            (SourceKind.POSTGRES, ErrorCode.READ_ERROR),
            (SourceKind.MYSQL, ErrorCode.MISSING_EXTRA),
        )
    )
    text = render_text(dataclasses.replace(report, sources=(first, *report.sources[1:], *failed)))
    assert t("report.first_rows") in text
    assert t("skip.timeout", limit=t("limit.lock_timeout_ms")) in text
    assert t("skip.unsupported_column", type="bytea") in text
    for code in ("connection_failed", "auth_failed", "read_error"):
        assert t(f"error.{code}") in text
    assert t("error.missing_extra", extra="mysql") in text
