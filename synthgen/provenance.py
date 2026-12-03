"""Provenance manifest for generation runs.

Every run of synthgen writes a `.synthgen_manifest.json` sidecar to the
output directory. The manifest records exactly what was done so the
synthetic data can never be confused for real data later: source spec,
spec SHA, policy settings, seed, timestamp, per-table row counts, tool
version. If a dataset ever leaves the generating team, this manifest is
how a downstream recipient confirms what it is and isn't.

Legal note: synthgen output under schema-only mode is not personal data
(no real records are ever read). Under future Mode B modes that sample
real data, this manifest will also carry an attestation about which
privacy preservation path (fingerprint vs sample-based) was used.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import socket
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from synthgen.policy import Policy


@dataclass
class RunManifest:
    """One generation run's provenance record."""

    tool: str = "synthgen"
    tool_version: str = "0.1.0"
    run_at_utc: str = ""
    source_type: str = ""           # "openapi" | "sql" | ...
    source_path: str = ""           # file path or URL
    source_sha256: Optional[str] = None
    seed: Optional[int] = None
    policy: dict[str, Any] = field(default_factory=dict)
    row_counts: dict[str, int] = field(default_factory=dict)
    tables: list[str] = field(default_factory=list)
    rng_locale: Optional[str] = None
    # Minimal environment capture — avoid anything that would identify
    # the user beyond what's needed to reproduce the run.
    environment: dict[str, str] = field(default_factory=dict)
    classification: str = "SYNTHETIC — not personal data (schema-only generation)"
    attestation: str = (
        "Rows in this dataset are synthetic. No real records were read "
        "or sampled to produce them. Do not treat as production data."
    )

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, sort_keys=False)


# Manifests are artifacts people share (attached to tickets, committed
# to test-fixture repos, handed to auditors). The machine name is
# identifying metadata that has no bearing on reproducibility, so it is
# OFF by default. Set SYNTHGEN_MANIFEST_HOSTNAME=1 when you specifically
# want run-provenance tied to a host.
def _environment_block() -> dict[str, str]:
    env = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    if os.environ.get("SYNTHGEN_MANIFEST_HOSTNAME") == "1":
        env["hostname"] = socket.gethostname()
    return env


def build_manifest(
    source_type: str,
    source_path: str,
    seed: Optional[int],
    policy: Policy,
    row_counts: dict[str, int],
    rng_locale: Optional[str] = None,
    classification: Optional[str] = None,
    attestation: Optional[str] = None,
) -> RunManifest:
    """Collect everything needed to describe this run."""
    kwargs: dict[str, Any] = dict(
        run_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        source_type=source_type,
        source_path=source_path,
        source_sha256=_sha256_of_source(source_path),
        seed=seed,
        policy=_policy_to_dict(policy),
        row_counts=dict(row_counts),
        tables=list(row_counts.keys()),
        rng_locale=rng_locale,
        environment=_environment_block(),
    )
    if classification is not None:
        kwargs["classification"] = classification
    if attestation is not None:
        kwargs["attestation"] = attestation
    return RunManifest(**kwargs)


def write_manifest(manifest: RunManifest, out_dir: str) -> str:
    """Serialize `manifest` to <out_dir>/.synthgen_manifest.json. Returns the path."""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, ".synthgen_manifest.json")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(manifest.to_json())
    return path


# ----------------------------------------------------------------------
# Internals
# ----------------------------------------------------------------------
def _sha256_of_source(source_path: str) -> Optional[str]:
    """SHA-256 of the source file. None for URL sources or unreadable paths."""
    if not source_path or not os.path.isfile(source_path):
        return None
    h = hashlib.sha256()
    with open(source_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(64 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _policy_to_dict(policy: Policy) -> dict[str, Any]:
    """Flatten the Policy dataclass to a plain dict."""
    return {
        "allow_db_execution": policy.allow_db_execution,
        "allow_api_calls": policy.allow_api_calls,
        "allow_vision_calls": policy.allow_vision_calls,
        "max_egress_bytes": policy.max_egress_bytes,
        "format_currency": policy.format_currency,
    }


__all__ = ["RunManifest", "build_manifest", "write_manifest"]
