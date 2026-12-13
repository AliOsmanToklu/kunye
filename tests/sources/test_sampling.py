from hypothesis import given
from hypothesis import strategies as st

from kunye.sources.sampling import pick


@given(total=st.integers(0, 50_000), size=st.integers(1, 2_000), key=st.text(max_size=20))
def test_pick_is_deterministic_bounded_and_spread(total: int, size: int, key: str) -> None:
    picked = pick(total, size, key)
    assert picked == pick(total, size, key)
    assert len(picked) == min(total, size)
    assert list(picked) == sorted(set(picked))  # ascending, no repeats
    assert all(0 <= index < total for index in picked)
    if total > size:
        assert picked[-1] >= total - 2 * (total // size)


def test_small_container_is_read_whole() -> None:
    assert pick(5, 10, "a.csv") == (0, 1, 2, 3, 4)


def test_pick_covers_the_end_when_the_sample_is_most_of_the_file() -> None:
    picked = pick(1999, 1000, "a.csv")
    assert picked[-1] >= 1997


def test_different_keys_shift_the_sample() -> None:
    assert len({pick(10_000, 10, f"file{index}.csv") for index in range(20)}) > 1
