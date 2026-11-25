"""Generators — turn Schema-IR into synthetic rows.

Ships ``SchemaOnlyGenerator`` only. ``SampleBasedGenerator`` (copula /
SDV engines) is not included in this edition.
"""

from synthgen.generate.base import Generator
from synthgen.generate.schema_only import SchemaOnlyGenerator

__all__ = ["Generator", "SchemaOnlyGenerator"]
