"""Semantic-hint handlers + value formatting — pure helpers.

Each handler takes `(Faker, Column, random.Random)` and returns a value,
so they're trivially testable and swappable. The indirection lets us
extend the hint catalogue without touching the generator's type-dispatch.

Also lives here: the monetary comma-formatter, and the identifier-like
fingerprint check — both small enough to share a module.

Importantly, nothing in here depends on `SchemaOnlyGenerator` or any
generator state — these are decoupled from the orchestrator so other
generators (B1 sample-based, future tiers) can share them.
"""

from __future__ import annotations

import random
from typing import Any, Callable

from faker import Faker

from synthgen.ir.models import Column, DataType, SemanticHint
# Community Edition: there is no probe module, so ColumnFingerprint is
# never a real type here. Stub it so the single `is_identifier_like`
# annotation still resolves. The function is only called on real
# fingerprints in the Pro edition; in Community it's imported for
# symbol compatibility with the shared schema_only.py.
class ColumnFingerprint: ...


# ----------------------------------------------------------------------
# Semantic hint handlers
# ----------------------------------------------------------------------
SemanticHandler = Callable[[Faker, Column, random.Random], Any]


def example_com_email(f: Faker, c: Column, r: random.Random) -> str:
    """Always-@example.com email. Keeps generated data unambiguously fake.

    `example.com` is reserved by RFC 2606 for documentation — no real mail
    server will ever route traffic to it, so a test suite that accidentally
    tries can't reach anyone.
    """
    user = f.user_name()
    user = "".join(ch for ch in user if ch.isalnum() or ch in "._-") or "user"
    return f"{user}@example.com"


def fictional_phone(f: Faker, c: Column, r: random.Random) -> str:
    """US fictional phone number in the 555-01xx range.

    The North American Numbering Plan reserves 555-01xx exclusively for
    fictional use — these numbers cannot be assigned to real subscribers,
    so a test harness that accidentally dials one hits nobody.
    """
    area = r.randint(201, 989)
    exchange = 555
    subscriber = r.randint(100, 199)  # keeps us in 555-01xx (0100-0199)
    return f"+1-{area}-{exchange}-0{subscriber}"


def price_value(f: Faker, c: Column, r: random.Random) -> Any:
    """Price value within the column's declared [min_value, max_value] bounds.

    Returned as a float; the final string formatting with commas happens
    centrally in `format_price` so integer PRICE columns get the same
    treatment when the policy enables formatting.
    """
    lo = c.min_value if c.min_value is not None else 1.0
    hi = c.max_value if c.max_value is not None else 9999.0
    # Scale defaults by the column type's natural magnitude when no bounds given.
    if c.min_value is None and c.max_value is None and c.type == DataType.BIGINT:
        # Likely cents or similar sub-unit storage; stay in a realistic range.
        return r.randint(100, 10_000_000)
    return round(r.uniform(lo, hi), 2)


def salary_value(f: Faker, c: Column, r: random.Random) -> Any:
    """Annual-salary-scale money within the column's declared bounds.

    Without this, a `salary DECIMAL(10,2)` column with no CHECK or
    overrides draws from the full 10-digit precision range and produces
    values like $73,703,768.61. Defaults here are a US-ish full-time
    annual band; explicit column bounds or an overrides min/max always
    win over them.
    """
    lo = c.min_value if c.min_value is not None else 35_000.0
    hi = c.max_value if c.max_value is not None else 250_000.0
    if lo > hi:
        lo, hi = hi, lo
    value = r.uniform(float(lo), float(hi))
    # Integer-typed salary columns (stored as whole dollars) shouldn't
    # come back with cents.
    if c.type in (DataType.SMALLINT, DataType.INTEGER, DataType.BIGINT):
        return int(round(value))
    return round(value, 2)


def semantic_handlers() -> dict[SemanticHint, SemanticHandler]:
    """Registry of hint → handler. Built fresh each time so lambdas don't
    accidentally share state across generators."""
    return {
        SemanticHint.EMAIL: example_com_email,
        SemanticHint.FIRST_NAME: lambda f, c, r: f.first_name(),
        SemanticHint.LAST_NAME: lambda f, c, r: f.last_name(),
        SemanticHint.FULL_NAME: lambda f, c, r: f.name(),
        SemanticHint.USERNAME: lambda f, c, r: f.user_name(),
        SemanticHint.PHONE: fictional_phone,
        SemanticHint.STREET_ADDRESS: lambda f, c, r: f.street_address(),
        SemanticHint.CITY: lambda f, c, r: f.city(),
        SemanticHint.STATE: lambda f, c, r: f.state(),
        SemanticHint.COUNTRY: lambda f, c, r: f.country(),
        SemanticHint.POSTAL_CODE: lambda f, c, r: f.postcode(),
        SemanticHint.COMPANY: lambda f, c, r: f.company(),
        SemanticHint.JOB_TITLE: lambda f, c, r: f.job(),
        SemanticHint.URL: lambda f, c, r: f.url(),
        SemanticHint.IP_ADDRESS: lambda f, c, r: f.ipv4(),
        SemanticHint.CURRENCY: lambda f, c, r: f.currency_code(),
        SemanticHint.PRICE: price_value,
        SemanticHint.SALARY: salary_value,
        SemanticHint.LATITUDE: lambda f, c, r: float(f.latitude()),
        SemanticHint.LONGITUDE: lambda f, c, r: float(f.longitude()),
        SemanticHint.CREATED_AT: lambda f, c, r: f.date_time_between(start_date="-2y", end_date="now"),
        SemanticHint.UPDATED_AT: lambda f, c, r: f.date_time_between(start_date="-30d", end_date="now"),
    }


