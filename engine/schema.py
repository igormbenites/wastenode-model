"""
Typed model objects for the WasteNODE framework.

Inline `Eq X.Y`, `Chapter N`, `Table`, and `Appendix` comments throughout the
engine refer to the model formulation; the paper's Supplementary Material maps
them to the article's numbered equations.

Design principles enforced here:
  P1  Mass conservation     - validated through share constraints
  P2  Configuration coexistence - multiple configs, same registry
  P3  Explicit source attribution - alpha propagated downstream
  P4  Separation of physical/organisational structure - distinct dimensions
  P5  Market realism - fair-price floor, buyer eligibility
  P7  Role-aware economic accounting - per-role income rules
"""
from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional
from pydantic import BaseModel, ConfigDict, field_validator, model_validator


# ---------------------------------------------------------------------------
# Enumerations - Eq 6.1 configuration tuple components
# ---------------------------------------------------------------------------

class OrgForm(str, Enum):
    """
    Organisation form o_k - ordered formality scale (§6.2.1).

    Determines income distribution, policy instrument eligibility,
    and the legal basis for municipal contracts.
    """
    OA = "OA"  # Individual autonomous picker (direct sale, no collective entity)
    OB = "OB"  # Informal collective (shared work/revenues, no legal registration)
    OC = "OC"  # Formal cooperative (legal entity, PNRS contract eligible, surplus sharing)
    OD = "OD"  # Formal association (non-profit legal entity, PNRS eligible)
    OE = "OE"  # Formal enterprise (public body or private firm, salaried workers)


class FacilityType(str, Enum):
    """
    Facility type f_k - civil infrastructure class (§6.2.2).

    Describes the physical space, NOT the sorting function.
    Sorting technology is captured by CapabilityLevel independently.
    """
    NONE_PUBLIC = "none_public"        # No fixed facility - public space, street, open yard (T1)
    RECEIVING_YARD = "receiving_yard"  # Receiving point or storage yard (T2)
    SHED = "shed"                      # Simple covered working space (T3)
    INDUSTRIAL = "industrial"          # Purpose-built or retrofitted industrial plant (T4-T5)


class CapabilityLevel(str, Enum):
    """
    Capability level ℓ_k - sorting technology intensity (§6.2.3).
    Activates Channel 4 (sorting energy attribution, Eq 11.8) when
    a mechanised baseline is defined.
    """
    L0 = "L0"  # No processing: direct sale or no dedicated sorting stage
    L1 = "L1"  # Manual MRF: sorting by human labour, no mechanised separation
    L2 = "L2"  # Semi-mechanised MRF: conveyors, balers, manual sorting central
    L3 = "L3"  # Fully mechanised / automated MRF


class CollectionMode(str, Enum):
    """
    Collection mode χ_k - inbound acquisition pathway (§6.2.7).

    THIS IS A STRUCTURAL PARAMETER, not an operational label.
    It determines which acquisition equations are active for this
    configuration and whether it is a pre-collection actor (K_pre).

    SOURCE_CAPTURE  - Actor intercepts waste directly at generation
                      sources BEFORE formal collection (K_pre member).
                      Equations: Eq 7.3-7.13 (N_cap × q_k × ŝ × D_k).

    DELIVERY        - Actor receives waste delivered by the municipal
                      formal collection system (NOT K_pre). The mass
                      available is the residual after source-capture
                      actors have taken their share.
                      Equation: Eq 7.21 (δ_{k,s} × m_col).

    TRADE           - Actor receives material through commercial purchase
                      from other configurations. Inflow is established via
                      BuyerAllocation(is_internal_trade=True) on the selling
                      configuration.
                      Equation: Eq 7.22 (τ_{h→k} × m_sale_basis).

    MIXED           - Actor combines source capture AND formal delivery
                      (both SOURCE_CAPTURE and DELIVERY fields apply).
                      The actor is K_pre for its source-capture component
                      and also receives from the formal collection pool.
    """
    SOURCE_CAPTURE = "source_capture"        # χ_k: pre-collection interception (K_pre) only
    DELIVERY = "delivery"                    # χ_k: receives from formal collection only
    TRADE = "trade"                          # χ_k: commercial transfer from other configs only
    MIXED = "mixed"                          # χ_k: source capture + formal delivery
    # Multi-pathway combinations - any two or three pathways active simultaneously
    SOURCE_CAPTURE_TRADE = "source_capture_trade"     # K_pre + commercial trade
    DELIVERY_TRADE = "delivery_trade"                 # formal delivery + commercial trade
    ALL = "all"                                        # K_pre + formal delivery + commercial trade


