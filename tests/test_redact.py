import random

from kunye import synthetic
from kunye.redact import clean_name, is_value


def test_clean_name_masks_valid_values_only() -> None:
    rng = random.Random(48)
    tckn = synthetic.tckn(rng)
    cleaned = clean_name(f"{tckn}_ozgecmis.pdf")
    assert tckn not in cleaned
    assert cleaned.endswith("_ozgecmis.pdf")
    assert clean_name("musteriler.xlsx › Sayfa1") == "musteriler.xlsx › Sayfa1"
    near_miss = synthetic.mutate_digit(rng, tckn)
    assert clean_name(f"{near_miss}.pdf") == f"{near_miss}.pdf"


def test_the_outer_of_two_overlapping_values_is_masked() -> None:
    # A mobile number written as an e-mail's local part: both detectors find it.
    rng = random.Random(49)
    phone = "0" + synthetic.mobile(rng)
    address = f"{phone}@ornekfirma.com.tr"
    cleaned = clean_name(f"yedek {address} notlar.txt")
    assert phone not in cleaned
    assert phone[-4:] not in cleaned
    assert "ornekfirma" not in cleaned  # the e-mail's mask hides its domain too
    assert cleaned.startswith("yedek ")
    assert cleaned.endswith(".txt")


def test_is_value() -> None:
    rng = random.Random(50)
    assert is_value(synthetic.tckn(rng))
    assert is_value("2024")
    assert is_value("123e4567-e89b-12d3-a456-426614174000")
    assert is_value(synthetic.email(rng))
    assert not is_value("eposta")
    assert not is_value("tel2")
    assert not is_value("")
