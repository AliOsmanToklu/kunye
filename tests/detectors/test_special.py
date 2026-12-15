import pytest

from kunye.detectors.special import special_categories
from kunye.kvkk import VerbisCategory as C


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("kan_grubu", C.SAGLIK_BILGILERI),
        ("KanGrubu", C.SAGLIK_BILGILERI),
        ("Hastalığı", C.SAGLIK_BILGILERI),
        ("hastalik_adi", C.SAGLIK_BILGILERI),
        ("hasta_adi", C.SAGLIK_BILGILERI),
        ("$.calisan.engellilik_durumu", C.SAGLIK_BILGILERI),
        ("blood type", C.SAGLIK_BILGILERI),
        ("SAĞLIK RAPORU", C.SAGLIK_BILGILERI),
        ("din", C.FELSEFI_INANC_DIN_MEZHEP_VE_DIGER_INANCLAR),
        ("mezhep", C.FELSEFI_INANC_DIN_MEZHEP_VE_DIGER_INANCLAR),
        ("religion", C.FELSEFI_INANC_DIN_MEZHEP_VE_DIGER_INANCLAR),
        ("etnik_koken", C.IRK_VE_ETNIK_KOKEN),
        ("irk", C.IRK_VE_ETNIK_KOKEN),
        ("siyasi_gorus", C.SIYASI_DUSUNCE),
        ("sendika_uyeligi", C.SENDIKA_UYELIGI),
        ("dernek_uyeligi", C.DERNEK_UYELIGI),
        ("vakif_uyeligi", C.VAKIF_UYELIGI),
        ("sabika_kaydi", C.CEZA_MAHKUMIYETI_VE_GUVENLIK_TEDBIRLERI),
        ("adli sicil", C.CEZA_MAHKUMIYETI_VE_GUVENLIK_TEDBIRLERI),
        ("parmak_izi", C.BIYOMETRIK_VERI),
        ("fingerprint", C.BIYOMETRIK_VERI),
        ("genetik_test", C.GENETIK_VERI),
        ("DNA", C.GENETIK_VERI),
        ("cinsel_yonelim", C.CINSEL_HAYAT),
        ("kilik_kiyafet", C.KILIK_VE_KIYAFET),
    ],
)
def test_a_special_name_is_recognised(name: str, expected: C) -> None:
    assert expected in special_categories(name)
    assert expected.special


@pytest.mark.parametrize(
    "name",
    [
        "dinlenme_suresi",  # "din" must stand alone
        "irkilme",
        "hastane_adi",  # a hospital's name is not a patient's health
        "parti_no",  # a batch, not a political party
        "ceza_tutari",  # a fine on an invoice
        "rapor_tarihi",
        "cinsiyet",  # gender, medeni hal and nationality are not special
        "uyruk",
        "medeni_hal",
        "musteri_adi",
        "ilac_stok",  # a stock code: the contrary hints still veto
        "siparis_hastalik_kodu",
        "",
    ],
)
def test_a_name_that_only_looks_alike_is_not(name: str) -> None:
    assert special_categories(name) == ()


def test_one_name_can_name_two_categories_in_a_stable_order() -> None:
    assert special_categories("saglik_ve_din") == (
        C.FELSEFI_INANC_DIN_MEZHEP_VE_DIGER_INANCLAR,
        C.SAGLIK_BILGILERI,
    )
