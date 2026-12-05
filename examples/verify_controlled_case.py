"""
Closed-form verification of the controlled synthetic case.

Every quantity the engine produces for examples/controlled_verification_case.json
is derived here analytically, equation by equation, from the equations of the
Complete Model Formulation (docs/) and the Tier-1 registry constants. The
script runs the engine, compares each engine output against its closed-form
value, prints the comparison table, and exits non-zero on any mismatch.
tests/test_controlled_case.py wraps the same check as a pytest.

Usage (from the repository root):
    python examples/verify_controlled_case.py

Optionally writes the closed-form values, the closure, and the warnings of the
run as JSON:
    python examples/verify_controlled_case.py --json controlled_results.json

-------------------------------------------------------------------------------
Analytic derivation (all t/yr, R$/yr, tCO2e/yr)
-------------------------------------------------------------------------------
Generation (Eq 7.1-7.2): M_fixed = 10,000; c_cont = 0.10
  contamination = 1,000;  recoverable = 9,000
  m_gen = Organic 4,500 | Paper 2,700 | PET 1,710 | Aluminium 90

Capture (Eq 7.4-7.13):
  Pickers A (tier 1): capability = 10*0.08*250 = 200
    weights {Alu 4, PET 1}, default 0 -> shares {Alu 0.8, PET 0.2}
    demand: Alu 160, PET 40
  Pickers B (tier 1): capability = 2*0.08*250 = 40; demand Alu 40
  Tier-1 Aluminium demand 200 > available 90 -> proportional split (Eq 7.9):
    A: 90*160/200 = 72;  B: 90*40/200 = 18
  Cooperative (tier 2): capability = 20*0.12*250 = 600
    weights {Paper 3, default 1 for Organic/PET/Alu}, sum 6
    demand: Paper 300, Organic 100, PET 100, Alu 100
    Aluminium pool exhausted by tier 1 -> 0; others available in full.

Inflow (Eq 7.19, 7.23-7.24): Cooperative transport loss 2% on 500 t -> 490 in,
  10 lost (Paper 294/6, Organic 98/2, PET 98/2). A and B lossless.

Recovery (Eq 8.1-8.2):
  A (L0, explicit rates): Alu 72*1.0=72 rec; PET 40*0.75=30 rec, 10 rej
  B (L0 pass-through default): Alu 18 rec
  Coop (L1; unlisted -> rho=0): Paper 294*0.5=147 rec/147 rej;
    PET 98*0.8=78.4 rec/19.6 rej; Organic 0 rec/98 rej (rej total 264.6)
  Desk (L0 pass-through): PET 78.4 rec

Markets (Eq 8.5-8.11):
  A: Alu 72 @ 5,000; PET 30 @ max(1,000, floor 1,250) = 1,250 (Eq 8.10)
  B: Alu 18 @ 5,000
  Coop: Paper 0.9*147 = 132.3 @ 400 external; 14.7 unsold -> landfill;
        PET 78.4 -> internal trade to desk @ 900 (Eq 7.22)
  Desk: PET 78.4 @ 1,200 external

Economics (Eq 9.1-9.12):
  A:    R_mat = 72*5,000 + 30*1,250 = 397,500 = Net (no costs)
        direct_sale, 10 workers -> 397,500/10/12 = 3,312.50 R$/worker-month
  B:    R_mat = 90,000 = Net -> 90,000/2/12 = 3,750.00 R$/worker-month
  Coop: R_mat = 132.3*400 + 78.4*900 = 52,920 + 70,560 = 123,480
        (R_mat_trade = 70,560); R_contract = 2,000*12 = 24,000
        C_op = 500*12 = 6,000; Net = 141,480
        equal_share, 20 members -> 141,480/20/12 = 589.50 R$/member-month
  Desk: R_mat = 78.4*1,200 = 94,080; C_buy_trade = 78.4*900 = 70,560
        Net = 23,520 (= 78.4 * the 300 R$/t margin)

Environment Layer A (Eq 11.3-11.9), registry constants:
  ch1_ef(Paper) = DOC 0.4 * DOC_f 0.5 * MCF 1 * F 0.5 * (16/12) * GWP 27.9 = 3.72
  EFsub: Alu -11.1, PET -2.192, Paper -0.82
  EF_burn(PET) = 0.625*0.58*(44/12) + (6.5*27.9 + 0.15*273 + 0.65*590)/1000
               = 1.32916667 + 0.6058 = 1.93496667
  A:    E1 = 0 (open-burning counterfactual declared -> Channel 1 disabled)
        E2 = -(72*11.1 + 30*2.192) = -864.96
        E5 = -30 * 1.93496667 = -58.04900  -> total -923.00900
  B:    E2 = -18*11.1 = -199.8             -> total -199.8
  Coop: E1 = -132.3*3.72 = -492.156 (sold mass basis; traded PET earns nothing)
        E2 = -132.3*0.82 = -108.486
        E3 = 500 * -0.002 = -1.0 (captured-inflow basis, Eq 11.7)
        E4 = 490 * -0.004 = -1.96 (sorted mass, Eq 11.8) -> total -603.602
  Desk: E2 = -78.4*2.192 = -171.8528 (the PET credit appears HERE, once)
                                            -> total -171.8528

Environment Layer B (Eq 11.2), defaults t/s/p/d = 0.01/0.005/0.01/0.002:
  A: 112*0.01 + 112*0.005 + 102*0.01 + 10*0.002      = 2.72
  B: 18*0.01 + 18*0.005 + 18*0.01                    = 0.45
  Coop: 500*0.01 + 490*0.005 + 225.4*0.01 + 279.3*0.002 = 10.2626
  Desk: 78.4*(0.01 + 0.005 + 0.01)                   = 1.96
  Municipal stream: 6,026.4*(0.01 + 0.002)           = 72.3168

Closure (Eq 12.x): residual 9,000 - 530 captured = 8,470
  outside coverage = 0.1*8,470 = 847?  NO: coverage applies per material --
  residual = Organic 4,400 + Paper 2,400 + PET 1,570 + Alu 0 = 8,370
  outside = 0.1*8,370 = 837; collected = 0.8*0.9*8,370 = 6,026.4;
  collection loss = 0.2*0.9*8,370 = 1,506.6
  finals: 837 + 1,506.6 + 6,026.4 + sold 330.7 + rejects 274.6
          + unsold 14.7 + transport loss 10 = 9,000 (exact)
"""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from examples.run_scenario import build_payload  # noqa: E402
from engine.orchestrator import run_simulation    # noqa: E402

