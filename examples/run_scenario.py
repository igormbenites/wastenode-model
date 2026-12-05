"""
Command-line runner for model scenario files.

Loads a scenario JSON ({name, description, global_params, nodes[], edges[]}),
converts it into the engine objects, runs the simulation, and prints a
validation-oriented report: physical summary, per-actor collected and sold
mass, economics, and mass-balance closure.

Usage (from the repository root):
    python examples/run_scenario.py <scenario>.json

The runner is case-agnostic and works for any scenario file that conforms to
the node/edge schema. It is a data-loading utility that sits outside the
engine package; build_payload() can be reused to read scenario files in other
scripts.
"""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from engine.schema import Configuration, Source, GlobalMarketParams  # noqa: E402
from engine.orchestrator import run_simulation  # noqa: E402


def _positive_entries(d):
    return {k: v for k, v in (d or {}).items() if v and v > 0}


def build_payload(scenario: dict):
    """Convert a scenario's nodes and edges into engine objects."""
    nodes = scenario.get("nodes", [])
    edges = scenario.get("edges", [])
    by_id = {n["id"]: n for n in nodes}

    sources = []
    for n in nodes:
        d = n.get("data", {})
        if d.get("nodeType") != "source":
            continue
        m_fixed = d.get("M_fixed_tpy") if d.get("use_fixed_tonnage") else None
        sources.append(Source(
            id=n["id"],
            P=float(d.get("P", 0)),
            g_pc=float(d.get("g_pc", 0)),
            D=int(d.get("D", 365)),
            M_fixed_tpy=float(m_fixed) if m_fixed else None,
            c_cont=float(d.get("c_cont", 0)),
            f=_positive_entries(d.get("f")),
            eta_cov=float(d.get("eta_cov", 1)),
            eta_col=float(d.get("eta_col", 1)),
        ))

    configs = []
    for n in nodes:
        d = n.get("data", {})
        if d.get("nodeType") != "config":
            continue

        buyers = []
        for bid, ba in (d.get("buyer_allocations") or {}).items():
            bn = by_id.get(bid)
            buyers.append({
                "buyer_id": (bn or {}).get("data", {}).get("label", bid),
                "buyer_class": ba.get("buyer_class", "other"),
                "material_shares": _positive_entries(ba.get("material_shares")),
                "prices_obs": _positive_entries(ba.get("prices_obs")),
                "is_internal_trade": False,
            })
        for aid, ta in (d.get("trade_buyer_allocations") or {}).items():
            an = by_id.get(aid)
            buyers.append({
                "buyer_id": (an or {}).get("data", {}).get("label", aid),
                "buyer_class": "other",
                "material_shares": _positive_entries(ta.get("material_shares")),
                "prices_obs": _positive_entries(ta.get("prices_obs")),
                "is_internal_trade": True,
            })

        # Reject/unsold routing: connected disposal nodes take precedence
        conn_disp = [
            by_id[e["target"]] for e in edges
            if e["source"] == n["id"] and e["target"] in by_id
            and by_id[e["target"]].get("data", {}).get("nodeType") == "disposal"
        ]
        rdest, udest = {}, {}
        if conn_disp:
            for disp in conn_disp:
                dtype = disp["data"].get("disposal_type", "controlled_landfill")
                rfrac = (d.get("reject_allocations") or {}).get(disp["id"], 0)
                ufrac = (d.get("unsold_allocations") or {}).get(disp["id"], 0)
                if rfrac > 0:
                    rdest[dtype] = rdest.get(dtype, 0) + rfrac
                if ufrac > 0:
                    udest[dtype] = udest.get(dtype, 0) + ufrac
        else:
            rdest = _positive_entries(d.get("reject_destinations"))
            udest = _positive_entries(d.get("unsold_destinations"))
        if not rdest:
            rdest = {"controlled_landfill": 1.0}
        if not udest:
            udest = {"controlled_landfill": 1.0}

        configs.append(Configuration(
            name=d.get("label", n["id"]),
            org_form=d.get("org_form", "OC"),
            facility_type=d.get("facility_type", "shed"),
            capability_level=d.get("capability_level", "L1"),
            collection_mode=d.get("collection_mode", "source_capture"),
            labour_arrangement=d.get("labour_arrangement", "cooperative"),
            fair_price_eligible=bool(d.get("fair_price_eligible", False)),
            acquisition={
                "transport_loss_fraction": float(d.get("transport_loss_fraction", 0)),
                "priority": int(d.get("priority", 2)),
                "N_cap": int(d.get("N_cap", 0)),
                "q_k": float(d.get("q_k", 0)),
                "D_k": int(d.get("D_k", 300)),
                "capture_capacity_tpy": (
                    float(d["capture_capacity_tpy"])
                    if d.get("use_direct_capability") and d.get("capture_capacity_tpy")
                    else None
                ),
                "selectivity": _positive_entries(d.get("selectivity")),
                "selectivity_default": float(d.get("selectivity_default", 0) or 0),
                "delivery_shares": _positive_entries(d.get("delivery_shares")),
                "delivery_shares_by_material": d.get("delivery_shares_by_material") or {},
            },
            processing={
                "recovery_rates": _positive_entries(d.get("recovery_rates")),
                "reject_destinations": rdest,
                "unsold_destinations": udest,
                "facility_capacity": float(d.get("facility_capacity", 1e9)),
                "tau_transfer": float(d.get("tau_transfer", 1)),
            },
            buyers=buyers,
            economics={
                "R_contract": float(d.get("R_contract", 0)),
                "R_other": float(d.get("R_other", 0)),
                "C_labour": float(d.get("C_labour", 0)),
                "C_maintenance": float(d.get("C_maintenance", 0)),
                "C_equipment": float(d.get("C_equipment", 0)),
                "C_transport": float(d.get("C_transport", 0)),
                "C_other_op": float(d.get("C_other_op", 0)),
                "C_buy": float(d.get("C_buy", 0)),
                "payment_rule": d.get("payment_rule", "equal_share"),
                "pes_lambda_tonne": float(d.get("pes_lambda_tonne", 0)),
                "pes_lambda_worker": float(d.get("pes_lambda_worker", 0)),
                "pes_lambda_fixed": float(d.get("pes_lambda_fixed", 0)),
                "pes_lambda_ghg": float(d.get("pes_lambda_ghg", 0)),
                "pes_cap": float(d.get("pes_cap", 1e9)),
            },
            roles=[{
                "id": r.get("id", f"r{i}"),
                "name": r.get("name", "Workers"),
                "headcount": int(r.get("headcount", 0)),
                "labour_status": r.get("labour_status", "informal"),
                "weight": float(r.get("weight", 1)),
                "zeta": float(r.get("zeta", 0)),
                "salary_monthly": float(r.get("salary_monthly", 0)),
                "bonus_monthly": float(r.get("bonus_monthly", 0)),
            } for i, r in enumerate(d.get("roles") or [])],
            environmental={
                "has_mechanised_baseline": bool(d.get("has_mechanised_baseline", False)),
                "has_open_burning_baseline": bool(d.get("has_open_burning_baseline", False)),
                "ef_transport_override": d.get("ef_transport_override"),
                "ef_sorting_override": d.get("ef_sorting_override"),
                "ef_processing_override": d.get("ef_processing_override"),
                "ef_transport_diff": d.get("ef_transport_diff"),
                "ef_sorting_diff": d.get("ef_sorting_diff"),
                "landfill_gas_recovery_fraction": float(d.get("landfill_gas_recovery_fraction") or 0),
                "landfill_oxidation_factor": float(d.get("landfill_oxidation_factor") or 0),
            },
        ))

    gp = scenario.get("global_params") or {}
    global_params = GlobalMarketParams(
        fair_price_floors=gp.get("fair_price_floors", {}),
        min_wage_monthly=float(gp.get("min_wage_monthly", 1412)),
    )
    return sources, configs, global_params