class PaymentRule(str, Enum):
    """Payment rule π_k - income distribution method (§6.2.4, Eq 9.7-9.12)."""
    DIRECT_SALE = "direct_sale"      # Income tied directly to sold material value (OA typical)
    EQUAL_SHARE = "equal_share"      # Net divided equally among eligible workers (Eq 9.8)
    WEIGHTED_SHARE = "weighted_share"  # Net divided by weight × headcount (Eq 9.9)
    SALARY = "salary"                # Fixed salary per role, independent of sales (Eq 9.10)
    MIXED = "mixed"                  # Combines direct sale, sharing, and/or salary (Eq 9.11)


class BuyerClass(str, Enum):
    """Buyer channel classification for market reporting and eligibility."""
    INDUSTRY_DIRECT = "industry_direct"  # Factory using material as production input
    MIDDLEMAN = "middleman"              # Trader / intermediary who aggregates and resells
    SCRAP_YARD = "scrap_yard"           # Local depot before forwarding to industry
    MUNICIPAL = "municipal"             # Public sector buyer
    OTHER = "other"


class LabourArrangement(str, Enum):
    """
    Labour arrangement λ_k - internal worker contract structure (§6.2.6).
    Determines whether income is individual revenue, member surplus,
    salary, or a hybrid form.
    """
    COOPERATIVE = "cooperative"    # Member-based: workers share collective net surplus
    CONTRACTED = "contracted"      # Employee-based: contracted wage workers
    INFORMAL = "informal"          # Autonomous: unregistered, self-managed workers
    FORMAL_WAGE = "formal_wage"    # Employee-based: registered workers under labour code (CLT)
    MIXED_ARRANGEMENT = "mixed_arrangement"  # Combination of the above


class DisposalDestination(str, Enum):
    """Final disposal destination types (set D, §5.1)."""
    CONTROLLED_LANDFILL = "controlled_landfill"  # Engineered sanitary landfill
    OPEN_DUMP = "open_dump"                      # Uncontrolled open disposal area
    OPEN_BURNING = "open_burning"                # Open combustion, no emission control
    COMPOSTING = "composting"                    # Biological decomposition of organics
    INCINERATION = "incineration"                # Controlled combustion, typically with energy recovery


class Stage(str, Enum):
    """Ledger stage identifiers - track the accounting state of each mass flow."""
    GENERATION = "generation"                # Eq 7.1: mass generated at source
    CONTAMINATION = "contamination"          # Eq 7.2: contamination mass separated out
    CAPTURE = "capture"                      # Eq 7.9: source-capture acquisition
    DELIVERY = "delivery"                    # Eq 7.21: formal collection delivered to config
    FORMAL_COLLECTION = "formal_collection"  # Eq 7.17: m_col formally collected, not delivered to any config
    OUTSIDE_COVERAGE = "outside_coverage"    # Eq 7.16: m_uncollected = (1-η_cov)·m_res, outside coverage
    DELIVERY_LOSS = "delivery_loss"          # Eq 7.19: transport loss during transit
    RECOVERY = "recovery"                    # Eq 8.1: material successfully recovered
    REJECT_DISPOSAL = "reject_disposal"      # Eq 8.4: reject routed to disposal
    SALE = "sale"                            # Eq 8.6: sold to an external buyer
    UNSOLD_DISPOSAL = "unsold_disposal"      # Eq 8.7: recovered but unsold, routed to disposal
    TRADE_OUTBOUND = "trade_outbound"        # Eq 7.22: sold to another configuration (internal trade)
    TRADE_INBOUND = "trade_inbound"          # Eq 7.22: received from another configuration
    TRANSFER_LOSS = "transfer_loss"          # Eq 7.20: loss during internal transfer stage
    COLLECTION_LOSS = "collection_loss"      # Eq 7.18: m_col_loss = (1-η_col)·m_formal_avail within coverage


# ---------------------------------------------------------------------------
# Material registry (Appendix A)
# ---------------------------------------------------------------------------

