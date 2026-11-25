"""SQL DDL ingester.

Parses `CREATE TABLE` statements into Schema-IR using `sqlglot`. Supports
multiple dialects (postgres, mysql, sqlite, snowflake, bigquery, tsql, ...).

What it extracts today:
  * Table name (schema-qualified if present)
  * Column name, type, nullability, default
  * PRIMARY KEY (inline and table-level, single and composite)
  * FOREIGN KEY references (inline REFERENCES and table-level FK constraints)
  * UNIQUE constraints
  * VARCHAR/CHAR max_length, DECIMAL precision/scale

What it does NOT extract (yet):
  * CHECK constraint bodies (we only pick up `IN (...)` as allowed_values)
  * Triggers, views, stored procedures
  * Index definitions beyond UNIQUE
"""

from __future__ import annotations

import os
import re
from typing import Optional

import sqlglot
from sqlglot import exp

from synthgen.ingest.base import Ingester
from synthgen.ir.models import (
    Column,
    DataType,
    ForeignKey,
    Schema,
    SemanticHint,
    Table,
)
from synthgen.policy import Policy


# Map sqlglot's type tokens to our canonical DataType.
# Keep this table the single source of truth for type normalization.
_TYPE_MAP: dict[str, DataType] = {
    # Integer family
    "TINYINT": DataType.SMALLINT,
    "SMALLINT": DataType.SMALLINT,
    "MEDIUMINT": DataType.INTEGER,
    "INT": DataType.INTEGER,
    "INTEGER": DataType.INTEGER,
    "BIGINT": DataType.BIGINT,
    "SERIAL": DataType.INTEGER,
    "BIGSERIAL": DataType.BIGINT,
    # Decimal / float
    "DECIMAL": DataType.DECIMAL,
    "NUMERIC": DataType.DECIMAL,
    "MONEY": DataType.DECIMAL,
    "FLOAT": DataType.FLOAT,
    "REAL": DataType.FLOAT,
    "DOUBLE": DataType.DOUBLE,
    # Boolean
    "BOOLEAN": DataType.BOOLEAN,
    "BOOL": DataType.BOOLEAN,
    "BIT": DataType.BOOLEAN,
    # String
    "CHAR": DataType.CHAR,
    "NCHAR": DataType.CHAR,
    "VARCHAR": DataType.VARCHAR,
    "NVARCHAR": DataType.VARCHAR,
    "TEXT": DataType.TEXT,
    "NTEXT": DataType.TEXT,
    "CLOB": DataType.TEXT,
    "LONGTEXT": DataType.TEXT,
    "MEDIUMTEXT": DataType.TEXT,
    # Temporal
    "DATE": DataType.DATE,
    "TIME": DataType.TIME,
    "DATETIME": DataType.DATETIME,
    "DATETIME2": DataType.DATETIME,
    "TIMESTAMP": DataType.TIMESTAMP,
    "TIMESTAMPTZ": DataType.TIMESTAMP,
    # Semi-structured
    "UUID": DataType.UUID,
    "JSON": DataType.JSON,
    "JSONB": DataType.JSON,
    "BINARY": DataType.BYTES,
    "VARBINARY": DataType.BYTES,
    "BLOB": DataType.BYTES,
}


# Name-based semantic hint inference. Ordered most-specific first so that
# "email_address" hits EMAIL before FULL_NAME catches "address".
# Each entry: (compiled regex on the *normalized* column name, hint).
_SEMANTIC_PATTERNS: list[tuple[re.Pattern[str], SemanticHint]] = [
    (re.compile(r"(^|_)email(_|$)"), SemanticHint.EMAIL),
    (re.compile(r"(^|_)first[_]?name(_|$)"), SemanticHint.FIRST_NAME),
    (re.compile(r"(^|_)last[_]?name(_|$)|(^|_)surname(_|$)"), SemanticHint.LAST_NAME),
    (re.compile(r"(^|_)(full[_]?)?name$"), SemanticHint.FULL_NAME),
    (re.compile(r"(^|_)user[_]?name(_|$)|(^|_)login(_|$)"), SemanticHint.USERNAME),
    (re.compile(r"(^|_)phone(_|$)|(^|_)mobile(_|$)|(^|_)tel(_|$)"), SemanticHint.PHONE),
    (re.compile(r"(^|_)street(_|$)|(^|_)address(_line)?(_|$)"), SemanticHint.STREET_ADDRESS),
    (re.compile(r"(^|_)city(_|$)|(^|_)town(_|$)"), SemanticHint.CITY),
    (re.compile(r"(^|_)state(_|$)|(^|_)province(_|$)|(^|_)region(_|$)"), SemanticHint.STATE),
    (re.compile(r"(^|_)country(_|$)"), SemanticHint.COUNTRY),
    (re.compile(r"(^|_)(zip|postal)[_]?code(_|$)|(^|_)postcode(_|$)"), SemanticHint.POSTAL_CODE),
    (re.compile(r"(^|_)company(_|$)|(^|_)employer(_|$)|(^|_)organization(_|$)"), SemanticHint.COMPANY),
    (re.compile(r"(^|_)job[_]?title(_|$)|(^|_)position(_|$)|(^|_)role(_|$)"), SemanticHint.JOB_TITLE),
    (re.compile(r"(^|_)url(_|$)|(^|_)website(_|$)|(^|_)link(_|$)"), SemanticHint.URL),
    (re.compile(r"(^|_)ip[_]?(address)?(_|$)"), SemanticHint.IP_ADDRESS),
    (re.compile(r"(^|_)(price|amount|cost|total)(_|$)"), SemanticHint.PRICE),
    (re.compile(r"(^|_)currency(_|$)"), SemanticHint.CURRENCY),
    (re.compile(r"(^|_)lat(itude)?(_|$)"), SemanticHint.LATITUDE),
    (re.compile(r"(^|_)lon(gitude)?(_|$)|(^|_)lng(_|$)"), SemanticHint.LONGITUDE),
    (re.compile(r"(^|_)created(_at|_on|_date)?$"), SemanticHint.CREATED_AT),
    (re.compile(r"(^|_)updated(_at|_on|_date)?$|(^|_)modified(_at|_on|_date)?$"), SemanticHint.UPDATED_AT),
]


