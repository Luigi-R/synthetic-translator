"""Per-table / per-column overrides.

Supports: row counts, per-column weighted values, numeric/date bounds,
null rates. Joint groups, reference-CSV sources, relationships, and
cardinality are not included in this edition.
"""

from synthgen.overrides.config import (
    ColumnOverride,
    Overrides,
    TableOverride,
)

__all__ = ["ColumnOverride", "Overrides", "TableOverride"]