class MaterialFactors(BaseModel):
    """Emission and conversion factors from Appendix A (§6.4)."""
    # Channel 1: avoided landfill CH4 (Eq 11.4-11.5)
    # NOTE: DOC values are IPCC 2006 Vol.5 Table 2.4 WET-WEIGHT defaults (= IPCC
    # 2006b Table 3.5), consistent with the model's as-generated (wet) tonnes and
    # independently confirmed by the SWEET model (Default Values!B48:E53).
    DOC: float = 0.0      # Degradable organic carbon fraction (wet weight, IPCC 2006e Tab.2.4)
    DOC_f: float = 0.5    # Fraction of deposited DOC that decomposes (IPCC 2006b Tab.3.5)
    MCF: float = 1.0      # Methane correction factor (1.0 = managed landfill, IPCC 2006b)
    F_ch4: float = 0.5    # Volumetric fraction of CH4 in landfill gas (IPCC 2006b Tab.3.5)
    OX: float = 0.0       # Per-material oxidation factor (unused; channel uses EnvironmentalParams.landfill_oxidation_factor)
    # Channel 2: material substitution (Eq 11.6) - kgCO2e per tonne sold
    EFsub: float = 0.0    # Substitution emission factor (negative = avoided)
    # Channel 5: avoided open burning (Eq 11.9)
    EF_open_burning: float = 0.0
    # Layer B operational factors
    EF_transport: float = 0.01    # tCO2e per tonne transported
    EF_sorting: float = 0.005     # tCO2e per tonne sorted
    EF_processing: float = 0.01   # tCO2e per tonne processed


class Material(BaseModel):
    name: str
    tier: int = 1              # 1 = Tier-1 (fully parameterized), 2 = Tier-2 (requires completion)
    is_biodegradable: bool = False
    factors: MaterialFactors = MaterialFactors()
    description: str = ""
    is_complete: bool = True   # Tier-2 gate: False until modeller supplies all factors


# ---------------------------------------------------------------------------
# Source (Eq 6.2, 7.1-7.2)
# ---------------------------------------------------------------------------

class Source(BaseModel):
    """
    A waste generation zone s ∈ S.
    Parameters drive the generation block (Eq 7.1-7.2) and the
    coverage/collection split (Eq 7.15-7.18).

    Two equivalent ways to specify the generated mass:
      - Demographic (Eq 7.1): P × g_pc × D / 1000  [t/yr], for zones described
        by population and a per-capita rate.
      - Direct (M_fixed_tpy): the measured annual tonnage, for streams known
        from weighbridge or contract data (commercial generators, transfer
        stations, a cooperative's recorded intake). When M_fixed_tpy is set
        (> 0) it IS the total generated mass and P/g_pc/D are ignored for the
        mass calculation. Composition f and c_cont apply identically in both
        modes.
    """
    id: str
    P: float = 0.0     # Population or service units (persons) - demographic mode
    g_pc: float = 0.0  # Per-capita waste generation, as-generated/wet (kg/cap/day)
    D: int = 365       # Operating days per year
    M_fixed_tpy: Optional[float] = None  # Direct mode: measured total generation (t/yr)
    c_cont: float = 0.0    # Contamination mass fraction (Eq 7.2)
    f: Dict[str, float]    # Material composition {material: fraction} - Eq 6.2
    eta_cov: float = 1.0   # Collection coverage fraction (Eq 7.15)
    eta_col: float = 1.0   # Collection efficiency on the covered residual (Eq 7.17)

    @field_validator("M_fixed_tpy")
    @classmethod
    def _fixed_nonneg(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError(f"M_fixed_tpy must be >= 0 t/yr, got {v}")
        return v

    @model_validator(mode="after")
    def _mass_specified(self) -> "Source":
        """The source must define mass one way or the other."""
        demographic = self.P > 0 and self.g_pc > 0
        direct = self.M_fixed_tpy is not None and self.M_fixed_tpy > 0
        if not demographic and not direct:
            raise ValueError(
                f"Source '{self.id}': specify either P and g_pc (demographic mode) "
                "or M_fixed_tpy (direct annual tonnage) - both are zero/unset."
            )
        return self

    @field_validator("c_cont")
    @classmethod
    def _c_cont_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"c_cont must be in [0,1], got {v}")
        return v

    @field_validator("eta_cov", "eta_col")
    @classmethod
    def _efficiency_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"Efficiency must be in [0,1], got {v}")
        return v

    @field_validator("P", "g_pc")
    @classmethod
    def _positive(cls, v: float) -> float:
        if v < 0:
            raise ValueError("P and g_pc must be >= 0")
        return v

    @field_validator("D")
    @classmethod
    def _days_physical(cls, v: int) -> int:
        if not 1 <= v <= 366:
            raise ValueError(f"D (operating days/year) must be in [1, 366], got {v}")
        return v

    @model_validator(mode="after")
    def _composition_closure(self) -> "Source":
        """Eq 6.2: sum_j f_{s,j} = 1."""
        if not self.f:
            raise ValueError("Composition dict f must not be empty (Eq 6.2)")
        total = sum(self.f.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                f"Composition fractions must sum to 1.0 (Eq 6.2), got {total:.8f}"
            )
        return self


