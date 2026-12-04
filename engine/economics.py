"""
Economics module - Chapter 9, Eq 9.1-9.20.

Computes material revenue, cost families, signed net result,
income distribution rules, and PES for each configuration.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from engine.schema import Configuration, GlobalMarketParams, PaymentRule, Stage
from engine.processing import ProcessingResult
from engine.ledger import FlowLedger
from engine.math_utils import safe_divide, MASS_TOL


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------

@dataclass
class ConfigEconomics:
    config_name: str
    # Revenue breakdown
    R_mat: float = 0.0       # Eq 9.1 (external sales + internal trade sales)
    R_mat_trade: float = 0.0  # portion of R_mat earned from internal trade (Eq 7.22 / 9.1)
    R_contract: float = 0.0
    R_PES: float = 0.0       # Eq 9.15-9.20
    R_other: float = 0.0
    R_total: float = 0.0
    # Cost breakdown (Eq 9.2)
    C_labour: float = 0.0
    C_maintenance: float = 0.0
    C_equipment: float = 0.0
    C_transport: float = 0.0
    C_other_op: float = 0.0
    C_op: float = 0.0        # sum of above
    C_buy: float = 0.0       # Eq 9.3 (manual annualised + computed trade procurement)
    C_buy_trade: float = 0.0  # computed procurement cost of internal trade inflow
    C_total: float = 0.0
    # Eq 9.4: SIGNED net result
    Net: float = 0.0
    # Eq 9.13-9.14: fair-price compliance
    tau_fair_weighted: float = 0.0  # mass-weighted average
    # Eq 9.15-9.20 PES sub-items
    PES_tonne: float = 0.0
    PES_worker: float = 0.0
    PES_fixed: float = 0.0
    PES_ghg: float = 0.0
    PES_total: float = 0.0


@dataclass
class RoleIncome:
    config_name: str
    role_id: str
    role_name: str
    headcount: int
    labour_status: str
    payment_rule: str
    # Eq 9.7-9.12
    I_dir: float = 0.0       # direct sale income
    I_share: float = 0.0     # equal or weighted share
    I_sal: float = 0.0       # salary + bonus (Eq 9.10)
    I_total: float = 0.0     # combined (Eq 9.11)
    I_per_worker: float = 0.0


@dataclass
class EconomicsResult:
    configs: List[ConfigEconomics] = field(default_factory=list)
    roles: List[RoleIncome] = field(default_factory=list)

    def by_config(self, name: str) -> Optional[ConfigEconomics]:
        return next((c for c in self.configs if c.config_name == name), None)


# ---------------------------------------------------------------------------
# PES calculation (Eq 9.15-9.20)
# ---------------------------------------------------------------------------

def _compute_pes(
    cfg: Configuration,
    m_recovered: float,      # total recovered mass this config
    N_workers: int,          # total headcount
    E_avoided: float,        # tCO2e avoided (from environment module; 0 here, filled later)
) -> tuple[float, float, float, float, float]:
    ep = cfg.economics
    pes_t = ep.pes_lambda_tonne * m_recovered
    pes_w = ep.pes_lambda_worker * N_workers
    pes_f = ep.pes_lambda_fixed
    pes_g = ep.pes_lambda_ghg * E_avoided
    pes_total = min(pes_t + pes_w + pes_f + pes_g, ep.pes_cap)
    return pes_t, pes_w, pes_f, pes_g, pes_total


# ---------------------------------------------------------------------------
# Income distribution rules (Eq 9.7-9.12)
# ---------------------------------------------------------------------------

def _distribute_income(
    cfg: Configuration,
    net_income: float,
    R_mat: float,
    roles_out: List[RoleIncome],
) -> None:
    ep = cfg.economics
    rule = ep.payment_rule
    roles = cfg.roles
    if not roles:
        return

    N_total = sum(r.headcount for r in roles)
    total_weight = sum(r.headcount * r.weight for r in roles) or 1.0
    total_zeta = sum(r.zeta for r in roles)

    for role in roles:
        hc = role.headcount
        ri = RoleIncome(
            config_name=cfg.name,
            role_id=role.id,
            role_name=role.name,
            headcount=hc,
            labour_status=role.labour_status,
            payment_rule=rule,
        )

        if rule == PaymentRule.DIRECT_SALE or rule == PaymentRule.DIRECT_SALE.value:
            # Eq 9.7 / §6.2.1 (OA autonomous picker): "income per worker equal to
            # gross sale revenue minus direct costs." The autonomous actor keeps the
            # configuration's distributable net result (sales + PES - direct costs),
            # which is what `net_income` (signed Net, Eq 9.4) already represents.
            #
            # Distribution across roles:
            #   - if role ζ weights (Eq 9.5) are supplied, split net by ζ;
            #   - otherwise split the net equally by headcount.
            # NOTE: this distributes Net (not gross R_mat) so that procurement and
            # operating costs incurred by the picker are not silently ignored. For a
            # zero-cost autonomous picker Net == R_mat, recovering the literal Eq 9.7.
            if total_zeta > MASS_TOL:
                ri.I_dir = safe_divide(role.zeta * net_income, hc) if hc > 0 else 0.0
            else:
                ri.I_dir = safe_divide(net_income, N_total) if N_total > 0 else 0.0
            ri.I_total = ri.I_dir

        elif rule == PaymentRule.EQUAL_SHARE or rule == PaymentRule.EQUAL_SHARE.value:
            # Eq 9.8
            ri.I_share = safe_divide(net_income, N_total) if N_total > 0 else 0.0
            ri.I_total = ri.I_share

        elif rule == PaymentRule.WEIGHTED_SHARE or rule == PaymentRule.WEIGHTED_SHARE.value:
            # Eq 9.9
            role_pool = net_income * safe_divide(hc * role.weight, total_weight)
            ri.I_share = safe_divide(role_pool, hc) if hc > 0 else 0.0
            ri.I_total = ri.I_share

        elif rule == PaymentRule.SALARY or rule == PaymentRule.SALARY.value:
            # Eq 9.10: I_sal = W + Bonus (annualised)
            ri.I_sal = (role.salary_monthly + role.bonus_monthly) * 12
            ri.I_total = ri.I_sal

        elif rule == PaymentRule.MIXED or rule == PaymentRule.MIXED.value:
            # Eq 9.11: direct sale share + salary
            # Eq 9.7: I_dir = zeta * R_mat / hc
            ri.I_dir = safe_divide(role.zeta * R_mat, hc) if hc > 0 else 0.0
            ri.I_sal = (role.salary_monthly + role.bonus_monthly) * 12
            ri.I_total = ri.I_dir + ri.I_sal

        ri.I_per_worker = ri.I_total  # already per-worker
        roles_out.append(ri)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def compute_economics(
    configs: List[Configuration],
    proc: ProcessingResult,
    global_params: GlobalMarketParams,
    avoided_emissions: Optional[Dict[str, float]] = None,  # {config: tCO2e} from environment
    ledger: Optional[FlowLedger] = None,
) -> EconomicsResult:
    """
    Run Chapter 9 for all configurations.

    avoided_emissions maps each configuration to its attributed mitigation
    (t CO2eq), used to value the GHG-based payment for environmental services
    (Eq 9.18). When omitted, that PES component is zero.

    ledger provides the internal-trade transaction rows (TRADE_INBOUND carries
    the realised price on the received mass). Each row is simultaneously the
    seller's material revenue (Eq 9.1) and the buyer's procurement cost
    (Eq 9.3), so the same money leaves one configuration and enters another.
    When omitted, internal trade is treated as financially neutral (the
    default for direct module-level calls).
    """
    if avoided_emissions is None:
        avoided_emissions = {}

    # Internal trade transactions: value = received mass × realised trade price.
    trade_revenue: Dict[str, float] = {}   # seller config → R$/yr earned
    trade_cost: Dict[str, float] = {}      # buyer config  → R$/yr paid
    if ledger is not None:
        for rec in ledger.query(stage=Stage.TRADE_INBOUND.value):
            value = rec.mass_tpy * rec.price_per_t
            if value <= 0.0:
                continue
            if rec.seller_h:
                trade_revenue[rec.seller_h] = trade_revenue.get(rec.seller_h, 0.0) + value
            trade_cost[rec.config_k] = trade_cost.get(rec.config_k, 0.0) + value

    result = EconomicsResult()

    for cfg in configs:
        k = cfg.name
        ep = cfg.economics
        sale = proc.sale

        # Eq 9.1: R_mat = sum_{b,j} m_sell(k,b,j) * p_real(k,b,j)
        # External sales plus internal trade sales (mass sold to other configs).
        R_mat = 0.0
        for buyer_id, mats in sale.m_sell.get(k, {}).items():
            for mat, m_sold in mats.items():
                p_r = sale.p_real.get(k, {}).get(buyer_id, {}).get(mat, 0.0)
                R_mat += m_sold * p_r
        R_mat_trade = trade_revenue.get(k, 0.0)
        R_mat += R_mat_trade

        # Annualised revenue from contract and other
        R_contract = ep.R_contract * 12
        R_other = ep.R_other * 12

        # PES - Eq 9.15-9.20
        m_recovered_total = sum(proc.recovery.m_rec.get(k, {}).values())
        N_total = sum(r.headcount for r in cfg.roles)
        E_avoided = avoided_emissions.get(k, 0.0)
        pes_t, pes_w, pes_f, pes_g, pes_total = _compute_pes(
            cfg, m_recovered_total, N_total, E_avoided
        )
        R_PES = pes_total

        R_total = R_mat + R_contract + R_PES + R_other

        # Eq 9.2: C_op = C_labour + C_maintenance + C_equipment + C_transport + C_other
        C_labour = ep.C_labour * 12
        C_maint = ep.C_maintenance * 12
        C_equip = ep.C_equipment * 12
        C_trans = ep.C_transport * 12
        C_other = ep.C_other_op * 12
        C_op = C_labour + C_maint + C_equip + C_trans + C_other

        # Eq 9.3: C_buy = manual monthly procurement (annualised) + computed
        # internal-trade procurement (already annual, from the ledger).
        C_buy_trade = trade_cost.get(k, 0.0)
        C_buy = ep.C_buy * 12 + C_buy_trade

        C_total = C_op + C_buy

        # Eq 9.4: net result is signed - a configuration whose costs exceed its
        # revenue reports a loss rather than being clamped to zero.
        Net = R_total - C_total

        # Eq 9.13-9.14: mass-weighted tau_fair
        total_sold_mass = 0.0
        fair_mass = 0.0
        for buyer_id, mats in sale.m_sell.get(k, {}).items():
            for mat, m_sold in mats.items():
                total_sold_mass += m_sold
                tau_f = sale.tau_fair.get(k, {}).get(mat, 1.0)
                fair_mass += m_sold * tau_f
        tau_fair_w = safe_divide(fair_mass, total_sold_mass, 1.0)

        ce = ConfigEconomics(
            config_name=k,
            R_mat=R_mat,
            R_mat_trade=R_mat_trade,
            R_contract=R_contract,
            R_PES=R_PES,
            R_other=R_other,
            R_total=R_total,
            C_labour=C_labour,
            C_maintenance=C_maint,
            C_equipment=C_equip,
            C_transport=C_trans,
            C_other_op=C_other,
            C_op=C_op,
            C_buy=C_buy,
            C_buy_trade=C_buy_trade,
            C_total=C_total,
            Net=Net,
            tau_fair_weighted=tau_fair_w,
            PES_tonne=pes_t,
            PES_worker=pes_w,
            PES_fixed=pes_f,
            PES_ghg=pes_g,
            PES_total=pes_total,
        )
        result.configs.append(ce)

        _distribute_income(cfg, Net, R_mat, result.roles)

    return result
