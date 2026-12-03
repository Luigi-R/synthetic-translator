"""What works, what's refused, where the boundaries live.

This file is the ground truth for this edition's surface:

  * Generate up to 100 rows per table works end-to-end.
  * --rows above 100 refuses with a clear cap message.
  * Overrides without joint_groups work.
  * Overrides WITH joint_groups refuse with a "not included" message.
  * calibrate / probe / presets subcommands all exist and all exit non-zero
    with a "not included in this edition" message.
  * Parquet output and --stream refuse the same way.
  * FK integrity + composite PK uniqueness are preserved at the cap.
"""

from __future__ import annotations

import json
import re
import pathlib

import pytest
from click.testing import CliRunner

from synthgen import COMMUNITY_ROW_CAP, __version__
from synthgen.cli import main

# Phrase that appears in every "feature not included" error message.
_NOT_INCLUDED = "not included in this edition"
# Phrase that opens every row-cap refusal.
_ROW_CAP = "Row cap:"


_SCHEMA = """
CREATE TABLE customers (
    customer_id BIGINT PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE
);
CREATE TABLE orders (
    order_id BIGINT PRIMARY KEY,
    customer_id BIGINT NOT NULL REFERENCES customers(customer_id),
    total DECIMAL(10,2)
);
CREATE TABLE order_items (
    order_id BIGINT NOT NULL,
    product_id BIGINT NOT NULL,
    qty INTEGER,
    PRIMARY KEY (order_id, product_id),
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);
"""


# ----------------------------------------------------------------------
# Version + CLI wiring
# ----------------------------------------------------------------------
def test_version_tag():
    assert re.match(r"^\d+\.\d+\.\d+", __version__), __version__


def test_cli_version_flag():
    runner = CliRunner()
    r = runner.invoke(main, ["--version"])
    assert r.exit_code == 0
    assert __version__ in r.output
    assert "community" in r.output.lower()


# ----------------------------------------------------------------------
# Happy path: generate at the cap
# ----------------------------------------------------------------------
def test_generate_at_cap_works(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema),
        "--rows", str(COMMUNITY_ROW_CAP),
        "--out", str(out), "--format", "json", "--seed", "42",
    ])
    assert r.exit_code == 0, r.output
    assert (out / "customers.json").exists()
    assert (out / ".synthgen_manifest.json").exists()
    customers = json.loads((out / "customers.json").read_text())
    assert len(customers) == COMMUNITY_ROW_CAP


def test_manifest_classification_tags_community(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    out = tmp_path / "out"
    runner = CliRunner()
    runner.invoke(main, [
        "generate", "--schema", str(schema), "--rows", "50",
        "--out", str(out), "--format", "json", "--seed", "1",
    ])
    manifest = json.loads((out / ".synthgen_manifest.json").read_text())
    assert "community" in manifest["classification"].lower()


def test_fk_integrity_preserved(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema), "--rows", "100",
        "--out", str(out), "--format", "json", "--seed", "42",
    ])
    assert r.exit_code == 0
    cust_ids = {c["customer_id"] for c in json.loads((out / "customers.json").read_text())}
    orders = json.loads((out / "orders.json").read_text())
    for o in orders:
        assert o["customer_id"] in cust_ids, (
            f"FK orphan in community output: {o['customer_id']}"
        )


def test_composite_pk_unique(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    out = tmp_path / "out"
    runner = CliRunner()
    runner.invoke(main, [
        "generate", "--schema", str(schema), "--rows", "100",
        "--out", str(out), "--format", "json", "--seed", "42",
    ])
    items = json.loads((out / "order_items.json").read_text())
    pks = [(r["order_id"], r["product_id"]) for r in items]
    assert len(pks) == len(set(pks)), (
        f"composite PK duplicates: {len(pks) - len(set(pks))}"
    )


# ----------------------------------------------------------------------
# Row cap enforced
# ----------------------------------------------------------------------
def test_rows_above_cap_rejected(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema),
        "--rows", str(COMMUNITY_ROW_CAP + 1),
        "--out", str(out), "--format", "json",
    ])
    assert r.exit_code != 0
    assert str(COMMUNITY_ROW_CAP) in r.output
    assert _NOT_INCLUDED in r.output or _ROW_CAP in r.output


def test_overrides_rows_above_cap_rejected(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    overrides = tmp_path / "o.yaml"
    overrides.write_text(
        "tables:\n  customers:\n    rows: 500\n"
    )
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema),
        "--overrides", str(overrides),
        "--out", str(out), "--format", "json",
    ])
    assert r.exit_code != 0
    assert "500" in r.output
    assert _NOT_INCLUDED in r.output or _ROW_CAP in r.output


