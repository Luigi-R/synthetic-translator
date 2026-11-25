"""Ingester abstract base class.

All input handlers (SQL, API, PBIX, vision) share this contract. This is
what makes the tiered architecture possible: any source maps to Schema-IR.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from synthgen.ir.models import Schema
from synthgen.policy import Policy


class Ingester(ABC):
    """Base class for all ingesters."""

    name: str = "base"

    def __init__(self, policy: Optional[Policy] = None) -> None:
        # Strict by default — concrete ingesters that touch the network,
        # databases, or external services must consult self.policy first.
        self.policy = policy if policy is not None else Policy.strict()

    @abstractmethod
    def ingest(self, source: str) -> Schema:
        """Read `source` and return a populated Schema-IR.

        `source` is interpreted by the concrete ingester — for SQL it is a
        path to a .sql file or a raw DDL string; for API it is a URL; etc.
        """
        ...
