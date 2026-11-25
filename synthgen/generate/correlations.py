"""Correlation preservation across already-generated rows.

Entry point: `apply_correlations(rows, table, correlations, rng)` —
reorders values in-place so correlated numeric columns approximate the
observed Pearson r. Marginal distributions are preserved exactly; only
the joint ordering changes.

Strategy picked automatically:
  * Joint (numpy / Iman-Conover) when numpy is installed AND the
    correlation graph covers ≥ 3 columns. Satisfies all pairs
    simultaneously via a Cholesky-sampled multivariate normal with the
    target correlation matrix.
  * Pairwise sort-and-swap otherwise. Approximate; iterates strongest
    pair first. Zero-dep.

FK and PK columns are always excluded from reordering — referential
integrity wins over correlation preservation.
"""

from __future__ import annotations

import logging
import random
from typing import Any

from synthgen.generate.joint_correlation import (
    can_run as _joint_available,
    reorder_for_joint_correlation as _joint_reorder,
)
from synthgen.ir.models import DataType, Table


log = logging.getLogger(__name__)


_NUMERIC_TYPES = (
    DataType.SMALLINT, DataType.INTEGER, DataType.BIGINT,
    DataType.FLOAT, DataType.DOUBLE, DataType.DECIMAL,
)


def apply_correlations(
    rows: list[dict[str, Any]],
    table: Table,
    correlations: dict[tuple[str, str], float],
    rng: random.Random,
) -> None:
    """Reorder values in `rows` in place so pairwise correlations approximate
    `correlations`. See module docstring for the two strategies."""
    n = len(rows)
    if n < 2:
        return

    column_lookup = {c.name: c for c in table.columns}
    fk_cols: set[str] = {col for fk in table.foreign_keys for col in fk.columns}
    pk_cols = set(table.effective_primary_key())

    def is_permutable(name: str) -> bool:
        col = column_lookup.get(name)
        if col is None:
            return False
        if name in fk_cols or name in pk_cols:
            return False
        return col.type in _NUMERIC_TYPES

    permutable_pairs = {
        (a, b): r for (a, b), r in correlations.items()
        if is_permutable(a) and is_permutable(b)
    }
    if not permutable_pairs:
        return

    # Collect the union of columns involved, in a stable order.
    involved: list[str] = []
    seen: set[str] = set()
    for a, b in permutable_pairs:
        for name in (a, b):
            if name not in seen:
                seen.add(name)
                involved.append(name)

    # Joint path when numpy is available and the correlation graph covers
    # 3+ columns — pairwise can't preserve transitive relationships.
    if _joint_available() and len(involved) >= 3:
        try:
            _joint_reorder(rows, involved, permutable_pairs, rng)
            return
        except Exception as e:  # noqa: BLE001
            log.warning(
                "joint correlation reorder failed (%s); falling back to pairwise",
                e,
            )

    # Pairwise fallback — strongest signals first.
    pairs = sorted(permutable_pairs.items(), key=lambda kv: -abs(kv[1]))
    for (col_a, col_b), target_r in pairs:
        _correlate_pair(rows, col_a, col_b, target_r, rng)


def _correlate_pair(
    rows: list[dict[str, Any]],
    col_a: str,
    col_b: str,
    target_r: float,
    rng: random.Random,
) -> None:
    """Permute col_b's values so cor(col_a, col_b) ≈ target_r.

    col_a's values are untouched — only col_b is reshuffled, keeping
    its marginal distribution intact. Interpolates between perfectly
    aligned (|r|=1) and unchanged (|r|=0) by randomly swapping adjacent
    pairs of the sorted list; larger |r| → fewer swaps → tighter alignment.
    """
    n = len(rows)
    indices = [
        i for i in range(n)
        if rows[i].get(col_a) is not None and rows[i].get(col_b) is not None
    ]
    if len(indices) < 3:
        return

    rank_order = sorted(indices, key=lambda i: rows[i][col_a])
    sorted_b_values = sorted(rows[i][col_b] for i in indices)
    if target_r < 0:
        sorted_b_values = list(reversed(sorted_b_values))

    swap_prob = max(0.0, 1.0 - abs(target_r))
    for i in range(0, len(sorted_b_values) - 1, 2):
        if rng.random() < swap_prob:
            sorted_b_values[i], sorted_b_values[i + 1] = (
                sorted_b_values[i + 1], sorted_b_values[i],
            )
    for pos, row_idx in enumerate(rank_order):
        rows[row_idx][col_b] = sorted_b_values[pos]


__all__ = ["apply_correlations"]
