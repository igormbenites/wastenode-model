"""
Scenario set for the Sao Carlos application.

Builds and runs every scenario reported in the article. The scenarios follow
the municipal selective-collection plan (PMCS-SC) and are parameterised from
its three planning documents:

  P01  Diagnostico (baseline data)
  P03  Prognostico (demand projections section 4.1.3; tendencial/desejado 4.2;
       reference cooperatives 5.1.1)
  P04  Metas, Projetos, Acoes e Programas (metas ch.3; CVMR Quadro 5;
       operational sizing p.122-125; projects B.6/B.7/F.1/F.2; market
       assessment Quadro 17)

Scenario set (full provenance in the Supplementary Material):

  B0   2024 formal-only representation (no inclusive configurations)
  B1   2024 calibrated coexistence baseline (anchors 673.0 / 1,064.8 / 323.4 t)
  H1a/b 2028 imediato:  CS coverage 50%,  adhesion 30%, sorting eff. 45%
  H2a/b 2030 curto:     coverage 100%, adhesion 51%, eff. 60%, glass x3
  H3a/b 2036 medio:     adhesion 67%, eff. 75%, plastics x2
  H4a/b 2045 longo:     adhesion 85%, eff. 90%

  variant a = expansion only (autonomous waste pickers keep today's channels
              and their calibrated first access to kerbside set-outs; their
              capture stays bounded by their own labour capability)
  variant b = a + the plan's inclusion measures: F.2 purchase desk at the
              CVMR buying the pickers' basket at the cooperative reference
              table (fair-price floors), plus the VALORIZA-style PES top-up
              (municipality pays 40% of the purchase value per tonne).

Access order (all horizons): the calibrated 2024 baseline order is retained,
waste pickers at tier 1 and the formal system at tier 2. Own-account street
collection reaches kerbside set-outs before the municipal trucks pass, and
informal collectors recover about two thirds of everything recycled in
Brazil (ABREMA 2024; Bouvier & Dias 2021). The opposite ordering, in which
the expanding formal system crowds the pickers out of street access, is an
exclusion outcome rather than a physical consequence of expansion; it is
quantified in the access-order sensitivity below.

Sensitivity blocks (keys of results.json["sensitivity"]):
  tier_H4                 street-access ordering at 2045 (baseline order,
                          shared tier, exclusionary formal-first) for both
                          variants
  cooperative_economics   member draw, beneficiation costs, and the break-even
                          service contract of the cooperative by horizon
  contract_sizing_H4b     plan sizing (80 cooperados) vs reference-cooperative
                          productivity (Cooperviva 4.25 t/cooperado-month)
  cooperative_sensitivity cooperative economics under price and beneficiation
                          cost variations
  cooperative_absorption  cooperative off-take (market-absorption) risk: a
                          capacity-bounded market strands a growing share of
                          the scaled output, re-opening the service contract
  headcount_pickers_H4    number of autonomous waste pickers at 2045
  fair_remuneration_H4    routes to a minimum-wage income for waste pickers
  mc_prices               price volatility: n=500 draws within the documented
                          price bands (examples/recycling_prices_brazil.json),
                          channel structure preserved; F.2 reference table
                          held fixed

Outputs (written next to this script):
  results.json  engine outputs of every scenario and sensitivity block
  scenarios/    each scenario of the set as a scenario document, which can be
                run on its own with examples/run_scenario.py

Run from the repository root:
    python applications/sao_carlos_plan/build_scenarios.py [--mc N]
"""
from __future__ import annotations

import copy
import json
import os
import random
import sys
from collections import defaultdict

# applications/sao_carlos_plan/ sits two levels below the repository root.
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, ROOT)

from examples.run_scenario import build_payload          # noqa: E402
from engine.orchestrator import run_simulation            # noqa: E402

CASE1 = os.path.join(ROOT, "examples", "sao_carlos_case1_municipal_msw.json")
OUT = os.path.join(HERE, "results.json")
SCENARIO_DIR = os.path.join(HERE, "scenarios")

# ---------------------------------------------------------------------------
# Case parameters (single place to edit; provenance in the Supplementary Material)
# ---------------------------------------------------------------------------

G_PC = 0.7742327          # kg/cap/day, back-calculated from P01 generation
C_CONT = 0.2175           # non-recoverable fraction carried as contamination
DRY_MATERIALS = ["Cardboard", "LDPE", "Other_Plastics", "Paper",
                 "Glass_Clear", "Steel", "Aluminium"]

# P03 Tabela 2 / P04 Quadro 1: horizon, population, coverage, adhesion,
# sorting-efficiency target (sold/collected; 2045 = 90% plan target,
# intermediate values linearly interpolated - flagged [interpolated]).
HORIZONS = {
    "H1": {"year": 2028, "pop": 257257, "coverage": 0.50, "adhesion": 0.30, "eff": 0.45},
    "H2": {"year": 2030, "pop": 259101, "coverage": 1.00, "adhesion": 0.51, "eff": 0.60},
    "H3": {"year": 2036, "pop": 260278, "coverage": 1.00, "adhesion": 0.67, "eff": 0.75},
    "H4": {"year": 2045, "pop": 258467, "coverage": 1.00, "adhesion": 0.85, "eff": 0.90},
}

# CVMR beneficiation value gains (P04 Quadro 17): glass crushed and sold
# direct to industry "triples the value" (equipment from curto prazo);
# plastics ground "doubles the value" (moedor from medio prazo).
GLASS_X3_FROM = "H2"
PLASTICS_X2_FROM = "H3"
PLASTICS = ["LDPE", "Other_Plastics"]

# CVMR sizing (P04 p.123): at least 80 cooperados from imediato prazo. The
# plan sizes headcount only to curto prazo; beyond it the reference-
# cooperative productivity is used (P03 5.1.1, Cooperviva: 170 t/mo / 40
# cooperados = 4.25 t per cooperado-month collected).
CVMR_COOPERADOS = 80
BENCHMARK_T_PER_COOP_MONTH = 4.25


def horizon_headcount(q_col: float) -> int:
    """Plan headcount (80) while it suffices at benchmark productivity,
    benchmark-scaled beyond (medio/longo prazo, not sized by the plan)."""
    return max(CVMR_COOPERADOS, round(q_col / 12.0 / BENCHMARK_T_PER_COOP_MONTH))

# Contract: baseline implicit rate (R$ 99,071/mo for 1,064.8 t/yr collected).
CONTRACT_RATE_PER_T = 99071.0 * 12 / 1064.8     # = 1,116.5 R$/t collected

# Baseline cooperative OPERATING costs (R$/mo), scaled with collected mass in
# the horizons. COOPERVIDA is
# equal_share, so members are paid solely from the distributable Net
# (Eq 9.8, I_share = Net/N/12). These C_* are therefore operating expenses
# paid out of revenue BEFORE the member distribution (hired non-member labour
# such as drivers, administrative and technical staff, fuel, maintenance), never
# member remuneration. Consequence: scaling them proportional to collected
# mass (more throughput -> more hired drivers/admin) does NOT double-count
# member pay, because no money in C_* ever reaches a member. P04 Quadro 6
# reinforces the reading (trucks/drivers are nominally a municipal obligation;
# the observed baseline still books them to the cooperative). B1 is built by
# make_b1 with no scaling (scale = 1), so its member income (R$3,068.1/mo) is
# the calibrated anchor and is insensitive to this scaling rule; folding
# C_labour out would inflate it +18.3% and break the calibration.
BASE_COOP_COSTS_MONTHLY = {"C_labour": 16800, "C_maintenance": 1000,
                           "C_equipment": 500, "C_transport": 10000}
BASE_COOP_COLLECTED = 1064.8

