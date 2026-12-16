from pathlib import Path

import pytest

from kunye.sources.files._io import detect_encoding, open_text


def test_detect_encoding(tmp_path: Path) -> None:
    bom = tmp_path / "bom.csv"
    bom.write_bytes(b"\xef\xbb\xbf" + "Ad;Soyad\nşğı\n".encode())
    assert detect_encoding(lambda: bom.open("rb")) == "utf-8-sig"

    cut = tmp_path / "cut.csv"  # a two-byte "ş" split by the 64 KiB boundary
    cut.write_bytes(b"a" * 65535 + "ş".encode() + b"\n")
    assert detect_encoding(lambda: cut.open("rb")) == "utf-8-sig"

    turkish = tmp_path / "excel.csv"
    turkish.write_bytes("Müşteri;Şehir\nığ;ş\n".encode("cp1254"))
    assert detect_encoding(lambda: turkish.open("rb")) == "cp1254"

    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    assert detect_encoding(lambda: empty.open("rb")) == "utf-8-sig"


def test_open_text_stops_at_max_bytes(tmp_path: Path) -> None:
    path = tmp_path / "big.txt"
    path.write_bytes(b"a" * 10_000)
    with open_text(
        lambda: path.open("rb"), max_bytes=1000, encoding="utf-8-sig", newline=None
    ) as bounded:
        assert len(bounded.stream.read()) == 1000
        assert bounded.truncated
    with open_text(
        lambda: path.open("rb"), max_bytes=10_000, encoding="utf-8-sig", newline=None
    ) as bounded:
        assert len(bounded.stream.read()) == 10_000
        assert not bounded.truncated


def test_open_text_replaces_bad_bytes(tmp_path: Path) -> None:
    path = tmp_path / "bad.txt"
    path.write_bytes(b"a" * 70_000 + b"\xff" + b"b")
    with open_text(
        lambda: path.open("rb"), max_bytes=1_000_000, encoding="utf-8-sig", newline=None
    ) as bounded:
        text = bounded.stream.read()
    assert "�" in text
    assert text.endswith("b")


@pytest.mark.parametrize(
    ("encoding", "expected"),
    [
        ("utf-16-le", "utf-16"),
        ("utf-16-be", "utf-16"),
        ("utf-32-le", "utf-32"),
        ("utf-32-be", "utf-32"),
    ],
)
def test_detect_encoding_reads_unicode_byte_order_marks(
    tmp_path: Path, encoding: str, expected: str
) -> None:
    # PowerShell 5.1's ">" and Notepad's "Unicode" write UTF-16 LE with a BOM.
    path = tmp_path / "metin.txt"
    path.write_bytes("\ufeffAd;Şehir\n".encode(encoding))
    assert detect_encoding(lambda: path.open("rb")) == expected
    with open_text(
        lambda: path.open("rb"), max_bytes=1000, encoding=expected, newline=None
    ) as bounded:
        assert bounded.stream.read() == "Ad;Şehir\n"
