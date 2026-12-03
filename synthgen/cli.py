"""synthgen CLI — schema-only synthetic data generation.

Free tier: schema-only generation (SQL DDL or OpenAPI), FK integrity,
CSV / JSON output, basic per-column overrides, capped at 100 rows per
table. Semantic hints keep emails as @example.com and phones in the
NANP fictional range, so the output can't be mistaken for real data.

Features not included in this edition (each exits non-zero with a
"not included" message if invoked):
  * calibrate (per-column, cross-column, numeric correlation)
  * probe (fingerprint / sample modes)
  * presets (ecommerce / saas / fintech)
  * --stream
  * --format parquet
  * --overrides with joint_groups / relationships
"""

from __future__ import annotations

import csv
import json
import os
from datetime import date, datetime
from typing import Any, Optional

import click

from synthgen import COMMUNITY_ROW_CAP, EDITION, __version__
from synthgen.generate.schema_only import SchemaOnlyGenerator
from synthgen.ingest.sql import SQLIngester
from synthgen.ingest.openapi import OpenAPIIngester
from synthgen.overrides import Overrides
from synthgen.policy import Policy
from synthgen.provenance import build_manifest, write_manifest


_UNAVAILABLE_IN_THIS_EDITION = {
    "calibrate": "Calibration (per-column KS / TV, cross-column joints, "
                 "numeric correlation preservation)",
    "probe": "Live-API probing (fingerprint / sample modes)",
    "presets": "Built-in preset library (ecommerce, saas, fintech)",
}


def _not_in_this_edition(feature_key: str) -> None:
    desc = _UNAVAILABLE_IN_THIS_EDITION.get(feature_key, feature_key)
    click.secho(
        f"\n  {desc} is not included in this edition.\n",
        fg="yellow",
    )
    raise click.exceptions.Exit(code=2)


@click.group()
@click.version_option(package_name="synthgen", version=__version__,
                      prog_name=f"synthgen ({EDITION})")
def main() -> None:
    """synthgen — synthetic data from your schemas (Community Edition)."""


# ----------------------------------------------------------------------
# generate — the one real subcommand
# ----------------------------------------------------------------------
@main.command()
@click.option("--schema", "schema_path",
              type=click.Path(exists=True, dir_okay=False, readable=True),
              help="Path to a .sql file with CREATE TABLE DDL.")
@click.option("--openapi", "openapi_source",
              help="Path or URL to an OpenAPI 3.x / Swagger 2.0 spec.")
@click.option("--dialect",
              help="SQL dialect hint for sqlglot (postgres, mysql, ...).")
@click.option("--rows", default=100, show_default=True, type=int,
              help=f"Rows per table. Community Edition cap: {COMMUNITY_ROW_CAP}.")
@click.option("--out", "out_dir", default="./out", show_default=True,
              type=click.Path(file_okay=False, writable=True))
@click.option("--format", "output_format", default="csv", show_default=True,
              type=click.Choice(["csv", "json", "parquet"], case_sensitive=False),
              help="Output format. Parquet is not included in this edition.")
@click.option("--stream", "stream_mode", is_flag=True,
              help="(Pro) Bounded-memory streaming output.")
@click.option("--seed", default=None, type=int,
              help="Seed for reproducibility.")
@click.option("--overrides", "overrides_path",
              type=click.Path(exists=True, dir_okay=False, readable=True),
              help="YAML file of per-column overrides. Joint groups are Pro.")
