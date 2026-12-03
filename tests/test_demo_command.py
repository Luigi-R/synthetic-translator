"""`synthgen demo` — zero-flag first-run experience."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from synthgen import COMMUNITY_ROW_CAP
from synthgen.cli import main


def test_demo_runs_with_no_flags(tmp_path):
    runner = CliRunner()
    r = runner.invoke(main, ["demo", "--out", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert "Sample row:" in r.output
    assert (tmp_path / "employees.json").exists()


def test_demo_output_is_coherent(tmp_path):
    """The whole point of demo is showing GOOD output. Guard the qualities
    a first-time user judges us on."""
    runner = CliRunner()
    r = runner.invoke(main, ["demo", "--out", str(tmp_path), "--rows", "50"])
    assert r.exit_code == 0, r.output
    emp = json.loads((tmp_path / "employees.json").read_text())

    for row in emp:
        # Email derives from name (no "Amy Davenport / russellwilliams@")
        local = row["email"].split("@")[0]
        first = "".join(c for c in row["first_name"].lower() if c.isalpha())
        assert first in local, f"email/name mismatch: {row['email']}"
        # Reserved domain
        assert row["email"].endswith("@example.com")
        # Fictional phone range
        assert "555" in row["phone"]
        # Realistic salary (the $73M regression)
        assert 1_000 < row["salary"] < 1_000_000, row["salary"]
        # No stray nulls in the demo output
        assert row["first_name"] is not None
        assert row["last_name"] is not None


def test_demo_fk_integrity(tmp_path):
    runner = CliRunner()
    r = runner.invoke(main, ["demo", "--out", str(tmp_path), "--rows", "40"])
    assert r.exit_code == 0, r.output
    depts = {d["dept_id"] for d in json.loads((tmp_path / "departments.json").read_text())}
    emps = json.loads((tmp_path / "employees.json").read_text())
    emp_ids = {e["employee_id"] for e in emps}
    events = json.loads((tmp_path / "payroll_events.json").read_text())

    assert all(e["dept_id"] in depts for e in emps), "employee->dept FK orphan"
    assert all(v["employee_id"] in emp_ids for v in events), "event->employee FK orphan"


def test_demo_respects_row_cap(tmp_path):
    runner = CliRunner()
    r = runner.invoke(main, [
        "demo", "--out", str(tmp_path), "--rows", str(COMMUNITY_ROW_CAP + 1),
    ])
    assert r.exit_code != 0
    assert "Row cap:" in r.output


def test_demo_csv_format(tmp_path):
    runner = CliRunner()
    r = runner.invoke(main, ["demo", "--out", str(tmp_path), "--format", "csv"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "employees.csv").exists()


def test_demo_is_deterministic(tmp_path):
    """demo uses a fixed seed so docs/screenshots stay stable."""
    runner = CliRunner()
    a = tmp_path / "a"
    b = tmp_path / "b"
    runner.invoke(main, ["demo", "--out", str(a), "--rows", "20"])
    runner.invoke(main, ["demo", "--out", str(b), "--rows", "20"])
    assert (a / "employees.json").read_text() == (b / "employees.json").read_text()


def test_bundled_schema_is_importable_package_data():
    """The schema must be reachable via importlib.resources, not a relative
    path — otherwise `synthgen demo` breaks when run from another directory
    or from inside a wheel."""
    from importlib import resources
    text = (
        resources.files("synthgen")
        .joinpath("examples/hr_schema.sql")
        .read_text(encoding="utf-8")
    )
    assert "CREATE TABLE employees" in text
