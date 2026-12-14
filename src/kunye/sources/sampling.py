"""Deterministic sampling of rows (design §5.3, §12.1).

The same container always gives the same sample, so two scans of unchanged data can be
compared. Picked rows are spread evenly over the whole container from an offset derived
from the container's name.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from hashlib import blake2b
from typing import TypeVar

_T = TypeVar("_T")


def pick(total: int, sample_size: int, key: str) -> tuple[int, ...]:
    """Ascending indexes of the rows to read out of ``total``: all of them when they fit
    in the sample, otherwise ``sample_size`` evenly spread ones."""
    if total <= sample_size:
        return tuple(range(total))
    digest = blake2b(key.encode("utf-8", "surrogatepass"), digest_size=8).digest()
    offset = int.from_bytes(digest, "big") % total
    # Row i of the sample sits at (i * total + offset) / sample_size: a fractional step,
    # so the end of the container is covered even when the sample is most of it.
    return tuple((index * total + offset) // sample_size for index in range(sample_size))


def take(items: Iterable[_T], indexes: Sequence[int]) -> Iterator[_T]:
    """The items at ``indexes`` (ascending, as :func:`pick` gives them). Nothing after
    the last index is read, so a row the first pass stopped before is never reached."""
    iterator = iter(items)
    position = -1
    for index in indexes:
        for item in iterator:
            position += 1
            if position == index:
                yield item
                break
        else:
            return