CASE = os.path.join(os.path.dirname(__file__), "controlled_verification_case.json")

A = "Pickers A (tier 1, value-ordered)"
B = "Pickers B (tier 1, aluminium only)"
COOP = "Cooperative (tier 2, preferred-plus-rest)"
DESK = "Trade desk (L0 pass-through)"

# Registry-derived factors (documented in the module docstring)
_CH1_PAPER = 0.4 * 0.5 * 1.0 * 0.5 * (16.0 / 12.0) * 27.9                  # = 3.72
_EF_BURN_PET = 0.625 * 0.58 * (44.0 / 12.0) + (6.5 * 27.9 + 0.15 * 273.0 + 0.65 * 590.0) / 1000.0

EXPECTED = {
    # --- masses by (config, stage), summed over materials -------------------
    "mass": {
        (A, "capture"): 112.0,            # Alu 72 + PET 40
        (B, "capture"): 18.0,
        (COOP, "capture"): 500.0,         # Paper 300 + Organic 100 + PET 100
        (COOP, "delivery_loss"): 10.0,
        (A, "recovery"): 102.0,
        (B, "recovery"): 18.0,
        (COOP, "recovery"): 225.4,        # Paper 147 + PET 78.4
        (DESK, "trade_inbound"): 78.4,
        (DESK, "recovery"): 78.4,
        (A, "sale"): 102.0,
        (B, "sale"): 18.0,
        (COOP, "sale"): 132.3,            # external Paper only
        (DESK, "sale"): 78.4,
        (A, "reject_disposal"): 10.0,
        (COOP, "reject_disposal"): 264.6,
        (COOP, "unsold_disposal"): 14.7,
    },
    # --- per-material spot checks -------------------------------------------
    "mass_by_material": {
        (A, "capture", "Aluminium"): 72.0,    # Eq 7.9 proportional split
        (B, "capture", "Aluminium"): 18.0,
        (COOP, "capture", "Aluminium"): 0.0,  # tier-2 exhaustion
        (COOP, "capture", "Organic_Food"): 100.0,  # selectivity_default = 1
        (COOP, "reject_disposal", "Organic_Food"): 98.0,  # rho = 0 at L1
    },
    # --- system-level stage totals -------------------------------------------
    "system": {
        "contamination": 1000.0,
        "generation": 9000.0,
        "outside_coverage": 837.0,
        "collection_loss": 1506.6,
        "formal_collection": 6026.4,
    },
    # --- economics (R$/yr) ----------------------------------------------------
    "economics": {
        A: {"R_mat": 397500.0, "R_mat_trade": 0.0, "R_contract": 0.0,
            "C_total": 0.0, "C_buy_trade": 0.0, "Net": 397500.0},
        B: {"R_mat": 90000.0, "R_mat_trade": 0.0, "R_contract": 0.0,
            "C_total": 0.0, "C_buy_trade": 0.0, "Net": 90000.0},
        COOP: {"R_mat": 123480.0, "R_mat_trade": 70560.0, "R_contract": 24000.0,
               "C_total": 6000.0, "C_buy_trade": 0.0, "Net": 141480.0},
        DESK: {"R_mat": 94080.0, "R_mat_trade": 0.0, "R_contract": 0.0,
               "C_total": 70560.0, "C_buy_trade": 70560.0, "Net": 23520.0},
    },
    # --- income per worker (R$/month) ----------------------------------------
    "income_monthly": {
        (A, "Pickers A"): 3312.50,
        (B, "Pickers B"): 3750.00,
        (COOP, "Cooperative members"): 589.50,
    },
    # --- Layer A (tCO2e/yr, negative = avoided) ------------------------------
    "layer_a": {
        A: {"E1": 0.0, "E2": -864.96, "E3": 0.0, "E4": 0.0,
            "E5": -30.0 * _EF_BURN_PET, "total": -864.96 - 30.0 * _EF_BURN_PET},
        B: {"E1": 0.0, "E2": -199.8, "E3": 0.0, "E4": 0.0, "E5": 0.0,
            "total": -199.8},
        COOP: {"E1": -132.3 * _CH1_PAPER, "E2": -108.486, "E3": -1.0,
               "E4": -1.96, "E5": 0.0,
               "total": -132.3 * _CH1_PAPER - 108.486 - 1.0 - 1.96},
        DESK: {"E1": 0.0, "E2": -78.4 * 2.192, "E3": 0.0, "E4": 0.0, "E5": 0.0,
               "total": -78.4 * 2.192},
    },
    # --- Layer B (tCO2e/yr) ---------------------------------------------------
    "layer_b": {
        A: 2.72,
        B: 0.45,
        COOP: 10.2626,
        DESK: 1.96,
        "municipal_system": 72.3168,
    },
    # --- fair price -----------------------------------------------------------
    # The desk resells PET at 1,200, below the 1,250 floor, and is not
    # floor-eligible: Eq 8.11 correctly reports its compliance share as 0.
    "tau_fair": {A: 1.0, B: 1.0, COOP: 1.0, DESK: 0.0},
    "pet_price_realised": 1250.0,   # floor lift, Eq 8.10
}

