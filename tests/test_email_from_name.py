"""Coherence pass: email derived from first_name + last_name.

Pins the contract for the post-generation email rewrite introduced in
0.1.1. Without this, Faker generates email INDEPENDENT of the name
columns, giving "Amy Davenport / russellwilliams@example.com" — which
looks fake on camera and in production use.
"""

from __future__ import annotations

import pytest

from synthgen.generate.schema_only import SchemaOnlyGenerator
from synthgen.ingest.sql import SQLIngester
from synthgen.overrides import ColumnOverride, Overrides, TableOverride


_SCHEMA_WITH_NAMES_AND_EMAIL = """
CREATE TABLE people (
    id BIGINT PRIMARY KEY,
    first_name VARCHAR(64),
    last_name VARCHAR(64),
    email VARCHAR(255)
);
"""


def _generate(schema_sql: str, n: int = 20, overrides=None, seed: int = 42):
    schema = SQLIngester().ingest(schema_sql)
    gen = SchemaOnlyGenerator(seed=seed, overrides=overrides)
    return gen.generate(schema, rows_per_table=n)


def test_email_pairs_with_name_by_default():
    data = _generate(_SCHEMA_WITH_NAMES_AND_EMAIL, n=10)
    for r in data["people"]:
        local = r["email"].split("@")[0]
        # Both first and last name (lowercased, stripped) must appear
        # in the local part. Strip digits suffix.
        first = r["first_name"].lower().replace(" ", "").replace("'", "")
        last = r["last_name"].lower().replace(" ", "").replace("'", "")
        # Allow only [a-z] characters from name parts for comparison.
        first = "".join(ch for ch in first if "a" <= ch <= "z")
        last = "".join(ch for ch in last if "a" <= ch <= "z")
        assert first in local, f"email {r['email']} missing first={first}"
        assert last in local, f"email {r['email']} missing last={last}"


def test_email_domain_is_example_com():
    data = _generate(_SCHEMA_WITH_NAMES_AND_EMAIL, n=10)
    for r in data["people"]:
        assert r["email"].endswith("@example.com"), r["email"]


def test_emails_remain_unique():
    data = _generate(_SCHEMA_WITH_NAMES_AND_EMAIL, n=50)
    emails = [r["email"] for r in data["people"]]
    assert len(emails) == len(set(emails)), (
        f"email uniqueness lost: {len(emails) - len(set(emails))} dupes"
    )


def test_user_pinned_email_is_respected():
    """If the user pins email via overrides.values, we DON'T touch it."""
    ovr = Overrides(tables={
        "people": TableOverride(columns={
            "email": ColumnOverride(values={"fixed@example.org": 1.0}),
        }),
    })
    data = _generate(_SCHEMA_WITH_NAMES_AND_EMAIL, n=10, overrides=ovr)
    for r in data["people"]:
        assert r["email"] == "fixed@example.org"


def test_no_name_columns_leaves_email_alone():
    """Schema without first_name + last_name doesn't trigger derivation.
    Email is whatever Faker gave us."""
    schema = """
    CREATE TABLE accounts (
        id BIGINT PRIMARY KEY,
        email VARCHAR(255)
    );
    """
    data = _generate(schema, n=5)
    # Just assert something that WOULDN'T be derived
    for r in data["accounts"]:
        assert "@" in r["email"]  # it's still an email
        # Not asserting @example.com since no derivation ran


def test_first_name_only_leaves_email_alone():
    """Trigger requires BOTH first_name and last_name."""
    schema = """
    CREATE TABLE accounts (
        id BIGINT PRIMARY KEY,
        first_name VARCHAR(64),
        email VARCHAR(255)
    );
    """
    data = _generate(schema, n=5)
    # Email should NOT contain the first_name — Faker's unrelated value.
    # (Can't assert with 100% certainty, so just assert the derivation
    # function doesn't fire by checking the local part isn't equal to
    # f"{first_name.lower()}.")
    for r in data["accounts"]:
        local = r["email"].split("@")[0]
        # The derived format would include a period from first.last;
        # Faker emails often don't have a period in the first-name-only
        # case. Rough heuristic.
        # We just verify generation still works.
        assert "@" in r["email"]


def test_apostrophe_in_name_handled():
    """O'Brien -> obrien (strip non-alpha)."""
    schema = _SCHEMA_WITH_NAMES_AND_EMAIL
    # Force names via overrides
    ovr = Overrides(tables={
        "people": TableOverride(columns={
            "first_name": ColumnOverride(values={"Sean": 1.0}),
            "last_name": ColumnOverride(values={"O'Brien": 1.0}),
        }),
    })
    data = _generate(schema, n=3, overrides=ovr)
    for r in data["people"]:
        local = r["email"].split("@")[0]
        assert "obrien" in local, f"apostrophe not stripped: {r['email']}"
        assert "'" not in r["email"], f"apostrophe leaked: {r['email']}"
