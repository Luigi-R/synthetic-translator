"""Schema-only generator — Strategy 1.

Produces synthetic rows purely from a Schema-IR. No real data ever touched.
Values are generated using:
  1. Column semantic hint (email, first_name, ...) when present
  2. allowed_values when the column had an `IN (...)` CHECK constraint
  3. DataType + length/precision as a fallback

Foreign-key integrity is enforced across tables: when a column participates
in an FK, we pull its value from the parent table's already-generated PK
column rather than fabricating a fresh one.

This generator is intentionally deterministic when given a seed so tests
stay stable and users can reproduce runs.
"""

from __future__ import annotations

import logging
import random
import string
import uuid
from datetime import date, datetime, time, timedelta
from typing import Any, Callable, Optional

from faker import Faker


log = logging.getLogger(__name__)

from synthgen import COMMUNITY_ROW_CAP
from synthgen.generate.base import Generator
from synthgen.generate.hints import (
    IDENTIFIER_UNIQUE_RATIO as _IDENTIFIER_UNIQUE_RATIO,
    SemanticHandler,
    derive_email_from_name as _derive_email_from_name,
    format_price as _format_price,
    is_identifier_like as _is_identifier_like,
    semantic_handlers as _semantic_handlers,
)
from synthgen.ir.heuristics import DEFAULT_ID_LENGTH, looks_like_id_column
from synthgen.ir.models import (
    Column,
    DataType,
    ForeignKey,
    Schema,
    SemanticHint,
    Table,
)
from synthgen.overrides import Overrides
from synthgen.policy import Policy


# Community Edition stub types — pro's schema_only.py references these
# classes in dead code paths (joint_groups, fingerprints, cardinality
# relationships). The community Overrides returns empty lists for all
# three, so the type names are never actually constructed; we only need
# names for annotations to resolve at module load.
class JointGroup: ...
class Cardinality: ...
class Relationship: ...
class ColumnFingerprint: ...
class TableFingerprint: ...


def apply_correlations(*args, **kwargs):
    """No-op in this edition. Correlation preservation is not included."""
    return None