# Two-part service contract (P04 Quadro 6, p.51-52).
# The plan prescribes two remuneration bases - one per tonne RECEIVED for
# sorting, one per tonne SOLD (diverted from landfill, sold or sent to reverse
# logistics) - plus goal bonuses, but fixes no monetary value. It is modelled as
#   R_contract = a * (t received) + b * (t sold),
# with split s = sold-leg share of the baseline contract, calibrated so the
# baseline reproduces R$99,071/mo. s=0 is per-received only (a single implicit
# rate); s=1 is per-sold only (Cooperviva's model, P03 5.1.1); the core s=0.5 is
# bracketed by YouGreen's 65% service / 35% sales split. The contract has no
# effect on mass flows, so each horizon's contract is sized once on the core
# (baseline-order, benchmark-sizing) received and sold and then held fixed.
BASE_CONTRACT_MONTHLY = 99071.0
BASE_RECEIVED_TPY = 1064.8        # COOPERVIDA collected, baseline (P01 Tabela 4)
BASE_SOLD_TPY = 323.4             # COOPERVIDA sold, baseline (engine, Case 1)
CONTRACT_SPLIT_CORE = 0.5         # sold-leg share used to express the break-even
                                  # contract as per-received + per-sold rates


def contract_rates(s: float) -> tuple[float, float]:
    """Two-part contract unit rates (a R$/t received, b R$/t sold) for split s,
    calibrated so a*BASE_RECEIVED + b*BASE_SOLD = the annual baseline contract.
    Used to express the break-even contract through the plan's two-part
    structure (P04 Quadro 6)."""
    annual = BASE_CONTRACT_MONTHLY * 12.0
    a = (1.0 - s) * annual / BASE_RECEIVED_TPY
    b = s * annual / BASE_SOLD_TPY
    return a, b


# Member living-wage draw model. Cooperative members
# are paid a bounded monthly draw (the way reference cooperatives report
# income, e.g. Cooperviva R$2,000-2,500/mo, P03 5.1.1), NOT the whole surplus
# divided by headcount. The engine's salary rule (Eq 9.10) pays the draw; the
# draw is booked as a labour cost so the configuration's Net is the cooperative's
# retained surplus, and the contract is sized (break-even) to sustain the draw.
# DRAW is set at runtime to the calibrated baseline member income (~R$3,068/mo,
# = 2.0x the minimum wage), held in real terms across horizons; surplus above it
# is a policy choice (reinvestment, lower contract, or funding inclusion).

# Beneficiation processing costs (R$/t), added to operating cost for the
# value-added materials where the plan's value multipliers apply (P04 Quadro 17:
# glass crushed and sold direct to industry, plastics ground). Without these the
# x3/x2 price uplift would raise revenue with no matching cost. Sourced estimates
# (no Sao Carlos-local cost data; basis documented in the Supplementary Material):
#   PLASTIC R$900/t - grinding/washing to flakes. Basis: mechanical-reprocessing
#     electricity ~0.5 kWh/kg (extrusion process load 0.4-0.6 kWh/kg, Plastics
#     Technology process-energy benchmark; corroborated by the JRC 2023 plastics-
#     recycling LCI) x the Brazilian industrial-class average tariff ~R$0.80/kWh
#     (EPE, Anuario Estatistico de Energia Eletrica, Tab. 2.15; CEIC industrial
#     series 2023 ~R$803/MWh) ~= R$400/t energy; energy is ~45% of mechanical
#     conversion OPEX, so ~R$900/t total - well below the EU full conversion cost
#     of EUR566-626/t (Larrain et al. 2021, Resources, Conservation and Recycling
#     170:105607), consistent with Brazil's lower labour and grinding-to-flake
#     (not virgin-grade pellet) processing.
#   GLASS R$200/t (~US$36/t) - crushing to cullet. Basis: crushing is
#     low-energy vs melting (glass-recycling LCA, RCR 2017, S0921344917303592);
#     reported glass-processing costs span US$20/t (a Florida MRF) to US$70-90/t
#     full single-stream recycling (Closed Loop Foundation 2017, via Resource
#     Recycling); "crushed and sold direct to industry" is the simpler operation,
#     so ~R$200/t (crushing energy + handling) is a mid-low, conservative value.
# A +/-50% sensitivity on both costs is reported in cooperative_sensitivity.
BENEF_COST_PLASTIC = 900.0
BENEF_COST_GLASS = 200.0


def benef_cost_annual(hid: str, sold_by_material: dict) -> float:
    """Beneficiation processing cost (R$/yr) for the materials whose value
    multiplier is active at this horizon, applied to the CVMR's sold tonnage."""
    order = ["H1", "H2", "H3", "H4"]
    cost = 0.0
    if order.index(hid) >= order.index(GLASS_X3_FROM):
        cost += BENEF_COST_GLASS * sold_by_material.get("Glass_Clear", 0.0)
    if order.index(hid) >= order.index(PLASTICS_X2_FROM):
        for j in PLASTICS:
            cost += BENEF_COST_PLASTIC * sold_by_material.get(j, 0.0)
    return cost

# VALORIZA-style PES: municipality tops up 40% of the purchase value paid to
# registered autonomous waste pickers (P04 p.173-174, ANCAT VALORIZA model).
PES_SHARE = 0.40

# F.2 reference purchase table = the cooperative-channel quotes of the
# baseline (Anuario/Recicla Sampa); also used as fair-price floors.
F2_TABLE = {"Cardboard": 650, "Paper": 700, "LDPE": 1700,
            "Other_Plastics": 1340, "Glass_Clear": 650,
            "Aluminium": 4720, "Steel": 870}

# Documented price bands (examples/recycling_prices_brazil.json), R$/t.
# Used as RELATIVE ranges around the band midpoint, applied multiplicatively
# to every channel of the material. Materials with a single documented quote
# keep zero variance (stated limitation). Other_Plastics and Cardboard borrow
# the documented relative range of their category (PP and Paper).
PRICE_BANDS = {
    "Paper": (360.0, 700.0),
    "LDPE": (1000.0, 1700.0),
    "Glass_Clear": (220.0, 650.0),
    "Other_Plastics": (900.0, 1900.0),   # PP range (same category, relative use)
    "Cardboard": (360.0, 700.0),         # Paper range (fibre category, relative use)
}

CATADORES = "cfg_catadores"
COOPERVIDA = "cfg_coopervida"
CVMR_ID = "cfg_cvmr"
DESK_ID = "cfg_desk_f2"
CVMR_LABEL = "COOPERVIDA, CVMR materials recovery centre (PMCS)"
DESK_LABEL = "CVMR, F.2 purchase desk (registered waste pickers)"

MC_DEFAULT = 500
RNG_SEED = 20260611

# Baseline COOPERVIDA effective recovery-rate set, solved against the
# observed sold share of collected mass (Case 2; see the Supplementary Material).
BASE_RATES = {"Cardboard": 0.4248, "Steel": 0.3628, "Glass_Clear": 0.0708,
              "LDPE": 0.1327, "Other_Plastics": 0.2212, "Paper": 0.3982,
              "PET": 0.4425, "PS": 0.0885, "Aluminium": 0.6637}
RATE_CAP = 0.95
CVMR_TRANSPORT_LOSS = 0.02


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _node(scn: dict, node_id: str) -> dict:
    return next(n for n in scn["nodes"] if n["id"] == node_id)


def _dry_generation(pop: float, f: dict) -> dict:
    """Per-material dry-recyclable generation (t/yr) at a horizon."""
    m_clean = pop * G_PC * 365 / 1000.0 * (1.0 - C_CONT)
    return {j: m_clean * f[j] for j in DRY_MATERIALS}


def horizon_q_col(base: dict, hid: str) -> float:
    """CS demand received at a horizon (t/yr) = coverage * adhesion * dry gen."""
    h = HORIZONS[hid]
    f = base["nodes"][0]["data"]["f"]
    return h["coverage"] * h["adhesion"] * sum(_dry_generation(h["pop"], f).values())


