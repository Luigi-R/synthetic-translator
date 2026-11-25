"""Generator abstract base class.

All generation modes (schema-only, fingerprint, sample-based) implement
this contract. Inputs: a Schema-IR. Outputs: rows keyed by table name.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

from synthgen.ir.models import Schema
from synthgen.overrides import Overrides
from synthgen.policy import Policy


class Generator(ABC):
    """Base class for all generators."""

    name: str = "base"

    def __init__(
        self,
        policy: Optional[Policy] = None,
        overrides: Optional[Overrides] = None,
    ) -> None:
        # Strict by default — generators that call out to sample data or
        # external services must consult self.policy first.
        self.policy = policy if policy is not None else Policy.strict()
        # Empty by default — concrete generators consult self.overrides
        # at value-selection time to honor row counts, distributions, etc.
        self.overrides = overrides if overrides is not None else Overrides.empty()

    @abstractmethod
    def generate(
        self,
        schema: Schema,
        rows_per_table: int = 100,
    ) -> dict[str, list[dict[str, Any]]]:
        """Produce synthetic rows for every table in the schema.

        Returns a dict keyed by (schema-qualified) table name, with each
        value a list of row dicts. Rows dict keys are column names.
        """
        ...
