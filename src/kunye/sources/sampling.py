"""Deterministic sampling of rows (design §5.3, §12.1).

The same container always gives the same sample, so two scans of unchanged data can be
compared. Picked rows are spread evenly over the whole container from an offset derived
from the container's name.
"""

from __future__ import annotations

from hashlib import blake2b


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