def _solve_rate_scale(f_hat: dict, eff: float) -> float:
    """Closed-form bisection: common scale s so that
    sum_j f_hat_j * (1-loss) * min(CAP, r_j*s) = eff (sold/collected)."""
    def sold_share(s: float) -> float:
        return sum(f_hat[j] * (1 - CVMR_TRANSPORT_LOSS)
                   * min(RATE_CAP, BASE_RATES[j] * s)
                   for j in f_hat)
    lo, hi = 1.0, 60.0
    if sold_share(hi) < eff - 1e-9:
        return hi
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if sold_share(mid) < eff:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def cvmr_prices(hid: str) -> dict:
    """CVMR channel prices at a horizon (beneficiation gains applied)."""
    p = dict(F2_TABLE)
    order = ["H1", "H2", "H3", "H4"]
    if order.index(hid) >= order.index(GLASS_X3_FROM):
        p["Glass_Clear"] = F2_TABLE["Glass_Clear"] * 3
    if order.index(hid) >= order.index(PLASTICS_X2_FROM):
        for j in PLASTICS:
            p[j] = F2_TABLE[j] * 2
    return p


# ---------------------------------------------------------------------------
# Scenario constructors (case-file JSON dicts, as in examples/)
# ---------------------------------------------------------------------------

def make_b0(base: dict) -> dict:
    scn = copy.deepcopy(base)
    scn["name"] = "B0: formal-only representation (2024)"
    scn["nodes"] = [n for n in scn["nodes"] if n["data"].get("nodeType") != "config"]
    keep = {n["id"] for n in scn["nodes"]}
    scn["edges"] = [e for e in scn["edges"] if e["source"] in keep and e["target"] in keep]
    return scn


def make_b1(base: dict) -> dict:
    scn = copy.deepcopy(base)
    scn["name"] = "B1: calibrated coexistence baseline (2024)"
    return scn


def make_horizon(base: dict, hid: str, variant: str,
                 catador_priority: int = 1, cvmr_priority: int = 2,
                 cooperados: int | None = None,
                 contract_model: str = "scaled",
                 contract_monthly: float | None = None,
                 price_factors: dict | None = None,
                 pes_lambda: float = 0.0,
                 pickers_n: int | None = None,
                 picker_q_scale: float = 1.0,
                 member_draw: float | None = None,
                 benef_cost_monthly: float = 0.0) -> dict:
    """Build one horizon scenario.

    Default access order = the calibrated baseline order (waste pickers
    tier 1, formal system tier 2); see the module docstring for grounding.

    variant: 'a' expansion only, 'b' inclusive integration (F.2 desk + PES),
             'x' infrastructure lag (collection expands per plan but the
             current shed - L1, 1,550 t/yr, 30 cooperados, baseline rates,
             prices, contract - is not replaced; the capacity gate routes the
             overflow to reject disposal).
    contract_monthly: explicit cooperative contract (R$/mo); when given it
             overrides contract_model. Sized per horizon in main() as the
             break-even contract that sustains the member draw (floored at 0).
    contract_model: fallback when contract_monthly is None - 'scaled' (single
             per-received rate, = split s=0) or 'fixed' (inherit the
             frozen baseline R$99,071/mo).
    price_factors: optional {material: multiplicative factor} applied to every
    market channel of the material (Monte Carlo draws); the F.2 reference
    table / fair floors stay fixed.
    pickers_n: override the autonomous waste-picker headcount (N_cap and role
             headcount together; q_k per picker unchanged) for the headcount
             sensitivity.
    picker_q_scale: multiply the picker per-capita capture rate q_k (the
             productivity lever); 1.0 leaves it at baseline.
    member_draw: if set, the cooperative pays members this fixed monthly draw
             (salary rule, Eq 9.10) and the draw is booked as a labour cost so
             Net is the retained surplus. If None, members are paid by the
             equal-share rule, as in the observed 2024 baseline.
    benef_cost_monthly: beneficiation processing cost (R$/mo) added to the
             CVMR operating cost (see benef_cost_annual); sized in main().
    """
    h = HORIZONS[hid]
    pf = price_factors or {}
    scn = copy.deepcopy(base)
    tag = {"a": "expansion only", "b": "inclusive integration",
           "x": "infrastructure lag"}[variant]
    scn["name"] = (f"{hid}{variant}: {h['year']} PMCS "
                   f"(cov {h['coverage']:.0%}, adh {h['adhesion']:.0%}, "
                   f"eff {h['eff']:.0%}, {tag})")

    # --- source: horizon population --------------------------------------
    src = _node(scn, "src_rdo")["data"]
    src["P"] = h["pop"]
    f = src["f"]

    # --- CS demand and CVMR construction ----------------------------------
    dry = _dry_generation(h["pop"], f)
    dry_total = sum(dry.values())
    q_col = h["coverage"] * h["adhesion"] * dry_total
    f_hat = {j: dry[j] / dry_total for j in DRY_MATERIALS}
    if cooperados is None:
        cooperados = horizon_headcount(q_col)
    scale = _solve_rate_scale(f_hat, h["eff"])
    rates = {j: min(RATE_CAP, BASE_RATES[j] * scale) for j in BASE_RATES}
    prices = cvmr_prices(hid)
    prices_mc = {j: prices[j] * pf.get(j, 1.0) for j in prices}
    cost_scale = q_col / BASE_COOP_COLLECTED

    coop = _node(scn, COOPERVIDA)
    coop["id"] = CVMR_ID
    d = coop["data"]
    d["priority"] = cvmr_priority
    d["use_direct_capability"] = True
    d["capture_capacity_tpy"] = q_col     # plan demand model (P03 4.1.3)
    d["q_k"] = 0.0
    d["selectivity"] = dict(f_hat)        # adhesion is material-blind
    d["selectivity_default"] = 0

    if variant == "x":
        # Infrastructure lag: today's shed must absorb the plan's collection.
        d["label"] = "COOPERVIDA, current shed (infrastructure lag)"
        # capability L1, capacity 1,550 t/yr, 30 cooperados, baseline rates,
        # prices, contract and costs all inherited from the baseline case.
    else:
        d["label"] = CVMR_LABEL
        d["capability_level"] = "L2"      # CVMR equipped (esteiras/prensas, Quadro 5)
        d["N_cap"] = cooperados
        d["facility_capacity"] = q_col * 1.2   # sized for universalisation (Quadro 5)
        d["recovery_rates"] = rates
        d["ef_sorting_override"] = 0.008  # semi-mechanised line (Layer B)
        # Two-part contract: explicit per-horizon value when supplied, else the
        # single-rate fallback ('scaled' = per-received only, s=0;
        # 'fixed' = inherit the frozen baseline value from the deepcopy).
        if contract_monthly is not None:
            d["R_contract"] = contract_monthly
        elif contract_model == "scaled":
            d["R_contract"] = CONTRACT_RATE_PER_T * q_col / 12.0
        for k, v in BASE_COOP_COSTS_MONTHLY.items():
            d[k] = v * cost_scale
        # Beneficiamento processing cost and (under the draw model) the member
        # draw are booked into C_other_op, so Net is the retained surplus.
        # The salary itself is set on the role below (which is rebuilt after this).
        d["C_other_op"] = benef_cost_monthly
        if member_draw is not None:
            d["payment_rule"] = "salary"
            d["C_other_op"] = benef_cost_monthly + member_draw * cooperados
    if variant != "x":
        d["buyer_allocations"] = {
            "buy_intermediarios": {
                "buyer_class": "middleman",
                "material_shares": {j: 1.0 for j in
                                    ["Cardboard", "Paper", "LDPE",
                                     "Other_Plastics", "Glass_Clear"]},
                "prices_obs": {j: prices_mc[j] for j in
                               ["Cardboard", "Paper", "LDPE",
                                "Other_Plastics", "Glass_Clear"]},
            },
            "buy_metais": {
                "buyer_class": "scrap_yard",
                "material_shares": {"Aluminium": 1.0, "Steel": 1.0},
                "prices_obs": {"Aluminium": prices_mc["Aluminium"],
                               "Steel": prices_mc["Steel"]},
            },
        }
        d["roles"] = [{"id": "r1", "name": "CVMR cooperative members",
                       "headcount": cooperados,
                       "labour_status": "cooperative", "weight": 1.0,
                       "zeta": 0.0,
                       "salary_monthly": member_draw if member_draw is not None else 0,
                       "bonus_monthly": 0}]

    # --- autonomous waste pickers: unchanged labour capability, baseline
    # access order retained (kerbside collection precedes the trucks) -------
    cat = _node(scn, CATADORES)["data"]
    cat["priority"] = catador_priority
    if pickers_n is not None:
        cat["N_cap"] = pickers_n
        cat["roles"][0]["headcount"] = pickers_n
    if picker_q_scale != 1.0:
        cat["q_k"] = cat["q_k"] * picker_q_scale
    # The autonomous pickers' aggregate handling capacity scales with their
    # number and per-capita productivity - each picker sells through to the
    # sucateiro/desk, there is no shared fixed facility - so the capacity gate
    # does not artificially throttle the headcount/productivity sensitivities.
    # cap_scale = 1 for the core (150 pickers, q_scale 1), so the main scenarios
    # and the baseline are unchanged (their capture sits below 1,500 t/yr).
    cap_scale = (pickers_n / 150.0 if pickers_n is not None else 1.0) * picker_q_scale
    if cap_scale != 1.0:
        cat["facility_capacity"] = cat["facility_capacity"] * cap_scale
    # variant a: today's sucateiro channel with MC factors applied
    suc = cat["buyer_allocations"]["buy_sucateiros"]
    suc["prices_obs"] = {j: p * pf.get(j, 1.0) for j, p in suc["prices_obs"].items()}

    if variant == "b":
        # F.2 purchase desk: catadores sell the whole basket to the CVMR desk
        # at the reference table (floors fixed; obs follows the market draw).
        cat["fair_price_eligible"] = True
        scn["global_params"]["fair_price_floors"] = dict(F2_TABLE)
        cat["buyer_allocations"] = {}
        cat["trade_buyer_allocations"] = {
            DESK_ID: {
                "material_shares": {j: 1.0 for j in DRY_MATERIALS},
                "prices_obs": {j: F2_TABLE[j] * pf.get(j, 1.0)
                               for j in DRY_MATERIALS},
            }
        }
        cat["pes_lambda_tonne"] = pes_lambda

        desk = {
            "id": DESK_ID, "type": "configNode",
            "position": {"x": 640, "y": 300},
            "data": {
                "label": DESK_LABEL, "nodeType": "config",
                "org_form": "OC", "facility_type": "receiving_yard",
                "capability_level": "L0", "collection_mode": "trade",
                "labour_arrangement": "cooperative",
                "fair_price_eligible": False,
                "priority": 3, "N_cap": 0, "q_k": 0, "D_k": 300,
                "transport_loss_fraction": 0.0,
                "selectivity": {}, "selectivity_default": 0,
                "delivery_shares": {}, "recovery_rates": {},
                "reject_destinations": {"controlled_landfill": 1.0},
                "unsold_destinations": {"controlled_landfill": 1.0},
                "facility_capacity": 1e9, "tau_transfer": 1.0,
                "buyer_allocations": {
                    "buy_intermediarios": {
                        "buyer_class": "middleman",
                        "material_shares": {j: 1.0 for j in DRY_MATERIALS},
                        "prices_obs": {j: prices_mc[j] for j in DRY_MATERIALS},
                    }
                },
                "trade_buyer_allocations": {},
                "R_contract": 0, "R_other": 0, "C_labour": 0,
                "C_maintenance": 0, "C_equipment": 0, "C_transport": 0,
                "C_other_op": 0, "C_buy": 0,
                "payment_rule": "equal_share",
                "pes_lambda_tonne": 0, "pes_lambda_worker": 0,
                "pes_lambda_fixed": 0, "pes_lambda_ghg": 0, "pes_cap": 1e9,
                "has_mechanised_baseline": False,
                "roles": [],
            },
        }
        scn["nodes"].append(desk)

    return scn