TOL = 1e-6


def run_case() -> dict:
    with open(CASE, encoding="utf-8") as fh:
        scenario = json.load(fh)
    sources, configs, gp = build_payload(scenario)
    res = run_simulation(sources, configs, gp)
    if res.get("errors"):
        raise RuntimeError(f"engine errors: {res['errors']}")
    return res


def check(res: dict) -> list[tuple[str, float, float]]:
    """Compare engine outputs to the closed-form values.

    Returns a list of (label, expected, actual) mismatches (empty = verified).
    """
    rows: list[tuple[str, float, float, bool]] = []

    by_cfg_stage: dict = defaultdict(float)
    by_cfg_stage_mat: dict = defaultdict(float)
    by_stage: dict = defaultdict(float)
    for rec in res["physical"]:
        by_cfg_stage[(rec["config_k"], rec["stage"])] += rec["mass_tpy"]
        by_cfg_stage_mat[(rec["config_k"], rec["stage"], rec["material_j"])] += rec["mass_tpy"]
        by_stage[rec["stage"]] += rec["mass_tpy"]

    for (cfg, stage), exp in EXPECTED["mass"].items():
        rows.append((f"mass {cfg} / {stage}", exp, by_cfg_stage.get((cfg, stage), 0.0), True))
    for (cfg, stage, mat), exp in EXPECTED["mass_by_material"].items():
        rows.append((f"mass {cfg} / {stage} / {mat}", exp,
                     by_cfg_stage_mat.get((cfg, stage, mat), 0.0), True))
    for stage, exp in EXPECTED["system"].items():
        rows.append((f"system {stage}", exp, by_stage.get(stage, 0.0), True))

    econ = {c["config_name"]: c for c in res["summaries"]["economic"]}
    for cfg, fields in EXPECTED["economics"].items():
        for key, exp in fields.items():
            rows.append((f"econ {cfg} / {key}", exp, econ[cfg][key], True))
    for cfg, exp in EXPECTED["tau_fair"].items():
        rows.append((f"tau_fair {cfg}", exp, econ[cfg]["tau_fair_weighted"], True))

    roles = {(r["config_name"], r["role_name"]): r for r in res["summaries"]["roles"]}
    for (cfg, role), exp in EXPECTED["income_monthly"].items():
        rows.append((f"income {cfg} / {role} (R$/mo)", exp,
                     roles[(cfg, role)]["I_per_worker"] / 12.0, True))

    la = {x["config_name"]: x for x in res["summaries"]["environment"]["layer_a"]}
    key_map = {"E1": "E1_avoided_ch4", "E2": "E2_substitution",
               "E3": "E3_transport_diff", "E4": "E4_sorting",
               "E5": "E5_open_burning", "total": "E_total_layer_a"}
    for cfg, fields in EXPECTED["layer_a"].items():
        for short, exp in fields.items():
            rows.append((f"layerA {cfg} / {short}", exp, la[cfg][key_map[short]], True))

    lb = {x["config_name"]: x for x in res["summaries"]["environment"]["layer_b"]}
    for cfg, exp in EXPECTED["layer_b"].items():
        rows.append((f"layerB {cfg} / B_total", exp, lb[cfg]["B_total"], True))

    # Realised PET price for Pickers A (floor lift)
    pet_price = next(
        rec["price_per_t"] for rec in res["physical"]
        if rec["stage"] == "sale" and rec["config_k"] == A and rec["material_j"] == "PET"
    )
    rows.append(("price A / PET realised", EXPECTED["pet_price_realised"], pet_price, True))

    # Closure must be exact
    cl = res["summaries"]["closure"]
    rows.append(("closure Delta (t/yr)", 0.0, cl["Delta_cl_tpy"], True))
    if not cl["is_balanced"]:
        rows.append(("closure is_balanced", 1.0, 0.0, True))

    return [(label, exp, act) for label, exp, act, _ in rows if abs(exp - act) > TOL]


def main(argv: list[str]) -> int:
    res = run_case()
    mismatches = check(res)

    n_checked = (
        len(EXPECTED["mass"]) + len(EXPECTED["mass_by_material"])
        + len(EXPECTED["system"])
        + sum(len(v) for v in EXPECTED["economics"].values())
        + len(EXPECTED["tau_fair"]) + len(EXPECTED["income_monthly"])
        + sum(len(v) for v in EXPECTED["layer_a"].values())
        + len(EXPECTED["layer_b"]) + 2
    )
    print(f"controlled case: {n_checked} closed-form checks, "
          f"{len(mismatches)} mismatch(es)")
    for label, exp, act in mismatches:
        print(f"  MISMATCH {label}: expected {exp!r}, engine {act!r}")

    if "--json" in argv:
        out_path = argv[argv.index("--json") + 1]
        payload = {
            "case": os.path.basename(CASE),
            "n_checks": n_checked,
            "n_mismatches": len(mismatches),
            "expected": {
                section: {str(k): v for k, v in values.items()}
                for section, values in EXPECTED.items() if isinstance(values, dict)
            },
            "closure": res["summaries"]["closure"],
            "warnings": res.get("warnings", []),
        }
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        print(f"wrote {out_path}")

    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