def _infer_semantic_hint(column_name: str) -> Optional[SemanticHint]:
    """Guess a semantic hint from the column name. None if nothing matches."""
    normalized = column_name.lower()
    for pattern, hint in _SEMANTIC_PATTERNS:
        if pattern.search(normalized):
            return hint
    return None


def _normalize_type(type_expr: exp.DataType) -> tuple[DataType, Optional[int], Optional[int], Optional[int]]:
    """Normalize a sqlglot DataType expression to (canonical, max_length, precision, scale)."""
    if type_expr is None:
        return DataType.UNKNOWN, None, None, None

    # sqlglot stores the base token in `.this` as a DataType.Type enum.
    raw_name = type_expr.this.name if hasattr(type_expr.this, "name") else str(type_expr.this)
    canonical = _TYPE_MAP.get(raw_name.upper(), DataType.UNKNOWN)

    max_length: Optional[int] = None
    precision: Optional[int] = None
    scale: Optional[int] = None

    # Expressions inside the type token carry length/precision/scale as Literals.
    params: list[int] = []
    for param in type_expr.expressions or []:
        if isinstance(param, exp.DataTypeParam):
            inner = param.this
        else:
            inner = param
        if isinstance(inner, exp.Literal) and inner.is_int:
            params.append(int(inner.name))

    if canonical in (DataType.VARCHAR, DataType.CHAR) and params:
        max_length = params[0]
    elif canonical == DataType.DECIMAL and params:
        precision = params[0]
        scale = params[1] if len(params) > 1 else 0

    return canonical, max_length, precision, scale