# ---------------------------------------------------------------------------
# Role (Eq 9.5-9.12, Ch. 10)
# ---------------------------------------------------------------------------

class Role(BaseModel):
    """
    A labour role r ∈ R_k within a configuration.
    Income is assigned per role by the configuration's payment rule.
    """
    id: str
    name: str
    headcount: int = 1              # N(k,r): workers in this role
    labour_status: str = "informal" # L(k,r): informal / formal / cooperative (§10.1)
    weight: float = 1.0             # ω(k,r): earning weight for weighted-share (Eq 9.9)
    zeta: float = 0.0               # ζ(k,r): sold-mass commission share (Eq 9.5)
    salary_monthly: float = 0.0     # W(k,r): monthly salary (Eq 9.10)
    bonus_monthly: float = 0.0      # Bonus(k,r): monthly bonus (Eq 9.10)

    @field_validator("headcount")
    @classmethod
    def _hc_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("headcount must be >= 0")
        return v

    @field_validator("weight", "salary_monthly", "bonus_monthly")
    @classmethod
    def _role_nonneg(cls, v: float) -> float:
        if v < 0:
            raise ValueError("weight, salary_monthly and bonus_monthly must be >= 0")
        return v

    @field_validator("zeta")
    @classmethod
    def _zeta_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"zeta must be in [0,1] (Eq 9.5), got {v}")
        return v


# ---------------------------------------------------------------------------
# Acquisition parameters (Ch. 7)
# ---------------------------------------------------------------------------

