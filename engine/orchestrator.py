"""
Top-level simulation orchestrator.

Runs the framework end to end for a set of sources and configurations:
acquisition (Ch. 7) -> processing and markets (Ch. 8) -> environment (Ch. 11)
-> economics and social (Ch. 9-10) -> closure (Ch. 12), returning a single
structured result dictionary.
"""
from __future__ import annotations

from typing import Dict, List

from engine.schema import Configuration, Source, GlobalMarketParams
from engine.ledger import FlowLedger
from engine.validators import validate_simulation
from engine.acquisition import compute_acquisition
from engine.processing import compute_processing
from engine.economics import compute_economics
from engine.social import compute_social
from engine.environment import compute_environment
from engine.closure import compute_closure


def run_simulation(
    sources: List[Source],
    configs: List[Configuration],
    global_params: GlobalMarketParams,
) -> Dict:
    """
    Execute the full WasteNODE simulation pipeline and return a structured result dict.

    The result shape:
    {
      "errors": [...],
      "warnings": [...],
      "physical": [...],          # flat ledger records
      "summaries": {
        "physical": {...},
        "economic": [...],
        "social": [...],
        "environment": {"layer_a": [...], "layer_b": [...]},
        "closure": {...},
        "fair_price": [...],
      }
    }
    """
    # Pre-flight validation
    errors, warnings = validate_simulation(sources, configs)
    if errors:
        return {"errors": errors, "warnings": warnings}

    ledger = FlowLedger()

    # Acquisition: generation, source capture, formal collection, delivery (Ch. 7).
    gen, cap, res, inflow = compute_acquisition(sources, configs, ledger)

    # Processing and markets: recovery, sale allocation, traced origin (Ch. 8).
    proc = compute_processing(configs, inflow, global_params, ledger)

    # Environment runs before economics so the attributed mitigation it produces
    # is available to value the GHG component of payment for environmental services.
    env = compute_environment(configs, cap, proc, ledger)

    # Economics and social outcomes (Ch. 9-10). The ledger supplies the
    # internal-trade transaction rows (seller revenue / buyer procurement cost).
    econ = compute_economics(configs, proc, global_params, env.avoided_per_config, ledger)
    social = compute_social(configs, econ, global_params)

    # Mass-balance closure check (Ch. 12).
    closure = compute_closure(ledger, gen, proc)

    # Assemble response
    fair_price_summary = [
        {
            "config": cfg.name,
            "fair_price_eligible": cfg.fair_price_eligible,
            "tau_fair_weighted": econ.by_config(cfg.name).tau_fair_weighted
            if econ.by_config(cfg.name) else None,
        }
        for cfg in configs
    ]

    return {
        "errors": [],
        "warnings": warnings + (
            [] if closure.is_balanced else [
                f"Closure residual {closure.Delta_cl:.4f} t/yr "
                f"(epsilon={closure.epsilon_cl:.4%}) - exceeds tolerance"
            ]
        ),
        "physical": ledger.to_records(),
        "physical_summary": ledger.physical_summary(),
        "summaries": {
            "physical": ledger.physical_summary(),
            "economic": [vars(ce) for ce in econ.configs],
            "roles": [vars(ri) for ri in econ.roles],
            "social": [vars(cs) for cs in social.configs],
            "environment": env.summary(),
            "closure": closure.summary(),
            "fair_price": fair_price_summary,
        },
    }
