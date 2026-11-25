"""Ingesters — turn external artifacts into Schema-IR.

Every ingester implements `Ingester.ingest(source) -> Schema`. New sources
(JSON Schema, OpenAPI, PBIX, screenshots) plug in without touching other
parts of the codebase.
"""

from synthgen.ingest.base import Ingester
from synthgen.ingest.sql import SQLIngester

__all__ = ["Ingester", "SQLIngester"]
