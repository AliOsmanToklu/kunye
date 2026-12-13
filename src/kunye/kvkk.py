"""KVKK / VERBİS personal-data categories.

The names and their order are those of the Authority's "Kişisel Veri İhlali Bildirimi"
form, item 12: fourteen ordinary categories, then the twelve special categories
("özel nitelikli kişisel veri"). Display names live in the message catalog
(``category.<value>``); the values here are stable ASCII identifiers for JSON output.
Sources and retrieval dates: design document §11.
"""

from __future__ import annotations

import enum

from kunye.i18n import t


class VerbisCategory(enum.StrEnum):
    KIMLIK = "kimlik"
    ILETISIM = "iletisim"
    LOKASYON = "lokasyon"
    OZLUK = "ozluk"
    HUKUKI_ISLEM = "hukuki_islem"
    MUSTERI_ISLEM = "musteri_islem"
    FIZIKSEL_MEKAN_GUVENLIGI = "fiziksel_mekan_guvenligi"
    ISLEM_GUVENLIGI = "islem_guvenligi"
    RISK_YONETIMI = "risk_yonetimi"
    FINANS = "finans"
    MESLEKI_DENEYIM = "mesleki_deneyim"
    PAZARLAMA = "pazarlama"
    GORSEL_VE_ISITSEL_KAYITLAR = "gorsel_ve_isitsel_kayitlar"
    DIGER = "diger"
    # Özel nitelikli kişisel veri (KVKK art. 6)
    IRK_VE_ETNIK_KOKEN = "irk_ve_etnik_koken"
    SIYASI_DUSUNCE = "siyasi_dusunce"
    FELSEFI_INANC_DIN_MEZHEP_VE_DIGER_INANCLAR = "felsefi_inanc_din_mezhep_ve_diger_inanclar"
    KILIK_VE_KIYAFET = "kilik_ve_kiyafet"
    DERNEK_UYELIGI = "dernek_uyeligi"
    VAKIF_UYELIGI = "vakif_uyeligi"
    SENDIKA_UYELIGI = "sendika_uyeligi"
    SAGLIK_BILGILERI = "saglik_bilgileri"
    CINSEL_HAYAT = "cinsel_hayat"
    CEZA_MAHKUMIYETI_VE_GUVENLIK_TEDBIRLERI = "ceza_mahkumiyeti_ve_guvenlik_tedbirleri"
    BIYOMETRIK_VERI = "biyometrik_veri"
    GENETIK_VERI = "genetik_veri"

    @property
    def special(self) -> bool:
        """True for the special categories of KVKK article 6."""
        return self in _SPECIAL

    @property
    def label(self) -> str:
        return t(f"category.{self.value}")


_SPECIAL = frozenset(list(VerbisCategory)[14:])