# ---------------------------------------------------------------------------
# Run + extraction
# ---------------------------------------------------------------------------

def run(scn: dict) -> dict:
    sources, configs, gp = build_payload(scn)
    res = run_simulation(sources, configs, gp)
    if res.get("errors"):
        raise RuntimeError(f"{scn['name']}: {res['errors']}")
    return res


def extract(res: dict, min_wage: float) -> dict:
    """Per-scenario record with every quantity the paper and figures use."""
    phys = res["physical_summary"]

    by_cfg_stage = defaultdict(lambda: defaultdict(float))
    cap_by_cfg_mat = defaultdict(lambda: defaultdict(float))
    sold_by_cfg_mat = defaultdict(lambda: defaultdict(float))
    by_stage = defaultdict(float)
    for rec in res["physical"]:
        by_cfg_stage[rec["config_k"]][rec["stage"]] += rec["mass_tpy"]
        by_stage[rec["stage"]] += rec["mass_tpy"]
        if rec["stage"] == "capture":
            cap_by_cfg_mat[rec["config_k"]][rec["material_j"]] += rec["mass_tpy"]
        elif rec["stage"] == "sale":
            sold_by_cfg_mat[rec["config_k"]][rec["material_j"]] += rec["mass_tpy"]

    configs = {}
    for k, st in by_cfg_stage.items():
        if k == "none":
            continue
        configs[k] = {
            "captured": round(st.get("capture", 0), 2),
            "delivered": round(st.get("delivery", 0), 2),
            "trade_in": round(st.get("trade_inbound", 0), 2),
            "recovered": round(st.get("recovery", 0), 2),
            "sold": round(st.get("sale", 0), 2),
            "traded_out": round(st.get("trade_outbound", 0), 2),
            "reject_disposed": round(st.get("reject_disposal", 0), 2),
            "unsold_disposed": round(st.get("unsold_disposal", 0), 2),
            "captured_by_material": {m: round(v, 3)
                                     for m, v in cap_by_cfg_mat[k].items()},
            "sold_by_material": {m: round(v, 3)
                                 for m, v in sold_by_cfg_mat[k].items()},
        }

    econ = {c["config_name"]: {
        "R_mat": round(c["R_mat"], 0),
        "R_mat_trade": round(c["R_mat_trade"], 0),
        "R_contract": round(c["R_contract"], 0),
        "R_PES": round(c["R_PES"], 0),
        "C_total": round(c["C_total"], 0),
        "C_buy_trade": round(c["C_buy_trade"], 0),
        "Net": round(c["Net"], 0),
        "tau_fair": round(c["tau_fair_weighted"], 4),
    } for c in res["summaries"]["economic"]}

    roles = [{
        "config": r["config_name"], "role": r["role_name"],
        "headcount": r["headcount"],
        "monthly_income": round(r["I_per_worker"] / 12.0, 1),
        "mw_ratio": round(r["I_per_worker"] / 12.0 / min_wage, 3),
    } for r in res["summaries"]["roles"]]

    layer_a = {la["config_name"]: {
        "E1": round(la["E1_avoided_ch4"], 1),
        "E2": round(la["E2_substitution"], 1),
        "E3": round(la["E3_transport_diff"], 1),
        "E4": round(la["E4_sorting"], 1),
        "E5": round(la["E5_open_burning"], 1),
        "total": round(la["E_total_layer_a"], 1),
    } for la in res["summaries"]["environment"]["layer_a"]}

    layer_b = {lb["config_name"]: {
        "transport": round(lb["B_transport"], 1),
        "sorting": round(lb["B_sorting"], 1),
        "processing": round(lb["B_processing"], 1),
        "disposal": round(lb["B_disposal"], 1),
        "total": round(lb["B_total"], 1),
    } for lb in res["summaries"]["environment"]["layer_b"]}

    cl = res["summaries"]["closure"]
    return {
        "physical": {k: round(v, 2) for k, v in phys.items()},
        "municipal_disposed": round(phys["M_formal_collection_tpy"], 1),
        "terminal_states": {s: round(by_stage.get(s, 0.0), 2) for s in
                            ["sale", "reject_disposal", "unsold_disposal",
                             "formal_collection", "collection_loss",
                             "outside_coverage", "delivery_loss",
                             "transfer_loss", "contamination"]},
        "configs": configs,
        "economics": econ,
        "roles": roles,
        "layer_a": layer_a,
        "layer_b": layer_b,
        "closure": {
            "M_gen": round(cl["M_gen_tpy"], 2),
            "Delta": round(cl["Delta_cl_tpy"], 6),
            "epsilon": cl["epsilon_cl"],
            "balanced": cl["is_balanced"],
        },
        "warnings": res.get("warnings", []),
    }


