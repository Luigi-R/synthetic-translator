"""Default null_rate is 0.0 — nullable columns are 100% populated
unless overrides say otherwise. Pins the 0.1.1 behavior change.
"""

from __future__ import annotations

from synthgen.generate.schema_only import SchemaOnlyGenerator
from synthgen.ingest.sql import SQLIngester
from synthgen.overrides import ColumnOverride, Overrides, TableOverride


def test_nullable_column_has_no_nulls_by_default():
    schema = SQLIngester().ingest("""
    CREATE TABLE t (
        id BIGINT PRIMARY KEY,
        phone VARCHAR(32)  -- nullable; no NOT NULL
    );
    """)
    data = SchemaOnlyGenerator(seed=0).generate(schema, rows_per_table=100)
    nulls = sum(1 for r in data["t"] if r["phone"] is None)
    assert nulls == 0, (
        f"default null_rate should be 0 in 0.1.1; got {nulls}/100 nulls"
    )


def test_user_null_rate_override_still_honored():
    schema = SQLIngester().ingest("""
    CREATE TABLE t (
        id BIGINT PRIMARY KEY,
        phone VARCHAR(32)
    );
    """)
    ovr = Overrides(tables={
        "t": TableOverride(columns={
            "phone": ColumnOverride(null_rate=1.0),
        }),
    })
    data = SchemaOnlyGenerator(seed=0, overrides=ovr).generate(
        schema, rows_per_table=50
    )
    nulls = sum(1 for r in data["t"] if r["phone"] is None)
    assert nulls == 50, (
        f"override null_rate=1.0 should give all nulls; got {nulls}/50"
    )


def test_user_partial_null_rate_honored():
    schema = SQLIngester().ingest("""
    CREATE TABLE t (
        id BIGINT PRIMARY KEY,
        phone VARCHAR(32)
    );
    """)
    ovr = Overrides(tables={
        "t": TableOverride(columns={
            "phone": ColumnOverride(null_rate=0.30),
        }),
    })
    # Community edition caps at 100 rows; binomial noise at n=100,
    # p=0.30 is ±~9 points at 2σ, so use a loose bound.
    data = SchemaOnlyGenerator(seed=0, overrides=ovr).generate(
        schema, rows_per_table=100
    )
    null_ratio = sum(1 for r in data["t"] if r["phone"] is None) / 100
    assert 0.18 < null_ratio < 0.42, (
        f"expected ~0.30 null rate, got {null_ratio}"
    )


def test_not_null_columns_still_populated():
    """Sanity: columns declared NOT NULL stay NOT NULL regardless of defaults."""
    schema = SQLIngester().ingest("""
    CREATE TABLE t (
        id BIGINT PRIMARY KEY,
        name VARCHAR(64) NOT NULL
    );
    """)
    data = SchemaOnlyGenerator(seed=0).generate(schema, rows_per_table=100)
    nulls = sum(1 for r in data["t"] if r["name"] is None)
    assert nulls == 0
