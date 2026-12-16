"""Write a folder of synthetic sample files and the findings expected from it.

    python scripts/make_samples.py --seed 2026 --out samples

Every value is generated from the seed (``kunye.synthetic``); check-digit valid numbers
may still belong to real people, so the folder is git-ignored and never committed. The
script prints only how many files it wrote. ``expected.json`` lists every detection a
scan of the folder must report and every item it must skip (design §10.4); the test
``tests/test_samples.py`` holds the scan to it. Needs the ``xlsx`` extra (openpyxl);
the SQLite database needs only the standard library.
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import openpyxl

from kunye import synthetic

PHONE_STYLES: tuple[synthetic.PhoneStyle, ...] = (
    "e164_spaced",
    "e164",
    "intl00",
    "trunk_spaced",
    "trunk",
    "bare",
    "parens",
)
CARD_ISSUERS = ("visa", "mastercard", "troy")
# The first bytes of an OLE2 compound file: the legacy .xls format.
OLE_HEADER = bytes.fromhex("d0cf11e0a1b11ae1")

FINDINGS = (
    ("musteriler.csv", "TC Kimlik No", "tckn"),
    ("musteriler.csv", "Cep Telefonu", "phone"),
    ("musteriler.csv", "E-posta", "email"),
    ("musteriler.csv", "IBAN", "iban"),
    ("personel.xlsx › Personel", "T.C. No", "tckn"),
    ("personel.xlsx › Personel", "Telefon", "phone"),
    ("personel.xlsx › Personel", "Araç Plakası", "plate"),
    ("personel.xlsx › Notlar", "Not", "phone"),
    ("personel.xlsx › Notlar", "Not", "iban"),
    ("siparisler.json", "$.musteri.eposta", "email"),
    ("siparisler.json", "$.musteri.telefon", "phone"),
    ("siparisler.json", "$.odeme.kart_no", "card"),
    ("olaylar.jsonl", "$.kullanici", "email"),
    ("notlar.txt", "(text)", "tckn"),
    ("crm.db › musteriler", "tc_kimlik", "tckn"),
    ("crm.db › musteriler", "telefon", "phone"),
    ("crm.db › musteriler", "eposta", "email"),
    ("crm.db › musteriler", "iban", "iban"),
    ("crm.db › siparisler", "plaka", "plate"),
)
SKIPPED = (
    ("arsiv/eski.xls", "unsupported_type"),
    ("crm.db › musteriler › foto", "unsupported_column"),
)
FILES = (
    "musteriler.csv",
    "personel.xlsx",
    "siparisler.json",
    "olaylar.jsonl",
    "notlar.txt",
    "arsiv/eski.xls",
    "crm.db",
)


@dataclass(frozen=True)
class Samples:
    expected: dict[str, object]
    # Every personal value written, and every long number written beside them, exactly as
    # written: for the canary test, which checks that none reaches an output. Memory only.
    values: frozenset[str]


class _Writer:
    def __init__(self, out: Path, seed: int) -> None:
        self.out = out
        self.rng = random.Random(seed)
        self.values: set[str] = set()

    def keep(self, value: str) -> str:
        self.values.add(value)
        return value

    def digits(self, count: int) -> str:
        return "".join(self.rng.choice("0123456789") for _ in range(count))

    def phone(self, nsn: str) -> str:
        return self.keep(synthetic.format_phone(nsn, self.rng.choice(PHONE_STYLES)))

    def iban(self) -> str:
        return self.keep(synthetic.format_iban(synthetic.iban(self.rng)))

    def card(self) -> str:
        while len(value := synthetic.card(self.rng, self.rng.choice(CARD_ISSUERS))) != 16:
            pass
        return self.keep(" ".join(value[start : start + 4] for start in range(0, 16, 4)))

    def customers(self) -> None:
        header = "Müşteri No;Ad Soyad;TC Kimlik No;Cep Telefonu;E-posta;IBAN;Sipariş No"
        lines = [header]
        for index in range(1, 301):
            cells = (
                f"M{self.digits(6)}",
                f"Müşteri {index}",
                self.keep(synthetic.tckn(self.rng)),
                self.phone(synthetic.mobile(self.rng)),
                self.keep(synthetic.email(self.rng)),
                self.iban(),
                self.keep(self.digits(11)),
            )
            lines.append(";".join(cells))
        data = "\r\n".join(lines) + "\r\n"
        (self.out / "musteriler.csv").write_bytes(b"\xef\xbb\xbf" + data.encode("utf-8"))

    def staff(self) -> None:
        workbook = openpyxl.Workbook()
        del workbook[workbook.sheetnames[0]]
        people = workbook.create_sheet("Personel")
        people.append(["Sicil", "T.C. No", "Telefon", "Araç Plakası"])
        for index in range(150):
            tckn = self.keep(synthetic.tckn(self.rng))
            phone = self.keep(synthetic.landline(self.rng))
            plate = self.keep(synthetic.format_plate(synthetic.plate(self.rng)))
            people.append([1000 + index, int(tckn), int(phone), plate])
        notes = workbook.create_sheet("Notlar")
        notes.append(["Not"])
        lines = [
            *(
                f"Personelin cep telefonu {self.phone(synthetic.mobile(self.rng))} "
                "olarak güncellendi."
                for _ in range(15)
            ),
            *(f"Maaş için IBAN {self.iban()} bildirildi." for _ in range(10)),
            *("Yıllık izin onaylandı." for _ in range(15)),
        ]
        self.rng.shuffle(lines)
        for line in lines:
            notes.append([line])
        workbook.save(self.out / "personel.xlsx")

    def orders(self) -> None:
        records = [
            {
                "siparis_no": "S-" + self.keep(self.digits(8)),
                "tutar": round(self.rng.uniform(10, 5000), 2),
                "musteri": {
                    "eposta": self.keep(synthetic.email(self.rng)),
                    "telefon": self.keep(
                        synthetic.format_phone(synthetic.mobile(self.rng), "e164")
                    ),
                },
                "odeme": {"kart_no": self.card()},
                "etiketler": ["kampanya", "yeni"],
            }
            for _ in range(120)
        ]
        text = json.dumps(records, ensure_ascii=False, indent=2)
        (self.out / "siparisler.json").write_text(text + "\n", encoding="utf-8")

    def events(self) -> None:
        start = 1_765_000_000_000
        lines = [
            json.dumps(
                {
                    "zaman": start + index * 60_000,
                    "olay": "giris",
                    "kullanici": self.keep(synthetic.email(self.rng)),
                }
            )
            for index in range(200)
        ]
        (self.out / "olaylar.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def notes(self) -> None:
        lines = [
            *(
                f"Müşteri T.C. kimlik no {self.keep(synthetic.tckn(self.rng))} ile kayıt açtı."
                for _ in range(20)
            ),
            *(f"Kargo takip no {self.keep(self.digits(16))} ile gönderildi." for _ in range(20)),
            *("Toplantı notu: bütçe ve takvim konuşuldu." for _ in range(20)),
        ]
        self.rng.shuffle(lines)
        (self.out / "notlar.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def database(self) -> None:
        """A SQLite file: customers with a photo column (skipped as binary) and orders
        with a plate column. Its tables are found by the file's header."""
        customers = [
            (
                f"Müşteri {index}",
                self.keep(synthetic.tckn(self.rng)),
                self.phone(synthetic.mobile(self.rng)),
                self.keep(synthetic.email(self.rng)),
                self.iban(),
                self.rng.randbytes(32),
            )
            for index in range(1, 201)
        ]
        orders = [
            (
                index,
                "KRG-" + self.keep(self.digits(9)),
                self.keep(synthetic.format_plate(synthetic.plate(self.rng))),
            )
            for index in range(1, 151)
        ]
        with closing(sqlite3.connect(self.out / "crm.db")) as database:
            database.execute(
                "CREATE TABLE musteriler (ad TEXT, tc_kimlik TEXT, telefon TEXT,"
                " eposta TEXT, iban TEXT, foto BLOB)"
            )
            database.executemany("INSERT INTO musteriler VALUES (?, ?, ?, ?, ?, ?)", customers)
            database.execute(
                "CREATE TABLE siparisler (id INTEGER PRIMARY KEY, kargo_no TEXT, plaka TEXT)"
            )
            database.executemany("INSERT INTO siparisler VALUES (?, ?, ?)", orders)
            database.commit()

    def archive(self) -> None:
        folder = self.out / "arsiv"
        folder.mkdir(exist_ok=True)
        (folder / "eski.xls").write_bytes(OLE_HEADER + bytes(504))


def build_samples(out: Path, seed: int) -> Samples:
    """Write the sample files into ``out`` (created if missing)."""
    out.mkdir(parents=True, exist_ok=True)
    writer = _Writer(out, seed)
    writer.customers()
    writer.staff()
    writer.orders()
    writer.events()
    writer.notes()
    writer.archive()
    writer.database()
    expected: dict[str, object] = {
        "seed": seed,
        "findings": [
            {"container": container, "field": field, "data_type": kind, "confidence": "high"}
            for container, field, kind in FINDINGS
        ],
        "skipped": [{"item": item, "code": code} for item, code in SKIPPED],
    }
    return Samples(expected, frozenset(writer.values))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write synthetic sample files.")
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, default=Path("samples"))
    args = parser.parse_args(argv)
    samples = build_samples(args.out, args.seed)
    manifest = json.dumps(samples.expected, ensure_ascii=False, indent=2) + "\n"
    (args.out / "expected.json").write_text(manifest, encoding="utf-8")
    print(f"wrote {len(FILES) + 1} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