class SchemaOnlyGenerator(Generator):
    """Generate synthetic rows from Schema-IR alone."""

    name = "schema_only"

    # Probability a nullable column actually produces NULL.
    # Probability a nullable column produces NULL in the absence of
    # explicit overrides or a fingerprint-observed null rate. 0.0 means
    # "nullable columns are 100% populated unless you say otherwise" —
    # the right default for first-time users. Set a non-zero value via
    # overrides.<column>.null_rate when you want realistic nulls.
    null_rate: float = 0.0

    def __init__(
        self,
        seed: Optional[int] = None,
        locale: str = "en_US",
        policy: Optional[Policy] = None,
        overrides: Optional[Overrides] = None,
        fingerprints: Optional[dict[str, TableFingerprint]] = None,
    ) -> None:
        super().__init__(policy=policy, overrides=overrides)
        self._rng = random.Random(seed)
        self._faker = Faker(locale)
        if seed is not None:
            # Faker has its own global RNG; seed it for reproducibility.
            Faker.seed(seed)
        self._handlers = _semantic_handlers()
        # Fingerprint data from a Mode B probe. Precedence at generation
        # time: user overrides > fingerprint > spec > semantic hint. The
        # fingerprint is observed truth about real data; it should guide
        # synthesis unless the user explicitly overrides.
        self._fingerprints: dict[str, TableFingerprint] = fingerprints or {}

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------
    def generate(
        self,
        schema: Schema,
        rows_per_table: int = 100,
    ) -> dict[str, list[dict[str, Any]]]:
        """Generate rows for every table, respecting FK order and overrides.

        This edition caps generation at ``COMMUNITY_ROW_CAP`` rows per
        table, including any per-table ``rows`` value from an overrides
        file.
        """
        # Row-cap enforcement. Applies to the CLI --rows value and to
        # any tables.<name>.rows entry in an overrides file.
        if rows_per_table > COMMUNITY_ROW_CAP:
            raise ValueError(
                f"Row cap: this edition generates at most "
                f"{COMMUNITY_ROW_CAP} rows per table (asked for "
                f"{rows_per_table}). Lower --rows to continue."
            )
        for tname, tovr in self.overrides.tables.items():
            if tovr.rows is not None and tovr.rows > COMMUNITY_ROW_CAP:
                raise ValueError(
                    f"Row cap: this edition generates at most "
                    f"{COMMUNITY_ROW_CAP} rows per table. Overrides set "
                    f"tables.{tname}.rows={tovr.rows}; lower it to continue."
                )

        # Surface any references to unknown tables/columns up front so the
        # user notices typos before staring at "why is my override ignored?"
        self.overrides.validate_against_schema(schema)

        # Topological order considers DDL FKs *and* user-authored relationships,
        # so cardinality children are always generated after their parents.
        ordered = _topological_sort(schema, self.overrides)
        out: dict[str, list[dict[str, Any]]] = {}

        for table in ordered:
            n_rows = self.overrides.rows_for(table.name, rows_per_table)
            out[table.qualified_name] = self._generate_table(table, n_rows, out)
        return out

    # ------------------------------------------------------------------
    # Streaming generation — Pro only.
    # ------------------------------------------------------------------
    def generate_streaming(self, *args, **kwargs):
        """Streaming output is not included in this edition."""
        raise RuntimeError(
            "Streaming output is not included in this edition."
        )

    def _generate_streaming_disabled(
        self,
        schema: Schema,
        rows_per_table: int = 100,
        chunk_size: int = 50_000,
    ):
        """Yield ``(qualified_table_name, row_dict)`` tuples row at a time.

        Memory profile: O(chunk_size + sum of parent PK index sizes).
        For a 10M-row child whose parent has 10k rows, peak RAM holds
        ~50k scratch rows plus 10k PK values — a few MB, regardless of
        the output size.

        Trade-offs vs. :meth:`generate`:

          * **Correlation reorder is disabled.** The permutation needs
            every row of the table in memory; streaming only buffers
            one chunk. If the fingerprint declares correlations we
            emit a one-time warning per table.
          * **Weight slot lists are rebuilt per chunk.** Over many
            chunks, cumulative weight proportions stay within sampling
            noise (~0.1%) of the target — not exact like the in-memory
            path's largest-remainder slot-list.

        Everything else — FK integrity, composite PK uniqueness, joint
        groups, policy gating, semantic hints — behaves identically.
        """
        self.overrides.validate_against_schema(schema)
        ordered = _topological_sort(schema, self.overrides)

        # Parent PK index: table_name -> list[dict] with ONLY the PK columns.
        # Children reference this via _resolve_parent_rows / FK fk_picks[...].
        pk_indexes: dict[str, list[dict[str, Any]]] = {}

        for table in ordered:
            n_rows = self.overrides.rows_for(table.name, rows_per_table)

            # One-time warning if correlations would have been applied.
            tfp = self._fingerprints.get(table.name)
            if tfp is not None and tfp.correlations:
                log.warning(
                    "streaming: correlation reorder disabled for table %s "
                    "(declared correlations: %s)",
                    table.name, sorted(tfp.correlations.keys()),
                )

            # Build a thin index of PK columns for FK-downstream lookups.
            pk_col_names = table.effective_primary_key()
            pk_index: list[dict[str, Any]] = []

            rows_generated = 0
            while rows_generated < n_rows:
                this_chunk = min(chunk_size, n_rows - rows_generated)
                # Reuse the existing row builder for the chunk, but with
                # correlation-reorder off — we only have the chunk's rows
                # in memory and a global permutation isn't possible here.
                chunk_rows = self._generate_table(
                    table,
                    this_chunk,
                    pk_indexes,
                    apply_correlation_reorder=False,
                )
                for row in chunk_rows:
                    # Keep only PK fields for the parent index — children
                    # of this table only ever read PK values.
                    if pk_col_names:
                        pk_index.append({c: row[c] for c in pk_col_names})
                    yield table.qualified_name, row
                rows_generated += this_chunk

            pk_indexes[table.name] = pk_index

    # ------------------------------------------------------------------
    # Per-table generation
    # ------------------------------------------------------------------
    def _generate_table(
        self,
        table: Table,
        n_rows_default: int,
        already_generated: dict[str, list[dict[str, Any]]],
        *,
        apply_correlation_reorder: bool = True,
    ) -> list[dict[str, Any]]:
        """Generate rows for `table`, honoring FKs, overrides, and cardinality.

        Cardinality model (v1, single relationship per child table):
          - At most one incoming relationship drives child-row cardinality.
            If multiple are declared, we use the first and warn.
          - For each parent row, sample `k_i ~ distribution(min, max)`. Build
            a flat slot list of `k_i` copies of that parent's PK value,
            shuffle, and assign one slot per emitted child row.
          - Row count derives from the slot total unless `tables.<name>.rows`
            is set explicitly — explicit wins.
          - User-authored relationships also act as virtual FKs at generation
            time, so a child column not in the DDL still references real
            parent values.
        """
        incoming = self.overrides.incoming_relationships(table.name)
        cardinality_rel: Optional[Relationship] = incoming[0] if incoming else None
        if len(incoming) > 1:
            extras = ", ".join(
                f"{r.parent.table}.{r.parent.column}" for r in incoming[1:]
            )
            log.warning(
                "multiple cardinality relationships target %s; using %s.%s "
                "and ignoring %s",
                table.name,
                cardinality_rel.parent.table, cardinality_rel.parent.column,
                extras,
            )

        # Slot list for the cardinality column, if any.
        slots: list[Any] = []
        if cardinality_rel is not None:
            parent_rows = self._resolve_parent_rows(
                cardinality_rel.parent.table, already_generated
            )
            parent_col = cardinality_rel.parent.column
            for p in parent_rows:
                k = self._sample_cardinality(cardinality_rel.cardinality)
                slots.extend([p.get(parent_col)] * k)
            self._rng.shuffle(slots)

        # Decide final row count. Precedence:
        #   explicit `tables.<name>.rows`  >  cardinality-derived  >  caller default
        if self.overrides.has_explicit_rows(table.name):
            n_rows = n_rows_default
        elif slots:
            n_rows = len(slots)
        else:
            n_rows = n_rows_default

        # Merge DDL FKs with user-authored virtual FKs (columns not in DDL).
        all_fks: list[ForeignKey] = list(table.foreign_keys)
        ddl_child_cols = {col for fk in table.foreign_keys for col in fk.columns}
        for rel in incoming:
            if rel.child.column in ddl_child_cols:
                continue
            all_fks.append(
                ForeignKey(
                    columns=[rel.child.column],
                    ref_table=rel.parent.table,
                    ref_columns=[rel.parent.column],
                    name=f"_user_{rel.parent.table}_{rel.parent.column}",
                )
            )

        col_to_fk_idx: dict[str, int] = {}
        for i, fk in enumerate(all_fks):
            for local in fk.columns:
                col_to_fk_idx[local] = i

        fk_parents: list[list[dict[str, Any]]] = [
            self._resolve_parent_rows(fk.ref_table, already_generated)
            for fk in all_fks
        ]

        cardinality_col = cardinality_rel.child.column if cardinality_rel else None

        # Composite PK bookkeeping. For a single-column PK the per-column
        # unique_trackers below are enough; for a composite PK we need a
        # tuple-level tracker, AND we must NOT enforce per-column
        # uniqueness on components that come from FKs — e.g., in an
        # `order_items(order_id, product_id)` PK, the same order_id must
        # be reusable with different product_ids.
        composite_pk_cols: list[str] = (
            list(table.primary_key) if len(table.primary_key) > 1 else []
        )
        composite_pk_fk_cols = {
            c for c in composite_pk_cols if c in col_to_fk_idx
        }
        composite_pk_all_fk = (
            bool(composite_pk_cols)
            and all(c in col_to_fk_idx for c in composite_pk_cols)
        )
        composite_pk_tracker: set[tuple[Any, ...]] = set()
        pk_collisions = 0

        unique_trackers: dict[str, set[Any]] = {
            col.name: set()
            for col in table.columns
            if (col.primary_key or col.unique)
            and col.name not in composite_pk_fk_cols
        }

        # Deterministic enum distribution: pre-build a slot list per column
        # that has either an explicit weights override or an allowed_values
        # list. Each row consumes the next slot, so the final distribution
        # matches the declared weights exactly (modulo rounding on odd totals).
        enum_slots: dict[str, list[Any]] = self._build_enum_slot_lists(
            table, n_rows
        )

        # Joint groups: pre-pick one tuple per row per group, weighted. The
        # same slot-list trick as enum_slots guarantees declared weights
        # land exactly. `joint_covers` tracks which columns are covered by
        # ANY joint group — those columns skip the per-column fill below
        # (unless they're also FK, in which case FK still wins).
        joint_tuples_by_group: list[list[dict[str, Any]]] = []
        joint_covers: dict[str, int] = {}  # col_name -> joint group index
        raw_joint_groups = self.overrides.joint_groups_for(table.name)
        schema_col_names = {c.name for c in table.columns}
        joint_groups: list[JointGroup] = []
        for gi, jg in enumerate(raw_joint_groups):
            # Silently skip groups whose columns aren't in the schema;
            # validate_against_schema already warned about that earlier.
            if not all(c in schema_col_names for c in jg.columns):
                continue
            joint_groups.append(jg)
            # Warn once per column where a per-column override is shadowed.
            for c in jg.columns:
                per_col = self.overrides.column(table.name, c)
                if per_col and (per_col.values or per_col.min is not None
                                or per_col.max is not None):
                    log.warning(
                        "overrides: joint_group on %s.%s shadows the "
                        "per-column override on the same column",
                        table.name, c,
                    )
                if c in joint_covers:
                    log.warning(
                        "overrides: column %s.%s is in multiple joint "
                        "groups; the first one wins",
                        table.name, c,
                    )
                else:
                    joint_covers[c] = len(joint_groups) - 1
            weight_map = {i: w for i, w in enumerate(jg.weights())}
            index_slots = self._weighted_slots(weight_map, n_rows)
            tuples = jg.tuples()
            joint_tuples_by_group.append(
                [tuples[i] for i in index_slots]
            )

        MAX_PK_RETRY = 50

        rows: list[dict[str, Any]] = []
        for slot_i in range(n_rows):
            # Pre-pick one parent row per FK. When the table has a
            # composite PK that is entirely FK-driven, retry the parent
            # picks until the resulting PK tuple has not been seen before
            # (bounded by MAX_PK_RETRY).
            fk_picks: dict[int, dict[str, Any]] = {}
            for retry in range(MAX_PK_RETRY):
                fk_picks = {
                    i: self._rng.choice(parents)
                    for i, parents in enumerate(fk_parents)
                    if parents
                }
                if not composite_pk_all_fk:
                    break
                key = tuple(
                    fk_picks[col_to_fk_idx[c]][
                        all_fks[col_to_fk_idx[c]].ref_columns[
                            all_fks[col_to_fk_idx[c]].columns.index(c)
                        ]
                    ]
                    for c in composite_pk_cols
                )
                if key not in composite_pk_tracker:
                    composite_pk_tracker.add(key)
                    break
            else:
                pk_collisions += 1

            # Pick one tuple per joint group for this row.
            joint_values_this_row: dict[str, Any] = {}
            for gi, slots_for_group in enumerate(joint_tuples_by_group):
                picked = slots_for_group[slot_i]
                for c, v in picked.items():
                    joint_values_this_row[c] = v

            row: dict[str, Any] = {}
            for col in table.columns:
                # Cardinality slot wins for the cardinality column.
                if cardinality_col == col.name and slots:
                    row[col.name] = slots[slot_i % len(slots)]
                    continue

                fk_idx = col_to_fk_idx.get(col.name)
                if fk_idx is not None and fk_idx in fk_picks:
                    # FK columns ignore overrides — referential integrity wins
                    # over joint groups too.
                    fk = all_fks[fk_idx]
                    ref_col = fk.ref_columns[fk.columns.index(col.name)]
                    row[col.name] = fk_picks[fk_idx][ref_col]
                    continue

                # Joint group covers this column — take the pre-picked tuple
                # value instead of running per-column generation.
                if col.name in joint_covers:
                    row[col.name] = joint_values_this_row[col.name]
                    continue

                value = self._value_for_column(
                    col, table.name, enum_slots=enum_slots, slot_index=slot_i
                )

                # Enforce uniqueness with a bounded retry.
                if col.name in unique_trackers:
                    attempts = 0
                    while value in unique_trackers[col.name] and attempts < 50:
                        value = self._value_for_column(
                            col, table.name, enum_slots=enum_slots, slot_index=slot_i
                        )
                        attempts += 1
                    unique_trackers[col.name].add(value)

                row[col.name] = value

            # Non-FK composite PK: check post-hoc. We can't easily retry
            # here because some PK components are expensive to regenerate,
            # but we can detect the collision and warn loudly.
            if composite_pk_cols and not composite_pk_all_fk:
                key = tuple(row[c] for c in composite_pk_cols)
                if key in composite_pk_tracker:
                    pk_collisions += 1
                composite_pk_tracker.add(key)

            rows.append(row)

        if pk_collisions:
            log.warning(
                "composite PK uniqueness: %d/%d rows in %s could not be "
                "deduplicated after %d retries",
                pk_collisions, n_rows, table.name, MAX_PK_RETRY,
            )

        # Correlation preservation: if the fingerprint carries pairwise
        # correlations for this table, reorder generated numeric columns
        # so their rank alignment approximates the observed Pearson r.
        # Marginal distributions are preserved (we only permute within
        # a column); only the joint ordering changes.
        #
        # Skipped in streaming mode: we only hold one chunk at a time so
        # a global permutation isn't possible. The streaming caller emits
        # a one-time warning for the whole table; we don't repeat it here.
        tfp = self._fingerprints.get(table.name)
        if (apply_correlation_reorder and tfp is not None
                and tfp.correlations):
            apply_correlations(rows, table, tfp.correlations, self._rng)

        # Coherence pass: derive email from first_name + last_name so
        # the on-screen pairing looks like a real person's email, not
        # Faker's independently-random pick.  Only runs when the table
        # has first_name + last_name + email columns AND the user did
        # NOT override the email column explicitly — we don't want to
        # stomp on a pinned enum or a null_rate override.
        _derive_email_from_name(rows, table, self.overrides, self._rng)

        return rows

    def _build_enum_slot_lists(
        self, table: Table, n_rows: int
    ) -> dict[str, list[Any]]:
        """Pre-build a shuffled slot list per enum column so the output
        distribution matches declared weights exactly.

        Four sources, in precedence order:
          1. overrides.values ({value: weight})            — user intent.
          2. col.allowed_values                            — spec enum.
          3. fingerprint.value_counts (observed freqs)     — real distribution.
          4. fingerprint.value_set (fallback: equal split) — observed values.
          5. (none) — column falls through to the random path.
        """
        slot_map: dict[str, list[Any]] = {}
        for col in table.columns:
            ovr = self.overrides.column(table.name, col.name)
            if ovr and ovr.values:
                slot_map[col.name] = self._weighted_slots(ovr.values, n_rows)
                continue
            if col.allowed_values:
                slot_map[col.name] = self._even_slots(col.allowed_values, n_rows)
                continue
            # Semantic hints are explicit author intent (e.g. "this is EMAIL").
            # The fingerprint's observed values could happen to be low-
            # cardinality in a small sample, but the hint still represents
            # the real-world semantic — don't let a tiny observation set
            # override it.
            if col.semantic_hint:
                continue
            fp = self._column_fingerprint(table.name, col.name)
            # Identifier-like columns (SKUs, order IDs): if a pattern was
            # inferred AND the observed values are mostly unique, we'd
            # rather generate novel pattern-matching values than echo real
            # ones back. More private, more useful downstream.
            if fp is not None and _is_identifier_like(fp):
                continue
            if fp is not None and fp.value_counts:
                # Preserve observed frequencies — the whole point of a probe.
                slot_map[col.name] = self._weighted_slots(fp.value_counts, n_rows)
                continue
            if fp is not None and fp.value_set:
                slot_map[col.name] = self._even_slots(fp.value_set, n_rows)
        return slot_map

    def _column_fingerprint(
        self, table_name: str, col_name: str
    ) -> Optional[ColumnFingerprint]:
        """Return the ColumnFingerprint for this column, if a probe produced one."""
        tfp = self._fingerprints.get(table_name)
        if tfp is None:
            return None
        return tfp.columns.get(col_name)

    def _even_slots(self, values: list[Any], n_rows: int) -> list[Any]:
        """n_rows slots evenly split across `values`. Shuffled for mix."""
        if not values:
            return []
        k = len(values)
        base, remainder = divmod(n_rows, k)
        slots: list[Any] = []
        for i, v in enumerate(values):
            count = base + (1 if i < remainder else 0)
            slots.extend([v] * count)
        self._rng.shuffle(slots)
        return slots

    def _weighted_slots(self, weights: dict[Any, float], n_rows: int) -> list[Any]:
        """n_rows slots whose proportions match the given weights exactly.

        Uses the largest-remainder method so counts always sum to n_rows.
        """
        items = [(v, max(0.0, float(w))) for v, w in weights.items()]
        total_w = sum(w for _, w in items)
        if total_w <= 0 or not items:
            return self._even_slots([v for v, _ in items], n_rows)

        raw = [(v, n_rows * w / total_w) for v, w in items]
        floors = [(v, int(x)) for v, x in raw]
        remainders = [(v, x - int(x)) for v, x in raw]
        remaining = n_rows - sum(c for _, c in floors)
        # Give the leftover slots to the entries with the biggest remainders.
        remainders.sort(key=lambda vr: vr[1], reverse=True)
        counts = {v: c for v, c in floors}
        for i in range(remaining):
            v = remainders[i % len(remainders)][0]
            counts[v] += 1

        slots: list[Any] = []
        for v, c in counts.items():
            slots.extend([v] * c)
        self._rng.shuffle(slots)
        return slots

    def _sample_cardinality(self, c: Cardinality) -> int:
        """Sample one child count drawn from the cardinality distribution."""
        if c.distribution == "uniform":
            return self._rng.randint(c.min, c.max)
        if c.distribution == "geometric":
            # Discretized exponential, anchored at `min` with a tail to `max`.
            # target_mean lives in [min, max]; lean toward the low end so the
            # distribution actually *looks* geometric (most parents low, a few high).
            target_mean = c.min + (c.max - c.min) / 3.0
            scale = max(target_mean - c.min, 0.5)
            sample = c.min + int(self._rng.expovariate(1.0 / scale))
            return max(c.min, min(c.max, sample))
        # Validator prevents this in practice; uniform as defensive fallback.
        return self._rng.randint(c.min, c.max)

    # ------------------------------------------------------------------
    # Column -> value
    # ------------------------------------------------------------------
    def _value_for_column(
        self,
        col: Column,
        table_name: str,
        enum_slots: Optional[dict[str, list[Any]]] = None,
        slot_index: int = 0,
    ) -> Any:
        """Pick a value for a single column.

        Precedence:
          null check  (override > fingerprint observed null_rate > class default)
          enum slots  (override weights > spec enum > fingerprint value_set)
          numeric range  (override > fingerprint min/max > spec min/max)
          semantic hint
          raw type
        PRICE-hinted values are comma-formatted on the way out when the
        policy enables it.
        """
        ovr = self.overrides.column(table_name, col.name)
        fp = self._column_fingerprint(table_name, col.name)

        # Null-rate precedence: override > fingerprint > class default.
        if ovr and ovr.null_rate is not None:
            null_rate = ovr.null_rate
        elif fp is not None and fp.n:
            null_rate = fp.null_rate
        else:
            null_rate = self.null_rate
        if col.nullable and not col.primary_key and self._rng.random() < null_rate:
            return None

        # Enum slots were pre-computed with fingerprint value sets already
        # considered — just consume the next slot.
        if enum_slots and col.name in enum_slots and enum_slots[col.name]:
            slots = enum_slots[col.name]
            value = slots[slot_index % len(slots)]
            return self._format_if_price(col, value)

        # Explicit user range beats everything else, including observed bounds.
        if ovr and (ovr.min is not None or ovr.max is not None):
            value = self._value_in_range(col, ovr.min, ovr.max)
            return self._format_if_price(col, value)

        # Observed numeric distribution — histogram wins over bare min/max
        # because it preserves the shape (skew, modes), not just the range.
        if fp is not None and fp.histogram and self._column_is_numeric(col):
            if col.min_value is None and col.max_value is None:
                value = self._sample_from_histogram(fp.histogram, col)
                return self._format_if_price(col, value)

        # Observed numeric bounds (no histogram available) — only applied
        # when the spec is silent. The fingerprint is a snapshot of one
        # API response, so we don't want it to narrow bounds the spec
        # author deliberately set wider.
        if fp is not None and self._fingerprint_has_numeric_bounds(fp, col):
            value = self._value_in_range(col, fp.min, fp.max)
            return self._format_if_price(col, value)

        # Observed string pattern — only when the spec didn't tag the
        # column with a semantic hint. A hint is explicit author intent;
        # a pattern is inferred from one response.
        if (
            fp is not None
            and fp.pattern
            and col.type in (DataType.VARCHAR, DataType.TEXT, DataType.CHAR)
            and not col.semantic_hint
        ):
            return self._generate_from_pattern(fp.pattern)

        # Semantic-hint path.
        if col.semantic_hint and col.semantic_hint in self._handlers:
            value = self._handlers[col.semantic_hint](self._faker, col, self._rng)
            return self._format_if_price(col, value)

        value = self._value_for_type(col)
        return self._format_if_price(col, value)

    @staticmethod
    def _column_is_numeric(col: Column) -> bool:
        return col.type in (
            DataType.SMALLINT, DataType.INTEGER, DataType.BIGINT,
            DataType.FLOAT, DataType.DOUBLE, DataType.DECIMAL,
        )

    def _sample_from_histogram(
        self,
        histogram: list[tuple[float, float, int]],
        col: Column,
    ) -> Any:
        """Pick a bucket proportionally to its count, then uniform within it.

        Reproduces the observed distribution shape rather than drawing
        uniformly across [min, max]. Preserves skewed distributions.
        """
        total = sum(c for _, _, c in histogram)
        if total <= 0:
            return self._value_for_type(col)
        pick = self._rng.random() * total
        running = 0.0
        for lo, hi, count in histogram:
            running += count
            if pick <= running:
                raw = self._rng.uniform(lo, hi)
                return self._coerce_numeric(raw, col)
        # Floating-point edge: fall through to last bucket.
        lo, hi, _ = histogram[-1]
        return self._coerce_numeric(self._rng.uniform(lo, hi), col)

    @staticmethod
    def _coerce_numeric(raw: float, col: Column) -> Any:
        if col.type in (DataType.SMALLINT, DataType.INTEGER, DataType.BIGINT):
            return int(round(raw))
        if col.type == DataType.DECIMAL:
            return round(raw, col.scale or 2)
        return round(raw, 4)

    # Well-known structural patterns that deserve valid-value generation
    # rather than digit-salad. If the pattern template matches one of these
    # (template, generator) pairs, we produce a real value of that shape.
    _STRUCTURED_PATTERNS: tuple[tuple[str, str], ...] = (
        ("0000-00-00",                            "iso_date"),
        ("0000-00-00T00:00:00",                   "iso_datetime"),
        ("0000-00-00T00:00:00Z",                  "iso_datetime_z"),
        ("00000000-0000-0000-0000-000000000000",  "uuid"),
    )

    def _generate_from_pattern(self, pattern: str) -> str:
        """Realize one character per template position.

        '0' → random digit, 'A' → random uppercase, 'a' → random lowercase,
        everything else is kept literal. Matches `pattern_template`.

        Well-known patterns (ISO dates, UUIDs) short-circuit to a dedicated
        generator so the output is a valid instance of that shape, not
        digit-salad like '6283-91-72'.
        """
        for template, kind in self._STRUCTURED_PATTERNS:
            if pattern == template:
                return self._generate_structured(kind)

        out = []
        for ch in pattern:
            if ch == "0":
                out.append(str(self._rng.randint(0, 9)))
            elif ch == "A":
                out.append(chr(self._rng.randint(ord("A"), ord("Z"))))
            elif ch == "a":
                out.append(chr(self._rng.randint(ord("a"), ord("z"))))
            else:
                out.append(ch)
        return "".join(out)

    def _generate_structured(self, kind: str) -> str:
        """Generate a valid-shape value for a recognized structural pattern."""
        if kind == "iso_date":
            return self._faker.date_between(start_date="-5y", end_date="today").isoformat()
        if kind == "iso_datetime":
            return self._faker.date_time_between(
                start_date="-2y", end_date="now",
            ).isoformat(timespec="seconds")
        if kind == "iso_datetime_z":
            return self._faker.date_time_between(
                start_date="-2y", end_date="now",
            ).isoformat(timespec="seconds") + "Z"
        if kind == "uuid":
            return str(uuid.UUID(int=self._rng.getrandbits(128)))
        return ""

    @staticmethod
    def _fingerprint_has_numeric_bounds(fp: ColumnFingerprint, col: Column) -> bool:
        """True when the fingerprint carries numeric bounds the generator
        should use (and the spec didn't already provide its own)."""
        if fp.min is None or fp.max is None:
            return False
        if col.min_value is not None or col.max_value is not None:
            return False
        # Only apply to numeric column types — strings have their own path.
        return col.type in (
            DataType.SMALLINT, DataType.INTEGER, DataType.BIGINT,
            DataType.FLOAT, DataType.DOUBLE, DataType.DECIMAL,
        )

    def _format_if_price(self, col: Column, value: Any) -> Any:
        """Comma-format PRICE values if the policy opted in.

        Default is numeric passthrough — flipping format_currency on makes
        PRICE columns strings like "1,234.56", which is nicer to read but
        breaks downstream code that parses them as numbers.
        """
        if (
            col.semantic_hint == SemanticHint.PRICE
            and value is not None
            and self.policy.format_currency
        ):
            return _format_price(value)
        return value

    def _weighted_choice(self, values: dict[Any, float]) -> Any:
        """Sample one value from a {value: weight} mapping. Auto-normalizes."""
        items = list(values.items())
        keys = [k for k, _ in items]
        weights = [float(w) for _, w in items]
        if sum(weights) <= 0:
            return self._rng.choice(keys)
        return self._rng.choices(keys, weights=weights, k=1)[0]

    def _value_in_range(self, col: Column, lo: Any, hi: Any) -> Any:
        """Generate a value within [lo, hi], coerced to the column's type."""
        t = col.type

        if t in (DataType.SMALLINT, DataType.INTEGER, DataType.BIGINT):
            lo_i = int(lo) if lo is not None else -2_000_000_000
            hi_i = int(hi) if hi is not None else 2_000_000_000
            return self._rng.randint(lo_i, hi_i)

        if t in (DataType.FLOAT, DataType.DOUBLE):
            lo_f = float(lo) if lo is not None else -10_000.0
            hi_f = float(hi) if hi is not None else 10_000.0
            return round(self._rng.uniform(lo_f, hi_f), 4)

        if t == DataType.DECIMAL:
            scale = col.scale or 2
            lo_f = float(lo) if lo is not None else 0.0
            hi_f = float(hi) if hi is not None else 10_000.0
            return round(self._rng.uniform(lo_f, hi_f), scale)

        if t == DataType.DATE:
            lo_d = _coerce_date(lo) if lo is not None else date(2020, 1, 1)
            hi_d = _coerce_date(hi) if hi is not None else date.today()
            span = max(0, (hi_d - lo_d).days)
            return (lo_d + timedelta(days=self._rng.randint(0, span))).isoformat()

        if t in (DataType.DATETIME, DataType.TIMESTAMP):
            lo_dt = _coerce_datetime(lo) if lo is not None else datetime(2020, 1, 1)
            hi_dt = _coerce_datetime(hi) if hi is not None else datetime.now()
            span = max(0.0, (hi_dt - lo_dt).total_seconds())
            return (lo_dt + timedelta(seconds=self._rng.uniform(0, span))).isoformat(sep=" ")

        # Fallback: range doesn't make sense for this type, use the default.
        return self._value_for_type(col)

    def _value_for_type(self, col: Column) -> Any:
        """Pure type-based generation, honoring schema-level numeric bounds.

        Default ranges are deliberately conservative: when the spec doesn't
        declare a `minimum`/`maximum`, we pick values at a human-plausible
        scale rather than exercising the full integer domain, which produced
        values like ±9 * 10^15 for columns that in reality hold cents or
        small counts.
        """
        t = col.type
        schema_min = col.min_value
        schema_max = col.max_value

        if t == DataType.SMALLINT:
            lo = int(schema_min) if schema_min is not None else 0
            hi = int(schema_max) if schema_max is not None else 32767
            return self._rng.randint(lo, hi)
        if t == DataType.INTEGER:
            lo = int(schema_min) if schema_min is not None else 0
            hi = int(schema_max) if schema_max is not None else 1_000_000
            return self._rng.randint(lo, hi)
        if t == DataType.BIGINT:
            lo = int(schema_min) if schema_min is not None else 0
            hi = int(schema_max) if schema_max is not None else 10_000_000_000
            return self._rng.randint(lo, hi)

        if t in (DataType.FLOAT, DataType.DOUBLE):
            lo = float(schema_min) if schema_min is not None else 0.0
            hi = float(schema_max) if schema_max is not None else 10_000.0
            return round(self._rng.uniform(lo, hi), 4)

        if t == DataType.DECIMAL:
            precision = col.precision or 10
            scale = col.scale or 2
            whole_digits = max(1, precision - scale)
            default_hi = 10 ** whole_digits - 1
            lo = float(schema_min) if schema_min is not None else 0.0
            hi = float(schema_max) if schema_max is not None else float(default_hi)
            return round(self._rng.uniform(lo, hi), scale)

        if t == DataType.BOOLEAN:
            return self._rng.choice([True, False])

        if t == DataType.CHAR:
            length = col.max_length or 1
            return "".join(self._rng.choices(string.ascii_uppercase, k=length))

        if t == DataType.VARCHAR:
            # Identifier columns (PK, or anything whose name ends in _id/_sid)
            # get a fixed-length identifier so output is consistent even when
            # the spec only declares a loose maxLength upper bound. We don't
            # treat 255 as "exactly 255 characters"; that's an API convention.
            if looks_like_id_column(col):
                target_len = min(DEFAULT_ID_LENGTH, col.max_length or DEFAULT_ID_LENGTH)
                return self._generate_id_string(target_len)
            cap = col.max_length or 32
            target = min(cap, self._rng.randint(4, 24))
            word = self._faker.word()
            return word[:target] if len(word) >= target else (
                word + "_" + "".join(self._rng.choices(
                    string.ascii_lowercase, k=max(0, target - len(word) - 1)
                ))
            )[:target]

        if t == DataType.TEXT:
            return self._faker.sentence()

        if t == DataType.DATE:
            return self._faker.date_between(start_date="-5y", end_date="today").isoformat()

        if t == DataType.TIME:
            # Faker returns a string; build a time object then stringify.
            seconds = self._rng.randint(0, 86_399)
            return time(seconds // 3600, (seconds % 3600) // 60, seconds % 60).isoformat()

        if t in (DataType.DATETIME, DataType.TIMESTAMP):
            dt: datetime = self._faker.date_time_between(start_date="-2y", end_date="now")
            return dt.isoformat(sep=" ")

        if t == DataType.UUID:
            return str(uuid.UUID(int=self._rng.getrandbits(128)))

        if t == DataType.JSON:
            return {
                "id": self._rng.randint(1, 10_000),
                "label": self._faker.word(),
            }

        if t == DataType.BYTES:
            return bytes(self._rng.randint(0, 255) for _ in range(16)).hex()

        # Fallback for UNKNOWN — emit a short opaque string.
        return self._faker.word()

    def _generate_id_string(self, length: int) -> str:
        """Fixed-length lowercase+digit identifier for unbounded ID columns."""
        alphabet = string.ascii_lowercase + string.digits
        return "".join(self._rng.choices(alphabet, k=length))

    # ------------------------------------------------------------------
    # FK resolution
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_parent_rows(
        ref_table: str,
        already_generated: dict[str, list[dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Look up parent rows by qualified or unqualified table name."""
        parent_rows = already_generated.get(ref_table)
        if parent_rows is not None:
            return parent_rows
        for key, rows in already_generated.items():
            if key.split(".")[-1] == ref_table:
                return rows
        return []


# ----------------------------------------------------------------------
# Type coercion helpers for override ranges.
# ----------------------------------------------------------------------
def _coerce_date(v: Any) -> date:
    """Accept a `date`, `datetime`, or ISO 8601 string."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v))


def _coerce_datetime(v: Any) -> datetime:
    """Accept a `datetime`, `date` (assumed midnight), or ISO 8601 string."""
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    return datetime.fromisoformat(str(v))


# ----------------------------------------------------------------------
# Topological sort: parents first, so FK children can reference them.
# ----------------------------------------------------------------------
def _topological_sort(schema: Schema, overrides: Overrides) -> list[Table]:
    """Order tables so that referenced tables come before their referrers.

    Considers DDL FKs *and* user-authored relationships from overrides —
    without that, a child whose FK only exists via a relationship would be
    generated before its parent, leaving cardinality slots empty.

    Cycles (rare, possible via composite FKs or contradictory user FKs) are
    broken arbitrarily — the offending FK falls back to fabricated values.
    """
    by_name = {t.name: t for t in schema.tables}
    visited: set[str] = set()
    ordered: list[Table] = []
    in_stack: set[str] = set()

    def parents_of(t: Table) -> set[str]:
        parents = {fk.ref_table for fk in t.foreign_keys}
        for rel in overrides.incoming_relationships(t.name):
            parents.add(rel.parent.table)
        return parents

    def visit(t: Table) -> None:
        if t.name in visited or t.name in in_stack:
            return
        in_stack.add(t.name)
        for parent_name in parents_of(t):
            parent = by_name.get(parent_name)
            if parent is not None and parent.name != t.name:
                visit(parent)
        in_stack.remove(t.name)
        visited.add(t.name)
        ordered.append(t)

    for table in schema.tables:
        visit(table)
    return ordered


__all__ = ["SchemaOnlyGenerator"]
