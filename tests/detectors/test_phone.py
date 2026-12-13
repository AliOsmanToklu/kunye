import random
from typing import get_args

import pytest

from kunye import synthetic
from kunye.detectors import Validity, phone
from kunye.detectors._btk import GEOGRAPHIC_AREA_CODES, MOBILE_PREFIXES
from kunye.detectors._text import normalize

STYLES: tuple[synthetic.PhoneStyle, ...] = get_args(synthetic.PhoneStyle)


@pytest.fixture
def rng() -> random.Random:
    return random.Random(1234)


def test_btk_tables() -> None:
    assert len(GEOGRAPHIC_AREA_CODES) == 82
    assert all(len(code) == 3 and code[0] in "234" for code in GEOGRAPHIC_AREA_CODES)
    assert all(code.isdigit() for code in GEOGRAPHIC_AREA_CODES | MOBILE_PREFIXES)
    assert all(prefix[0] == "5" and 3 <= len(prefix) <= 5 for prefix in MOBILE_PREFIXES)
    assert {"212", "216", "312", "488"} <= GEOGRAPHIC_AREA_CODES
    assert {"532", "542", "505", "5720", "51616"} <= MOBILE_PREFIXES


def test_format_phone_shapes() -> None:
    sample = "555" + "1110000"  # a placeholder by construction: not anyone's number
    assert phone.validate(sample) is Validity.PLACEHOLDER
    assert [synthetic.format_phone(sample, style) for style in STYLES] == [
        "+90 555 111 00 00",
        "+905551110000",
        "0090 555 111 00 00",
        "0555 111 00 00",
        "05551110000",
        "5551110000",
        "(0555) 111-00-00",
    ]


@pytest.mark.parametrize("style", STYLES)
def test_find_variants(rng: random.Random, style: synthetic.PhoneStyle) -> None:
    for number in (synthetic.mobile(rng), synthetic.landline(rng)):
        text = synthetic.format_phone(number, style)
        found = list(phone.find(f"Tel: {text}, mesai"))
        assert [candidate.value for candidate in found] == [number], style
        assert found[0].formatted is (style != "bare")


def test_find_other_prefix_forms(rng: random.Random) -> None:
    number = synthetic.mobile(rng)
    spaced = f"{number[:3]} {number[3:6]} {number[6:8]} {number[8:]}"
    texts = (f"+ 90 {spaced}", f"90{number}", f"+90 ({number[:3]}) {number[3:]}")
    for index, text in enumerate(texts):
        assert [candidate.value for candidate in phone.find(text)] == [number], index
    dotted = f"0{number[:3]}.{number[3:6]}.{number[6:8]}.{number[8:]}"
    assert [candidate.value for candidate in phone.find(dotted)] == [number]


def test_find_with_unicode_dashes_and_nbsp(rng: random.Random) -> None:
    number = synthetic.mobile(rng)
    raw = f"0{number[:3]} {number[3:6]}–{number[6:8]}–{number[8:]}"
    assert [candidate.value for candidate in phone.find(normalize(raw))] == [number]


def test_find_rejects_glued_digits(rng: random.Random) -> None:
    number = synthetic.mobile(rng)
    trunk = synthetic.format_phone(number, "trunk")
    assert number not in [candidate.value for candidate in phone.find("1" + trunk)]
    assert number not in [candidate.value for candidate in phone.find(trunk + "9")]
    assert list(phone.find("+" + number)) == []  # "+5..." is no Turkish number


def test_tckn_is_not_a_phone() -> None:
    first_digits = set()
    for seed in range(400):
        value = synthetic.tckn(random.Random(seed))
        first_digits.add(value[0])
        assert list(phone.find(value)) == [], value[0]
    assert first_digits == set("123456789")


def test_validate(rng: random.Random) -> None:
    mobile = synthetic.mobile(rng)
    assert phone.validate(mobile) is Validity.VALID
    assert phone.validate(synthetic.landline(rng)) is Validity.VALID
    tail = mobile[3:]
    assert phone.validate("850" + tail) is Validity.SERVICE
    assert phone.validate("900" + tail) is Validity.SERVICE
    assert phone.validate("211" + tail) is Validity.INVALID  # no such area code
    assert phone.validate("570" + tail) is Validity.INVALID  # block not allocated
    assert phone.validate("5720" + tail[1:]) is Validity.VALID  # 4-digit block
    assert phone.validate("51616" + tail[2:]) is Validity.VALID  # MVNO block
    assert phone.validate("100" + tail) is Validity.INVALID
    assert phone.validate("555" + "0" * 7) is Validity.PLACEHOLDER
    assert phone.validate(mobile[:9]) is Validity.INVALID


def test_mask_shape(rng: random.Random) -> None:
    number = synthetic.mobile(rng)
    masked = phone.mask(number)
    assert masked.startswith("+90 5** *** ** ")
    assert masked.endswith(number[-2:])
    assert len(masked) == 17


def test_detector_metadata() -> None:
    detector = phone.DETECTOR
    assert (detector.id, detector.category, detector.strength) == ("phone", "iletisim", "structure")
    assert detector.chance_pass is None
    assert "gsm" in detector.name_hints
    assert "whatsapp" in detector.context_words


def test_ipv4_address_is_not_a_phone(rng: random.Random) -> None:
    checked = 0
    for _ in range(500):
        number = synthetic.landline(rng)
        groups = (number[:3], number[3:6], number[6:8], number[8:])
        dotted = ".".join(groups)
        if all(int(group) <= 255 for group in groups):
            assert list(phone.find(f"GET / from {dotted} 200")) == []
            assert [c.value for c in phone.find(f"Tel: 0{dotted}")] == [number]
            checked += 1
    assert checked >= 5


def test_dotted_mobile_without_prefix_is_found(rng: random.Random) -> None:
    number = synthetic.mobile(rng)  # 5xx cannot be an IPv4 octet
    dotted = f"{number[:3]}.{number[3:6]}.{number[6:8]}.{number[8:]}"
    assert [candidate.value for candidate in phone.find(dotted)] == [number]