def generate(
    schema_path: Optional[str],
    openapi_source: Optional[str],
    dialect: Optional[str],
    rows: int,
    out_dir: str,
    output_format: str,
    stream_mode: bool,
    seed: Optional[int],
    overrides_path: Optional[str],
) -> None:
    """Parse a schema and emit synthetic data (schema-only)."""
    # Pro flag guards.
    if stream_mode:
        _not_in_this_edition("Streaming output")
    if output_format.lower() == "parquet":
        _not_in_this_edition("Parquet output")

    # Exactly one source.
    if not schema_path and not openapi_source:
        raise click.ClickException("One of --schema or --openapi is required.")
    if schema_path and openapi_source:
        raise click.ClickException("Pass --schema OR --openapi, not both.")

    # Load + validate overrides. If --overrides wasn't passed, look
    # for a ./synthgen.yaml in the current directory and auto-load it
    # (convention over configuration — one-less flag for the common case).
    overrides = None
    effective_overrides_path = overrides_path
    if effective_overrides_path is None and os.path.isfile("./synthgen.yaml"):
        effective_overrides_path = "./synthgen.yaml"
        click.echo("Auto-loaded ./synthgen.yaml  "
                   "(pass --overrides to use a different file)")
    if effective_overrides_path:
        try:
            overrides = Overrides.from_yaml(effective_overrides_path)
        except ValueError as e:
            raise click.ClickException(str(e))

    # Parse schema.
    if schema_path:
        source_type = "sql"
        source_path = schema_path
        schema = SQLIngester(dialect=dialect).ingest(
            open(schema_path, encoding="utf-8").read()
        )
    else:
        source_type = "openapi"
        source_path = openapi_source
        schema = OpenAPIIngester().ingest(openapi_source)

    click.echo(f"synthgen Community Edition  ({EDITION}, v{__version__})")
    click.echo(f"Policy: schema-only, no network, {COMMUNITY_ROW_CAP}-row cap")
    click.echo(f"Parsed {len(schema)} table(s) from {source_path}")
    for t in schema.tables:
        pk = ",".join(t.effective_primary_key()) or "-"
        click.echo(f"  • {t.name}  cols={len(t.columns)}  pk=[{pk}]  "
                   f"fks={len(t.foreign_keys)}")

    # Generate. The generator raises a friendly error on --rows > cap.
    generator = SchemaOnlyGenerator(
        seed=seed, policy=Policy.strict(), overrides=overrides,
    )
    try:
        data = generator.generate(schema, rows_per_table=rows)
    except ValueError as e:
        # Row-cap violation — pretty-print.
        raise click.ClickException(str(e))

    # Write.
    os.makedirs(out_dir, exist_ok=True)
    row_counts: dict[str, int] = {}
    for table_name, rows_list in data.items():
        safe = table_name.replace(".", "__")
        path = os.path.join(out_dir, f"{safe}.{output_format.lower()}")
        if output_format.lower() == "csv":
            _write_csv(path, rows_list)
        else:
            _write_json(path, rows_list)
        row_counts[table_name] = len(rows_list)

    for table_name, count in row_counts.items():
        click.echo(f"  → wrote {count:>4} rows to "
                   f"{os.path.join(out_dir, table_name.replace('.', '__'))}"
                   f".{output_format.lower()}")

    total = sum(row_counts.values())
    click.echo(f"Done. {total} rows total across {len(row_counts)} table(s).")

    manifest = build_manifest(
        source_type=source_type,
        source_path=str(source_path),
        seed=seed,
        policy=Policy.strict(),
        row_counts=row_counts,
        classification=f"SYNTHETIC — not personal data "
                       f"(synthgen {EDITION} v{__version__}, schema-only)",
    )
    manifest_path = write_manifest(manifest, out_dir)
    click.echo(f"Manifest at {manifest_path}")

    # Intentionally no upsell banner — the row cap speaks for itself.


# ----------------------------------------------------------------------
# Pro-only subcommand stubs
# ----------------------------------------------------------------------
@main.command("calibrate")
def calibrate_cmd() -> None:
    """(Pro) Grade synthetic output against a reference dataset."""
    _not_in_this_edition("calibrate")


@main.command("probe")
def probe_cmd() -> None:
    """(Pro) Probe a live API for fingerprints or samples."""
    _not_in_this_edition("probe")


@main.command("presets")
@click.argument("name", required=False)
def presets_cmd(name: Optional[str]) -> None:
    """(Pro) List or print built-in preset bundles."""
    _not_in_this_edition("presets")


