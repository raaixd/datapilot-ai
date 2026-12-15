"""Bundled sample datasets, so a new user can try the product without their own file."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


@dataclass(frozen=True)
class SampleDataset:
    id: str
    name: str
    filename: str
    description: str

    @property
    def path(self) -> Path:
        return _DATA_DIR / self.filename


SAMPLES: dict[str, SampleDataset] = {
    s.id: s
    for s in (
        SampleDataset(
            id="retail-orders",
            name="Retail orders",
            filename="sample_sales.csv",
            description="Eighteen months of store orders by region and product category, "
            "with a few real-world flaws: missing customer IDs and duplicate rows.",
        ),
        SampleDataset(
            id="ecommerce-transactions",
            name="E-commerce transactions",
            filename="sample_ecommerce.csv",
            description="A year of online, marketplace and in-store transactions by item, "
            "using different column names to show schema-aware matching.",
        ),
    )
}


@cache
def sample_shape(sample_id: str) -> tuple[int, int]:
    """(row_count, column_count) of a bundled sample, read once."""
    with SAMPLES[sample_id].path.open(newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader, [])
        rows = sum(1 for row in reader if row)
    return rows, len(header)


def available_samples() -> list[SampleDataset]:
    return [s for s in SAMPLES.values() if s.path.is_file()]
