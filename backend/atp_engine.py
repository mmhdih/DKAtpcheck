"""
atp_engine.py
--------------
The core ATP computation. Two independent things are computed here:

  1. DKPC-level ATP (weight-aware): exact DKPC match first, then — only if
     no exact match and a sold weight is resolvable — a same-seller,
     same-DKP weight search within +/- tolerance%.
  2. DKP-level ATP (weight-INDEPENDENT): true iff the seller has at least
     one live DKPC under that DKP, regardless of weight.

Both are computed on UNIQUE (seller, dkp) / (seller, dkpc) pairs — sale
quantity is irrelevant per the spec.

Design for extensibility: DKPC-level matching is a small rule pipeline
(Chain of Responsibility). Adding a new rule later means adding one class
to `DEFAULT_DKPC_RULES` (or passing a custom list into ATPEngine) — nothing
else in this file, or in summary_generator/missing_generator, needs to
change.

Performance design: see ATPIndex docstring below.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import CanonicalColumns as C
from .config import CategoryBucket
from .models import ATPMatchType
from .utils import get_logger

logger = get_logger(__name__)


# --------------------------------------------------------------------------- #
# Seller-partitioned index over Live_Data — built once, queried many times.
# --------------------------------------------------------------------------- #
@dataclass
class ATPIndex:
    """
    Pre-computed, per-seller lookup structures built from Live_Data in a
    single pass (via groupby — no per-row Python loop over 500k rows).

    Attributes:
        dkpc_by_seller: seller_key -> set of live DKPCs (exact match, O(1) lookup)
        dkp_by_seller:  seller_key -> set of live DKPs (weight-independent, O(1) lookup)
        weights_by_seller_dkp: (seller_key, dkp) -> sorted np.ndarray of live
            weights for that exact DKP (NaN-free). Scoped to the same DKP,
            not just the same seller — a sold item's weight is only ever
            compared against live weights of the SAME product. Used with
            np.searchsorted for O(log n) "is any weight within [lo, hi]"
            range queries instead of an O(n) scan per sold row.
    """

    dkpc_by_seller: dict[str, frozenset[str]]
    dkp_by_seller: dict[str, frozenset[str]]
    weights_by_seller_dkp: dict[tuple[str, str], np.ndarray]

    @classmethod
    def build(cls, live_df: pd.DataFrame) -> "ATPIndex":
        dkpc_by_seller = {
            seller_key: frozenset(group[C.DKPC])
            for seller_key, group in live_df.groupby(C.SELLER_KEY)[[C.DKPC]]
        }
        dkp_by_seller = {
            seller_key: frozenset(group[C.DKP])
            for seller_key, group in live_df.groupby(C.SELLER_KEY)[[C.DKP]]
        }

        weighted = live_df.dropna(subset=[C.WEIGHT])
        weights_by_seller_dkp = {
            key: np.sort(group[C.WEIGHT].to_numpy(dtype=float))
            for key, group in weighted.groupby([C.SELLER_KEY, C.DKP])[[C.WEIGHT]]
        }

        logger.info(
            "Built ATPIndex for %d sellers (%d (seller,DKP) pairs with at least one resolvable live weight).",
            len(dkpc_by_seller),
            len(weights_by_seller_dkp),
        )
        return cls(
            dkpc_by_seller=dkpc_by_seller,
            dkp_by_seller=dkp_by_seller,
            weights_by_seller_dkp=weights_by_seller_dkp,
        )

    def has_weight_within_tolerance(
        self, seller_key: str, dkp: str, weight: float, tolerance_pct: float
    ) -> bool:
        """O(log n) check: does this seller's SAME DKP have any live weight in [weight*(1-t), weight*(1+t)]?"""
        arr = self.weights_by_seller_dkp.get((seller_key, dkp))
        if arr is None or arr.size == 0:
            return False
        low = weight * (1 - tolerance_pct / 100.0)
        high = weight * (1 + tolerance_pct / 100.0)
        left = np.searchsorted(arr, low, side="left")
        right = np.searchsorted(arr, high, side="right")
        return right > left


