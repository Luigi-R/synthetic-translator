# Design decisions

Why the project is shaped the way it is. Code explains *what*; this
explains *why*, so a future change doesn't quietly undo a deliberate
tradeoff.

Newest first.

---

## D-008 — Two repositories, not one

**Date:** 2026-12-03

This repository is public and contains the Community Edition only. The
full edition — calibration, probe modes, streaming/Parquet, preset
library, joint groups, HMAC audit logs — lives in a separate private
repository.

**Why:** Elastic 2.0 is a *source-available* licence; the community
edition is meant to be read, audited, and forked. A reviewer asking
"where's the source?" is the single most common objection for a tool
handling schema metadata. But the paid feature set is the business.
Git history is permanent — one accidental commit of the private
codebase to a public repo would be unrecoverable.

**Guard:** a manifest check runs before any public push and aborts if a
Pro-only module name or directory appears in the file set.

---

## D-007 — Overclaims removed from all public copy

**Date:** 2026-11-30

"Air-gapped" became "no reachable network path", plus the command to
disprove it. "SOC-friendly" was removed entirely. A section was added
stating what the manifest does *not* prove.

**Why:** an enterprise security reviewer evaluating this wrote: *"a flag
that the same binary could flip is not air-gap — it's a config
default"*, and *"SOC 2 doesn't bless tools, it blesses controls."* Both
land as vendor tells and cost more credibility than the claims buy.
Stating a limitation before the reviewer finds it is worth more than
the claim you'd have lost.

While verifying the replacement claim, two real bugs surfaced: an error
message citing a non-existent flag, and hostname leakage into every
manifest. Both fixed in 0.1.1.

---

## D-006 — Nullable columns default to zero nulls

**Date:** 2026-11-27

`null_rate` default changed 0.05 → 0.0.

**Why:** in schema-only mode there is no source data to observe a null
rate from, so 5% was an invented number. Users who declare a column
nullable are describing what the schema *permits*, not requesting
sparse test data. Nulls are now opt-in via
`overrides.<column>.null_rate`.

**Tradeoff:** output is less "realistic" out of the box for schemas
where nulls genuinely are common. Accepted because surprising defaults
cost more than a missing one.

---

## D-005 — Hint inference has exactly one implementation

**Date:** 2026-11-27

`ir/heuristics.infer_semantic_hint` is the only pattern table.

**Why:** `ingest/sql.py` previously carried a private copy. The copies
drifted, and every pattern added to the shared table silently did
nothing for SQL-ingested schemas — a latent correctness bug that went
unnoticed because nobody had added a pattern since the fork. Found when
a new `SALARY` pattern failed to take effect.

**Guard:** `tests/test_money_columns.py::test_sql_ingester_uses_shared_heuristics`
asserts the private names are absent.

---

## D-004 — Email is derived from name in a post-generation pass

**Date:** 2026-11-27

Rather than reordering column generation so `email` can see
`first_name` / `last_name`, rows are built normally and the email
column is rewritten afterwards.

**Why:** generation order is driven by FK topology and slot-list
precomputation. Introducing an intra-row dependency graph to satisfy
one semantic rule would complicate the hot path for every schema,
including the majority that have no name columns at all. The
post-pass is O(rows), touches nothing else, and no-ops when the trigger
conditions are absent.

**Tradeoff:** two passes over the row list. Negligible — the pass is a
dict lookup and a string format per row.

---

## D-003 — 100-row cap in the Community Edition

**Date:** 2026-11-25

**Why:** the free tier must be genuinely useful — enough to prototype a
staging environment, build test fixtures, or validate a schema change —
while leaving a clear reason to upgrade. 100 rows across every table
meets that bar. PyPI's PEP 541 policy also disallows name-squatting
packages with no real functionality; a crippled stub would be
indefensible.

**Rejected alternative:** time-limited trial. Harder to implement
honestly offline, and expiry surprises are worse than a visible ceiling.

---

## D-002 — Elastic License 2.0, not MIT

**Date:** 2026-11-25

**Why:** MIT would let a competitor take the community edition and
build the commercial product we intend to sell. ELv2 permits unlimited
internal use — including commercial internal use — while prohibiting
offering the software to third parties as a hosted service.

**Known cost:** ELv2 is not OSI-approved. Enterprise legal review
typically routes it to an OSPO, adding 2–6 weeks. Documented in the
vendor questionnaire rather than glossed over.

**Note:** describing ELv2 as "MIT-adjacent" is inaccurate and was
removed from draft marketing copy before publication.

---

## D-001 — Policy gating is strict by default and opt-in only

**Date:** 2026-11-20

Every capability that touches the network, retains samples, or reaches
private address space requires an explicit flag. `Policy.strict()` is
the shipping default.

**Why:** this tool is aimed at environments where copying production
data is the problem being solved. A default that quietly phones out —
or retains a real sample — would defeat the purpose and be
indefensible in review.

**In the Community Edition** the gate is not even reachable: the flag
that would relax it does not exist in this edition's CLI.

---

## Template for new entries

```markdown
## D-00N — Short imperative title

**Date:** YYYY-MM-DD

What changed, in one or two sentences.

**Why:** the reasoning, including what problem it solves.

**Tradeoff / known cost:** what this makes worse, honestly.

**Guard:** the test or check that prevents regression, if any.
```