# ----------------------------------------------------------------------
# Currency formatting
# ----------------------------------------------------------------------
def format_price(value: Any) -> Any:
    """Render a monetary value with thousands separators.

    Integer in → '123,456' (no decimals; keeps cent-based storage intact).
    Float in   → '1,234.56' (two decimals).
    None stays None so downstream NULL handling still works.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


# ----------------------------------------------------------------------
# Fingerprint-based classification
# ----------------------------------------------------------------------
# Threshold above which a column counts as "mostly unique" — i.e. the
# observed values are identifiers rather than categorical labels.
IDENTIFIER_UNIQUE_RATIO = 0.5


def is_identifier_like(fp: ColumnFingerprint) -> bool:
    """True when a fingerprinted column looks like identifiers, not an enum.

    Signals both must be present:
      * A consistent character-class pattern was inferred (so the column
        has structure the generator can reproduce).
      * The distinct value ratio is high — most observations were unique,
        which is the identifier shape, not an enum shape.
    """
    if not fp.pattern:
        return False
    if fp.n <= 0 or fp.distinct_count <= 0:
        return False
    return (fp.distinct_count / fp.n) >= IDENTIFIER_UNIQUE_RATIO


__all__ = [
    "SemanticHandler",
    "example_com_email",
    "fictional_phone",
    "price_value",
    "salary_value",
    "semantic_handlers",
    "format_price",
    "is_identifier_like",
    "IDENTIFIER_UNIQUE_RATIO",
    "derive_email_from_name",
]


# ----------------------------------------------------------------------
# Post-generation coherence: derive email from first_name + last_name
# ----------------------------------------------------------------------
_NAME_COLUMNS = ("first_name", "last_name")
_EMAIL_COLUMN = "email"


def _is_pinned(overrides, table_name: str, col_name: str) -> bool:
    """True if the user set an explicit values list on this column.

    We don't want to stomp an enum override; null_rate and min/max are
    fine to layer on top of a derived email.
    """
    if overrides is None:
        return False
    col = overrides.column(table_name, col_name)
    return col is not None and col.values is not None


def _slugify_name(s: str) -> str:
    """Lowercase + strip non-[a-z] characters so
    'O'Brien' -> 'obrien' and 'van der Berg' -> 'vanderberg'."""
    return "".join(ch for ch in s.lower() if "a" <= ch <= "z")


def derive_email_from_name(rows: list, table, overrides, rng) -> None:
    """Rewrite the email column in-place so it pairs with first/last name.

    Pattern:  '{first}.{last}{suffix}@example.com'
    where suffix is a small integer ensuring uniqueness WITHIN the table.
    Case-folded (amy.davenport42@), always under 64 chars for the local
    part (RFC 5321 limit).

    Trigger conditions (ALL must be true):
      * table has first_name, last_name, AND email columns
      * the email column is NOT user-pinned via overrides.values
      * table has no FK on the email column (FK integrity wins)

    Silently no-op otherwise. Email uniqueness constraint in the schema
    is honored by varying the numeric suffix.
    """
    col_names = {c.name for c in table.columns}
    if not all(n in col_names for n in _NAME_COLUMNS) \
            or _EMAIL_COLUMN not in col_names:
        return
    if _is_pinned(overrides, table.name, _EMAIL_COLUMN):
        return
    # FK on the email column means some parent table's value owns it.
    fk_cols = {c for fk in table.foreign_keys for c in fk.columns}
    if _EMAIL_COLUMN in fk_cols:
        return

    seen: set[str] = set()
    for row in rows:
        first = row.get("first_name")
        last = row.get("last_name")
        if not first or not last:
            continue
        local_base = f"{_slugify_name(str(first))}.{_slugify_name(str(last))}"
        if not local_base or local_base == ".":
            continue  # pathological names, leave existing email
        # RFC 5321: local part ≤ 64 chars. Leave room for a 3-digit suffix.
        local_base = local_base[:60]
        candidate = f"{local_base}@example.com"
        if candidate in seen:
            for _ in range(50):
                suffix = rng.randint(1, 9999)
                candidate = f"{local_base}{suffix}@example.com"
                if candidate not in seen:
                    break
        seen.add(candidate)
        row[_EMAIL_COLUMN] = candidate
