import random
import unicodedata

import pytest

from kunye import synthetic
from kunye.detectors import Detector, card, hints, iban, phone, tckn
from kunye.detectors import email as email_detector


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("TCKimlikNo", ("tc", "kimlik", "no")),
        ("musteri_tckn", ("musteri", "tckn")),
        ("E-Posta Adresi", ("e", "posta", "adresi")),
        ("TELEFON2", ("telefon", "2")),
        ("MÜŞTERİ_TELEFONU", ("musteri", "telefonu")),
        ("cepTel", ("cep", "tel")),
        ("IBANNo", ("iban", "no")),
        ("T.C. No", ("tc", "no")),
        ("T.C.Kimlik", ("tc", "kimlik")),
        ("musteri.tckn", ("musteri", "tckn")),
        ("e.posta", ("e", "posta")),
        ("  ", ()),
    ],
)
def test_tokens(name: str, expected: tuple[str, ...]) -> None:
    assert hints.tokens(name) == expected


def test_fold_turkish_letters() -> None:
    assert hints.fold("ÇĞIİÖŞÜ çğıiöşü") == "cgiiosu cgiiosu"


@pytest.mark.parametrize(
    "name",
    ["TC Kimlik No", "tckimlikno", "musteri_tckn", "NationalID", "T.C. No", "T.C.", "TCKNO"],
)
def test_name_matches_tckn_hints(name: str) -> None:
    assert hints.name_matches(name, tckn.DETECTOR.name_hints)


@pytest.mark.parametrize("name", ["etc", "tcp_port", "TCP", ""])
def test_name_does_not_match_tckn_hints(name: str) -> None:
    assert not hints.name_matches(name, tckn.DETECTOR.name_hints)


def test_long_hint_matches_inside_a_longer_word() -> None:
    # "kimlik" has six letters, so it counts inside "kimlikbilgisi" (design §7.2)
    assert hints.name_matches("kimlikbilgisi", tckn.DETECTOR.name_hints)


@pytest.mark.parametrize("name", ["MusteriTelefonu", "cep_tel", "GSM"])
def test_name_matches_phone_hints(name: str) -> None:
    assert hints.name_matches(name, phone.DETECTOR.name_hints)


@pytest.mark.parametrize("name", ["E-Posta", "e_mail", "musteriEmail"])
def test_name_matches_email_hints(name: str) -> None:
    assert hints.name_matches(name, email_detector.DETECTOR.name_hints)


def test_short_hint_does_not_match_inside_a_word() -> None:
    assert not hints.name_matches("hotel_adi", phone.DETECTOR.name_hints)  # "tel"
    assert hints.name_matches("hesap_no", iban.DETECTOR.name_hints)


def test_contrary_and_free_text() -> None:
    assert hints.is_contrary("siparis_no")
    assert hints.is_contrary("OrderRef")
    assert hints.is_contrary("SİPARİŞ NO")
    assert not hints.is_contrary("telefon")
    assert hints.is_free_text_name("Açıklama")
    assert hints.is_free_text_name("notes")
    assert not hints.is_free_text_name("telefon")


def test_hint_tables_are_folded() -> None:
    for table in (hints.CONTRARY_HINTS, hints.FREE_TEXT_HINTS, hints.CONTRARY_CONTEXT):
        assert all(word == hints.fold(word) and word.isascii() for word in table)
    assert "siparis" in hints.CONTRARY_HINTS
    assert "aciklama" in hints.FREE_TEXT_HINTS


def _span(text: str, value: str) -> tuple[int, int]:
    start = text.index(value)
    return start, start + len(value)


def test_context_near_suffixes_and_window() -> None:
    rng = random.Random(1234)
    number = synthetic.format_phone(synthetic.mobile(rng), "trunk_spaced")
    text = f"Müşterinin telefonu: {number}"
    assert hints.context_near(text, *_span(text, number), phone.DETECTOR.context_words)

    far = f"Müşterinin telefonu{' ' * 60}{number}"
    assert not hints.context_near(far, *_span(far, number), phone.DETECTOR.context_words)

    value = synthetic.tckn(rng)
    text = f"T.C. no: {value}"
    assert hints.context_near(text, *_span(text, value), tckn.DETECTOR.context_words)

    text = f"Sipariş no {value}"
    assert hints.context_near(text, *_span(text, value), hints.CONTRARY_CONTEXT)
    assert not hints.context_near(text, *_span(text, value), tckn.DETECTOR.context_words)


def test_context_near_looks_after_the_value_and_needs_a_left_boundary() -> None:
    rng = random.Random(99)
    value = synthetic.iban(rng)
    text = f"{value} (havale için)"
    assert hints.context_near(text, *_span(text, value), iban.DETECTOR.context_words)
    text = f"otel {value}"
    assert not hints.context_near(text, *_span(text, value), phone.DETECTOR.context_words)


def test_short_context_words_need_a_whole_word() -> None:
    value = "5" * 11  # any placeholder: only the window around [start, end) matters
    cases: list[tuple[str, tuple[str, ...], bool]] = [
        (f"TCDD {value}", ("tc",), False),
        (f"T.C. {value}", ("tc",), True),
        (f"televizyon {value}", ("tel",), False),
        (f"Tel: {value}", ("tel",), True),
        (f"telefonu {value}", ("telefon",), True),  # longer words keep their suffixes
    ]
    for index, (text, words, expected) in enumerate(cases):
        assert hints.context_near(text, *_span(text, value), words) is expected, index


def test_word_cut_by_the_window_edge_is_not_a_word() -> None:
    value = "5" * 11
    # The 40-character window starts inside "Otel" and ends inside "Tele".
    text = "Otel" + " " * 37 + value + " " * 37 + "Tele"
    assert not hints.context_near(text, *_span(text, value), ("tel",))


def test_order_number_phrase_is_not_phone_context() -> None:
    assert "numara" not in phone.DETECTOR.context_words
    text = "Sipariş numarası: " + "5" * 10
    assert not hints.context_near(text, 18, 28, phone.DETECTOR.context_words)


def test_kimligi_is_tckn_context() -> None:
    text = "Kimliği " + "5" * 11
    assert hints.context_near(text, 8, 19, tckn.DETECTOR.context_words)


def test_tokens_of_decomposed_names() -> None:
    name = unicodedata.normalize("NFD", "MÜŞTERİ_TELEFONU")
    assert hints.tokens(name) == ("musteri", "telefonu")


@pytest.mark.parametrize(
    ("name", "detector"),
    [
        ("Kart Numarası", card.DETECTOR),
        ("KartNumarasi", card.DETECTOR),
        ("Hesap Numarası", iban.DETECTOR),
    ],
)
def test_numarasi_headers_match(name: str, detector: Detector) -> None:
    assert hints.name_matches(name, detector.name_hints)
