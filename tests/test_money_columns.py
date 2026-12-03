"""Money-column semantic hints (0.1.1).

Two things pinned here:

1. `salary`-family columns get the SALARY hint and land in a realistic
   annual band instead of drawing from the full DECIMAL precision range.
   Before 0.1.1, `salary DECIMAL(10,2)` with no overrides produced values
   like $73,703,768.61.

2. The SQL ingester uses the SHARED `heuristics.infer_semantic_hint`.
   It previously carried a private copy of the pattern table, so any
   pattern added to heuristics.py silently did nothing for SQL-ingested
   schemas. This test fails loudly if that duplication ever comes back.
"""

from __future__ import annotations

import pytest

from synthgen.generate.schema_only import SchemaOnlyGenerator
from synthgen.ingest.sql import SQLIngester
from synthgen.ir.heuristics import infer_semantic_hint
from synthgen.ir.models import SemanticHint
from synthgen.overrides import ColumnOverride, Overrides, TableOverride


# ----------------------------------------------------------------------
# 1. The regression that started it all
# ----------------------------------------------------------------------
def test_salary_without_overrides_is_realistic():
    schema = SQLIngester().ingest(
        "CREATE TABLE e (id BIGINT PRIMARY KEY, salary DECIMAL(10,2) NOT NULL);"
    )
    rows = SchemaOnlyGenerator(seed=42).generate(schema, rows_per_table=100)["e"]
    sal = [r["salary"] for r in rows]
    assert max(sal) < 1_000_000, (
        f"salary should stay in an annual band without overrides; "
        f"max was ${max(sal):,.2f}"
    )
    assert min(sal) > 1_000, f"salary floor too low: ${min(sal):,.2f}"


@pytest.mark.parametrize("col_name", [
    "salary", "annual_salary", "base_salary", "salaries",
    "wage", "hourly_wage", "wages", "compensation", "income",
])
def test_salary_family_names_get_salary_hint(col_name):
    assert infer_semantic_hint(col_name) == SemanticHint.SALARY


@pytest.mark.parametrize("col_name", [
    "price", "unit_price", "amount", "total", "cost",
    "fee", "fees", "subtotal", "charge",
])
def test_price_family_names_get_price_hint(col_name):
    assert infer_semantic_hint(col_name) == SemanticHint.PRICE


# ----------------------------------------------------------------------
# 2. The DRY guard — SQL ingester must use the shared table
# ----------------------------------------------------------------------
def test_sql_ingester_uses_shared_heuristics():
    """Guards against re-introducing a private pattern table in sql.py.

    If someone copies the pattern list back into the ingester, new
    patterns added to heuristics.py stop reaching SQL schemas and this
    test catches it.
    """
    from synthgen.ingest import sql as sql_mod
    assert not hasattr(sql_mod, "_SEMANTIC_PATTERNS"), (
        "sql.py has re-introduced a private _SEMANTIC_PATTERNS table. "
        "Import infer_semantic_hint from synthgen.ir.heuristics instead."
    )
    assert not hasattr(sql_mod, "_infer_semantic_hint"), (
        "sql.py has re-introduced a private _infer_semantic_hint. "
        "Use the shared synthgen.ir.heuristics.infer_semantic_hint."
    )


def test_sql_ingested_salary_column_carries_hint():
    """End-to-end: a SQL-ingested salary column must carry the hint."""
    schema = SQLIngester().ingest(
        "CREATE TABLE e (id BIGINT PRIMARY KEY, salary DECIMAL(10,2));"
    )
    col = [c for c in schema.tables[0].columns if c.name == "salary"][0]
    assert col.semantic_hint == SemanticHint.SALARY


# ----------------------------------------------------------------------
# 3. Precedence — explicit bounds still beat the smart default
# ----------------------------------------------------------------------
def test_overrides_beat_salary_default():
    schema = SQLIngester().ingest(
        "CREATE TABLE e (id BIGINT PRIMARY KEY, salary DECIMAL(10,2) NOT NULL);"
    )
    ovr = Overrides(tables={
        "e": TableOverride(columns={
            "salary": ColumnOverride(min=1000, max=2000),
        }),
    })
    rows = SchemaOnlyGenerator(seed=0, overrides=ovr).generate(
        schema, rows_per_table=50
    )["e"]
    sal = [r["salary"] for r in rows]
    assert all(1000 <= v <= 2000 for v in sal), (
        f"explicit overrides must win; got range "
        f"[{min(sal):,.2f}, {max(sal):,.2f}]"
    )


def test_integer_salary_column_has_no_cents():
    schema = SQLIngester().ingest(
        "CREATE TABLE e (id BIGINT PRIMARY KEY, salary INTEGER NOT NULL);"
    )
    rows = SchemaOnlyGenerator(seed=7).generate(schema, rows_per_table=30)["e"]
    for r in rows:
        assert isinstance(r["salary"], int), (
            f"INTEGER salary column should yield int, got {type(r['salary'])}"
        )
