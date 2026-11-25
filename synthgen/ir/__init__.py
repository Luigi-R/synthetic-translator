"""Schema Intermediate Representation.

Every ingester outputs a `Schema` object. Every generator consumes one.
This is the contract that keeps ingest and generate decoupled.
"""

from synthgen.ir.models import (
    Column,
    DataType,
    ForeignKey,
    Schema,
    Table,
)

__all__ = ["Column", "DataType", "ForeignKey", "Schema", "Table"]