def catador_income(rec: dict) -> float:
    for r in rec["roles"]:
        if r["config"].startswith("Autonomous waste picker"):
            return r["monthly_income"]
    return 0.0


def coop_income(rec: dict) -> float:
    for r in rec["roles"]:
        if "CVMR" in r["config"] or "COOPERVIDA" in r["config"]:
            return r["monthly_income"]
    return 0.0


# ---------------------------------------------------------------------------
# PES solve (variant b): lambda = PES_SHARE x desk purchase value / tonne
# ---------------------------------------------------------------------------

def solve_pes_lambda(base: dict, hid: str, pickers_n: int | None = None,
                     picker_q_scale: float = 1.0) -> float:
    """VALORIZA PES rate: 40% of the desk purchase value per tonne. Re-solved
    for the given picker headcount / productivity so it always equals 40% of
    the actual per-tonne value the desk pays at that configuration."""
    pre = run(make_horizon(base, hid, "b", pes_lambda=0.0,
                           pickers_n=pickers_n, picker_q_scale=picker_q_scale))
    trade_value = trade_mass = 0.0
    for c in pre["summaries"]["economic"]:
        if c["config_name"].startswith("Autonomous waste picker"):
            trade_value = c["R_mat_trade"]
    for rec in pre["physical"]:
        if rec["stage"] == "trade_inbound" and rec["config_k"] == DESK_LABEL:
            trade_mass += rec["mass_tpy"]
    if trade_mass <= 0:
        return 0.0
    return PES_SHARE * trade_value / trade_mass


def picker_run_H4(base: dict, min_wage: float, contract_h4: float,
                  q_scale: float = 1.0, pickers_n: int = 150) -> dict:
    """Variant-b H4 run at PES lambda = 0; returns the picker quantities the
    fairness solves need. Income is then affine in the PES rate (PES = lambda *
    recovered) and these quantities are lambda-independent, so each PES solve is
    a closed form and the productivity solve is a 1-run-per-step bisection."""
    rec = extract(run(make_horizon(base, "H4", "b", pickers_n=pickers_n,
                                   picker_q_scale=q_scale, pes_lambda=0.0,
                                   contract_monthly=contract_h4)), min_wage)
    ck = next(k for k in rec["configs"] if k.startswith("Autonomous waste picker"))
    ek = next(k for k in rec["economics"] if k.startswith("Autonomous waste picker"))
    c, e = rec["configs"][ck], rec["economics"][ek]
    return {
        "trade_value": e["R_mat_trade"],         # desk pays pickers (sales value)
        "recovered": c["recovered"],             # PES base (lambda applies here)
        "captured": c["captured"],
        "marketed": c["sold"] + c["traded_out"],
        "c_total": e["C_total"],
        "desk_mass": rec["configs"].get(DESK_LABEL, {}).get("trade_in", 0.0),
        "desk_R_mat": rec["economics"].get(DESK_LABEL, {}).get("R_mat", 0.0),
    }


def _bisect(f, target: float, lo: float, hi: float, iters: int = 36) -> float:
    """Solve f(x) = target on [lo, hi] for f monotone increasing; hi is doubled
    first if it does not yet bracket the target."""
    while f(hi) < target and hi < 1e4:
        hi *= 2.0
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


# ---------------------------------------------------------------------------
# Monte Carlo price volatility
# ---------------------------------------------------------------------------

def mc_factors(rng: random.Random) -> dict:
    out = {}
    for j, (lo, hi) in PRICE_BANDS.items():
        mid = 0.5 * (lo + hi)
        out[j] = rng.uniform(lo / mid, hi / mid)
    return out


def run_mc(base: dict, min_wage: float, n: int, pes: dict,
           contract_core: dict, draw: float, benef: dict) -> dict:
    rng = random.Random(RNG_SEED)
    draws = [mc_factors(rng) for _ in range(n)]
    out = {}

    def collect(sid, make):
        cat, coop = [], []
        for pf in draws:
            rec = extract(run(make(pf)), min_wage)
            cat.append(catador_income(rec))
            coop.append(coop_income(rec))
        out[sid] = {
            "catador_monthly": _pcts(cat),
            "coop_monthly": _pcts(coop),
        }

    collect("B1", lambda pf: _b1_with_prices(base, pf))
    for hid in HORIZONS:
        collect(f"{hid}a", lambda pf, h=hid: make_horizon(
            base, h, "a", price_factors=pf, contract_monthly=contract_core[h],
            member_draw=draw, benef_cost_monthly=benef[h] / 12.0))
        collect(f"{hid}b", lambda pf, h=hid: make_horizon(
            base, h, "b", price_factors=pf, pes_lambda=pes[h],
            contract_monthly=contract_core[h],
            member_draw=draw, benef_cost_monthly=benef[h] / 12.0))
    return out


def _b1_with_prices(base: dict, pf: dict) -> dict:
    scn = copy.deepcopy(base)
    scn["name"] = "B1 (MC draw)"
    for nid in (CATADORES, COOPERVIDA):
        d = _node(scn, nid)["data"]
        for ba in d["buyer_allocations"].values():
            ba["prices_obs"] = {j: p * pf.get(j, 1.0)
                                for j, p in ba["prices_obs"].items()}
    return scn