# ----------------------------------------------------------------------
# Overrides: basic works, joint_groups refused
# ----------------------------------------------------------------------
def test_basic_overrides_work(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(
        "CREATE TABLE t (id INT PRIMARY KEY, status VARCHAR(20));"
    )
    overrides = tmp_path / "o.yaml"
    overrides.write_text(
        "tables:\n"
        "  t:\n"
        "    columns:\n"
        "      status:\n"
        "        values: {active: 0.8, churn: 0.2}\n"
    )
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema),
        "--overrides", str(overrides),
        "--rows", "100",
        "--out", str(out), "--format", "json", "--seed", "42",
    ])
    assert r.exit_code == 0, r.output
    rows = json.loads((out / "t.json").read_text())
    statuses = {r["status"] for r in rows if r["status"]}
    assert statuses <= {"active", "churn"}


def test_joint_groups_in_overrides_refused(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    overrides = tmp_path / "o.yaml"
    overrides.write_text(
        "tables:\n"
        "  customers:\n"
        "    joint_groups:\n"
        "      - columns: [state, country]\n"
        "        values:\n"
        "          - {state: CA, country: USA}\n"
    )
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema),
        "--overrides", str(overrides),
        "--rows", "50",
        "--out", str(out), "--format", "json",
    ])
    assert r.exit_code != 0
    assert "joint_groups" in r.output
    assert _NOT_INCLUDED in r.output or _ROW_CAP in r.output


def test_relationships_in_overrides_refused(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    overrides = tmp_path / "o.yaml"
    overrides.write_text(
        "relationships:\n"
        "  - parent: {table: customers, column: customer_id}\n"
        "    child: {table: orders, column: customer_id}\n"
        "    cardinality: {min: 1, max: 5, distribution: uniform}\n"
    )
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema),
        "--overrides", str(overrides),
        "--rows", "50",
        "--out", str(out), "--format", "json",
    ])
    assert r.exit_code != 0
    assert "relationships" in r.output
    assert _NOT_INCLUDED in r.output or _ROW_CAP in r.output


# ----------------------------------------------------------------------
# Pro-only subcommands refuse with upgrade message
# ----------------------------------------------------------------------
@pytest.mark.parametrize("cmd", [
    ["calibrate"],
    ["probe"],
    ["presets"],
])
def test_pro_subcommand_refused(cmd):
    runner = CliRunner()
    r = runner.invoke(main, cmd)
    assert r.exit_code != 0
    assert _NOT_INCLUDED in r.output or _ROW_CAP in r.output
    assert _NOT_INCLUDED in r.output


# ----------------------------------------------------------------------
# Pro-only flags on generate
# ----------------------------------------------------------------------
def test_parquet_refused(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema),
        "--rows", "10",
        "--out", str(out), "--format", "parquet",
    ])
    assert r.exit_code != 0
    assert "Parquet" in r.output
    assert _NOT_INCLUDED in r.output or _ROW_CAP in r.output


def test_stream_refused(tmp_path):
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    out = tmp_path / "out"
    runner = CliRunner()
    r = runner.invoke(main, [
        "generate", "--schema", str(schema),
        "--rows", "10", "--stream",
        "--out", str(out), "--format", "json",
    ])
    assert r.exit_code != 0
    assert "Streaming" in r.output
    assert _NOT_INCLUDED in r.output or _ROW_CAP in r.output


# ----------------------------------------------------------------------
# Streaming helper method on the generator also refuses
# ----------------------------------------------------------------------
def test_generator_streaming_api_refuses():
    from synthgen.generate.schema_only import SchemaOnlyGenerator
    gen = SchemaOnlyGenerator(seed=0)
    with pytest.raises(RuntimeError, match=_NOT_INCLUDED):
        list(gen.generate_streaming(object(), rows_per_table=5))


# ----------------------------------------------------------------------
# The direct generator API honors the cap too
# ----------------------------------------------------------------------
def test_direct_generator_honors_cap():
    from synthgen.generate.schema_only import SchemaOnlyGenerator
    from synthgen.ingest.sql import SQLIngester
    schema = SQLIngester().ingest("CREATE TABLE t (id INT);")
    gen = SchemaOnlyGenerator(seed=0)
    with pytest.raises(ValueError, match=_ROW_CAP):
        gen.generate(schema, rows_per_table=200)
