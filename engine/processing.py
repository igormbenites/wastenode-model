"""
Processing, traced origin, and markets - Chapter 8 (Eq 8.1-8.17).

Incoming material is converted into recovered output and rejects (Eq 8.1-8.2),
the recovered fraction is allocated to buyer channels or left unsold (Eq 8.5-8.8),
and realised prices are resolved against the fair-price floor (Eq 8.9-8.11).

Source attribution travels with the material. Every recovered, sold, rejected,
and traded flow is split by its traced-origin share alpha(k,j,s) (Eq 8.12-8.17)
and written to the ledger one row per origin source, so that a downstream sale
can always be linked back to the generation source it came from. Internal trade
(Eq 7.22) carries those same origin shares into the buying configuration, so a
material bought from another actor keeps its provenance rather than becoming
anonymous.

No mass is created or destroyed: each tonne entering recovery leaves as the sum
of sold, unsold, and reject mass, and each traded tonne leaves the seller as the
sum of the mass received by the buyer and the transfer loss.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from engine.schema import (
    Configuration,
    GlobalMarketParams,
    Stage,
    BuyerAllocation,
    CapabilityLevel,
)
from engine.ledger import FlowLedger
from engine.acquisition import InflowResult
from engine.math_utils import safe_divide, MASS_TOL, CURRENCY_TOL


# Default destinations used when a configuration does not specify routing.
_DEFAULT_REJECT_DEST = "controlled_landfill"
_DEFAULT_UNSOLD_DEST = "controlled_landfill"

# Internal trade can chain across configurations (a buys from b, b from c, ...).
# The resolution loop iterates until no new trade is generated; this bound guards
# against a misconfigured trade cycle.
_MAX_TRADE_PASSES = 10


def _recovery_rate(cfg: Configuration, mat: str) -> float:
    """Effective recovery rate rho(k,j) honouring the capability-level semantics.

    L0 means "no dedicated sorting stage - direct sale" (section 6.2.3): material
    an L0 actor acquires passes through unless the modeller explicitly declares a
    handling loss for it. Materials WITHOUT an explicit rate therefore default to
    rho = 1 (pass-through) at L0, and to rho = 0 (cannot be sorted out) at L1+,
    where recovery requires a declared sorting efficiency. Explicit rates always
    take precedence at every level.
    """
    rates = cfg.processing.recovery_rates
    if mat in rates:
        return rates[mat]
    is_l0 = cfg.capability_level in (CapabilityLevel.L0, CapabilityLevel.L0.value)
    return 1.0 if is_l0 else 0.0


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------

@dataclass
class RecoveryResult:
    """Recovered and reject mass per (config, material) - Eq 8.1-8.2."""
    m_rec: Dict[str, Dict[str, float]] = field(default_factory=dict)
    m_rej: Dict[str, Dict[str, float]] = field(default_factory=dict)


@dataclass
class SaleResult:
    """Sale allocation and price realisation per config - Eq 8.5-8.11."""
    # {config: {buyer: {material: mass_sold}}}
    m_sell: Dict[str, Dict[str, Dict[str, float]]] = field(default_factory=dict)
    # {config: {material: mass_unsold}}
    m_unsold: Dict[str, Dict[str, float]] = field(default_factory=dict)
    # {config: {buyer: {material: realised_price}}}
    p_real: Dict[str, Dict[str, Dict[str, float]]] = field(default_factory=dict)
    # {config: {material: fair-price compliance share}} - Eq 8.11
    tau_fair: Dict[str, Dict[str, float]] = field(default_factory=dict)


@dataclass
class ProcessingResult:
    """Aggregated output of the Chapter 8 pipeline."""
    recovery: RecoveryResult = field(default_factory=RecoveryResult)
    sale: SaleResult = field(default_factory=SaleResult)
    # Trade inflow handed to a buying configuration, keyed by origin source so
    # that provenance survives the transfer: {buyer: {material: {source: mass}}}.
    trade_inflow: Dict[str, Dict[str, Dict[str, float]]] = field(default_factory=dict)
    # Traced-origin shares carried in from acquisition (Eq 8.12).
    alpha: Dict[str, Dict[str, Dict[str, float]]] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Routing helpers
# ---------------------------------------------------------------------------

def _route_reject(
    cfg: Configuration,
    mat: str,
    m_rej: float,
    alpha: Dict[str, float],
    ledger: FlowLedger,
) -> None:
    """Distribute reject mass over disposal destinations and origin sources (Eq 8.3-8.4, 8.16)."""
    if m_rej < MASS_TOL:
        return
    destinations = cfg.processing.reject_destinations or {_DEFAULT_REJECT_DEST: 1.0}
    for dest_id, gamma in destinations.items():
        for source_s, share in alpha.items():
            m_dest = m_rej * gamma * share
            if m_dest < MASS_TOL:
                continue
            ledger.add(
                stage=Stage.REJECT_DISPOSAL.value,
                source_s=source_s,
                config_k=cfg.name,
                material_j=mat,
                mass_tpy=m_dest,
                disposal_d=dest_id,
                origin_share=share,
                is_final_state=True,
                equation_ref="Eq8.4",
            )


def _route_unsold(
    cfg: Configuration,
    mat: str,
    m_unsold: float,
    alpha: Dict[str, float],
    ledger: FlowLedger,
) -> None:
    """Send recovered-but-unsold mass to disposal, preserving origin (Eq 8.7-8.8).

    Unsold mass never disappears: it leaves the system through a disposal
    destination and remains visible in the mass balance.
    """
    if m_unsold < MASS_TOL:
        return
    destinations = cfg.processing.unsold_destinations or {_DEFAULT_UNSOLD_DEST: 1.0}
    for dest_id, gamma in destinations.items():
        for source_s, share in alpha.items():
            m_dest = m_unsold * gamma * share
            if m_dest < MASS_TOL:
                continue
            ledger.add(
                stage=Stage.UNSOLD_DISPOSAL.value,
                source_s=source_s,
                config_k=cfg.name,
                material_j=mat,
                mass_tpy=m_dest,
                disposal_d=dest_id,
                origin_share=share,
                is_final_state=True,
                equation_ref="Eq8.7",
            )


def _realised_price(
    cfg: Configuration,
    buyer: BuyerAllocation,
    mat: str,
    global_params: GlobalMarketParams,
) -> float:
    """Realised transaction price, lifted to the fair-price floor when the
    configuration is fair-price eligible (Eq 8.10)."""
    p_obs = buyer.prices_obs.get(mat, 0.0)
    if cfg.fair_price_eligible:
        p_floor = global_params.fair_price_floors.get(mat, 0.0)
        return max(p_obs, p_floor)
    return p_obs


# ---------------------------------------------------------------------------
# Single configuration
# ---------------------------------------------------------------------------

def _process_config(
    cfg: Configuration,
    m_in: Dict[str, float],
    alpha_by_mat: Dict[str, Dict[str, float]],
    global_params: GlobalMarketParams,
    ledger: FlowLedger,
    result: ProcessingResult,
    throughput_used: Dict[str, float],
) -> None:
    """Run recovery, reject routing, and sale allocation for one configuration.

    alpha_by_mat holds the origin shares {source: share} for the mass entering
    this configuration on this pass; every output flow is split by those shares.

    Facility capacity: recovery only applies to inflow within the remaining
    annual throughput capacity. Inflow beyond capacity physically arrives but
    cannot be sorted - it leaves as reject through the configured reject
    destinations, so mass is conserved. throughput_used tracks the cumulative
    processed mass per configuration across trade passes.
    """
    k = cfg.name

    # Capacity constraint: fraction of this pass's inflow that can be processed.
    total_in = sum(v for v in m_in.values() if v > MASS_TOL)
    remaining_capacity = max(0.0, cfg.processing.facility_capacity - throughput_used.get(k, 0.0))
    if total_in > remaining_capacity + MASS_TOL:
        phi_capacity = remaining_capacity / total_in if total_in > MASS_TOL else 0.0
    else:
        phi_capacity = 1.0
    throughput_used[k] = throughput_used.get(k, 0.0) + min(total_in, remaining_capacity)

    for mat, m_in_val in m_in.items():
        if m_in_val < MASS_TOL:
            continue

        alpha = alpha_by_mat.get(mat) or {"unattributed": 1.0}

        rho = _recovery_rate(cfg, mat)
        # Eq 8.1 with capacity gate: only the processable share can be recovered;
        # the overflow (1 - phi_capacity) leaves as reject.
        m_rec = rho * phi_capacity * m_in_val
        m_rej = m_in_val - m_rec        # Eq 8.2 (includes unprocessed overflow)

        result.recovery.m_rec.setdefault(k, {})[mat] = (
            result.recovery.m_rec.get(k, {}).get(mat, 0.0) + m_rec
        )
        result.recovery.m_rej.setdefault(k, {})[mat] = (
            result.recovery.m_rej.get(k, {}).get(mat, 0.0) + m_rej
        )

        # Recovered output, traced to origin (Eq 8.1, 8.14).
        if m_rec > MASS_TOL:
            for source_s, share in alpha.items():
                m_rec_s = m_rec * share
                if m_rec_s > MASS_TOL:
                    ledger.add(
                        stage=Stage.RECOVERY.value,
                        source_s=source_s,
                        config_k=k,
                        material_j=mat,
                        mass_tpy=m_rec_s,
                        origin_share=share,
                        equation_ref="Eq8.1",
                    )

        _route_reject(cfg, mat, m_rej, alpha, ledger)

        if m_rec < MASS_TOL:
            continue

        # Buyer allocation shares are validated to satisfy sum_b beta <= 1, so the
        # unsold remainder beta_disp = 1 - sum_b beta is always non-negative (Eq 8.5).
        total_beta = sum(b.material_shares.get(mat, 0.0) for b in cfg.buyers)
        beta_disp = max(0.0, 1.0 - total_beta)

        for buyer in cfg.buyers:
            beta_b = buyer.material_shares.get(mat, 0.0)
            if beta_b < MASS_TOL:
                continue
            m_sold = m_rec * beta_b     # Eq 8.6

            if buyer.is_internal_trade:
                _route_internal_trade(cfg, buyer, mat, m_sold, alpha, global_params, ledger, result)
            else:
                _record_sale(cfg, buyer, mat, m_sold, alpha, global_params, ledger, result)

        # Unsold recovered mass routed to disposal (Eq 8.7).
        m_unsold = m_rec * beta_disp
        result.sale.m_unsold.setdefault(k, {})[mat] = (
            result.sale.m_unsold.get(k, {}).get(mat, 0.0) + m_unsold
        )
        _route_unsold(cfg, mat, m_unsold, alpha, ledger)

        _record_fair_price_compliance(cfg, mat, m_rec, global_params, result)


def _record_sale(
    cfg: Configuration,
    buyer: BuyerAllocation,
    mat: str,
    m_sold: float,
    alpha: Dict[str, float],
    global_params: GlobalMarketParams,
    ledger: FlowLedger,
    result: ProcessingResult,
) -> None:
    """Record an external sale, one ledger row per origin source (Eq 8.6, 8.17)."""
    k = cfg.name
    p_real = _realised_price(cfg, buyer, mat, global_params)

    result.sale.m_sell.setdefault(k, {}).setdefault(buyer.buyer_id, {})[mat] = (
        result.sale.m_sell.get(k, {}).get(buyer.buyer_id, {}).get(mat, 0.0) + m_sold
    )
    result.sale.p_real.setdefault(k, {}).setdefault(buyer.buyer_id, {})[mat] = p_real

    for source_s, share in alpha.items():
        m_sold_s = m_sold * share
        if m_sold_s < MASS_TOL:
            continue
        ledger.add(
            stage=Stage.SALE.value,
            source_s=source_s,
            config_k=k,
            material_j=mat,
            mass_tpy=m_sold_s,
            buyer_b=buyer.buyer_id,
            price_per_t=p_real,
            origin_share=share,
            is_final_state=True,
            equation_ref="Eq8.6",
        )


def _route_internal_trade(
    cfg: Configuration,
    buyer: BuyerAllocation,
    mat: str,
    m_sold: float,
    alpha: Dict[str, float],
    global_params: GlobalMarketParams,
    ledger: FlowLedger,
    result: ProcessingResult,
) -> None:
    """Transfer sold mass to another configuration, carrying origin (Eq 7.22).

    The transfer efficiency tau_transfer splits the sold mass into the part the
    buyer receives and the transfer loss. Both keep the seller's origin shares,
    so the buying configuration processes material that still knows where it came
    from.

    Internal trade is a commercial transaction (Eq 9.1 / 9.3): the transaction
    price is resolved like any sale (fair-price floor applies if the seller is
    eligible) and recorded on the TRADE_INBOUND row, whose mass (the received
    mass) is the payment basis. Economics reads that single row for BOTH the
    seller's trade revenue and the buyer's procurement cost, so money is
    conserved across the transfer.
    """
    k = cfg.name
    tau = cfg.processing.tau_transfer
    target = buyer.buyer_id
    p_trade = _realised_price(cfg, buyer, mat, global_params)

    for source_s, share in alpha.items():
        m_sold_s = m_sold * share
        if m_sold_s < MASS_TOL:
            continue
        m_received = m_sold_s * tau
        m_loss = m_sold_s - m_received

        if m_received > MASS_TOL:
            result.trade_inflow.setdefault(target, {}).setdefault(mat, {})
            result.trade_inflow[target][mat][source_s] = (
                result.trade_inflow[target][mat].get(source_s, 0.0) + m_received
            )
            ledger.add(
                stage=Stage.TRADE_OUTBOUND.value,
                source_s=source_s,
                config_k=k,
                material_j=mat,
                mass_tpy=m_sold_s,
                buyer_b=target,
                seller_h=k,
                origin_share=share,
                equation_ref="Eq7.22",
            )
            # The same flow recorded from the buyer's side, so its inflow is
            # visible in the ledger and keeps the seller's origin (Eq 7.22-7.23).
            # The transaction price lives here: payment basis = received mass.
            ledger.add(
                stage=Stage.TRADE_INBOUND.value,
                source_s=source_s,
                config_k=target,
                material_j=mat,
                mass_tpy=m_received,
                seller_h=k,
                price_per_t=p_trade,
                origin_share=share,
                equation_ref="Eq7.23",
            )
        if m_loss > MASS_TOL:
            ledger.add(
                stage=Stage.TRANSFER_LOSS.value,
                source_s=source_s,
                config_k=k,
                material_j=mat,
                mass_tpy=m_loss,
                origin_share=share,
                is_final_state=True,
                equation_ref="Eq7.20",
            )


def _record_fair_price_compliance(
    cfg: Configuration,
    mat: str,
    m_rec: float,
    global_params: GlobalMarketParams,
    result: ProcessingResult,
) -> None:
    """Share of external sales meeting the fair-price floor for this material (Eq 8.11)."""
    fair_sold = 0.0
    total_sold = 0.0
    for buyer in cfg.buyers:
        beta_b = buyer.material_shares.get(mat, 0.0)
        if beta_b < MASS_TOL or buyer.is_internal_trade:
            continue
        m_sold_b = m_rec * beta_b
        total_sold += m_sold_b
        p_real = _realised_price(cfg, buyer, mat, global_params)
        p_floor = global_params.fair_price_floors.get(mat, 0.0)
        # Price comparison uses the currency tolerance, not the mass tolerance.
        if p_floor < CURRENCY_TOL or p_real >= p_floor - CURRENCY_TOL:
            fair_sold += m_sold_b
    result.sale.tau_fair.setdefault(cfg.name, {})[mat] = safe_divide(fair_sold, total_sold, 1.0)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def compute_processing(
    configs: List[Configuration],
    inflow: InflowResult,
    global_params: GlobalMarketParams,
    ledger: FlowLedger,
) -> ProcessingResult:
    """Run Chapter 8 for every configuration.

    Configurations are processed in passes. The first pass handles the material
    each configuration acquired directly (capture and delivery). Any internal
    trade generated in a pass becomes inflow for the buying configuration in the
    next pass, so a chain of actors trading to one another is resolved in order.
    The loop stops once no further trade is produced.
    """
    result = ProcessingResult(alpha=inflow.alpha)

    # Material available to each configuration this pass, keyed by origin source:
    # {config: {material: {source: mass}}}. The origin shares alpha are derived
    # from this breakdown so that every pass, including traded inflow, is traced.
    in_by_source: Dict[str, Dict[str, Dict[str, float]]] = {
        k: {mat: dict(sources) for mat, sources in mats.items()}
        for k, mats in inflow.m_in_by_source.items()
    }

    # Cumulative processed mass per configuration - the facility capacity is an
    # annual throughput bound that spans all passes, including traded inflow.
    throughput_used: Dict[str, float] = {}

    for _ in range(_MAX_TRADE_PASSES):
        result.trade_inflow = {}

        for cfg in configs:
            mats = in_by_source.get(cfg.name, {})
            m_in = {mat: sum(sources.values()) for mat, sources in mats.items()}
            if not any(v > MASS_TOL for v in m_in.values()):
                continue
            alpha_by_mat = {
                mat: {s: safe_divide(m, m_in[mat]) for s, m in sources.items() if m > MASS_TOL}
                for mat, sources in mats.items()
                if m_in[mat] > MASS_TOL
            }
            _process_config(cfg, m_in, alpha_by_mat, global_params, ledger, result, throughput_used)

        if not result.trade_inflow:
            break
        in_by_source = result.trade_inflow

    return result
