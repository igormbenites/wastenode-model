"""
Cross-object validators invoked before simulation begins.
Catches structural problems that Pydantic field validators can't see
(e.g. references to unknown materials, missing buyers).
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from engine.schema import Configuration, Source
import engine.registry as registry
from engine.acquisition import (
    _is_delivery,
    _is_k_pre,
    capture_capability_tpy,
    delivery_delta,
)
from engine.math_utils import SHARE_TOL


def _err(msg: str) -> str:
    return msg


def validate_sources(sources: List[Source]) -> List[str]:
    errors: List[str] = []
    seen_ids: set = set()
    for src in sources:
        # Source ids are ledger keys and delivery-share references: duplicates
        # would silently merge two physical zones.
        if src.id in seen_ids:
            errors.append(
                f"Duplicate source id '{src.id}' - every source must have a "
                "unique id (delivery shares and the ledger reference it)."
            )
        seen_ids.add(src.id)
        for mat in src.f:
            m = registry.get(mat)
            if m is None:
                errors.append(f"Source '{src.id}': material '{mat}' not in registry")
            elif not m.is_complete:
                errors.append(
                    f"Source '{src.id}': material '{mat}' is Tier-2 but incomplete "
                    "(Eq 6.5 completion gate)"
                )
    return errors


def validate_configurations(
    configs: List[Configuration],
    sources: List[Source],
) -> List[str]:
    errors: List[str] = []
    config_names = {c.name for c in configs}

    # Configuration names are the engine's identity: internal trade targets,
    # economics, and every ledger row reference them. Duplicates silently merge
    # two actors into one.
    seen: set = set()
    for cfg in configs:
        if cfg.name in seen:
            errors.append(
                f"Duplicate configuration name '{cfg.name}' - every actor must "
                "have a unique name/label (trade targets and the ledger reference it)."
            )
        seen.add(cfg.name)

    for cfg in configs:
        # Selectivity references valid materials
        for mat in cfg.acquisition.selectivity:
            if registry.get(mat) is None:
                errors.append(
                    f"Config '{cfg.name}': selectivity references unknown material '{mat}'"
                )

        # Recovery rates reference valid materials
        for mat in cfg.processing.recovery_rates:
            if registry.get(mat) is None:
                errors.append(
                    f"Config '{cfg.name}': recovery_rates references unknown material '{mat}'"
                )

        # Buyer shares per material sum <= 1.0 (already checked in schema, but double-check)
        material_totals: Dict[str, float] = {}
        for buyer in cfg.buyers:
            for mat, share in buyer.material_shares.items():
                material_totals[mat] = material_totals.get(mat, 0.0) + share
            # Internal trade target must exist
            if buyer.is_internal_trade and buyer.buyer_id not in config_names:
                errors.append(
                    f"Config '{cfg.name}': internal trade target '{buyer.buyer_id}' "
                    "not found in configuration list"
                )
        for mat, total in material_totals.items():
            if total > 1.0 + SHARE_TOL:
                errors.append(
                    f"Config '{cfg.name}': buyer shares for '{mat}' sum to "
                    f"{total:.6f} > 1.0 (Eq 8.5 violated)"
                )

        # Roles: zeta sum <= 1.0
        total_zeta = sum(r.zeta for r in cfg.roles)
        if total_zeta > 1.0 + SHARE_TOL:
            errors.append(
                f"Config '{cfg.name}': role zeta values sum to {total_zeta:.6f} > 1.0 "
                "(Eq 9.6 violated)"
            )

    errors += _validate_delivery_closure(configs)
    return errors


def _validate_delivery_closure(configs: List[Configuration]) -> List[str]:
    """Cross-configuration delivery closure (Eq 7.21).

    For each source the formally collected pool m_col(j,s) can be split across
    delivery-mode configurations up to 100%. If Σ_k δ exceeds 1 the engine would
    deliver more than was collected - creating mass and silently clamping the
    municipal residual to zero - so it must be rejected here.

    Both the commingled per-source share and any per-material override are checked.
    The commingled bound covers every material that is not individually overridden;
    each overridden material is checked separately, falling back to the commingled
    share for configurations that do not override it.
    """
    errors: List[str] = []
    delivery_configs = [c for c in configs if _is_delivery(c)]

    # Sources referenced by any delivery configuration.
    sources = {
        src
        for cfg in delivery_configs
        for src in set(cfg.acquisition.delivery_shares) | set(cfg.acquisition.delivery_shares_by_material)
    }

    for src_id in sources:
        scalar_total = sum(
            cfg.acquisition.delivery_shares.get(src_id, 0.0) for cfg in delivery_configs
        )
        sharers = [
            cfg.name for cfg in delivery_configs
            if cfg.acquisition.delivery_shares.get(src_id, 0.0) > 0.0
        ]
        if scalar_total > 1.0 + SHARE_TOL:
            errors.append(
                f"Commingled delivery shares δ for source '{src_id}' sum to "
                f"{scalar_total:.6f} > 1.0 across [{', '.join(sharers)}] (Eq 7.21)."
            )

        # Materials that any configuration overrides for this source.
        overridden = {
            mat
            for cfg in delivery_configs
            for mat in cfg.acquisition.delivery_shares_by_material.get(src_id, {})
        }
        for mat in overridden:
            total = sum(delivery_delta(cfg, src_id, mat) for cfg in delivery_configs)
            if total > 1.0 + SHARE_TOL:
                errors.append(
                    f"Delivery shares δ for source '{src_id}', material '{mat}' "
                    f"sum to {total:.6f} > 1.0 (Eq 7.21)."
                )

    return errors


def validate_simulation(
    sources: List[Source],
    configs: List[Configuration],
) -> Tuple[List[str], List[str]]:
    """
    Return (errors, warnings).
    Errors block simulation; warnings are informational.
    """
    errors = validate_sources(sources) + validate_configurations(configs, sources)

    warnings: List[str] = []

    # Materials actually present in any source: capture effort spent on absent
    # materials is silently wasted (demand allocated against an empty pool).
    source_materials = {mat for src in sources for mat, frac in src.f.items() if frac > 0}

    for src in sources:
        # Both mass-specification modes set: the direct tonnage wins; flag it so
        # the modeller knows the demographic fields are inert.
        if (src.M_fixed_tpy is not None and src.M_fixed_tpy > 0
                and src.P > 0 and src.g_pc > 0):
            warnings.append(
                f"Source '{src.id}': both M_fixed_tpy and P/g_pc are set - the "
                f"direct tonnage ({src.M_fixed_tpy:.1f} t/yr) is used and the "
                "demographic parameters are ignored."
            )

    for cfg in configs:
        # Warn if no buyers and no reject destinations defined
        if not cfg.buyers:
            warnings.append(
                f"Config '{cfg.name}': no buyers defined - all recovered mass "
                "will route to unsold disposal"
            )
        if not cfg.processing.reject_destinations:
            warnings.append(
                f"Config '{cfg.name}': no reject_destinations defined - "
                "reject defaults to controlled_landfill"
            )

        # Capacity vs declared capture capability (static upper bound; the
        # binding check happens in processing, which folds overflow into reject).
        acq = cfg.acquisition
        capability = capture_capability_tpy(cfg)
        if _is_k_pre(cfg) and capability > cfg.processing.facility_capacity + SHARE_TOL:
            warnings.append(
                f"Config '{cfg.name}': source-capture capability "
                f"{capability:.1f} t/yr exceeds facility_capacity "
                f"{cfg.processing.facility_capacity:.1f} t/yr - inflow above "
                "capacity will be rejected unprocessed"
            )

        # Structurally inactive acquisition pathway (mode declared, no capability).
        # Empty selectivity is NO LONGER a problem - it means uniform capture over
        # all accessible materials (Eq 7.4), a valid and common configuration.
        if _is_k_pre(cfg) and capability <= 0:
            warnings.append(
                f"Config '{cfg.name}': collection_mode includes source capture but "
                "the collection capability (N_cap × q_k × D_k or "
                "capture_capacity_tpy) is zero - the actor will capture nothing"
            )
        if _is_delivery(cfg) and not (
            acq.delivery_shares or acq.delivery_shares_by_material
        ):
            warnings.append(
                f"Config '{cfg.name}': collection_mode includes delivery but no "
                "delivery_shares are defined - the actor will receive nothing"
            )

        # Selectivity entries for materials no source generates have no effect:
        # weights are normalised over accessible (generated) materials only
        # (Eq 7.4), so a "ghost" material is silently ignored - usually a typo or
        # a leftover entry the modeller should remove.
        if _is_k_pre(cfg) and acq.selectivity and source_materials:
            ghost = sorted(set(acq.selectivity) - source_materials)
            if ghost:
                warnings.append(
                    f"Config '{cfg.name}': selectivity targets materials absent "
                    f"from every source ({', '.join(ghost)}) - these entries have "
                    "no effect (they are not collected and do not change other "
                    "materials' shares)."
                )

        # Channel 4 (Eq 11.8): a declared mechanised baseline with no sourced
        # differential earns nothing. WIEGO defines no default sorting factor -
        # it must come from the baseline plant's measured energy - so flag the
        # silent zero rather than inventing a value.
        env = cfg.environmental
        if env.has_mechanised_baseline and env.ef_sorting_diff is None:
            warnings.append(
                f"Config '{cfg.name}': has_mechanised_baseline is set but "
                "ef_sorting_diff is not - Channel 4 (sorting benefit) credits "
                "nothing. Supply a site-specific/cited mechanised-vs-manual "
                "differential (tCO2e/t, negative), or the channel is omitted."
            )

        # -- Workforce / economics cross-module consistency ------------------
        total_headcount = sum(r.headcount for r in cfg.roles)
        if _is_k_pre(cfg) and total_headcount > 0 and acq.N_cap > total_headcount:
            warnings.append(
                f"Config '{cfg.name}': N_cap ({acq.N_cap} collection workers) "
                f"exceeds the total workforce defined in roles ({total_headcount}). "
                "N_cap should count the field-collection subset of the workforce."
            )

        # The payment rule and C_labour are not cross-checked. In the
        # cooperative arrangements this framework represents, members are paid
        # the residual surplus or a living-wage draw while the operation may
        # also carry a separate hired-labour cost (C_labour). Both are valid
        # inputs and the engine accounts for each of them once.

    return errors, warnings
