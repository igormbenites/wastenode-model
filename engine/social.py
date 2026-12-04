"""
Social indicators module - Chapter 10, Eq 10.1-10.3.

Computes config-level average income, role-level averages,
min-wage ratio, and labour-status share distribution.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from engine.schema import Configuration, GlobalMarketParams
from engine.economics import EconomicsResult
from engine.math_utils import safe_divide


@dataclass
class ConfigSocial:
    config_name: str
    # Eq 10.1: config-level average income per worker
    I_avg_config: float = 0.0
    # Eq 10.3: ratio to minimum wage
    min_wage_ratio: float = 0.0
    # Labour-status shares (fractions of total headcount)
    share_informal: float = 0.0
    share_formal: float = 0.0
    share_cooperative: float = 0.0
    # Headcount
    N_total: int = 0
    # Per-role averages (Eq 10.2)
    role_avg_income: Dict[str, float] = field(default_factory=dict)


@dataclass
class SocialResult:
    configs: List[ConfigSocial] = field(default_factory=list)


def compute_social(
    configs: List[Configuration],
    econ: EconomicsResult,
    global_params: GlobalMarketParams,
) -> SocialResult:
    result = SocialResult()

    for cfg in configs:
        k = cfg.name
        roles = cfg.roles
        if not roles:
            result.configs.append(ConfigSocial(config_name=k))
            continue

        N_total = sum(r.headcount for r in roles)
        if N_total == 0:
            result.configs.append(ConfigSocial(config_name=k))
            continue

        # Collect income per worker for each role from economics result.
        # Keyed by role id (unique within a configuration) - keying by display
        # name would silently merge duplicate-named roles.
        role_incomes: Dict[str, float] = {}
        for ri in econ.roles:
            if ri.config_name == k:
                role_incomes[ri.role_id] = ri.I_per_worker

        # Eq 10.1: config average = headcount-weighted mean of per-worker incomes
        weighted_sum = 0.0
        for role in roles:
            ri_income = role_incomes.get(role.id, 0.0)
            weighted_sum += role.headcount * ri_income
        I_avg = safe_divide(weighted_sum, N_total)

        # Eq 10.3: min-wage ratio
        min_wage_annual = global_params.min_wage_monthly * 12
        mwr = safe_divide(I_avg, min_wage_annual)

        # Labour-status distribution
        informal_hc = sum(r.headcount for r in roles if r.labour_status == "informal")
        formal_hc = sum(r.headcount for r in roles if r.labour_status == "formal")
        coop_hc = sum(r.headcount for r in roles if r.labour_status == "cooperative")

        # Eq 10.2: per-role average (display-keyed by name, computed by id)
        role_avg: Dict[str, float] = {}
        for role in roles:
            role_avg[role.name] = role_incomes.get(role.id, 0.0)

        cs = ConfigSocial(
            config_name=k,
            I_avg_config=I_avg,
            min_wage_ratio=mwr,
            share_informal=safe_divide(informal_hc, N_total),
            share_formal=safe_divide(formal_hc, N_total),
            share_cooperative=safe_divide(coop_hc, N_total),
            N_total=N_total,
            role_avg_income=role_avg,
        )
        result.configs.append(cs)

    return result
