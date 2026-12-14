"""Bounds on what one scan reads (design §8.3).

When a limit stops work, the item is skipped or its container is marked truncated in
the report with the limit's name, so a bound never fails silently.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

_MIB = 2**20


@dataclass(frozen=True, slots=True)
class Limits:
    max_file_bytes: int = 200 * _MIB  # CSV, TXT, JSON, JSONL
    max_zip_bytes: int = 50 * _MIB  # XLSX on disk
    max_zip_members: int = 10_000
    max_zip_uncompressed: int = 500 * _MIB
    max_zip_ratio: int = 100
    zip_ratio_min_member: int = _MIB  # the ratio check applies to members above this size
    max_files: int = 100_000
    max_depth: int = 64
    max_rows_read: int = 1_000_000
    max_fields: int = 1_000
    max_cell_chars: int = 10_000
    max_json_depth: int = 64
    # Databases (design §8.3): per query, per lock wait, per connection attempt.
    statement_timeout_ms: int = 30_000
    lock_timeout_ms: int = 2_000
    connect_timeout_s: int = 10
    max_tables: int = 1_000  # per database

    def to_dict(self) -> dict[str, int]:
        return asdict(self)
