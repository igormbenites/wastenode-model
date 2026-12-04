"""
Dual-layer environmental module - Chapter 11, Eq 11.1-11.9.

Layer A: attribution accounting - five channels of net GHG impact.
Layer B: whole-system operational inventory.

The two layers measure different things (avoided emissions versus the system's
own footprint) and are reported separately; they are never silently summed.

Diversion basis (Channels 1 and 5)
----------------------------------
The disposal counterfactual is only avoided for mass whose FINAL fate is not
that disposal. A tonne captured by an actor and then rejected back to landfill
produces exactly the landfill CH4 of the counterfactual, so it earns no credit.
Channels 1 and 5 therefore credit the mass that permanently LEAVES the waste
stream through an external sale (ledger stage SALE), per material. This basis:
  - works identically for source-capture, delivery, and trade configurations
    (the counterfactual fate of formally collected material is municipal
    disposal, so delivered material that is recovered and sold is diverted);
  - attributes the credit to the configuration that externalises the material,
    so a trade chain never credits the same tonne twice;
  - is consistent with the Channel 2 substitution basis (also sold mass).

Counterfactual exclusivity
--------------------------
Channel 1 (landfill) and Channel 5 (open burning) describe two different
baseline fates of the same tonne. They are mutually exclusive per
configuration: declaring has_open_burning_baseline switches the disposal
counterfactual from landfill to open burning and disables Channel 1.

Landfill gas recovery
---------------------
The avoided emission per tonne is the CH4 that would actually have reached the
atmosphere: generated CH4 × (1 - R) × (1 - OX), where R is the counterfactual
landfill's gas-recovery fraction and OX the cover oxidation factor (IPCC FOD
terms). Defaults R = OX = 0 give the upper-bound credit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import engine.registry as registry
from engine.schema import Configuration, Stage
from engine.ledger import FlowLedger
from engine.processing import ProcessingResult
from engine.acquisition import CaptureResult
from engine.math_utils import MASS_TOL

# Eq 11.1: AR6 100-year GWP for CH4
GWP_CH4 = registry.GWP_CH4

# Ledger stages whose mass constitutes physical inflow transported to a
# configuration's facility (used as the Layer B transport / Channel 3 basis).
_INFLOW_STAGES = [Stage.CAPTURE.value, Stage.DELIVERY.value, Stage.TRADE_INBOUND.value]

# Nominal operational emission factors (tCO2e per tonne handled) used when no
# override is supplied. The disposal factor covers compaction/operation of the
# disposal site, not the waste's decomposition emissions (those belong to the
# counterfactual accounting of Layer A, not the inventory).
# These are coarse order-of-magnitude placeholders for the Layer B operational
# inventory. SWEET builds operational emissions bottom-up (truck km × fuel
# economy × fuel EF; equipment HP × hours), so no single per-tonne value can be
# cited for the Layer B inventory. Transport 0.01 is consistent with a
# ~40-60 km diesel collection haul (WIEGO-implied 0.003-0.009 tCO2/t at 30 km;
# SWEET HD-truck activity data). Override per configuration with ef_*_override
# for site-specific values.
_DEFAULT_EF_TRANSPORT = 0.01
_DEFAULT_EF_SORTING = 0.005
_DEFAULT_EF_PROCESSING = 0.01
_DEFAULT_EF_DISPOSAL_OPS = 0.002

# Synthetic Layer B row for the formal municipal stream that no configuration
# receives (transport to and operation of municipal disposal).
MUNICIPAL_SYSTEM = "municipal_system"


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------

@dataclass
class LayerA:
    """Eq 11.3: Layer A = E1 + E2 + E3 + E4 + E5 (tCO2e, negative = avoided)."""
    config_name: str
    # Channel 1: avoided landfill CH4 (Eq 11.4-11.5)
    E1_avoided_ch4: float = 0.0
    # Channel 2: material substitution on sold mass (Eq 11.6)
    E2_substitution: float = 0.0
    # Channel 3: transport differential (Eq 11.7)
    E3_transport_diff: float = 0.0
    # Channel 4: sorting benefit vs mechanised baseline (Eq 11.8)
    E4_sorting: float = 0.0
    # Channel 5: avoided open burning (Eq 11.9)
    E5_open_burning: float = 0.0
    # Total (Eq 11.3)
    E_total_layer_a: float = 0.0
    # Per-material breakdown
    by_material: Dict[str, float] = field(default_factory=dict)


@dataclass
class LayerB:
    """Eq 11.2: Layer B = operational emissions of the system."""
    config_name: str
    B_transport: float = 0.0
    B_sorting: float = 0.0
    B_processing: float = 0.0
    B_disposal: float = 0.0
    B_other: float = 0.0
    B_total: float = 0.0


@dataclass
class EnvironmentResult:
    layer_a: List[LayerA] = field(default_factory=list)
    layer_b: List[LayerB] = field(default_factory=list)
    # Total avoided emissions per config (used by economics for PES_ghg)
    avoided_per_config: Dict[str, float] = field(default_factory=dict)

    def summary(self) -> Dict:
        return {
            "layer_a": [vars(la) for la in self.layer_a],
            "layer_b": [vars(lb) for lb in self.layer_b],
        }


# ---------------------------------------------------------------------------
# Shared bases
# ---------------------------------------------------------------------------

def _sold_by_material(cfg: Configuration, ledger: FlowLedger) -> Dict[str, float]:
    """Mass externally sold by this configuration, per material (ledger SALE rows).

    This is the diverted mass for the disposal-counterfactual channels: it is
    the only mass that permanently leaves the waste stream. Rejected and unsold
    mass returns to a disposal destination and keeps its counterfactual fate.
    """
    sold: Dict[str, float] = {}
    for rec in ledger.query(stage=Stage.SALE.value, config_k=cfg.name):
        sold[rec.material_j] = sold.get(rec.material_j, 0.0) + rec.mass_tpy
    return sold


def _inflow_mass(cfg: Configuration, ledger: FlowLedger) -> float:
    """Total mass physically transported into this configuration's facility:
    source capture + formal delivery + internal trade received."""
    return ledger.sum_mass(stage=_INFLOW_STAGES, config_k=cfg.name)


# ---------------------------------------------------------------------------
# Channel calculations
# ---------------------------------------------------------------------------

def _channel1(
    cfg: Configuration,
    ledger: FlowLedger,
) -> tuple[float, Dict[str, float]]:
    """
    Eq 11.4-11.5: Channel 1 - avoided CH4 from diverting biodegradable waste
    from landfill, credited on mass actually diverted (externally sold).

    Avoided CH4 per tonne = L0(j) × (1 - R) × (1 - OX), where R is the
    counterfactual landfill's gas-recovery fraction and OX its cover oxidation
    factor. Result is negative (avoided emissions).

    Disabled when the configuration declares an open-burning counterfactual:
    the same tonne cannot avoid both fates (see Channel 5).
    """
    if cfg.environmental.has_open_burning_baseline:
        return 0.0, {}
    env = cfg.environmental
    atmospheric_fraction = (
        (1.0 - env.landfill_gas_recovery_fraction)
        * (1.0 - env.landfill_oxidation_factor)
    )
    total = 0.0
    by_mat: Dict[str, float] = {}
    for mat, m_sold in _sold_by_material(cfg, ledger).items():
        ef = registry.ch1_ef(mat)  # 0.0 for non-biodegradable
        if ef < MASS_TOL or m_sold < MASS_TOL:
            continue
        avoided = -m_sold * ef * atmospheric_fraction  # negative = avoided
        total += avoided
        by_mat[mat] = avoided
    return total, by_mat


def _channel2(
    cfg: Configuration,
    proc: ProcessingResult,
) -> tuple[float, Dict[str, float]]:
    """
    Eq 11.6: Channel 2 - material substitution credited on the mass actually
    sold through external buyer channels, m_sell(k,b,j). Diverted-but-unsold
    material earns no substitution credit. EFsub is stored negative (avoided
    emissions), so the contribution is negative.
    """
    total = 0.0
    by_mat: Dict[str, float] = {}
    for buyer_id, mats in proc.sale.m_sell.get(cfg.name, {}).items():
        for mat, m_sold in mats.items():
            ef_sub = registry.efsub(mat)  # negative value
            impact = m_sold * ef_sub      # negative = avoided
            total += impact
            by_mat[mat] = by_mat.get(mat, 0.0) + impact
    return total, by_mat


def _channel3(
    cfg: Configuration,
    ledger: FlowLedger,
) -> float:
    """
    Eq 11.7: Channel 3 - transport differential between the recovery chain and
    the baseline waste-collection chain, applied to the mass the configuration
    moves (its total physical inflow).

    Uses the DEDICATED differential parameter ef_transport_diff (tCO2e/t,
    negative = the recovery chain transports more efficiently than the
    baseline). The Layer B operational override ef_transport_override is an
    absolute factor describing one system and MUST NOT be used here.
    """
    diff = cfg.environmental.ef_transport_diff
    if diff is None:
        return 0.0  # no differential declared
    return _inflow_mass(cfg, ledger) * diff


def _channel4(
    cfg: Configuration,
    proc: ProcessingResult,
) -> float:
    """
    Eq 11.8: Channel 4 - sorting benefit vs mechanised baseline.
    Only active if cfg.environmental.has_mechanised_baseline = True.

    Uses the dedicated differential ef_sorting_diff (tCO2e/t, negative =
    manual sorting avoids emissions vs the mechanised baseline). There is NO
    default value: WIEGO's calculator computes the avoided amount from the
    baseline plant's measured energy (electricity kWh × country grid factor +
    fuel), with manual sorting assumed zero, and recommends omitting the channel
    when no site data exist (PDF p.24; Sorting sheet). So an undeclared
    differential yields no credit (returns 0); the validators warn when a
    mechanised baseline is declared without one.
    """
    if not cfg.environmental.has_mechanised_baseline:
        return 0.0
    ef_sort = cfg.environmental.ef_sorting_diff
    if ef_sort is None:
        return 0.0  # no sourced differential → no credit (WIEGO: omit the channel)
    m_in_total = sum(proc.recovery.m_rec.get(cfg.name, {}).values()) + \
                 sum(proc.recovery.m_rej.get(cfg.name, {}).values())
    return m_in_total * ef_sort  # negative = avoided


def _channel5(
    cfg: Configuration,
    ledger: FlowLedger,
) -> tuple[float, Dict[str, float]]:
    """
    Eq 11.9: Channel 5 - avoided open burning, credited on mass actually
    diverted (externally sold).

    Only credited when the configuration declares an open-burning
    counterfactual (has_open_burning_baseline); Channel 1 is disabled for such
    configurations so each tonne carries exactly one disposal counterfactual.
    """
    if not cfg.environmental.has_open_burning_baseline:
        return 0.0, {}
    total = 0.0
    by_mat: Dict[str, float] = {}
    for mat, m_sold in _sold_by_material(cfg, ledger).items():
        ef = registry.ef_open_burning(mat)
        if ef < MASS_TOL or m_sold < MASS_TOL:
            continue
        avoided = -m_sold * ef  # negative = avoided
        total += avoided
        by_mat[mat] = avoided
    return total, by_mat


# ---------------------------------------------------------------------------
# Layer B operational inventory
# ---------------------------------------------------------------------------

def _layer_b(
    cfg: Configuration,
    proc: ProcessingResult,
    ledger: FlowLedger,
) -> LayerB:
    """Eq 11.2: operational emissions from transport, sorting, processing, disposal.

    Transport basis is the configuration's total physical inflow (capture +
    delivery + trade received): the per-tonne transport EF applies to every
    tonne moved to the facility regardless of acquisition pathway.
    """
    ef_env = cfg.environmental

    m_transported = _inflow_mass(cfg, ledger)
    m_sorted = sum(proc.recovery.m_rec.get(cfg.name, {}).values()) + \
               sum(proc.recovery.m_rej.get(cfg.name, {}).values())
    m_processed = sum(proc.recovery.m_rec.get(cfg.name, {}).values())
    m_disposed = sum(
        r.mass_tpy for r in ledger.query(
            stage=[Stage.REJECT_DISPOSAL.value, Stage.UNSOLD_DISPOSAL.value],
            config_k=cfg.name,
        )
    )

    ef_t = ef_env.ef_transport_override if ef_env.ef_transport_override is not None else _DEFAULT_EF_TRANSPORT
    ef_s = ef_env.ef_sorting_override if ef_env.ef_sorting_override is not None else _DEFAULT_EF_SORTING
    ef_p = ef_env.ef_processing_override if ef_env.ef_processing_override is not None else _DEFAULT_EF_PROCESSING
    ef_d = _DEFAULT_EF_DISPOSAL_OPS

    B_t = m_transported * ef_t
    B_s = m_sorted * ef_s
    B_p = m_processed * ef_p
    B_d = m_disposed * ef_d

    return LayerB(
        config_name=cfg.name,
        B_transport=B_t,
        B_sorting=B_s,
        B_processing=B_p,
        B_disposal=B_d,
        B_other=0.0,
        B_total=B_t + B_s + B_p + B_d,
    )


def _layer_b_municipal(ledger: FlowLedger) -> Optional[LayerB]:
    """Operational inventory of the formal municipal stream that no
    configuration receives: collection transport plus disposal-site operation
    of the FORMAL_COLLECTION mass. Without this row the 'whole-system'
    inventory silently excluded the largest mass flow in the system."""
    m_municipal = ledger.sum_mass(stage=Stage.FORMAL_COLLECTION.value)
    if m_municipal < MASS_TOL:
        return None
    B_t = m_municipal * _DEFAULT_EF_TRANSPORT
    B_d = m_municipal * _DEFAULT_EF_DISPOSAL_OPS
    return LayerB(
        config_name=MUNICIPAL_SYSTEM,
        B_transport=B_t,
        B_disposal=B_d,
        B_total=B_t + B_d,
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def compute_environment(
    configs: List[Configuration],
    cap: CaptureResult,  # retained in the signature for API stability
    proc: ProcessingResult,
    ledger: FlowLedger,
) -> EnvironmentResult:
    """
    Execute Chapter 11 for all configurations.
    Returns separate Layer A and Layer B results.
    """
    result = EnvironmentResult()

    for cfg in configs:
        # Channel 1 (mutually exclusive with Channel 5 - one counterfactual per tonne)
        e1, by_mat_ch1 = _channel1(cfg, ledger)
        # Channel 2
        e2, by_mat_ch2 = _channel2(cfg, proc)
        # Channel 3
        e3 = _channel3(cfg, ledger)
        # Channel 4
        e4 = _channel4(cfg, proc)
        # Channel 5
        e5, by_mat_ch5 = _channel5(cfg, ledger)

        # Merge per-material contributions
        all_mats = set(by_mat_ch1) | set(by_mat_ch2) | set(by_mat_ch5)
        by_mat_total = {}
        for mat in all_mats:
            by_mat_total[mat] = (
                by_mat_ch1.get(mat, 0.0) +
                by_mat_ch2.get(mat, 0.0) +
                by_mat_ch5.get(mat, 0.0)
            )

        E_total = e1 + e2 + e3 + e4 + e5

        la = LayerA(
            config_name=cfg.name,
            E1_avoided_ch4=e1,
            E2_substitution=e2,
            E3_transport_diff=e3,
            E4_sorting=e4,
            E5_open_burning=e5,
            E_total_layer_a=E_total,
            by_material=by_mat_total,
        )
        result.layer_a.append(la)
        result.avoided_per_config[cfg.name] = abs(E_total) if E_total < 0 else 0.0

        lb = _layer_b(cfg, proc, ledger)
        result.layer_b.append(lb)

    municipal = _layer_b_municipal(ledger)
    if municipal is not None:
        result.layer_b.append(municipal)

    return result