class AcquisitionParams(BaseModel):
    """
    Parameters for the acquisition block (Eq 7.3-7.24).

    Active fields depend on the configuration's collection_mode (χ_k):

    SOURCE_CAPTURE and MIXED → source-capture fields apply
        (priority, N_cap, q_k, D_k, selectivity)

    DELIVERY and MIXED → delivery fields apply
        (delivery_shares: δ_{k,s} per source)

    TRADE → no direct acquisition parameters; inflow is established
        through BuyerAllocation(is_internal_trade=True) on the SELLING
        configuration, then processed through the trade resolution loop.

    transport_loss_fraction applies to the CAPTURE and DELIVERY pathways:
    fraction of acquired mass lost in transit from the source or collection
    point to the facility. Trade transfers are NOT affected by it - their
    transit loss is governed by the SELLING configuration's tau_transfer
    (Eq 7.22), so a traded tonne is never charged two transit losses.
    """
    # -- Capture + delivery pathways ------------------------------------------
    # λ_transport: fraction of mass lost in transit to facility.
    # Distinct from the seller-side trade transfer loss (τ_transfer).
    transport_loss_fraction: float = 0.0

    # -- Source-capture fields (SOURCE_CAPTURE, MIXED) -------------------------
    # This actor is a K_pre member: it reduces the formal collection pool.
    #
    # The actor's total annual collection capability can be specified two ways:
    #   - Bottom-up (Eq 7.5): N_cap × q_k × D_k, for actors described by a
    #     collection workforce and per-worker productivity (autonomous pickers,
    #     small cooperatives). N_cap counts only workers doing field collection
    #     - it may be a subset of the total workforce defined in roles.
    #   - Direct (capture_capacity_tpy): the known annual collection capability
    #     in t/yr, for actors described by fleet or contract data (formal
    #     companies, municipal concessions) where a per-worker rate is not a
    #     meaningful planning quantity. When set (> 0) it takes precedence and
    #     N_cap/q_k/D_k are ignored for the capability calculation.
    # In both modes the capability is split across materials by the normalised
    # selectivity weights ŝ (Eq 7.4) and competes through the priority tiers.
    priority: int = 2                    # Eq 7.3: priority tier (1 = highest priority)
    N_cap: int = 0                       # Eq 7.5: workers deployed for field collection
    q_k: float = 0.0                    # Eq 7.5: tonnes collected per field worker per day
    D_k: int = 300                       # Eq 7.5: collection operating days per year
    capture_capacity_tpy: Optional[float] = None  # Direct mode: annual capability (t/yr)
    # Eq 7.4: s_{k,j} unnormalised preference weights over ACCESSIBLE materials
    # (those generated by the sources). The effective weight of an accessible
    # material j is selectivity.get(j, selectivity_default), with the empty-dict
    # case special-cased to uniform weight 1. This gives three behaviours through
    # one scalar (no mode enum):
    #   - empty selectivity            → uniform capture over all accessible
    #     materials (the actor collects everything it can reach, no preference);
    #   - listed, selectivity_default = 0 → "only these" - unlisted materials get
    #     weight 0 and are not collected (the original behaviour, backward compatible);
    #   - listed, selectivity_default > 0 → "preferred, rest still collected" - the
    #     scalar sets how much weight the unlisted (accessible) materials get.
    # Weights are normalised over accessible materials (Eq 7.4), so a listed
    # material absent from every source ("ghost") simply has no effect.
    selectivity: Dict[str, float] = {}
    selectivity_default: float = 0.0     # Eq 7.4: weight for accessible materials not listed in selectivity

    # -- Delivery fields (DELIVERY, MIXED) --------------------------------------
    # δ_{k,s}: fraction of the formally collected mass from source s delivered to
    # this configuration. This is the commingled case (the same fraction applies to
    # every material from that source), appropriate when formal collection is mixed.
    # Constraint (Eq 7.21): across all delivery configs, Σ_k δ_{k,s} ≤ 1 per source.
    # The undelivered remainder (1 - Σ_k δ_{k,s}) of m_col goes to municipal disposal.
    delivery_shares: Dict[str, float] = {}              # {source_id: δ_{k,s}}

    # δ_{k,j,s}: per-material override for source-segregated collection, where the
    # delivered fraction differs by material (Eq 7.21 with the full j index). When a
    # (source, material) appears here it takes precedence over the commingled
    # delivery_shares scalar; materials absent here fall back to that scalar.
    delivery_shares_by_material: Dict[str, Dict[str, float]] = {}  # {source_id: {material: δ}}

    # -- Trade: no fields here -------------------------------------------------
    # Trade inflow is established by the SELLING configuration via BuyerAllocation
    # with is_internal_trade=True. The buyer configuration (TRADE or MIXED mode)
    # receives the traded mass through the processing engine's iterative trade pass.

    @field_validator("transport_loss_fraction")
    @classmethod
    def _loss_fraction_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(
                f"transport_loss_fraction must be in [0,1], got {v}. "
                "A value above 1 would destroy more mass than was acquired."
            )
        return v

    @field_validator("N_cap", "D_k")
    @classmethod
    def _capture_nonneg_int(cls, v: int) -> int:
        if v < 0:
            raise ValueError(f"N_cap and D_k must be >= 0, got {v}")
        return v

    @field_validator("D_k")
    @classmethod
    def _dk_physical(cls, v: int) -> int:
        if v > 366:
            raise ValueError(f"D_k (operating days/year) cannot exceed 366, got {v}")
        return v

    @field_validator("q_k")
    @classmethod
    def _qk_nonneg(cls, v: float) -> float:
        if v < 0:
            raise ValueError(f"q_k (t/worker/day) must be >= 0, got {v}")
        return v

    @field_validator("capture_capacity_tpy")
    @classmethod
    def _capacity_nonneg(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError(f"capture_capacity_tpy must be >= 0 t/yr, got {v}")
        return v

    @field_validator("selectivity")
    @classmethod
    def _selectivity_nonneg(cls, v: Dict[str, float]) -> Dict[str, float]:
        for mat, s in v.items():
            if s < 0:
                raise ValueError(f"selectivity['{mat}'] = {s} must be >= 0 (Eq 7.4)")
        return v

    @field_validator("selectivity_default")
    @classmethod
    def _selectivity_default_nonneg(cls, v: float) -> float:
        if v < 0:
            raise ValueError(f"selectivity_default = {v} must be >= 0 (Eq 7.4)")
        return v


# ---------------------------------------------------------------------------
# Processing parameters (Ch. 8)
# ---------------------------------------------------------------------------

class ProcessingParams(BaseModel):
    """
    Parameters for recovery, reject routing, and sale allocation (Eq 8.1-8.11).
    """
    recovery_rates: Dict[str, float] = {}      # ρ(k,j): recovery efficiency (Eq 8.1)
    reject_destinations: Dict[str, float] = {} # γ_rej(k,j,d): reject routing (Eq 8.3-8.4)
    unsold_destinations: Dict[str, float] = {} # γ_unsold(k,j,d): unsold routing (Eq 8.7-8.8)
    facility_capacity: float = 1e9             # Maximum annual throughput (t/yr)
    tau_transfer: float = 1.0                  # Internal trade transfer efficiency (Eq 7.22)

    @field_validator("recovery_rates")
    @classmethod
    def _recovery_physical(cls, v: Dict[str, float]) -> Dict[str, float]:
        """Eq 8.1: ρ ∈ [0,1]. ρ > 1 would create mass (m_rec > m_in) while the
        negative reject m_rej = m_in - m_rec would silently vanish from the balance."""
        for mat, rho in v.items():
            if not 0.0 <= rho <= 1.0:
                raise ValueError(
                    f"recovery_rates['{mat}'] = {rho} is outside [0,1] (Eq 8.1). "
                    "Recovery efficiency cannot exceed 100% of inflow."
                )
        return v

    @field_validator("tau_transfer")
    @classmethod
    def _tau_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"tau_transfer must be in [0,1] (Eq 7.22), got {v}")
        return v

    @field_validator("facility_capacity")
    @classmethod
    def _capacity_nonneg(cls, v: float) -> float:
        if v < 0:
            raise ValueError(f"facility_capacity must be >= 0 t/yr, got {v}")
        return v

    @model_validator(mode="after")
    def _routing_closure(self) -> "ProcessingParams":
        """
        Eq 8.3: Σ_d γ_rej = 1.
        Eq 8.8: Σ_d γ_unsold ≤ 1 (unsold routing must account for all unsold mass).
        """
        if self.reject_destinations:
            total = sum(self.reject_destinations.values())
            if abs(total - 1.0) > 1e-6:
                raise ValueError(
                    f"reject_destinations must sum to 1.0 (Eq 8.3), got {total:.8f}"
                )
        if self.unsold_destinations:
            total = sum(self.unsold_destinations.values())
            if abs(total - 1.0) > 1e-6:
                raise ValueError(
                    f"unsold_destinations must sum to 1.0 (Eq 8.8), got {total:.8f}"
                )
        return self


