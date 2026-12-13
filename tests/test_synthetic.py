import random

from hypothesis import given
from hypothesis import strategies as st

from kunye import synthetic


def test_same_seed_same_values() -> None:
    first, second = random.Random(7), random.Random(7)
    assert [synthetic.tckn(first) for _ in range(20)] == [synthetic.tckn(second) for _ in range(20)]


@given(st.integers())
def test_mutate_digit_changes_exactly_one_digit(seed: int) -> None:
    rng = random.Random(seed)
    value = synthetic.tckn(rng)
    mutated = synthetic.mutate_digit(rng, value)
    assert len(mutated) == len(value)
    differences = [(a, b) for a, b in zip(value, mutated, strict=True) if a != b]
    assert len(differences) == 1
    assert all(char.isdigit() for char in differences[0])


def test_mutate_digit_skips_non_digits() -> None:
    rng = random.Random(3)
    for _ in range(50):
        mutated = synthetic.mutate_digit(rng, "TR-1-ab")
        assert mutated[:3] == "TR-"
        assert mutated[4:] == "-ab"
        assert mutated[3] != "1"


def test_iban_bank_code_starts_with_00() -> None:
    rng = random.Random(7)
    assert all(synthetic.iban(rng)[4:6] == "00" for _ in range(200))
