"""
Numeric utilities for the WasteNODE engine.
All tolerances are defined once here and referenced everywhere else.
"""
from __future__ import annotations
from typing import Dict

# ---------------------------------------------------------------------------
# Tolerances (set once, used everywhere)
# ---------------------------------------------------------------------------
MASS_TOL: float = 1e-6       # tonnes - acceptable floating-point residual
SHARE_TOL: float = 1e-6      # dimensionless share closure
CURRENCY_TOL: float = 1e-2   # monetary units
CLOSURE_REL_TOL: float = 1e-3  # 0.1 % relative closure error (Eq 12.9)


# ---------------------------------------------------------------------------
# Basic arithmetic guards
# ---------------------------------------------------------------------------

def safe_divide(numerator: float, denominator: float, fallback: float = 0.0) -> float:
    if abs(denominator) < MASS_TOL:
        return fallback
    return numerator / denominator


def assert_nonnegative_mass(x: float, label: str = "") -> None:
    if x < -MASS_TOL:
        raise ValueError(f"Negative mass detected{' in ' + label if label else ''}: {x:.6e} t")


def close_enough(a: float, b: float, tol: float = MASS_TOL) -> bool:
    return abs(a - b) <= tol


# ---------------------------------------------------------------------------
# Share arithmetic
# ---------------------------------------------------------------------------

def validate_share_sum(values: Dict[str, float], target: float = 1.0, tol: float = SHARE_TOL) -> bool:
    total = sum(values.values())
    return abs(total - target) <= tol


def normalize_weights(w: Dict[str, float]) -> Dict[str, float]:
    """Normalize a dict of weights so values sum to 1.0."""
    total = sum(w.values())
    if total < SHARE_TOL:
        raise ValueError("Cannot normalize zero-sum weights")
    return {k: v / total for k, v in w.items()}


# ---------------------------------------------------------------------------
# Allocation algorithms
# ---------------------------------------------------------------------------

def allocate_proportionally(total: float, demands: Dict[str, float]) -> Dict[str, float]:
    """
    Distribute `total` across keys proportionally to their demands.
    If sum(demands) <= total: everyone gets exactly their demand.
    Otherwise: proportional split so no one exceeds their demand share.
    """
    sum_demands = sum(demands.values())
    if sum_demands < MASS_TOL:
        return {k: 0.0 for k in demands}
    if sum_demands <= total + MASS_TOL:
        return dict(demands)
    factor = total / sum_demands
    return {k: v * factor for k, v in demands.items()}


def allocate_priority_tiers(
    available: float,
    tiered_demands: Dict[int, Dict[str, float]],
) -> Dict[str, float]:
    """
    Tiered proportional allocation (Eq 7.7-7.10).

    tiered_demands: {priority_tier: {entity_id: demand_mass}}
    Lower tier number = higher priority (tier 1 is served first).

    Returns: {entity_id: allocated_mass}

    Within a tier, if total demand exceeds the remaining available mass it is
    split proportionally to each configuration's demand, so the order in which
    configurations are listed does not affect the result.
    """
    allocations: Dict[str, float] = {}
    remaining = max(0.0, available)

    for tier in sorted(tiered_demands.keys()):
        if remaining < MASS_TOL:
            # Nothing left; all subsequent tiers get zero
            for entity_id in tiered_demands[tier]:
                allocations[entity_id] = 0.0
            continue

        tier_demands = tiered_demands[tier]
        tier_total = sum(tier_demands.values())

        if tier_total <= remaining + MASS_TOL:
            # Full satisfaction for this tier
            for entity_id, demand in tier_demands.items():
                allocations[entity_id] = demand
            remaining -= tier_total
        else:
            # Proportional split within tier (Eq 7.9)
            for entity_id, demand in tier_demands.items():
                if tier_total > MASS_TOL:
                    allocations[entity_id] = remaining * (demand / tier_total)
                else:
                    allocations[entity_id] = 0.0
            remaining = 0.0

    return allocations


# ---------------------------------------------------------------------------
# Closure metric
# ---------------------------------------------------------------------------

def relative_error(residual: float, denominator: float) -> float:
    """Eq 12.9: epsilon_cl = |Delta_cl| / M_gen."""
    if abs(denominator) < MASS_TOL:
        return 0.0
    return abs(residual) / abs(denominator)