# ---------------------------------------------------------------------------
# Buyer allocation (Ch. 8, Eq 8.5-8.9)
# ---------------------------------------------------------------------------

class BuyerAllocation(BaseModel):
    """
    Defines how recovered material is allocated to a buyer channel b ∈ B_k.

    If is_internal_trade=True, buyer_id refers to another configuration
    name (not an external market). Mass flows from this config's sale basis
    to the target configuration as trade inflow (Eq 7.22). The processing
    engine resolves this iteratively.
    """
    buyer_id: str
    buyer_class: BuyerClass = BuyerClass.OTHER
    material_shares: Dict[str, float] = {}   # β_{k,b,j}: fraction of sale basis (Eq 8.5-8.6)
    prices_obs: Dict[str, float] = {}        # p_obs(k,b,j): observed price (Eq 8.10)
    is_internal_trade: bool = False          # True → buyer_id is a config name (Eq 7.22)

    @field_validator("material_shares")
    @classmethod
    def _beta_range(cls, v: Dict[str, float]) -> Dict[str, float]:
        """Eq 8.5: each β ∈ [0,1]. A negative β would offset another buyer's share
        in the Σβ ≤ 1 check while routing negative mass."""
        for mat, beta in v.items():
            if not 0.0 <= beta <= 1.0:
                raise ValueError(f"material_shares['{mat}'] = {beta} is outside [0,1] (Eq 8.5)")
        return v

    @field_validator("prices_obs")
    @classmethod
    def _prices_nonneg(cls, v: Dict[str, float]) -> Dict[str, float]:
        for mat, p in v.items():
            if p < 0:
                raise ValueError(f"prices_obs['{mat}'] = {p} must be >= 0")
        return v