# ----------------------------------------------------------------------
# Writers (same code path as Pro, no compression)
# ----------------------------------------------------------------------
def _write_csv(path: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        open(path, "w").close()
        return
    fieldnames = list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for row in rows:
            w.writerow({k: _stringify(v) for k, v in row.items()})


def _write_json(path: str, rows: list[dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=2, default=str)


def _stringify(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


# ----------------------------------------------------------------------
# `synthgen demo` — zero-flag first run
# ----------------------------------------------------------------------
@main.command("demo")
@click.option("--out", "out_dir", default=None,
              type=click.Path(file_okay=False, writable=True),
              help="Where to write. Defaults to a temp directory.")
@click.option("--rows", default=25, show_default=True, type=int,
              help="Rows per table.")
@click.option("--format", "output_format", default="json", show_default=True,
              type=click.Choice(["csv", "json"], case_sensitive=False))
def demo_cmd(out_dir, rows, output_format):
    """Generate sample data from a bundled schema. No setup required.

    Runs the bundled HR example (3 FK-linked tables) so you can see what
    output looks like before wiring up your own schema.
    """
    import tempfile
    from importlib import resources

    if rows > COMMUNITY_ROW_CAP:
        raise click.ClickException(
            f"Row cap: this edition generates at most {COMMUNITY_ROW_CAP} "
            f"rows per table (asked for {rows}). Lower --rows to continue."
        )

    # Read the bundled schema out of package data so this works from any
    # directory and from inside a wheel.
    try:
        schema_text = (
            resources.files("synthgen")
            .joinpath("examples/hr_schema.sql")
            .read_text(encoding="utf-8")
        )
    except (FileNotFoundError, ModuleNotFoundError, AttributeError) as e:
        raise click.ClickException(
            f"Bundled demo schema is missing from this install ({e}). "
            f"Reinstall with: pip install --force-reinstall schema-to-synth"
        )

    if out_dir is None:
        out_dir = tempfile.mkdtemp(prefix="synthgen-demo-")

    click.echo(f"synthgen demo  (v{__version__})")
    click.echo("Schema: bundled HR example "
               "(departments \u2192 employees \u2192 payroll_events)")
    click.echo()

    schema = SQLIngester().ingest(schema_text)
    generator = SchemaOnlyGenerator(seed=42, policy=Policy.strict())
    data = generator.generate(schema, rows_per_table=rows)

    os.makedirs(out_dir, exist_ok=True)
    for table_name, rows_list in data.items():
        safe = table_name.replace(".", "__")
        path = os.path.join(out_dir, f"{safe}.{output_format.lower()}")
        if output_format.lower() == "csv":
            _write_csv(path, rows_list)
        else:
            _write_json(path, rows_list)
        click.echo(f"  \u2192 {len(rows_list):>4} rows  {path}")

    # Demo writes a manifest too — provenance is a headline feature and
    # the first-run experience should show it, not hide it.
    manifest = build_manifest(
        source_type="sql",
        source_path="<bundled hr_schema.sql>",
        seed=42,
        policy=Policy.strict(),
        row_counts={k: len(v) for k, v in data.items()},
        classification=f"SYNTHETIC \u2014 not personal data "
                       f"(synthgen {EDITION} v{__version__}, schema-only)",
    )
    manifest_path = write_manifest(manifest, out_dir)
    click.echo(f"  \u2192 manifest  {manifest_path}")

    # Show one row so the user sees the shape without opening a file.
    employees = data.get("employees") or next(iter(data.values()), [])
    if employees:
        click.echo()
        click.echo("Sample row:")
        for k, v in list(employees[0].items())[:8]:
            click.echo(f"  {k:<18} {v}")

    click.echo()
    click.echo("Next: point it at your own schema \u2014")
    click.echo("  synthgen generate --schema your_schema.sql --out out/")


if __name__ == "__main__":
    main()