class SQLIngester(Ingester):
    """Parse CREATE TABLE DDL into a Schema."""

    name = "sql"

    def __init__(
        self,
        dialect: Optional[str] = None,
        policy: Optional[Policy] = None,
    ) -> None:
        super().__init__(policy=policy)
        # sqlglot auto-detects when dialect is None, but passing it explicitly
        # (e.g. "postgres", "mysql") improves parsing of dialect-specific syntax.
        self.dialect = dialect

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def ingest(self, source: str) -> Schema:
        """Parse a .sql file path OR a raw DDL string into a Schema."""
        ddl = self._load_source(source)
        statements = sqlglot.parse(ddl, read=self.dialect)

        schema = Schema(source=self.name, dialect=self.dialect)
        for stmt in statements:
            if stmt is None:
                continue
            # We only care about CREATE TABLE. Ignore CREATE INDEX, VIEW, etc.
            if isinstance(stmt, exp.Create) and stmt.args.get("kind", "").upper() == "TABLE":
                table = self._parse_create_table(stmt)
                if table is not None:
                    schema.tables.append(table)
        return schema

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    @staticmethod
    def _load_source(source: str) -> str:
        """Return raw DDL. `source` may be a file path or a DDL string."""
        # Heuristic: anything with a newline or common SQL keywords is treated
        # as raw DDL. Otherwise, try to read it as a file path.
        if os.path.isfile(source):
            with open(source, "r", encoding="utf-8") as fh:
                return fh.read()
        return source

    def _parse_create_table(self, stmt: exp.Create) -> Optional[Table]:
        """Turn a sqlglot CREATE TABLE node into a Table."""
        table_expr = stmt.this  # exp.Schema wrapping the table definition
        if not isinstance(table_expr, exp.Schema):
            return None

        table_ref = table_expr.this  # exp.Table
        if not isinstance(table_ref, exp.Table):
            return None

        table_name = table_ref.name
        schema_name = table_ref.args.get("db").name if table_ref.args.get("db") else None

        columns: list[Column] = []
        composite_pk: list[str] = []
        foreign_keys: list[ForeignKey] = []
        unique_constraints: list[list[str]] = []

        for item in table_expr.expressions:
            if isinstance(item, exp.ColumnDef):
                columns.append(self._parse_column(item, foreign_keys))
            elif isinstance(item, exp.PrimaryKey):
                composite_pk = [c.name for c in item.expressions]
            elif isinstance(item, exp.ForeignKey):
                fk = self._parse_table_level_fk(item)
                if fk is not None:
                    foreign_keys.append(fk)
            elif isinstance(item, exp.UniqueColumnConstraint):
                # Table-level UNIQUE(col1, col2, ...)
                names = [c.name for c in (item.this.expressions if hasattr(item.this, "expressions") else [])]
                if names:
                    unique_constraints.append(names)
            elif isinstance(item, exp.Constraint):
                # Named constraints wrap a kind; re-dispatch.
                for kind in item.expressions:
                    if isinstance(kind, exp.PrimaryKey):
                        composite_pk = [c.name for c in kind.expressions]
                    elif isinstance(kind, exp.ForeignKey):
                        fk = self._parse_table_level_fk(kind)
                        if fk is not None:
                            foreign_keys.append(fk)

        # Apply composite PK: flip primary_key flag on matching columns.
        if composite_pk:
            for col in columns:
                if col.name in composite_pk:
                    col.primary_key = True
                    col.nullable = False

        return Table(
            name=table_name,
            schema=schema_name,
            columns=columns,
            primary_key=composite_pk,
            foreign_keys=foreign_keys,
            unique_constraints=unique_constraints,
        )

    def _parse_column(
        self, col_def: exp.ColumnDef, foreign_keys_out: list[ForeignKey]
    ) -> Column:
        """Turn a ColumnDef into a Column; inline FK REFERENCES go into foreign_keys_out."""
        name = col_def.name
        canonical_type, max_length, precision, scale = _normalize_type(col_def.args.get("kind"))

        nullable = True
        primary_key = False
        unique = False
        default: Optional[str] = None
        allowed_values: Optional[list[str]] = None

        for constraint in col_def.constraints or []:
            kind = constraint.args.get("kind")
            if isinstance(kind, exp.NotNullColumnConstraint):
                nullable = False
            elif isinstance(kind, exp.PrimaryKeyColumnConstraint):
                primary_key = True
                nullable = False
            elif isinstance(kind, exp.UniqueColumnConstraint):
                unique = True
            elif isinstance(kind, exp.DefaultColumnConstraint):
                default = kind.this.sql() if kind.this is not None else None
            elif isinstance(kind, exp.CheckColumnConstraint):
                # Try to harvest `col IN (...)` as allowed_values.
                allowed_values = _extract_in_list(kind.this)
            elif isinstance(kind, exp.Reference):
                # Inline FOREIGN KEY: `foo_id INT REFERENCES other(id)`
                ref_table, ref_cols = _parse_reference(kind)
                if ref_table:
                    foreign_keys_out.append(
                        ForeignKey(
                            columns=[name],
                            ref_table=ref_table,
                            ref_columns=ref_cols or [name],
                        )
                    )

        return Column(
            name=name,
            type=canonical_type,
            nullable=nullable,
            primary_key=primary_key,
            unique=unique,
            default=default,
            max_length=max_length,
            precision=precision,
            scale=scale,
            allowed_values=allowed_values,
            semantic_hint=_infer_semantic_hint(name),
        )

    @staticmethod
    def _parse_table_level_fk(fk: exp.ForeignKey) -> Optional[ForeignKey]:
        """Table-level FOREIGN KEY (cols) REFERENCES other(cols)."""
        local_cols = [c.name for c in fk.expressions]
        ref = fk.args.get("reference")
        if ref is None:
            return None
        ref_table, ref_cols = _parse_reference(ref)
        if not ref_table:
            return None
        return ForeignKey(
            columns=local_cols,
            ref_table=ref_table,
            ref_columns=ref_cols or local_cols,
        )


# ----------------------------------------------------------------------
# Module-level helpers
# ----------------------------------------------------------------------
def _parse_reference(ref: exp.Expression) -> tuple[Optional[str], list[str]]:
    """Extract (ref_table, ref_columns) from a REFERENCES clause."""
    inner = ref.this if isinstance(ref, exp.Reference) else ref
    if isinstance(inner, exp.Schema):
        table_node = inner.this
        ref_cols = [c.name for c in inner.expressions]
    else:
        table_node = inner
        ref_cols = []
    if isinstance(table_node, exp.Table):
        return table_node.name, ref_cols
    return None, ref_cols


def _extract_in_list(check_expr: exp.Expression) -> Optional[list[str]]:
    """If the CHECK is `col IN (v1, v2, ...)`, return [v1, v2, ...]."""
    if not isinstance(check_expr, exp.In):
        # Walk down a layer in case it's wrapped in parentheses
        for node in check_expr.walk():
            # .walk() in sqlglot yields (node, parent, key) tuples in older
            # versions, or just nodes in newer ones. Handle both.
            candidate = node[0] if isinstance(node, tuple) else node
            if isinstance(candidate, exp.In):
                check_expr = candidate
                break
        else:
            return None
    values: list[str] = []
    for v in check_expr.expressions:
        if isinstance(v, exp.Literal):
            values.append(v.name)
    return values or None
