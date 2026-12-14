"""Draining a container in tests."""

from kunye.sources import Container, ReadStats, Record


def drain(container: Container, sample_size: int = 1000) -> tuple[list[Record], ReadStats]:
    """Every record ``container.read`` yields, and the stats it returns."""
    reader = container.read(sample_size)
    records: list[Record] = []
    while True:
        try:
            records.append(next(reader))
        except StopIteration as stop:
            return records, stop.value


def column(records: list[Record], name: str) -> list[str | None]:
    """The cells of field ``name``, in record order."""
    return [cell for record in records for field, cell in record if field.name == name]
