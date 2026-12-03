"""Schema Intermediate Representation — the contract between ingesters
and generators. Every ingester produces a `Schema`; every generator
consumes one.

Dialect-agnostic (SQL Server BIGINT, Postgres int8, BigQuery INT64 all
map to `DataType.BIGINT`), lossless enough for synthesis (nullability,
length, bounds, PK/FK, semantic hint) without trying to round-trip to
DDL, and cheap to extend (new DataType members don't break generators
that fall back by type).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Union

# A numeric value whose underlying Python type depends on the column:
# int for SMALLINT/INTEGER/BIGINT, float for DECIMAL/FLOAT/DOUBLE. Keeping
# both arms avoids silently truncating BIGINT bounds through float.
Numeric = Union[int, float]


class DataType(str, Enum):
    """Canonical types. Dialect-specific types are normalized to these."""

    # Integer family
    SMALLINT = "smallint"
    INTEGER = "integer"
    BIGINT = "bigint"

    # Decimal / float family
    DECIMAL = "decimal"
    FLOAT = "float"
    DOUBLE = "double"

    # Boolean
    BOOLEAN = "boolean"

    # String family
    CHAR = "char"
    VARCHAR = "varchar"
    TEXT = "text"

    # Temporal
    DATE = "date"
    TIME = "time"
    DATETIME = "datetime"
    TIMESTAMP = "timestamp"

    # Semi-structured / other
    UUID = "uuid"
    JSON = "json"
    BYTES = "bytes"

    # Fallback — ingesters should avoid this when possible
    UNKNOWN = "unknown"


class SemanticHint(str, Enum):
    """Name-based hints that let the generator produce realistic values.

    Inferred from column names at ingest time. Optional — generators must
    still work when no hint is present.
    """

    EMAIL = "email"
    FIRST_NAME = "first_name"
    LAST_NAME = "last_name"
    FULL_NAME = "full_name"
    USERNAME = "username"
    PHONE = "phone"
    STREET_ADDRESS = "street_address"
    CITY = "city"
    STATE = "state"
    COUNTRY = "country"
    POSTAL_CODE = "postal_code"
    COMPANY = "company"
    JOB_TITLE = "job_title"
    URL = "url"
    IP_ADDRESS = "ip_address"
    CURRENCY = "currency"
    PRICE = "price"
    SALARY = "salary"
    LATITUDE = "latitude"
    LONGITUDE = "longitude"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"


@dataclass
class Column:
    """A single column definition."""

    name: str
    type: DataType
    nullable: bool = True
    primary_key: bool = False
    unique: bool = False
    default: Optional[str] = None
    # Length / precision constraints
    max_length: Optional[int] = None
    precision: Optional[int] = None
    scale: Optional[int] = None
    # Numeric bounds — populated when the spec declares minimum/maximum.
    # Generators MUST honor these; they are not just metadata. The int vs
    # float arm is preserved so BIGINT bounds don't quietly truncate.
    min_value: Optional[Numeric] = None
    max_value: Optional[Numeric] = None
    # Enum / check constraint values (when we can extract them)
    allowed_values: Optional[list[str]] = None
    # Auto-inferred from column name at ingest time
    semantic_hint: Optional[SemanticHint] = None
    comment: Optional[str] = None

    def __post_init__(self) -> None:
        if self.primary_key:
            # Primary keys are never nullable.
            self.nullable = False


@dataclass
class ForeignKey:
    """A foreign-key relationship between tables.

    `columns` and `ref_columns` are parallel lists for composite FKs.
    """

    columns: list[str]
    ref_table: str
    ref_columns: list[str]
    name: Optional[str] = None

    def __post_init__(self) -> None:
        if len(self.columns) != len(self.ref_columns):
            raise ValueError(
                f"ForeignKey column count mismatch: "
                f"{self.columns} -> {self.ref_table}.{self.ref_columns}"
            )


@dataclass
class Table:
    """A table with its columns and constraints."""

    name: str
    columns: list[Column] = field(default_factory=list)
    # Composite PK support: if a single column has primary_key=True, leave
    # this empty. If PK spans multiple columns, populate this instead.
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    unique_constraints: list[list[str]] = field(default_factory=list)
    schema: Optional[str] = None  # schema/database qualifier, e.g. "public"
    comment: Optional[str] = None

    @property
    def qualified_name(self) -> str:
        return f"{self.schema}.{self.name}" if self.schema else self.name

    def column(self, name: str) -> Column:
        """Look up a column by name. Raises KeyError if missing."""
        for col in self.columns:
            if col.name == name:
                return col
        raise KeyError(f"Column {name!r} not found on table {self.name!r}")

    def effective_primary_key(self) -> list[str]:
        """Return the effective PK columns, whether single or composite."""
        if self.primary_key:
            return list(self.primary_key)
        return [c.name for c in self.columns if c.primary_key]


@dataclass
class Schema:
    """A collection of tables — the root Schema-IR object."""

    tables: list[Table] = field(default_factory=list)
    name: Optional[str] = None
    source: Optional[str] = None  # which ingester produced this, for diagnostics
    dialect: Optional[str] = None  # source SQL dialect if ingested from SQL

    def table(self, name: str) -> Table:
        """Look up a table by name. Accepts qualified or unqualified names."""
        for t in self.tables:
            if t.name == name or t.qualified_name == name:
                return t
        raise KeyError(f"Table {name!r} not found in schema")

    def __len__(self) -> int:
        return len(self.tables)