def main(path: str) -> int:
    with open(path, encoding="utf-8") as fh:
        scenario = json.load(fh)

    sources, configs, global_params = build_payload(scenario)
    result = run_simulation(sources, configs, global_params)

    if result.get("errors"):
        print("ENGINE ERRORS:")
        for e in result["errors"]:
            print("  -", e)
        return 1

    name = scenario.get("name", os.path.basename(path))
    print(f"=== {name} ===")
    for w in result.get("warnings", []):
        print("warning:", w)

    phys = result["physical_summary"]
    total_gen = phys["M_generated_tpy"] + phys["M_contamination_tpy"]
    print("\n-- Physical summary (t/yr) --")
    print(f"Total generated (incl. contamination): {total_gen:12,.1f}")
    for k, v in phys.items():
        print(f"  {k:28s} {v:12,.1f}")

    # Per-config stage aggregation from the ledger
    by_cfg = defaultdict(lambda: defaultdict(float))
    for rec in result["physical"]:
        by_cfg[rec["config_k"]][rec["stage"]] += rec["mass_tpy"]
    print("\n-- Per-actor mass (t/yr) --")
    for cfg, stages in by_cfg.items():
        if cfg == "none":
            continue
        inflow = stages.get("capture", 0) + stages.get("delivery", 0)
        print(f"  {cfg}")
        print(f"    collected (capture+delivery): {inflow:10,.1f}")
        for st in ("capture", "delivery", "recovery", "sale",
                   "reject_disposal", "unsold_disposal", "delivery_loss"):
            if stages.get(st):
                print(f"    {st:26s} {stages[st]:10,.1f}")

    print("\n-- Economics (R$/yr) --")
    for ce in result["summaries"]["economic"]:
        print(f"  {ce['config_name']}: R_mat={ce['R_mat']:,.0f}  "
              f"R_contract={ce['R_contract']:,.0f}  C_total={ce['C_total']:,.0f}  "
              f"Net={ce['Net']:,.0f}")
    print("\n-- Worker income --")
    mw = global_params.min_wage_monthly
    for ri in result["summaries"]["roles"]:
        monthly = ri["I_per_worker"] / 12.0
        print(f"  {ri['config_name']} / {ri['role_name']} (n={ri['headcount']}): "
              f"R$ {monthly:,.0f}/month  ({monthly / mw:.2f} x min wage)")

    cl = result["summaries"]["closure"]
    print("\n-- Closure --")
    for k, v in cl.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python examples/run_scenario.py <scenario.json>")
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
