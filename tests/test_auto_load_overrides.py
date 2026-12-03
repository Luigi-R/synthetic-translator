"""Auto-load ./synthgen.yaml when --overrides isn't passed.

Convention-over-configuration: one less CLI flag in the common case.
"""

from __future__ import annotations

import os

import yaml
from click.testing import CliRunner

from synthgen.cli import main


_SCHEMA = """
CREATE TABLE t (id BIGINT PRIMARY KEY, status VARCHAR(20));
"""


def _pin_status_yaml():
    return yaml.safe_dump({
        "tables": {"t": {"columns": {"status": {"values": {"pinned": 1.0}}}}}
    })


def _run_generate(tmp_path, cwd, extra_args=None):
    """Invoke `synthgen generate` with cwd inside `cwd`. Returns CliRunner result."""
    schema = tmp_path / "s.sql"
    schema.write_text(_SCHEMA)
    runner = CliRunner()
    args = [
        "generate",
        "--schema", str(schema),
        "--rows", "10",
        "--out", str(tmp_path / "out"),
        "--format", "json",
        "--seed", "1",
    ] + (extra_args or [])
    old_cwd = os.getcwd()
    try:
        os.chdir(cwd)
        return runner.invoke(main, args)
    finally:
        os.chdir(old_cwd)


def test_auto_loads_synthgen_yaml_from_cwd(tmp_path):
    cwd = tmp_path / "work"
    cwd.mkdir()
    (cwd / "synthgen.yaml").write_text(_pin_status_yaml())

    result = _run_generate(tmp_path, cwd)
    assert result.exit_code == 0, result.output
    assert "Auto-loaded ./synthgen.yaml" in result.output

    import json
    rows = json.loads((tmp_path / "out" / "t.json").read_text())
    assert {r["status"] for r in rows} == {"pinned"}


def test_no_auto_load_when_file_missing(tmp_path):
    cwd = tmp_path / "work"
    cwd.mkdir()  # no synthgen.yaml
    result = _run_generate(tmp_path, cwd)
    assert result.exit_code == 0, result.output
    assert "Auto-loaded" not in result.output


def test_explicit_overrides_wins_over_auto_load(tmp_path):
    cwd = tmp_path / "work"
    cwd.mkdir()
    # Auto-load candidate pins to "pinned"
    (cwd / "synthgen.yaml").write_text(_pin_status_yaml())
    # Explicit --overrides pins to "explicit"
    explicit = tmp_path / "explicit.yaml"
    explicit.write_text(yaml.safe_dump({
        "tables": {"t": {"columns": {"status": {"values": {"explicit": 1.0}}}}}
    }))

    result = _run_generate(tmp_path, cwd, ["--overrides", str(explicit)])
    assert result.exit_code == 0, result.output
    assert "Auto-loaded" not in result.output

    import json
    rows = json.loads((tmp_path / "out" / "t.json").read_text())
    assert {r["status"] for r in rows} == {"explicit"}