# ---------------------------------------------------------------------------
# Economic parameters (Ch. 9)
# ---------------------------------------------------------------------------

class EconomicParams(BaseModel):
    """
    Monthly operating financial parameters. The engine annualizes all
    monthly values (× 12) before computing Net (Eq 9.4).
    """
    R_contract: float = 0.0    # R_contract(k): monthly contracted revenue (Eq 9.1)
    R_other: float = 0.0       # R_other(k): monthly other revenue
    C_labour: float = 0.0      # C_labour: monthly labour cost paid from operating budget
    C_maintenance: float = 0.0  # Monthly maintenance and repair costs
    C_equipment: float = 0.0    # Monthly equipment depreciation / lease
    C_transport: float = 0.0    # Monthly transport and fuel costs
    C_other_op: float = 0.0    # Monthly other operating costs
    C_buy: float = 0.0          # C_buy: monthly procurement cost (Eq 9.3 - manual or computed)
    payment_rule: PaymentRule = PaymentRule.EQUAL_SHARE
    # PES parameters (Eq 9.15-9.20)
    pes_lambda_tonne: float = 0.0    # r_PES,tonne: PES rate per tonne recovered
    pes_lambda_worker: float = 0.0   # r_PES,worker: PES rate per registered worker
    pes_lambda_fixed: float = 0.0    # r_PES,fixed: fixed annual PES grant
    pes_lambda_ghg: float = 0.0     # r_carbon: PES rate per tCO2e avoided
    pes_cap: float = 1e9            # PES_cap(k): annual PES ceiling (Eq 9.20)


# ---------------------------------------------------------------------------
# Environmental parameters (Ch. 11)
# ---------------------------------------------------------------------------

class EnvironmentalParams(BaseModel):
    has_mechanised_baseline: bool = False   # Channel 4 gate (Eq 11.8): comparison baseline exists
    # Channel 5 gate (Eq 11.9): only credit avoided open burning when the modeller
    # declares that the counterfactual fate of this material was open burning.
    # The two disposal counterfactuals are MUTUALLY EXCLUSIVE per configuration:
    # when this flag is True, Channel 1 (avoided landfill CH4) is disabled for the
    # configuration - a tonne cannot be both landfilled AND burned in the baseline.
    has_open_burning_baseline: bool = False

    # -- Layer B operational EF overrides (absolute, tCO2e per tonne handled) --
    # These describe THIS system's own footprint and are used ONLY by Layer B.
    ef_transport_override: Optional[float] = None
    ef_sorting_override: Optional[float] = None
    ef_processing_override: Optional[float] = None

    # -- Layer A differential EFs (tCO2e per tonne; negative = recovery chain
    #    emits LESS than the baseline). Distinct from the Layer B overrides above:
    #    a differential compares two systems, an override describes one. --
    ef_transport_diff: Optional[float] = None   # Channel 3 (Eq 11.7); None → 0
    # Channel 4 (Eq 11.8). None → no credit (0): WIEGO defines no default sorting
    # differential - it derives the avoided amount from the baseline plant's
    # measured energy (kWh × grid factor) and omits the channel when no data
    # exist. Set this only from a site-specific/cited mechanised-vs-manual figure.
    ef_sorting_diff: Optional[float] = None

    # -- Counterfactual landfill description (Channel 1, Eq 11.4-11.5) --
    # Fraction of generated landfill CH4 captured by a gas-recovery system at the
    # counterfactual landfill (IPCC FOD recovery term R). The São Carlos sanitary
    # landfill (SCA/Solvi) operates biogas capture: leaving this at 0 yields the
    # UPPER BOUND of the avoided-CH4 credit. SWEET's realistic value for a managed
    # landfill with a gas system is 0.6 (Default Values!C64); set from site data.
    landfill_gas_recovery_fraction: float = 0.0
    # Fraction of non-recovered CH4 oxidised in the landfill cover (IPCC OX;
    # 0 = conservative upper-bound credit). SWEET uses 0.1 for a managed landfill
    # without gas capture, 0.22 with (Default Values!C68:D69 / Assumptions!B117).
    landfill_oxidation_factor: float = 0.0

    @field_validator("landfill_gas_recovery_fraction", "landfill_oxidation_factor")
    @classmethod
    def _fraction_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"Landfill counterfactual fractions must be in [0,1], got {v}")
        return v


