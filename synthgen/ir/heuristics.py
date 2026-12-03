"""Column heuristics shared by every ingester and generator.

If any module needs to decide "is this an ID column?" or "does this name
look like an email field?", the answer lives here. Keeping this logic
central prevents the ingesters and generators from drifting into
inconsistent behavior over time.
"""

from __future__ import annotations

import re
from typing import Optional

from synthgen.ir.models import Column, SemanticHint


# Default length for identifier-style VARCHAR columns when the spec only
# declares a loose maxLength bound. 16 chars gives 10^28 unique values at
# the ascii_lowercase+digits alphabet while staying visually tidy.
DEFAULT_ID_LENGTH: int = 16


# Priority list for picking a primary key. Lower-cased, exact match on
# property name after stripping the table-name prefix.
PK_NAMES: tuple[str, ...] = ("id", "sid", "uuid", "guid", "key")


# Name-based semantic hint inference. Ordered most-specific first so that
# "email_address" hits EMAIL before FULL_NAME catches "address".
SEMANTIC_PATTERNS: list[tuple[re.Pattern[str], SemanticHint]] = [
    (re.compile(r"(^|_)email(_|$)"),                              SemanticHint.EMAIL),
    (re.compile(r"(^|_)first[_]?name(_|$)"),                      SemanticHint.FIRST_NAME),
    (re.compile(r"(^|_)last[_]?name(_|$)|(^|_)surname(_|$)"),     SemanticHint.LAST_NAME),
    (re.compile(r"(^|_)(full[_]?)?name$"),                        SemanticHint.FULL_NAME),
    (re.compile(r"(^|_)user[_]?name(_|$)|(^|_)login(_|$)"),       SemanticHint.USERNAME),
    (re.compile(r"(^|_)phone(_|$)|(^|_)mobile(_|$)|(^|_)tel(_|$)"), SemanticHint.PHONE),
    (re.compile(r"(^|_)street(_|$)|(^|_)address(_line)?(_|$)"),   SemanticHint.STREET_ADDRESS),
    (re.compile(r"(^|_)city(_|$)|(^|_)town(_|$)"),                SemanticHint.CITY),
    (re.compile(r"(^|_)state(_|$)|(^|_)province(_|$)|(^|_)region(_|$)"), SemanticHint.STATE),
    (re.compile(r"(^|_)country(_|$)"),                            SemanticHint.COUNTRY),
    (re.compile(r"(^|_)(zip|postal)[_]?code(_|$)|(^|_)postcode(_|$)"), SemanticHint.POSTAL_CODE),
    (re.compile(r"(^|_)company(_|$)|(^|_)employer(_|$)|(^|_)organization(_|$)"), SemanticHint.COMPANY),
    (re.compile(r"(^|_)job[_]?title(_|$)|(^|_)position(_|$)|(^|_)role(_|$)"), SemanticHint.JOB_TITLE),
    (re.compile(r"(^|_)url(_|$)|(^|_)website(_|$)|(^|_)link(_|$)"), SemanticHint.URL),
    (re.compile(r"(^|_)ip[_]?(address)?(_|$)"),                   SemanticHint.IP_ADDRESS),
    # Salary-scale money. Must precede PRICE so a column named
    # e.g. "annual_compensation_total" is treated as salary-scale
    # (tens of thousands) rather than price-scale (single digits
    # to low thousands).
    (re.compile(r"(^|_)(salary|salaries|wage|wages|compensation|income)(_|$)"), SemanticHint.SALARY),
    (re.compile(r"(^|_)(price|amount|cost|total|fee|fees|subtotal|charge)(_|$)"), SemanticHint.PRICE),
    (re.compile(r"(^|_)currency(_|$)"),                           SemanticHint.CURRENCY),
    (re.compile(r"(^|_)lat(itude)?(_|$)"),                        SemanticHint.LATITUDE),
    (re.compile(r"(^|_)lon(gitude)?(_|$)|(^|_)lng(_|$)"),         SemanticHint.LONGITUDE),
    (re.compile(r"(^|_)created(_at|_on|_date)?$"),                SemanticHint.CREATED_AT),
    (re.compile(r"(^|_)updated(_at|_on|_date)?$|(^|_)modified(_at|_on|_date)?$"), SemanticHint.UPDATED_AT),
]


def infer_semantic_hint(column_name: str) -> Optional[SemanticHint]:
    """Guess a semantic hint from the column name. None if nothing matches."""
    normalized = column_name.lower()
    for pattern, hint in SEMANTIC_PATTERNS:
        if pattern.search(normalized):
            return hint
    return None


def looks_like_id_column(col: Column) -> bool:
    """True when this column semantically represents an identifier.

    PK columns always qualify; so do anything called `id` or ending in
    `_id`, `_sid`, or `_uuid`. This is the gate for ID-string length
    defaults in generators.
    """
    if col.primary_key:
        return True
    name = col.name.lower()
    return name == "id" or name.endswith(("_id", "_sid", "_uuid"))


def pick_primary_key(
    property_names: list[str],
    table_name: str,
    fk_cols: Optional[set[str]] = None,
) -> Optional[str]:
    """Pick the best primary-key column name, avoiding declared FK columns.

    Priority order:
      1. Exact-match on a known PK name (`id`, `sid`, `uuid`, `guid`, `key`)
      2. `<table>_<pk_name>` (e.g. `customer_id` on the `customer` table)
      3. Any property ending in `_<pk_name>` suffix
    """
    fk_cols = fk_cols or set()
    tname = table_name.lower()
    lowered = {name.lower(): name for name in property_names if name not in fk_cols}

    for cand in PK_NAMES:
        if cand in lowered:
            return lowered[cand]
    for cand in PK_NAMES:
        qualified = f"{tname}_{cand}"
        if qualified in lowered:
            return lowered[qualified]
    for cand in PK_NAMES:
        suffix = f"_{cand}"
        for low, orig in lowered.items():
            if low.endswith(suffix):
                return orig
    return None


__all__ = [
    "DEFAULT_ID_LENGTH",
    "PK_NAMES",
    "SEMANTIC_PATTERNS",
    "infer_semantic_hint",
    "looks_like_id_column",
    "pick_primary_key",
]
