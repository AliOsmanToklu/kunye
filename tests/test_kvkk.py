from kunye.i18n import catalog
from kunye.kvkk import VerbisCategory

# KVKK, "Kişisel Veri İhlali Bildirimi" form, item 12 (design §11.1), in the form's order.
OFFICIAL_LABELS = [
    "Kimlik",
    "İletişim",
    "Lokasyon",
    "Özlük",
    "Hukuki İşlem",
    "Müşteri İşlem",
    "Fiziksel Mekan Güvenliği",
    "İşlem Güvenliği",
    "Risk Yönetimi",
    "Finans",
    "Mesleki Deneyim",
    "Pazarlama",
    "Görsel ve İşitsel Kayıtlar",
    "Diğer",
    "Irk ve Etnik Köken",
    "Siyasi Düşünce",
    "Felsefi İnanç, Din, Mezhep ve Diğer İnançlar",
    "Kılık ve Kıyafet",
    "Dernek Üyeliği",
    "Vakıf Üyeliği",
    "Sendika Üyeliği",
    "Sağlık Bilgileri",
    "Cinsel Hayat",
    "Ceza Mahkumiyeti ve Güvenlik Tedbirleri",
    "Biyometrik Veri",
    "Genetik Veri",
]


def test_category_counts() -> None:
    assert len(VerbisCategory) == 26
    assert sum(category.special for category in VerbisCategory) == 12


def test_special_categories_are_the_last_twelve() -> None:
    members = list(VerbisCategory)
    assert not any(category.special for category in members[:14])
    assert all(category.special for category in members[14:])


def test_labels_match_official_names() -> None:
    assert [category.label for category in VerbisCategory] == OFFICIAL_LABELS
    assert VerbisCategory.FINANS.label == "Finans"
    assert VerbisCategory.GORSEL_VE_ISITSEL_KAYITLAR.label == "Görsel ve İşitsel Kayıtlar"


def test_values_are_ascii_snake_case_with_catalog_labels() -> None:
    for category in VerbisCategory:
        assert category.value.isascii()
        assert category.value == category.value.lower()
        assert f"category.{category.value}" in catalog()
