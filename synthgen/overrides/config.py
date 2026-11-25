"""Overrides config — Community Edition.

Supports per-column overrides (weighted values, min/max, null_rate) and
per-table row counts. Joint groups, reference-CSV sources, cardinality
relationships, and FK virtual relationships are not included in this
edition — using them from a YAML file raises a clear error.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

import yaml

from synthgen.ir.models import Schema

log = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# Per-column overrides (same shape as Pro)
# ----------------------------------------------------------------------
@dataclass
class ColumnOverride:
    values: Optional[dict[Any, float]] = None
    min: Any = None
    max: Any = None
    null_rate: Optional[float] = None


@dataclass
class TableOverride:
    rows: Optional[int] = None
    columns: dict[str, ColumnOverride] = field(default_factory=dict)


@dataclass
class Overrides:
    tables: dict[str, TableOverride] = field(default_factory=dict)
    # Community edition does NOT support relationships.
    relationships: list = field(default_factory=list)

    @classmethod
    def empty(cls) -> "Overrides":
        return cls()

    @classmethod
    def from_yaml(cls, path: str) -> "Overrides":
        with open(path, "r", encoding="utf-8") as fh:
            return cls._from_raw(yaml.safe_load(fh) or {})

    @classmethod
    def from_yaml_text(cls, text: str) -> "Overrides":
        return cls._from_raw(yaml.safe_load(text) or {})

    @classmethod
    def from_dict(cls, payload: dict) -> "Overrides":
        return cls._from_raw(payload or {})

    @classmethod
    def _from_raw(cls, raw: dict) -> "Overrides":
        if raw.get("relationships"):
            raise ValueError(
                "overrides.relationships is not included in this edition."
            )
        tables: dict[str, TableOverride] = {}
        for table_name, table_cfg in (raw.get("tables") or {}).items():
            table_cfg = table_cfg or {}
            if table_cfg.get("joint_groups"):
                raise ValueError(
                    f"tables.{table_name}.joint_groups is not included in this edition."
                )
            columns: dict[str, ColumnOverride] = {}
            for col_name, col_cfg in (table_cfg.get("columns") or {}).items():
                col_cfg = col_cfg or {}
                values = col_cfg.get("values")
                if values is not None:
                    values = {k: float(v) for k, v in values.items()}
                columns[col_name] = ColumnOverride(
                    values=values,
                    min=col_cfg.get("min"),
                    max=col_cfg.get("max"),
                    null_rate=col_cfg.get("null_rate"),
                )
            tables[table_name] = TableOverride(
                rows=table_cfg.get("rows"),
                columns=columns,
            )
        return cls(tables=tables)

    # Lookup helpers (same shape as Pro, minus joint_groups/relationships)
    def rows_for(self, table_name: str, default: int) -> int:
        t = self.tables.get(table_name)
        if t is not None and t.rows is not None:
            return t.rows
        return default

    def has_explicit_rows(self, table_name: str) -> bool:
        t = self.tables.get(table_name)
        return t is not None and t.rows is not None

    def column(self, table_name: str, col_name: str) -> Optional[ColumnOverride]:
        t = self.tables.get(table_name)
        if t is None:
            return None
        return t.columns.get(col_name)

    def joint_groups_for(self, table_name: str) -> list:
        """Always empty in Community Edition."""
        return []

    def incoming_relationships(self, table_name: str) -> list:
        return []

    def outgoing_relationships(self, table_name: str) -> list:
        return []

    def validate_against_schema(self, schema: Schema) -> list[str]:
        warnings: list[str] = []
        schema_tables = {t.name: t for t in schema.tables}
        for table_name, table_ovr in self.tables.items():
            t = schema_tables.get(table_name)
            if t is None:
                warnings.append(
                    f"overrides reference unknown table '{table_name}' — ignored"
                )
                continue
            schema_cols = {c.name for c in t.columns}
            for col_name in table_ovr.columns:
                if col_name not in schema_cols:
                    warnings.append(
                        f"overrides reference unknown column "
                        f"'{table_name}.{col_name}' — ignored"
                    )
        for msg in warnings:
            log.warning(msg)
        return warnings


__all__ = ["ColumnOverride", "TableOverride", "Overrides"]
