"""Per-project policy — runtime rules the tool enforces.

Policy sits between the schema layer and anything with external side
effects: network, databases, file writes beyond the output directory,
raw-row retention. Every operation that would widen the tool's blast
radius must consult `self.policy` and refuse when the flag is off.

New flags default off so adding one never changes behavior for existing
callers; `Policy.strict()` is the shipped default.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    """Runtime capabilities. Strict defaults; opt in explicitly."""

    # Mode B / network capabilities.
    allow_db_execution: bool = False
    allow_api_calls: bool = False
    allow_vision_calls: bool = False
    max_egress_bytes: int = 0

    # Output formatting. False keeps PRICE columns numeric so downstream
    # consumers can parse them; True renders them as "1,234.56" strings.
    format_currency: bool = False

    # Mode B1 — retain raw rows in memory while SampleBasedGenerator fits
    # its joint model. B2 fingerprint drops rows immediately; B1 can't.
    allow_sample_retention: bool = False

    # SSRF guard — refuse to touch private / loopback / link-local IPs.
    # Cloud-metadata endpoints are hard-blocked regardless. See
    # synthgen/probe/safety.py.
    allow_private_urls: bool = False

    @classmethod
    def strict(cls) -> "Policy":
        """Default — nothing leaves the machine."""
        return cls()

    @classmethod
    def permissive(cls) -> "Policy":
        """Development-only — every capability on."""
        return cls(
            allow_db_execution=True,
            allow_api_calls=True,
            allow_vision_calls=True,
            max_egress_bytes=10 * 1024 * 1024,
            format_currency=False,
            allow_sample_retention=True,
            allow_private_urls=True,
        )


__all__ = ["Policy"]