# --------------------------------------------------------------------------- #
# DKPC-level rule pipeline (Chain of Responsibility)
# --------------------------------------------------------------------------- #
class ATPRule(ABC):
    """
    A single matching rule. `evaluate` returns True if this rule grants
    ATP status for the given sold (seller_key, dkp, dkpc, weight) against
    the index. ATPEngine runs rules in order and stops at the first True.
    """

    match_type: ATPMatchType

    @abstractmethod
    def evaluate(
        self, *, seller_key: str, dkp: str, dkpc: str, weight: float | None, index: ATPIndex
    ) -> bool: ...


class ExactDKPCRule(ATPRule):
    """Step 1: the exact DKPC exists in Live_Data for the same seller."""

    match_type = ATPMatchType.EXACT_DKPC

    def evaluate(self, *, seller_key: str, dkp: str, dkpc: str, weight: float | None, index: ATPIndex) -> bool:
        return dkpc in index.dkpc_by_seller.get(seller_key, frozenset())


class WeightToleranceRule(ATPRule):
    """
    Step 2: only applies if the sold weight is resolvable. Any live DKPC of
    the same seller AND the same DKP with weight within +/- tolerance%
    grants ATP (scoped to the same product — a live item of a different
    product must never grant ATP just because its weight happens to be
    close). Sold rows with no resolvable weight never reach this rule with
    a match (weight=None short-circuits to False, meaning exact-match-only
    applies).
    """

    match_type = ATPMatchType.WEIGHT_TOLERANCE

    def __init__(self, tolerance_pct: float) -> None:
        self.tolerance_pct = tolerance_pct

    def evaluate(self, *, seller_key: str, dkp: str, dkpc: str, weight: float | None, index: ATPIndex) -> bool:
        if weight is None or (isinstance(weight, float) and np.isnan(weight)):
            return False
        return index.has_weight_within_tolerance(seller_key, dkp, weight, self.tolerance_pct)


def default_dkpc_rules(tolerance_pct: float) -> list[ATPRule]:
    """The standard two-step pipeline described in the spec, in order."""
    return [ExactDKPCRule(), WeightToleranceRule(tolerance_pct)]


# --------------------------------------------------------------------------- #
# Category bucket assignment (Bullion vs Jewelry) — a reporting concern, not
# a matching rule, but applied before compute() so it rides through the
# existing per-DKPC/per-DKP dedup for free.
# --------------------------------------------------------------------------- #
def assign_bucket(sold_df: pd.DataFrame, bullion_categories: set[str]) -> pd.DataFrame:
    """
    Returns sold_df with a new `bucket` column: CategoryBucket.BULLION if
    the row's `category` is one of bullion_categories, else
    CategoryBucket.JEWELRY (this also covers blank/unmatched categories).
    """
    bucket = np.where(
        sold_df[C.CATEGORY].isin(bullion_categories), CategoryBucket.BULLION, CategoryBucket.JEWELRY
    )
    return sold_df.assign(**{C.BUCKET: bucket})


def attach_dkp_names(sold_df: pd.DataFrame) -> pd.DataFrame:
    """
    Returns sold_df with its `dkp_name` column (read from Sold_Data's
    product-name column, see excel_loader.load_sold_data) filled in where
    a row's own name is blank, so every DKP-bearing report can show the
    product name.

    A row keeps its OWN name when it has one: with the default name column
    (the variant name) that keeps each DKPC row's name consistent with its
    own weight. Only blank names are back-filled, with the first non-blank
    name of the same DKP from anywhere in the file — deliberately
    marketplace-wide (keyed on DKP alone, not on seller), since a DKP is a
    marketplace product id. A DKP with no name anywhere stays "" rather
    than dropping the row.

    Like assign_bucket, this runs BEFORE ATPEngine.compute() so the name
    rides through the per-DKPC/per-DKP dedup for free.
    """
    own = sold_df[C.DKP_NAME].fillna("").astype(str)
    names = (
        sold_df.loc[own != "", [C.DKP, C.DKP_NAME]]
        .drop_duplicates(subset=[C.DKP])
        .set_index(C.DKP)[C.DKP_NAME]
    )
    resolved = own.where(own != "", sold_df[C.DKP].map(names)).fillna("")
    logger.info(
        "Resolved product names for %d of %d sold row(s) (%d named DKP(s)).",
        int((resolved != "").sum()), len(sold_df), len(names),
    )
    return sold_df.assign(**{C.DKP_NAME: resolved})


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #
@dataclass
class ATPResult:
    """Everything downstream modules (summary/missing/seller_export) need."""

    # columns: seller_id, seller, seller_key, dkp, dkp_name, dkpc, weight,
    #          category, bucket, tail_badge, volume, dkp_volume, match_type, is_atp
    dkpc_results: pd.DataFrame
    # columns: seller_id, seller, seller_key, dkp, dkp_name, category, bucket, tail_badge,
    #          dkp_volume, is_atp
    dkp_results: pd.DataFrame