# ---------------------------------------------------------------------------
# Configuration tuple (Eq 6.1)
# ---------------------------------------------------------------------------

class Configuration(BaseModel):
    """
    The atomic model object representing a recovery arrangement.

    c_k = <o_k, f_k, ℓ_k, π_k, a_k, λ_k, χ_k>  (Eq 6.1)

    where:
      o_k = org_form        (organisation form)
      f_k = facility_type   (civil infrastructure class)
      ℓ_k = capability_level (sorting technology)
      π_k = economics.payment_rule
      a_k = buyers          (buyer access set B_k)
      λ_k = labour_arrangement
      χ_k = collection_mode (acquisition pathway - structural)
    """
    model_config = ConfigDict(use_enum_values=True)

    name: str
    # Configuration tuple attributes (Eq 6.1)
    org_form: OrgForm = OrgForm.OC
    facility_type: FacilityType = FacilityType.SHED
    capability_level: CapabilityLevel = CapabilityLevel.L1
    collection_mode: CollectionMode = CollectionMode.SOURCE_CAPTURE
    labour_arrangement: LabourArrangement = LabourArrangement.COOPERATIVE
    fair_price_eligible: bool = False  # Activates Eq 8.10 fair-price floor

    # Sub-parameter blocks
    acquisition: AcquisitionParams = AcquisitionParams()
    processing: ProcessingParams = ProcessingParams()
    buyers: List[BuyerAllocation] = []
    economics: EconomicParams = EconomicParams()
    roles: List[Role] = []
    environmental: EnvironmentalParams = EnvironmentalParams()

    @model_validator(mode="after")
    def _validate_buyer_shares(self) -> "Configuration":
        """
        Eq 8.5: For each material j, Σ_b β_{k,b,j} ≤ 1.
        Over-allocation (sum > 1) would create mass - rejected here.
        """
        material_totals: Dict[str, float] = {}
        for buyer in self.buyers:
            for mat, share in buyer.material_shares.items():
                material_totals[mat] = material_totals.get(mat, 0.0) + share
        for mat, total in material_totals.items():
            if total > 1.0 + 1e-6:
                raise ValueError(
                    f"Buyer β shares for '{mat}' sum to {total:.6f} > 1.0 (Eq 8.5). "
                    "Over-allocation creates mass. Reduce beta values."
                )
        return self

    @model_validator(mode="after")
    def _validate_zeta_closure(self) -> "Configuration":
        """Eq 9.6: Σ_r ζ(k,r) ≤ 1."""
        total_zeta = sum(r.zeta for r in self.roles)
        if total_zeta > 1.0 + 1e-6:
            raise ValueError(
                f"Role ζ (sold-mass shares) sum to {total_zeta:.6f} > 1.0 (Eq 9.6). "
                "Reduce role zeta values."
            )
        return self

    @model_validator(mode="after")
    def _validate_delivery_shares(self) -> "Configuration":
        """
        Each delivery share δ must be in [0,1]. The cross-configuration constraint
        (Σ_k δ ≤ 1 for each source/material) is checked by the validators module,
        which sees all configurations at once.
        """
        for src_id, delta in self.acquisition.delivery_shares.items():
            if not 0.0 <= delta <= 1.0:
                raise ValueError(
                    f"delivery_shares['{src_id}'] = {delta} is outside [0,1]. "
                    "δ is a fraction of formally collected mass."
                )
        for src_id, by_mat in self.acquisition.delivery_shares_by_material.items():
            for mat, delta in by_mat.items():
                if not 0.0 <= delta <= 1.0:
                    raise ValueError(
                        f"delivery_shares_by_material['{src_id}']['{mat}'] = {delta} "
                        "is outside [0,1]."
                    )
        return self


# ---------------------------------------------------------------------------
# Global market parameters
# ---------------------------------------------------------------------------

class GlobalMarketParams(BaseModel):
    fair_price_floors: Dict[str, float] = {}  # p_floor(j): minimum price per material (Eq 8.10)
    min_wage_monthly: float = 1412.0           # Reference wage for min-wage ratio (Eq 10.3)
