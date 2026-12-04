"""
Closure and diagnostics - Chapter 12, Eq 12.1-12.9.

Implements the mass-balance identity and computes the relative closure error.

Two recovered-mass quantities are tracked to keep the balance unambiguous:
  M_recovered_sold  = sum m_sell(k,b,j)   - the mass that actually leaves through
                                            a buyer; this is what enters the
                                            closure identity (Eq 12.7).
  M_recovered_gross = sum m_rec(k,j)       - total recovered output, reported
                                            separately for Channel 2 accounting.
Recovered mass that is not sold is counted under M_disposed, never under
M_recovered_sold, so no tonne is counted twice.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from engine.schema import Stage
from engine.ledger import FlowLedger
from engine.acquisition import GenerationResult
from engine.processing import ProcessingResult
from engine.math_utils import relative_error, CLOSURE_REL_TOL, MASS_TOL


@dataclass
class ClosureResult:
    # Eq 12.1
    M_gen: float = 0.0           # generated (dry) + contamination
    M_gen_dry: float = 0.0
    M_cont: float = 0.0
    # Eq 12.2: sold mass enters the identity; gross recovered is reported alongside.
    M_recovered_sold: float = 0.0
    M_recovered_gross: float = 0.0  # for reporting / Ch. 11
    # Eq 12.3
    M_disposed: float = 0.0
    M_reject_disposed: float = 0.0
    M_unsold_disposed: float = 0.0
    # Eq 12.4
    M_losses: float = 0.0
    M_delivery_loss: float = 0.0
    M_collection_loss: float = 0.0
    M_transfer_loss: float = 0.0
    # Eq 12.5
    M_uncollected: float = 0.0
    M_outside_coverage: float = 0.0
    # Eq 12.6 (zero unless explicitly provided)
    M_stock: float = 0.0
    # Eq 12.7-12.8
    Delta_cl: float = 0.0        # residual
    epsilon_cl: float = 0.0      # relative error (Eq 12.9)
    is_balanced: bool = True
    closure_tolerance: float = CLOSURE_REL_TOL

    # Diagnostics per configuration
    config_diagnostics: List[Dict] = field(default_factory=list)

    def summary(self) -> Dict:
        return {
            "M_gen_tpy": self.M_gen,
            "M_recovered_sold_tpy": self.M_recovered_sold,
            "M_recovered_gross_tpy": self.M_recovered_gross,
            "M_disposed_tpy": self.M_disposed,
            "M_losses_tpy": self.M_losses,
            "M_uncollected_tpy": self.M_uncollected,
            "M_stock_tpy": self.M_stock,
            "Delta_cl_tpy": self.Delta_cl,
            "epsilon_cl": self.epsilon_cl,
            "is_balanced": self.is_balanced,
            "config_diagnostics": self.config_diagnostics,
        }


def compute_closure(
    ledger: FlowLedger,
    gen: GenerationResult,
    proc: ProcessingResult,
) -> ClosureResult:
    """Execute Chapter 12 closure equations."""
    cl = ClosureResult()

    # Eq 12.1: M_gen = sum m_gen + sum m_cont
    cl.M_gen_dry = ledger.sum_mass(stage=Stage.GENERATION.value)
    cl.M_cont = ledger.sum_mass(stage=Stage.CONTAMINATION.value)
    cl.M_gen = cl.M_gen_dry + cl.M_cont

    # Eq 12.2: M_recovered_sold = sum m_sell (mass leaving through buyer channels)
    cl.M_recovered_sold = ledger.sum_mass(stage=Stage.SALE.value)
    # M_recovered_gross for reporting only
    cl.M_recovered_gross = sum(
        v for cfg_dict in proc.recovery.m_rec.values()
        for v in cfg_dict.values()
    )

    # Eq 12.3: M_disposed = reject + unsold + municipal (formally collected, no config) + contamination
    cl.M_reject_disposed = ledger.sum_mass(stage=Stage.REJECT_DISPOSAL.value)
    cl.M_unsold_disposed = ledger.sum_mass(stage=Stage.UNSOLD_DISPOSAL.value)
    M_formally_collected = ledger.sum_mass(stage=Stage.FORMAL_COLLECTION.value)
    cl.M_disposed = cl.M_reject_disposed + cl.M_unsold_disposed + M_formally_collected + cl.M_cont

    # Eq 12.4: M_losses = delivery + collection + transfer
    cl.M_delivery_loss = ledger.sum_mass(stage=Stage.DELIVERY_LOSS.value)
    cl.M_collection_loss = ledger.sum_mass(stage=Stage.COLLECTION_LOSS.value)
    cl.M_transfer_loss = ledger.sum_mass(stage=Stage.TRANSFER_LOSS.value)
    cl.M_losses = cl.M_delivery_loss + cl.M_collection_loss + cl.M_transfer_loss

    # Eq 12.5: uncollected mass is the residual outside the collection coverage
    # area (Eq 7.16). Mass within coverage that is not collected is a collection
    # loss (Eq 7.18) and is accounted under M_losses, not here.
    cl.M_outside_coverage = ledger.sum_mass(stage=Stage.OUTSIDE_COVERAGE.value)
    cl.M_uncollected = cl.M_outside_coverage

    # Eq 12.7: M_gen = M_recovered_sold + M_disposed + M_losses + M_uncollected + M_stock
    rhs = (
        cl.M_recovered_sold
        + cl.M_disposed
        + cl.M_losses
        + cl.M_uncollected
        + cl.M_stock
    )

    # Eq 12.8: Delta_cl
    cl.Delta_cl = cl.M_gen - rhs

    # Eq 12.9: epsilon_cl = |Delta_cl| / M_gen
    cl.epsilon_cl = relative_error(cl.Delta_cl, cl.M_gen)
    cl.is_balanced = cl.epsilon_cl <= CLOSURE_REL_TOL

    # Per-configuration diagnostics
    all_config_names = set(proc.recovery.m_rec.keys()) | set(proc.recovery.m_rej.keys())
    for k in all_config_names:
        # Inflow = source capture + formal delivery + trade received (Eq 7.23)
        m_in = (
            ledger.sum_mass(stage=Stage.CAPTURE.value, config_k=k)
            + ledger.sum_mass(stage=Stage.DELIVERY.value, config_k=k)
            + ledger.sum_mass(stage=Stage.TRADE_INBOUND.value, config_k=k)
        )
        m_rec = sum(proc.recovery.m_rec.get(k, {}).values())
        m_rej = sum(proc.recovery.m_rej.get(k, {}).values())
        m_sold = ledger.sum_mass(stage=Stage.SALE.value, config_k=k)
        m_unsold = sum(proc.sale.m_unsold.get(k, {}).values())
        m_traded_out = ledger.sum_mass(stage=Stage.TRADE_OUTBOUND.value, config_k=k)
        m_del_loss = ledger.sum_mass(stage=Stage.DELIVERY_LOSS.value, config_k=k)

        # Inflow balance: what comes in (less transit loss) equals recovered + rejected.
        m_in_post_del = m_in - m_del_loss
        cfg_residual = m_in_post_del - (m_rec + m_rej)

        # Recovery balance: recovered mass leaves as external sales, internal
        # trade, or unsold disposal.
        rec_residual = m_rec - (m_sold + m_unsold + m_traded_out)

        cl.config_diagnostics.append({
            "config": k,
            "m_inflow_tpy": m_in,
            "m_delivery_loss_tpy": m_del_loss,
            "m_recovered_tpy": m_rec,
            "m_rejected_tpy": m_rej,
            "m_sold_tpy": m_sold,
            "m_unsold_disposed_tpy": m_unsold,
            "inflow_residual": cfg_residual,
            "recovery_residual": rec_residual,
            "inflow_balanced": abs(cfg_residual) < MASS_TOL * 10,
            "recovery_balanced": abs(rec_residual) < MASS_TOL * 10,
        })

    return cl