class ATPEngine:
    """
    Orchestrates the ATP computation for a Sold_Data DataFrame against a
    pre-built ATPIndex.

    To add a future rule: pass a custom `dkpc_rules` list (or subclass and
    override `_default_rules`). The rest of the compute() pipeline —
    deduplication to unique DKPCs, DKP-level independence from weight, and
    the output shape — does not need to change.

    Precondition: `sold_df` must already carry `bucket` (see assign_bucket)
    and, if tail-badge filtering/reporting is in use, `tail_badge` — both
    are request-time concerns computed by the caller (app.py), not by this
    engine.
    """

    def __init__(self, index: ATPIndex, tolerance_pct: float, dkpc_rules: list[ATPRule] | None = None) -> None:
        self.index = index
        self.tolerance_pct = tolerance_pct
        self.dkpc_rules = dkpc_rules or default_dkpc_rules(tolerance_pct)

    def _classify_dkpc(self, seller_key: str, dkp: str, dkpc: str, weight: float | None) -> ATPMatchType:
        for rule in self.dkpc_rules:
            if rule.evaluate(seller_key=seller_key, dkp=dkp, dkpc=dkpc, weight=weight, index=self.index):
                return rule.match_type
        return ATPMatchType.NOT_ATP

    def compute(self, sold_df: pd.DataFrame) -> ATPResult:
        # --- DKPC-level: unique per (seller_key, dkpc); quantity is irrelevant ---
        unique_dkpc = sold_df.drop_duplicates(subset=[C.SELLER_KEY, C.DKPC]).reset_index(drop=True)

        match_types = [
            self._classify_dkpc(seller_key, dkp, dkpc, weight)
            for seller_key, dkp, dkpc, weight in zip(
                unique_dkpc[C.SELLER_KEY], unique_dkpc[C.DKP], unique_dkpc[C.DKPC], unique_dkpc[C.WEIGHT]
            )
        ]
        unique_dkpc = unique_dkpc.assign(
            match_type=match_types,
            is_atp=[m != ATPMatchType.NOT_ATP for m in match_types],
        )

        # --- DKP-level: unique per (seller_key, dkp); weight-independent ---
        unique_dkp = sold_df.drop_duplicates(subset=[C.SELLER_KEY, C.DKP]).reset_index(drop=True)
        unique_dkp = unique_dkp.assign(
            is_atp=[
                dkp in self.index.dkp_by_seller.get(seller_key, frozenset())
                for seller_key, dkp in zip(unique_dkp[C.SELLER_KEY], unique_dkp[C.DKP])
            ]
        )

        logger.info(
            "ATP computed: %d unique sold DKPCs (%d ATP), %d unique sold DKPs (%d ATP).",
            len(unique_dkpc),
            int(unique_dkpc["is_atp"].sum()),
            len(unique_dkp),
            int(unique_dkp["is_atp"].sum()),
        )

        dkpc_cols = [
            C.SELLER_ID, C.SELLER, C.SELLER_KEY, C.DKP, C.DKP_NAME, C.DKPC, C.WEIGHT,
            C.CATEGORY, C.BUCKET, C.TAIL_BADGE, C.VOLUME, C.DKP_VOLUME, "match_type", "is_atp",
        ]
        dkp_cols = [
            C.SELLER_ID, C.SELLER, C.SELLER_KEY, C.DKP, C.DKP_NAME,
            C.CATEGORY, C.BUCKET, C.TAIL_BADGE, C.DKP_VOLUME, "is_atp",
        ]

        return ATPResult(
            dkpc_results=unique_dkpc[dkpc_cols],
            dkp_results=unique_dkp[dkp_cols],
        )