def _pcts(xs: list) -> dict:
    s = sorted(xs)
    n = len(s)

    def q(p):
        i = min(n - 1, max(0, int(round(p * (n - 1)))))
        return round(s[i], 1)
    return {"p05": q(0.05), "p25": q(0.25), "p50": q(0.50),
            "p75": q(0.75), "p95": q(0.95)}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    n_mc = MC_DEFAULT
    if "--mc" in argv:
        n_mc = int(argv[argv.index("--mc") + 1])

    with open(CASE1, encoding="utf-8") as fh:
        base = json.load(fh)
    min_wage = float(base["global_params"]["min_wage_monthly"])

    # PES lambda per horizon (variant b)
    pes = {hid: solve_pes_lambda(base, hid) for hid in HORIZONS}

    # Living-wage member draw = the calibrated baseline member income, held in
    # real terms across horizons. Members are paid a fixed draw (salary rule),
    # not the whole surplus / headcount. B1 stays equal_share
    # (the observed 2024 system, where members split all net); horizons pay the
    # draw and retain the surplus.
    DRAW = round(coop_income(extract(run(make_b1(base)), min_wage)), 1)

    # Probe each horizon once (variant a, benchmark sizing, no draw/benef) to
    # read the CVMR sold-by-material, sales and scaled operating cost. The draw,
    # the beneficiation cost and the contract do not affect mass flows, so the
    # cooperative draw-model economics all derive from this single probe.
    probe = {hid: extract(run(make_horizon(base, hid, "a")), min_wage)
             for hid in HORIZONS}
    received = {hid: horizon_q_col(base, hid) for hid in HORIZONS}
    sold_core = {hid: probe[hid]["configs"][CVMR_LABEL]["sold"] for hid in HORIZONS}
    benef = {hid: benef_cost_annual(
        hid, probe[hid]["configs"][CVMR_LABEL]["sold_by_material"]) for hid in HORIZONS}

    # Per-horizon draw-model economics: beneficiation cost on the value-added
    # tonnage, member draws as a cost, and the break-even contract that sustains
    # the draw (floored at zero; surplus above break-even is retained when the
    # operation is self-financing). The contract is expressed through the plan's
    # two-part structure (split s=0.5: per tonne received + per tonne sold).
    coop_econ = {}
    contract_core = {}     # R$/mo, the break-even contract actually used
    for hid in HORIZONS:
        e = probe[hid]["economics"][CVMR_LABEL]
        n = horizon_headcount(received[hid])
        c_op_scaled = e["C_total"]                       # scaled base operating cost
        draws = DRAW * n * 12.0
        breakeven = c_op_scaled + benef[hid] + draws - e["R_mat"]    # annual R$
        contract_used = max(0.0, breakeven)
        contract_core[hid] = contract_used / 12.0
        surplus = e["R_mat"] + contract_used - c_op_scaled - benef[hid] - draws
        coop_econ[hid] = {
            "headcount": n,
            "received_tpy": round(received[hid], 1),
            "sold_tpy": round(sold_core[hid], 1),
            "member_draw_monthly": DRAW,
            "member_draw_mw": round(DRAW / min_wage, 2),
            "R_mat": round(e["R_mat"], 0),
            "C_op_scaled": round(c_op_scaled, 0),
            "benef_cost_yr": round(benef[hid], 0),
            "member_draws_yr": round(draws, 0),
            "contract_required_monthly": round(contract_used / 12.0, 0),
            "contract_breakeven_monthly": round(breakeven / 12.0, 0),   # may be < 0
            "implied_rate_received": round(
                (1 - CONTRACT_SPLIT_CORE) * contract_used / received[hid], 1),
            "implied_rate_sold": round(
                CONTRACT_SPLIT_CORE * contract_used / sold_core[hid], 1) if sold_core[hid] else 0.0,
            "surplus_yr": round(surplus, 0),
            "self_financing": breakeven <= 0,
        }

    scenarios = {"B0": make_b0(base), "B1": make_b1(base)}
    for hid in HORIZONS:
        bm, cm = benef[hid] / 12.0, contract_core[hid]
        scenarios[f"{hid}a"] = make_horizon(base, hid, "a", member_draw=DRAW,
                                            benef_cost_monthly=bm, contract_monthly=cm)
        scenarios[f"{hid}b"] = make_horizon(base, hid, "b", member_draw=DRAW,
                                            benef_cost_monthly=bm, contract_monthly=cm,
                                            pes_lambda=pes[hid])
        scenarios[f"{hid}x"] = make_horizon(base, hid, "x")

    out = {
        "meta": {
            "base_case": os.path.basename(CASE1),
            "min_wage_monthly": min_wage,
            "horizons": HORIZONS,
            "g_pc": G_PC, "c_cont": C_CONT,
            "member_draw_monthly": DRAW,
            "member_draw_mw": round(DRAW / min_wage, 2),
            "benef_cost_plastic_per_t": BENEF_COST_PLASTIC,
            "benef_cost_glass_per_t": BENEF_COST_GLASS,
            "contract_split_core": CONTRACT_SPLIT_CORE,
            "contract_required_monthly": {h: round(v, 0) for h, v in contract_core.items()},
            "cvmr_cooperados": CVMR_COOPERADOS,
            "pes_share": PES_SHARE,
            "pes_lambda_per_t": {h: round(v, 1) for h, v in pes.items()},
            "f2_table": F2_TABLE,
            "glass_x3_from": GLASS_X3_FROM, "plastics_x2_from": PLASTICS_X2_FROM,
            "price_bands": PRICE_BANDS,
            "mc_n": n_mc, "rng_seed": RNG_SEED,
        },
        "scenarios": {},
        "sensitivity": {},
    }

    os.makedirs(SCENARIO_DIR, exist_ok=True)
    for sid, scn in scenarios.items():
        year = HORIZONS[sid[:2]]["year"] if sid[:2] in HORIZONS else 2024
        with open(os.path.join(SCENARIO_DIR, f"{sid}_{year}.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(scn, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        rec = extract(run(scn), min_wage)
        rec["name"] = scn["name"]
        out["scenarios"][sid] = rec
        print(f"{sid}: municipal={rec['municipal_disposed']:>9,.0f}  "
              f"sold={rec['terminal_states']['sale']:>8,.1f}  "
              f"cat={catador_income(rec):>7,.0f}/mo  "
              f"coop={coop_income(rec):>7,.0f}/mo  "
              f"eps={rec['closure']['epsilon']:.1e}")

    # --- sensitivity: street-access ordering at H4 -------------------------
    # baseline_order = calibrated 2024 order (pickers reach set-outs first);
    # shared_tier    = same-tier proportional competition;
    # formal_first   = exclusionary expansion (formal system crowds pickers
    #                  out of street access; a policy outcome, not a default).
    tier = {}
    for variant in ("a", "b"):
        lam = pes["H4"] if variant == "b" else 0.0
        for tag, (cp, vp) in {"baseline_order": (1, 2),
                              "shared_tier": (1, 1),
                              "formal_first": (2, 1)}.items():
            rec = extract(run(make_horizon(base, "H4", variant,
                                           catador_priority=cp, cvmr_priority=vp,
                                           pes_lambda=lam, member_draw=DRAW,
                                           benef_cost_monthly=benef["H4"] / 12.0,
                                           contract_monthly=contract_core["H4"])),
                          min_wage)
            cat_cfg = rec["configs"].get(
                next(k for k in rec["configs"] if k.startswith("Autonomous waste picker")), {})
            tier[f"{tag}_{variant}"] = {
                "catador_monthly": catador_income(rec),
                "coop_monthly": coop_income(rec),
                "catador_marketed": round(cat_cfg.get("sold", 0)
                                          + cat_cfg.get("traded_out", 0), 2),
                "catador_captured_by_material":
                    cat_cfg.get("captured_by_material", {}),
                "cvmr_sold": rec["configs"].get(CVMR_LABEL, {}).get("sold", 0),
            }
    out["sensitivity"]["tier_H4"] = tier

    # --- cooperative economics: living-wage draw + contract as lever -------
    # Members are paid a fixed living-wage draw (the calibrated baseline income,
    # held real); the contract is sized to break even at that draw (P04 Quadro 6
    # two-part structure, split s=0.5 into per-received + per-sold rates), floored
    # at zero. Where universalisation and beneficiation let sales cover the
    # draws and costs, the contract falls to zero and the operation retains a
    # surplus (reinvestment, a lower contract, or a source for funding picker
    # inclusion). Per-horizon figures (coop_econ) were computed above from the
    # probe; beneficiation processing costs (sourced) are charged on the
    # value-added tonnage.
    out["sensitivity"]["cooperative_economics"] = {
        "member_draw_monthly": DRAW,
        "member_draw_mw": round(DRAW / min_wage, 2),
        "reference_band": [2000, 2500],
        "benef_cost_plastic_per_t": BENEF_COST_PLASTIC,
        "benef_cost_glass_per_t": BENEF_COST_GLASS,
        "split_for_implied_rates": CONTRACT_SPLIT_CORE,
        "by_horizon": coop_econ,
    }

    # Cross-checks: the engine's draw-model member income equals the set draw,
    # and the engine Net equals the analytic retained surplus.
    assert abs(coop_income(out["scenarios"]["H4a"]) - DRAW) < 1.0
    _eng_surplus = out["scenarios"]["H4a"]["economics"][CVMR_LABEL]["Net"]
    assert abs(_eng_surplus - coop_econ["H4"]["surplus_yr"]) < 5.0, (
        _eng_surplus, coop_econ["H4"]["surplus_yr"])

    # contract_sizing_H4b retained for downstream figure/table consumers;
    # superseded by cooperative_economics. Member income is now the draw
    # (sizing-independent); the variation is in the break-even contract required.
    n_bench_h4 = horizon_headcount(received["H4"])
    eh4 = probe["H4"]["economics"][CVMR_LABEL]
    grid = {}
    for tag_n, n in (("plan80", CVMR_COOPERADOS), (f"bench{n_bench_h4}", n_bench_h4)):
        be = eh4["C_total"] + benef["H4"] + DRAW * n * 12.0 - eh4["R_mat"]
        grid[f"draw_{tag_n}"] = {
            "contract_model": "draw", "headcount": n,
            "coop_monthly": DRAW,
            "mw_ratio": round(DRAW / min_wage, 2),
            "t_per_coop_month": round(received["H4"] / 12.0 / n, 2),
            "contract_annual": round(max(0.0, be), 0),
        }
    out["sensitivity"]["contract_sizing_H4b"] = grid

    # --- sensitivity: cooperative cost & price assumptions -----------------
    # The member draw is fixed in every cell; the responsive quantities are the
    # break-even contract and the retained surplus. Two levers, analytic from
    # coop_econ: (1) beneficiation cost +/-50% (the sourced estimates are
    # uncertain); (2) a uniform CVMR realised-price factor 0.6-1.0, since the
    # reference prices are national, not Sao Carlos-observed (base-case caveat) -
    # this quantifies how the self-financing crossover and surplus depend on the
    # price level. self_financing_from = earliest horizon that self-finances.
    def _crossover(price_f=1.0, benef_f=1.0):
        for hid in HORIZONS:
            v = coop_econ[hid]
            need = v["C_op_scaled"] + v["benef_cost_yr"] * benef_f + v["member_draws_yr"]
            if price_f * v["R_mat"] >= need:
                return hid
        return None

    def _fin_h4(price_f=1.0, benef_f=1.0):
        v = coop_econ["H4"]
        be = (v["C_op_scaled"] + v["benef_cost_yr"] * benef_f
              + v["member_draws_yr"] - price_f * v["R_mat"])
        return {"H4_contract_monthly": round(max(0.0, be) / 12.0, 0),
                "H4_surplus_yr": round(max(0.0, -be), 0),
                "H4_self_financing": be <= 0}

    out["sensitivity"]["cooperative_sensitivity"] = {
        "note": "Member income is the fixed living-wage draw in every cell; "
                "the contract required and the retained surplus respond.",
        "benef_cost_factor": {
            f"{bf:g}x": {"self_financing_from": _crossover(benef_f=bf), **_fin_h4(benef_f=bf)}
            for bf in (0.5, 1.0, 1.5)},
        "price_level": {
            f"{pf:g}x": {"self_financing_from": _crossover(price_f=pf), **_fin_h4(price_f=pf)}
            for pf in (0.6, 0.7, 0.8, 0.9, 1.0)},
    }

    # --- sensitivity: cooperative market absorption (off-take) -------------
    # The price sensitivity above assumes the whole sorted output clears the
    # market at a (possibly low) price. This second axis relaxes that: regional
    # off-take is capacity-bounded, so as the plan scales the sorted output S(h)
    # fifteen-fold, a market that absorbs at most A tonnes per year strands a
    # GROWING share u(h) = max(0, 1 - A/S(h)). Stranded material earns no sale
    # (revenue R_mat falls to R_mat*(1-u)) and is landfilled at a gate fee. The
    # crucial difference from the uniform price haircut is the horizon dynamics:
    # at low early volumes everything clears (u=0), and the shortfall appears
    # only once volume outgrows the market, re-opening a contract the base case
    # had driven to zero. The gate fee is small against the ~R$2,100/t of sale
    # revenue lost per stranded tonne, so the result is set by lost sales.
    GATE_FEE = 100.0   # R$/t, order-of-magnitude Brazilian sanitary-landfill tip
    S_H4 = sold_core["H4"]

    def absorb_contract(hid, A):
        """Break-even contract (R$/yr, floored) at horizon hid when the market
        absorbs at most A t/yr of the cooperative's sorted output."""
        v = coop_econ[hid]
        S = v["sold_tpy"]
        u = max(0.0, 1.0 - A / S) if S > 0 else 0.0
        revenue = v["R_mat"] * (1.0 - u)
        disposal = GATE_FEE * S * u
        be = v["C_op_scaled"] + v["benef_cost_yr"] + v["member_draws_yr"] + disposal - revenue
        return max(0.0, be), u

    def absorb_balance_h4(A):
        """H4 operating balance before contract (R$/yr); positive = surplus."""
        be, u = absorb_contract("H4", A)
        v = coop_econ["H4"]
        S = v["sold_tpy"]
        u = max(0.0, 1.0 - A / S)
        revenue = v["R_mat"] * (1.0 - u)
        disposal = GATE_FEE * S * u
        return revenue - v["C_op_scaled"] - v["benef_cost_yr"] - v["member_draws_yr"] - disposal

    # representative fixed market ceilings, named by the plan-year output they
    # match, for the contract trajectory (the "growing through the horizon" view)
    ceilings = {
        "full": float("inf"),                 # unconstrained off-take (base case)
        "A_2036": sold_core["H3"],            # market saturates at the 2036 volume
        "A_2030": sold_core["H2"],            # market saturates at the 2030 volume
    }
    trajectory = {
        tag: {hid: {"contract_monthly": round(absorb_contract(hid, A)[0] / 12.0, 0),
                    "unsold_share": round(absorb_contract(hid, A)[1], 3)}
              for hid in HORIZONS}
        for tag, A in ceilings.items()
    }
    # H4 cross-section: balance and required contract vs the share of H4 output
    # the market absorbs (A/S_H4), with the self-financing threshold.
    fracs = [round(0.40 + 0.05 * i, 2) for i in range(13)]   # 0.40 .. 1.00
    cross = {f"{f:.2f}": {
        "h4_balance_yr": round(absorb_balance_h4(f * S_H4), 0),
        "h4_contract_monthly": round(absorb_contract("H4", f * S_H4)[0] / 12.0, 0),
        "self_financing": absorb_balance_h4(f * S_H4) >= 0,
    } for f in fracs}
    # self-financing threshold: smallest absorbed share with balance >= 0
    thr = next((f for f in fracs if absorb_balance_h4(f * S_H4) >= 0), None)
    out["sensitivity"]["cooperative_absorption"] = {
        "note": "Off-take is capacity-bounded; stranded output earns no sale and "
                "is landfilled at a gate fee. Unsold share grows as volume "
                "outgrows the market, re-opening the contract.",
        "gate_fee_per_t": GATE_FEE,
        "h4_sold_tpy": round(S_H4, 1),
        "h4_full_absorption_surplus_yr": round(absorb_balance_h4(float("inf")), 0),
        "self_financing_absorbed_share_threshold": thr,
        "ceilings_tpy": {k: (round(v, 1) if v != float("inf") else None)
                         for k, v in ceilings.items()},
        "contract_trajectory": trajectory,
        "h4_cross_section": cross,
    }

    # --- sensitivity: waste-picker headcount at H4 ------------------------
    # N pickers with q_k per picker held constant, so collection capability
    # scales with N. Expected mechanics: per-picker income is structurally flat
    # (capacity/availability-bound) and declines at high N as the value-dense
    # materials (aluminium first) saturate; desk throughput and the PES budget
    # scale ~ linearly with N. The variant-b leg exercises the F.2 desk buying
    # the pickers' basket. PES is re-solved (40% rule) at each N.
    hc = {}
    for n_pick in (75, 150, 300, 600, 1671):
        for variant in ("a", "b"):
            lam = solve_pes_lambda(base, "H4", pickers_n=n_pick) if variant == "b" else 0.0
            rec = extract(run(make_horizon(base, "H4", variant, pickers_n=n_pick,
                                           pes_lambda=lam,
                                           contract_monthly=contract_core["H4"])),
                          min_wage)
            ck = next(k for k in rec["configs"] if k.startswith("Autonomous waste picker"))
            ek = next(k for k in rec["economics"] if k.startswith("Autonomous waste picker"))
            c, e = rec["configs"][ck], rec["economics"][ek]
            marketed = c["sold"] + c["traded_out"]
            hc[f"n{n_pick}_{variant}"] = {
                "pickers": n_pick, "variant": variant,
                "picker_monthly": catador_income(rec),
                "picker_mw": round(catador_income(rec) / min_wage, 3),
                "captured_tpy": c["captured"],
                "marketed_tpy": round(marketed, 1),
                "marketed_per_picker_month": round(marketed / n_pick / 12.0, 3),
                "desk_purchase_value": round(e["R_mat_trade"], 0) if variant == "b" else 0,
                "pes_budget": round(e["R_PES"], 0) if variant == "b" else 0,
                "pes_lambda": round(lam, 1),
                "system_sold_tpy": rec["terminal_states"]["sale"],
                "system_recovery_pct": round(
                    100 * rec["terminal_states"]["sale"] / rec["closure"]["M_gen"], 2),
            }
    out["sensitivity"]["headcount_pickers_H4"] = hc

    # --- fair-remuneration design at H4 (150 pickers, desk active) ---------
    # Four routes to the minimum wage, generalising the plan's F.1 floor +
    # incentive template (P04 p.99): PES floor (the guaranteed component),
    # productivity path (the incentive component), mixed (both), and salaried
    # absorption (the bound, generalising Acacia's assembly-set role pay).
    # Income per picker = (trade_value + lambda*recovered - C_total)/N/12, with
    # the desk's 40% rule giving lambda = PES_SHARE*trade_value/desk_mass.
    NP = 150
    m0 = picker_run_H4(base, min_wage, contract_core["H4"], q_scale=1.0)
    lam40_base = PES_SHARE * m0["trade_value"] / m0["desk_mass"]

    def picker_income(m, lam):
        return (m["trade_value"] + lam * m["recovered"] - m["c_total"]) / NP / 12.0

    income_sales_only = picker_income(m0, 0.0)            # desk sales, no PES
    income_b_40 = picker_income(m0, lam40_base)           # baseline variant b

    # (i) PES floor: solve lambda so income = MW (income is affine in lambda)
    lam_mw = (min_wage - income_sales_only) * NP * 12.0 / m0["recovered"]
    pes_cost_floor = lam_mw * m0["recovered"]

    # (ii) Productivity path: scale q_k so income at the 40% PES reaches MW
    def income40_at(q):
        m = picker_run_H4(base, min_wage, contract_core["H4"], q_scale=q)
        lam = PES_SHARE * m["trade_value"] / m["desk_mass"] if m["desk_mass"] else 0.0
        return picker_income(m, lam)
    q_prod = _bisect(income40_at, min_wage, 1.0, 8.0)
    m_prod = picker_run_H4(base, min_wage, contract_core["H4"], q_scale=q_prod)
    lam_prod = PES_SHARE * m_prod["trade_value"] / m_prod["desk_mass"]

    # (iii) Mixed path: productivity at the organised benchmark (1.0 t marketed
    # per picker-month), residual PES solved to MW
    def marketed_pp_at(q):
        return picker_run_H4(base, min_wage, contract_core["H4"],
                             q_scale=q)["marketed"] / NP / 12.0
    q_mix = _bisect(marketed_pp_at, 1.0, 1.0, 8.0)
    m_mix = picker_run_H4(base, min_wage, contract_core["H4"], q_scale=q_mix)
    income_mix_sales = picker_income(m_mix, 0.0)
    lam_mix = (min_wage - income_mix_sales) * NP * 12.0 / m_mix["recovered"]
    pes_cost_mix = lam_mix * m_mix["recovered"]

    # (iv) Salaried absorption (bound): 150 workers at MW; the basket's market
    # revenue (desk onward sales) offsets the wage bill.
    wage_bill = NP * min_wage * 12.0
    mat_rev = m0["desk_R_mat"]

    # Income decomposition (sales vs PES top-up) and municipal PES cost per route.
    # Each route reaches the minimum wage differently.
    base_b_pes = income_b_40 - income_sales_only
    base_b_municipal = lam40_base * m0["recovered"]
    prod_sales = picker_income(m_prod, 0.0)
    prod_pes = picker_income(m_prod, lam_prod) - prod_sales
    prod_municipal = lam_prod * m_prod["recovered"]

    out["sensitivity"]["fair_remuneration_H4"] = {
        "min_wage": min_wage, "pickers": NP,
        "baseline_b_monthly": round(income_b_40, 0),
        "baseline_b_mw": round(income_b_40 / min_wage, 3),
        "baseline_b_sales": round(income_sales_only, 0),
        "baseline_b_pes": round(base_b_pes, 0),
        "baseline_b_municipal_pes_cost_yr": round(base_b_municipal, 0),
        "pes_floor": {
            "income_sales_only": round(income_sales_only, 0),
            "lambda_mw": round(lam_mw, 1),
            "municipal_pes_cost_yr": round(pes_cost_floor, 0),
            "sales_share": round(income_sales_only / min_wage, 3),
            "pes_share": round((min_wage - income_sales_only) / min_wage, 3),
        },
        "productivity_path": {
            "q_scale": round(q_prod, 3),
            "marketed_per_picker_month": round(m_prod["marketed"] / NP / 12.0, 3),
            "captured_per_picker_month": round(m_prod["captured"] / NP / 12.0, 3),
            "pes_lambda_plan40": round(lam_prod, 1),
            "income_check": round(income40_at(q_prod), 0),
            "income_sales_component": round(prod_sales, 0),
            "pes_component": round(prod_pes, 0),
            "municipal_pes_cost_yr": round(prod_municipal, 0),
            "today_marketed_per_picker_month": round(m0["marketed"] / NP / 12.0, 3),
            "benchmark_cooperviva_collected_pp_month": 4.25,
        },
        "mixed_path": {
            "q_scale": round(q_mix, 3),
            "marketed_per_picker_month": round(m_mix["marketed"] / NP / 12.0, 3),
            "income_sales_component": round(income_mix_sales, 0),
            "pes_component": round(min_wage - income_mix_sales, 0),
            "lambda_resid": round(lam_mix, 1),
            "municipal_pes_cost_yr": round(pes_cost_mix, 0),
            "pes_share": round((min_wage - income_mix_sales) / min_wage, 3),
        },
        "salaried": {
            "headcount": NP,
            "wage_bill_yr": round(wage_bill, 0),
            "material_revenue_yr": round(mat_rev, 0),
            "municipal_cost_yr": round(wage_bill - mat_rev, 0),
            "revenue_covers_share": round(mat_rev / wage_bill, 3),
        },
    }

    # --- sensitivity: price volatility (Monte Carlo) -----------------------
    if n_mc > 0:
        print(f"Monte Carlo: {n_mc} draws x 9 scenarios ...")
        out["sensitivity"]["mc_prices"] = run_mc(base, min_wage, n_mc, pes,
                                                 contract_core, DRAW, benef)

    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(f"\nwrote {OUT}")
    print(f"wrote {len(scenarios)} scenario documents to {SCENARIO_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
