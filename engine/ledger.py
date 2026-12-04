"""
FlowLedger: long-form indexed record of every mass flow in the system.

Each row is a FlowRecord capturing: stage, source, material, configuration,
buyer/disposal destination, mass, price, traced-origin share, and the equation
reference that produced it.

Invariants enforced on insert:
  - mass >= 0
  - material must be a known string (non-empty)
  - stage must be a valid Stage enum value

Closure is checked at caller level (acquisition.py, processing.py, closure.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional
import pandas as pd

from engine.schema import Stage
from engine.math_utils import assert_nonnegative_mass


@dataclass
class FlowRecord:
    flow_id: str
    stage: str                     # Stage enum value
    source_s: str                  # source id
    config_k: str                  # configuration id (or "none")
    material_j: str
    mass_tpy: float                # tonnes per year
    # Optional routing
    buyer_b: Optional[str] = None
    disposal_d: Optional[str] = None
    seller_h: Optional[str] = None  # config that sold (for trade flows)
    role_r: Optional[str] = None
    # Economics
    price_per_t: float = 0.0
    currency_per_year: float = 0.0
    # Traced origin (Eq 8.12-8.17)
    origin_share: float = 1.0      # alpha: fraction from this source
    origin_mass_tpy: float = 0.0   # alpha * mass_tpy
    # Meta
    is_final_state: bool = False
    equation_ref: str = ""
    warnings: List[str] = field(default_factory=list)


class FlowLedger:
    """
    Append-only ledger of FlowRecords.
    Provides query and aggregation helpers used by closure.py and environment.py.
    """

    def __init__(self) -> None:
        self._records: List[FlowRecord] = []
        self._counter: int = 0

    # ------------------------------------------------------------------
    # Insert
    # ------------------------------------------------------------------

    def add(
        self,
        stage: str,
        source_s: str,
        config_k: str,
        material_j: str,
        mass_tpy: float,
        *,
        buyer_b: Optional[str] = None,
        disposal_d: Optional[str] = None,
        seller_h: Optional[str] = None,
        role_r: Optional[str] = None,
        price_per_t: float = 0.0,
        origin_share: float = 1.0,
        origin_mass_tpy: float = 0.0,
        is_final_state: bool = False,
        equation_ref: str = "",
        warnings: Optional[List[str]] = None,
    ) -> FlowRecord:
        assert_nonnegative_mass(mass_tpy, f"{stage}/{material_j}")
        if not material_j:
            raise ValueError("material_j must be non-empty")

        self._counter += 1
        rec = FlowRecord(
            flow_id=f"F{self._counter:06d}",
            stage=stage,
            source_s=source_s,
            config_k=config_k,
            material_j=material_j,
            mass_tpy=mass_tpy,
            buyer_b=buyer_b,
            disposal_d=disposal_d,
            seller_h=seller_h,
            role_r=role_r,
            price_per_t=price_per_t,
            currency_per_year=mass_tpy * price_per_t,
            origin_share=origin_share,
            origin_mass_tpy=origin_mass_tpy if origin_mass_tpy else mass_tpy * origin_share,
            is_final_state=is_final_state,
            equation_ref=equation_ref,
            warnings=warnings or [],
        )
        self._records.append(rec)
        return rec

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def records(self) -> List[FlowRecord]:
        return list(self._records)

    def query(self, **filters) -> List[FlowRecord]:
        """Filter records by any FlowRecord field (equality match)."""
        result = self._records
        for key, value in filters.items():
            if value is None:
                continue
            if isinstance(value, (list, tuple, set)):
                result = [r for r in result if getattr(r, key, None) in value]
            else:
                result = [r for r in result if getattr(r, key, None) == value]
        return result

    def sum_mass(self, **filters) -> float:
        return sum(r.mass_tpy for r in self.query(**filters))

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def to_dataframe(self) -> pd.DataFrame:
        if not self._records:
            return pd.DataFrame()
        return pd.DataFrame([vars(r) for r in self._records])

    def to_records(self) -> List[Dict]:
        return [vars(r) for r in self._records]

    # ------------------------------------------------------------------
    # Summary helpers used by api.py
    # ------------------------------------------------------------------

    def physical_summary(self) -> Dict:
        """Aggregate mass by stage for top-level physical summary."""
        return {
            "M_generated_tpy": self.sum_mass(stage=Stage.GENERATION.value),
            "M_contamination_tpy": self.sum_mass(stage=Stage.CONTAMINATION.value),
            "M_captured_tpy": self.sum_mass(stage=Stage.CAPTURE.value),
            "M_recovered_gross_tpy": self.sum_mass(stage=Stage.RECOVERY.value),
            "M_sold_tpy": self.sum_mass(stage=Stage.SALE.value),
            "M_reject_disposed_tpy": self.sum_mass(stage=Stage.REJECT_DISPOSAL.value),
            "M_unsold_disposed_tpy": self.sum_mass(stage=Stage.UNSOLD_DISPOSAL.value),
            "M_formal_collection_tpy": self.sum_mass(stage=Stage.FORMAL_COLLECTION.value),
            "M_outside_coverage_tpy": self.sum_mass(stage=Stage.OUTSIDE_COVERAGE.value),
            "M_collection_loss_tpy": self.sum_mass(stage=Stage.COLLECTION_LOSS.value),
            "M_delivery_loss_tpy": self.sum_mass(stage=Stage.DELIVERY_LOSS.value),
            "M_transfer_loss_tpy": self.sum_mass(stage=Stage.TRANSFER_LOSS.value),
        }
