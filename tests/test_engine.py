"""
WasteNODE engine test suite.

Covers the equation unit tests, mass-balance property tests, source attribution,
registry factors, economics and PES, environmental channels, closure, and the
full pipeline. Tests are labelled with the equation they exercise, so a failure
points straight back to the corresponding step of the model formulation.
"""
import pytest
import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from engine.schema import (
    Source, Configuration, GlobalMarketParams,
    AcquisitionParams, ProcessingParams, EconomicParams,
    BuyerAllocation, Role, EnvironmentalParams,
    PaymentRule, BuyerClass, OrgForm, FacilityType,
    CapabilityLevel, CollectionMode, LabourArrangement,
)
from engine.ledger import FlowLedger
from engine.math_utils import (
    allocate_priority_tiers, allocate_proportionally,
    validate_share_sum, relative_error, MASS_TOL, CLOSURE_REL_TOL,
)
from engine.acquisition import compute_acquisition
from engine.processing import compute_processing
from engine.economics import compute_economics
from engine.social import compute_social
from engine.environment import compute_environment
from engine.closure import compute_closure
from engine.orchestrator import run_simulation
import engine.registry as registry


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def make_source(materials=None, P=1000, g_pc=1.0, D=365, c_cont=0.0,
                eta_cov=1.0, eta_col=1.0, sid="S1"):
    if materials is None:
        materials = {"PET": 1.0}
    return Source(
        id=sid, P=P, g_pc=g_pc, D=D, c_cont=c_cont,
        f=materials, eta_cov=eta_cov, eta_col=eta_col,
    )


def make_config(name="K1", priority=1, N_cap=10, q_k=1.0, D_k=300,
                selectivity=None, recovery_rates=None, buyers=None,
                roles=None, payment_rule=PaymentRule.EQUAL_SHARE,
                economics=None, reject_destinations=None):
    if selectivity is None:
        selectivity = {"PET": 1.0}
    if recovery_rates is None:
        recovery_rates = {"PET": 0.9}
    if reject_destinations is None:
        reject_destinations = {"controlled_landfill": 1.0}
    if buyers is None:
        buyers = []
    if roles is None:
        roles = [Role(id="r1", name="Workers", headcount=10)]
    if economics is None:
        economics = EconomicParams(payment_rule=payment_rule)
    return Configuration(
        name=name,
        org_form=OrgForm.OC,
        facility_type=FacilityType.SHED,
        capability_level=CapabilityLevel.L1,
        collection_mode=CollectionMode.SOURCE_CAPTURE,
        labour_arrangement=LabourArrangement.COOPERATIVE,
        acquisition=AcquisitionParams(
            N_cap=N_cap, q_k=q_k, D_k=D_k, priority=priority,
            selectivity=selectivity,
        ),
        processing=ProcessingParams(
            recovery_rates=recovery_rates,
            reject_destinations=reject_destinations,
        ),
        buyers=buyers,
        roles=roles,
        economics=economics,
    )


def make_buyer(bid="B1", shares=None, prices=None, buyer_class=BuyerClass.INDUSTRY_DIRECT):
    if shares is None:
        shares = {"PET": 1.0}
    if prices is None:
        prices = {"PET": 1000.0}
    return BuyerAllocation(
        buyer_id=bid,
        buyer_class=buyer_class,
        material_shares=shares,
        prices_obs=prices,
    )


# ---------------------------------------------------------------------------
# math_utils unit tests
# ---------------------------------------------------------------------------

class TestMathUtils:
    def test_proportional_allocation_under(self):
        """All demands satisfied when total <= available."""
        result = allocate_proportionally(100.0, {"A": 40.0, "B": 30.0})
        assert result["A"] == pytest.approx(40.0)
        assert result["B"] == pytest.approx(30.0)

    def test_proportional_allocation_over(self):
        """Proportional split when total > available."""
        result = allocate_proportionally(50.0, {"A": 40.0, "B": 40.0})
        assert result["A"] == pytest.approx(25.0)
        assert result["B"] == pytest.approx(25.0)
        assert sum(result.values()) == pytest.approx(50.0)

    def test_tiered_allocation_different_tiers(self):
        """Higher priority tier is fully satisfied before lower tier."""
        result = allocate_priority_tiers(
            available=60.0,
            tiered_demands={1: {"K1": 50.0}, 2: {"K2": 50.0}},
        )
        assert result["K1"] == pytest.approx(50.0)
        assert result["K2"] == pytest.approx(10.0)

    def test_tiered_allocation_same_tier_proportional(self):
        """Configurations sharing a tier receive a proportional share of the
        available mass, independent of their listing order."""
        result = allocate_priority_tiers(
            available=36_500.0,
            tiered_demands={2: {"A": 30_000.0, "B": 30_000.0}},
        )
        assert result["A"] == pytest.approx(18_250.0, rel=1e-4)
        assert result["B"] == pytest.approx(18_250.0, rel=1e-4)

    def test_relative_error(self):
        assert relative_error(10.0, 1000.0) == pytest.approx(0.01)
        assert relative_error(0.0, 100.0) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------

class TestSchemaValidation:
    def test_composition_must_sum_to_one(self):
        with pytest.raises(Exception):
            Source(id="S", P=1000, g_pc=1.0, D=365, f={"PET": 0.5, "HDPE": 0.3})

    def test_buyer_shares_over_one_rejected(self):
        """Eq 8.5: over-allocation must be rejected at schema level."""
        with pytest.raises(Exception):
            Configuration(
                name="K",
                org_form=OrgForm.OA,
                facility_type=FacilityType.SHED,
                capability_level=CapabilityLevel.L1,
                collection_mode=CollectionMode.SOURCE_CAPTURE,
                labour_arrangement=LabourArrangement.INFORMAL,
                buyers=[
                    BuyerAllocation(
                        buyer_id="B1",
                        material_shares={"PET": 0.8},
                        prices_obs={"PET": 100.0},
                    ),
                    BuyerAllocation(
                        buyer_id="B2",
                        material_shares={"PET": 0.8},  # total 1.6 > 1.0
                        prices_obs={"PET": 100.0},
                    ),
                ],
            )

    def test_reject_destinations_must_sum_to_one(self):
        with pytest.raises(Exception):
            ProcessingParams(
                recovery_rates={"PET": 0.9},
                reject_destinations={"A": 0.4, "B": 0.4},  # sum=0.8 ≠ 1
            )


# ---------------------------------------------------------------------------
# Eq 7.1-7.2: Generation
# ---------------------------------------------------------------------------

class TestGeneration:
    def test_generation_eq71(self):
        """Eq 7.1: m_gen = P * g_pc * f * (1-c_cont) * D / 1000."""
        src = make_source(P=1000, g_pc=1.0, D=365, c_cont=0.0)
        expected = 1000 * 1.0 * 1.0 * 1.0 * 365 / 1000  # = 365.0 t/yr
        ledger = FlowLedger()
        gen, *_ = compute_acquisition([src], [], ledger)
        assert gen.m_gen["S1"]["PET"] == pytest.approx(expected)

    def test_contamination_eq72(self):
        """Eq 7.2: m_cont = P * g_pc * c_cont * D / 1000."""
        src = make_source(P=1000, g_pc=1.0, D=365, c_cont=0.1)
        ledger = FlowLedger()
        gen, *_ = compute_acquisition([src], [], ledger)
        # dry mass = 1000*1.0*(1.0)*0.9*365/1000 = 328.5
        assert gen.m_gen["S1"]["PET"] == pytest.approx(328.5)
        assert gen.m_cont["S1"] == pytest.approx(36.5)

    def test_no_capture_scenario(self):
        """Single source, no configuration - all mass is uncollected."""
        src = make_source(P=10_000, g_pc=1.0, D=365)
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [], ledger)
        assert not cap.m_cap  # no captures
        # All residual goes to uncollected (eta_cov=1, eta_col=1 → all collected → 0 uncol??)
        # Actually with no configs, residual = generation, all goes to m_col
        # but there's no config to receive it, so it ends in m_col (formally collected but no actor)
        # With eta_cov=1, eta_col=1: m_uncol=0, m_col = m_res (= m_gen)
        assert res.m_res["S1"]["PET"] == pytest.approx(gen.m_gen["S1"]["PET"])


# ---------------------------------------------------------------------------
# Eq 7.7-7.10: Same-tier proportional allocation
# ---------------------------------------------------------------------------

class TestCapture:
    def test_same_tier_proportional(self):
        """Two same-tier configs each desiring 30k from a 36.5k pool split it evenly."""
        src = make_source(P=100_000, g_pc=1.0, D=365, materials={"PET": 1.0})
        # m_gen = 100_000 * 1.0 * 1.0 * 365/1000 = 36_500 t/yr
        cfg_a = make_config("A", priority=2, N_cap=100, q_k=0.274, D_k=300,
                             selectivity={"PET": 1.0})  # ~8220 t
        cfg_b = make_config("B", priority=2, N_cap=100, q_k=0.274, D_k=300,
                             selectivity={"PET": 1.0})
        ledger = FlowLedger()
        gen, cap, *_ = compute_acquisition([src], [cfg_a, cfg_b], ledger)
        cap_a = cap.m_cap.get("A", {}).get("PET", 0)
        cap_b = cap.m_cap.get("B", {}).get("PET", 0)
        # Both have same demand - should be equal
        assert abs(cap_a - cap_b) < 1.0  # within 1 tonne

    def test_higher_priority_served_first(self):
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"PET": 1.0})
        # m_gen = 3650 t/yr
        cfg1 = make_config("P1", priority=1, N_cap=50, q_k=1.0, D_k=300,
                            selectivity={"PET": 1.0})  # wants 15_000 t (more than available)
        cfg2 = make_config("P2", priority=2, N_cap=50, q_k=1.0, D_k=300,
                            selectivity={"PET": 1.0})
        ledger = FlowLedger()
        gen, cap, *_ = compute_acquisition([src], [cfg1, cfg2], ledger)
        cap_p1 = cap.m_cap.get("P1", {}).get("PET", 0)
        cap_p2 = cap.m_cap.get("P2", {}).get("PET", 0)
        # P1 takes all available; P2 gets nothing
        assert cap_p1 == pytest.approx(gen.m_gen["S1"]["PET"], rel=1e-4)
        assert cap_p2 == pytest.approx(0.0, abs=MASS_TOL)


# ---------------------------------------------------------------------------
# Eq 7.4 (W2): selectivity behaviour through the single selectivity_default scalar
# ---------------------------------------------------------------------------

class TestSelectivity:
    def _caps(self, cfg):
        """Capture totals per material for one source-capture config over a
        two-material source (PET 0.5 / HDPE 0.5), demand-limited."""
        src = make_source(P=100_000, g_pc=1.0, D=365,
                          materials={"PET": 0.5, "HDPE": 0.5})
        ledger = FlowLedger()
        gen, cap, *_ = compute_acquisition([src], [cfg], ledger)
        return cap.m_cap.get(cfg.name, {})

    def test_empty_selectivity_captures_uniformly(self):
        """Empty selectivity → uniform capture over all accessible materials,
        not zero. Capability 1000 t splits 500/500 across the two materials."""
        cfg = make_config("K", N_cap=10, q_k=1.0, D_k=100, selectivity={},
                          recovery_rates={"PET": 0.9, "HDPE": 0.9})
        caps = self._caps(cfg)
        assert caps.get("PET", 0.0) == pytest.approx(500.0, rel=1e-6)
        assert caps.get("HDPE", 0.0) == pytest.approx(500.0, rel=1e-6)

    def test_listed_default_zero_is_only_these(self):
        """Listed selectivity with selectivity_default=0 (the default) captures
        only the listed materials - the original, backward-compatible behaviour."""
        cfg = make_config("K", N_cap=10, q_k=1.0, D_k=100,
                          selectivity={"PET": 1.0},
                          recovery_rates={"PET": 0.9, "HDPE": 0.9})
        caps = self._caps(cfg)
        assert caps.get("PET", 0.0) == pytest.approx(1000.0, rel=1e-6)  # full capability
        assert caps.get("HDPE", 0.0) == pytest.approx(0.0, abs=MASS_TOL)

    def test_listed_positive_default_collects_the_rest(self):
        """selectivity_default>0 → listed materials preferred, the rest still
        collected at the default weight. PET weight 1, HDPE weight 0.25 →
        shares 0.8 / 0.2 of the 1000 t capability."""
        cfg = make_config("K", N_cap=10, q_k=1.0, D_k=100,
                          selectivity={"PET": 1.0},
                          recovery_rates={"PET": 0.9, "HDPE": 0.9})
        cfg.acquisition.selectivity_default = 0.25
        caps = self._caps(cfg)
        assert caps.get("PET", 0.0) == pytest.approx(800.0, rel=1e-6)
        assert caps.get("HDPE", 0.0) == pytest.approx(200.0, rel=1e-6)
        assert caps["PET"] == pytest.approx(4.0 * caps["HDPE"], rel=1e-6)

    def test_ghost_material_has_no_effect_on_shares(self):
        """A listed material absent from every source does not consume capability:
        normalisation is over accessible materials only (Eq 7.4)."""
        # Source has PET only; selectivity lists PET plus a ghost (Aluminium).
        src = make_source(P=100_000, g_pc=1.0, D=365, materials={"PET": 1.0})
        cfg = make_config("K", N_cap=10, q_k=1.0, D_k=100,
                          selectivity={"PET": 1.0, "Aluminium": 1.0},
                          recovery_rates={"PET": 0.9})
        ledger = FlowLedger()
        gen, cap, *_ = compute_acquisition([src], [cfg], ledger)
        # PET still receives the full 1000 t capability - the ghost weight is
        # excluded from the denominator (old behaviour would have halved it).
        assert cap.m_cap["K"]["PET"] == pytest.approx(1000.0, rel=1e-6)

    def test_empty_selectivity_does_not_warn_capture_nothing(self):
        """Empty selectivity is valid (uniform capture) and must not trigger the
        'will capture nothing' warning when capability is positive."""
        from engine.validators import validate_simulation
        src = make_source(materials={"PET": 1.0})
        cfg = make_config("K", N_cap=10, q_k=0.5, D_k=300, selectivity={})
        _, warnings = validate_simulation([src], [cfg])
        assert not any("capture nothing" in w for w in warnings), warnings


# ---------------------------------------------------------------------------
# Mass balance property tests
# ---------------------------------------------------------------------------

class TestMassBalance:
    def _run(self, sources, configs, gp=None):
        if gp is None:
            gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition(sources, configs, ledger)
        proc = compute_processing(configs, inflow, gp, ledger)
        closure = compute_closure(ledger, gen, proc)
        return closure, ledger, proc

    def test_no_buyer_mass_does_not_vanish(self):
        """Recovered mass with no buyer must appear as unsold disposal, not vanish."""
        src = make_source(P=100_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=100, q_k=1.0, D_k=300,
                           recovery_rates={"PET": 0.9},
                           buyers=[])  # no buyers
        closure, ledger, proc = self._run([src], [cfg])
        m_rec = sum(proc.recovery.m_rec.get("K1", {}).values())
        m_unsold = ledger.sum_mass(stage="unsold_disposal", config_k="K1")
        # All recovered must appear as unsold disposal
        assert m_rec == pytest.approx(m_unsold, rel=1e-4)
        # Closure must be balanced
        assert closure.is_balanced, f"Closure failed: epsilon={closure.epsilon_cl:.4%}"

    def test_full_pipeline_closure(self):
        """Full pipeline with one buyer: closure must hold."""
        src = make_source(P=50_000, g_pc=1.0, D=365, c_cont=0.05)
        buyer = make_buyer("B1", shares={"PET": 0.8}, prices={"PET": 1000.0})
        cfg = make_config("K1", N_cap=50, q_k=1.0, D_k=300,
                           recovery_rates={"PET": 0.9},
                           buyers=[buyer])
        closure, ledger, proc = self._run([src], [cfg])
        assert closure.is_balanced, (
            f"Closure failed: Delta={closure.Delta_cl:.4f}, eps={closure.epsilon_cl:.4%}"
        )

    def test_multiple_configs_closure(self):
        """Two configs competing for same source - closure must hold."""
        src = make_source(P=100_000, g_pc=1.0, D=365, materials={"PET": 0.6, "HDPE": 0.4})
        b1 = make_buyer("B1", shares={"PET": 1.0, "HDPE": 1.0}, prices={"PET": 800, "HDPE": 600})
        b2 = make_buyer("B2", shares={"PET": 1.0, "HDPE": 1.0}, prices={"PET": 750, "HDPE": 550})
        cfg_a = make_config("A", priority=1, N_cap=30, q_k=0.5, D_k=300,
                             selectivity={"PET": 0.7, "HDPE": 0.3},
                             recovery_rates={"PET": 0.9, "HDPE": 0.85},
                             buyers=[b1])
        cfg_b = make_config("B", priority=2, N_cap=50, q_k=0.5, D_k=300,
                             selectivity={"PET": 0.5, "HDPE": 0.5},
                             recovery_rates={"PET": 0.85, "HDPE": 0.80},
                             buyers=[b2])
        closure, ledger, proc = self._run([src], [cfg_a, cfg_b])
        assert closure.is_balanced, (
            f"Closure failed: Delta={closure.Delta_cl:.4f}, eps={closure.epsilon_cl:.4%}"
        )

    def test_coverage_and_collection_losses_balanced(self):
        """With partial coverage and collection efficiency, closure still holds."""
        src = make_source(P=20_000, g_pc=1.0, D=365, eta_cov=0.6, eta_col=0.7)
        cfg = make_config("K1", N_cap=5, q_k=0.5, D_k=200,
                           buyers=[make_buyer()])
        closure, ledger, proc = self._run([src], [cfg])
        assert closure.is_balanced, (
            f"Closure failed: Delta={closure.Delta_cl:.4f}, eps={closure.epsilon_cl:.4%}"
        )

    def test_internal_trade_closure_and_traced_origin(self):
        """
        Internal trade (Eq 7.22) must conserve mass and carry source attribution:
        a config buying material from another keeps its provenance through to the
        downstream sale (Eq 8.13-8.17).
        """
        src = make_source(P=20_000, g_pc=1.0, D=365, materials={"Aluminium": 1.0})
        seller = Configuration(
            name="Seller",
            collection_mode=CollectionMode.SOURCE_CAPTURE,
            acquisition=AcquisitionParams(N_cap=30, q_k=0.5, D_k=300,
                                          selectivity={"Aluminium": 1.0}),
            processing=ProcessingParams(recovery_rates={"Aluminium": 1.0},
                                        reject_destinations={"controlled_landfill": 1.0},
                                        tau_transfer=0.95),
            buyers=[BuyerAllocation(buyer_id="Buyer", is_internal_trade=True,
                                    material_shares={"Aluminium": 1.0})],
        )
        buyer = Configuration(
            name="Buyer",
            collection_mode=CollectionMode.TRADE,
            processing=ProcessingParams(recovery_rates={"Aluminium": 0.9},
                                        reject_destinations={"controlled_landfill": 1.0}),
            buyers=[BuyerAllocation(buyer_id="Smelter", material_shares={"Aluminium": 1.0},
                                    prices_obs={"Aluminium": 5000.0})],
        )
        closure, ledger, proc = self._run([src], [seller, buyer])
        assert closure.is_balanced, (
            f"Closure failed: Delta={closure.Delta_cl:.4f}, eps={closure.epsilon_cl:.4%}"
        )
        # The buying config's external sale must trace back to the original source.
        buyer_sales = ledger.query(stage="sale", config_k="Buyer")
        assert buyer_sales, "Buyer produced no sales"
        assert {r.source_s for r in buyer_sales} == {"S1"}


# ---------------------------------------------------------------------------
# Eq 8.10, 8.11: Fair-price floor
# ---------------------------------------------------------------------------

class TestFairPrice:
    def test_fair_price_floor_raises_revenue(self):
        """An active fair-price floor lifts the realised price and hence revenue."""
        src = make_source(P=10_000, g_pc=1.0, D=365)
        buyer = BuyerAllocation(
            buyer_id="B1",
            material_shares={"PET": 1.0},
            prices_obs={"PET": 100.0},  # below floor
        )
        cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300,
                           recovery_rates={"PET": 0.9},
                           buyers=[buyer])
        cfg.fair_price_eligible = True

        gp = GlobalMarketParams(fair_price_floors={"PET": 500.0})

        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        econ = compute_economics([cfg], proc, gp)

        # Revenue with floor should be higher than without
        r_mat_with_floor = econ.by_config("K1").R_mat

        gp_no_floor = GlobalMarketParams(fair_price_floors={})
        ledger2 = FlowLedger()
        gen2, cap2, res2, inflow2 = compute_acquisition([src], [cfg], ledger2)
        proc2 = compute_processing([cfg], inflow2, gp_no_floor, ledger2)
        cfg.fair_price_eligible = False
        econ2 = compute_economics([cfg], proc2, gp_no_floor)
        r_mat_no_floor = econ2.by_config("K1").R_mat

        assert r_mat_with_floor > r_mat_no_floor


# ---------------------------------------------------------------------------
# Eq 9.4: Signed net income
# ---------------------------------------------------------------------------

class TestSignedNetIncome:
    def test_negative_net_is_not_clipped(self):
        """Costs above revenue produce a negative net result, not a clamped zero."""
        src = make_source(P=1000, g_pc=0.1, D=100)  # tiny generation
        buyer = make_buyer(prices={"PET": 0.01})  # nearly zero price
        very_high_cost = EconomicParams(
            C_labour=100_000.0,   # 100k/month
            payment_rule=PaymentRule.EQUAL_SHARE,
        )
        cfg = make_config("K1", N_cap=1, q_k=0.001, D_k=100,
                           buyers=[buyer], economics=very_high_cost)

        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        econ = compute_economics([cfg], proc, gp)
        net = econ.by_config("K1").Net
        assert net < 0, f"Expected negative net income, got {net}"


# ---------------------------------------------------------------------------
# Eq 9.8-9.12: Income distribution rules
# ---------------------------------------------------------------------------

class TestIncomeDistribution:
    def _econ(self, payment_rule, roles, buyers=None):
        src = make_source(P=10_000, g_pc=1.0, D=365)
        if buyers is None:
            buyers = [make_buyer(prices={"PET": 1000.0})]
        ep = EconomicParams(payment_rule=payment_rule)
        cfg = make_config("K1", N_cap=20, q_k=0.5, D_k=300,
                           buyers=buyers, roles=roles, economics=ep)
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        return compute_economics([cfg], proc, gp)

    def test_equal_share(self):
        """Eq 9.8: all workers get equal per-worker income."""
        roles = [
            Role(id="r1", name="Sorters", headcount=8),
            Role(id="r2", name="Drivers", headcount=2),
        ]
        econ = self._econ(PaymentRule.EQUAL_SHARE, roles)
        incomes = {ri.role_name: ri.I_per_worker for ri in econ.roles}
        assert incomes["Sorters"] == pytest.approx(incomes["Drivers"], rel=1e-4)

    def test_weighted_share(self):
        """Eq 9.9: higher weight → higher per-worker income."""
        roles = [
            Role(id="r1", name="Supervisors", headcount=2, weight=2.0),
            Role(id="r2", name="Workers", headcount=8, weight=1.0),
        ]
        econ = self._econ(PaymentRule.WEIGHTED_SHARE, roles)
        incomes = {ri.role_name: ri.I_per_worker for ri in econ.roles}
        assert incomes["Supervisors"] > incomes["Workers"]

    def test_salary_rule(self):
        """Eq 9.10: salary rule → income = (W + Bonus) * 12."""
        roles = [
            Role(id="r1", name="Workers", headcount=10,
                 salary_monthly=2000.0, bonus_monthly=200.0),
        ]
        econ = self._econ(PaymentRule.SALARY, roles)
        ri = econ.roles[0]
        assert ri.I_total == pytest.approx(2200.0 * 12, rel=1e-4)

    def test_direct_sale_income_nonzero(self):
        """
        DIRECT_SALE (the OA autonomous picker) distributes the configuration's
        net result to workers, so income per worker is non-zero (§6.2.1, Eq 9.7).
        """
        roles = [Role(id="r1", name="Waste pickers", headcount=10, labour_status="informal")]
        econ = self._econ(PaymentRule.DIRECT_SALE, roles)
        ce = econ.by_config("K1")
        ri = econ.roles[0]
        assert ce.Net > 0.0
        # With zeta unset, net splits equally by headcount.
        assert ri.I_total == pytest.approx(ce.Net / 10, rel=1e-4)
        assert ri.I_total > 0.0

    def test_direct_sale_respects_zeta(self):
        """DIRECT_SALE with role ζ weights distributes net per Eq 9.5/9.7."""
        roles = [
            Role(id="r1", name="Senior", headcount=2, zeta=0.6),
            Role(id="r2", name="Junior", headcount=8, zeta=0.4),
        ]
        econ = self._econ(PaymentRule.DIRECT_SALE, roles)
        ce = econ.by_config("K1")
        incomes = {ri.role_name: ri.I_total for ri in econ.roles}
        assert incomes["Senior"] == pytest.approx(0.6 * ce.Net / 2, rel=1e-4)
        assert incomes["Junior"] == pytest.approx(0.4 * ce.Net / 8, rel=1e-4)


# ---------------------------------------------------------------------------
# Cross-config delivery closure (Eq 7.21 mass-conservation guard)
# ---------------------------------------------------------------------------

class TestDeliveryClosure:
    def test_overallocated_delivery_rejected(self):
        """Σ_k δ_{k,s} > 1 must be rejected - it would create mass (Eq 7.21)."""
        from engine.validators import validate_simulation

        src = make_source(P=10_000, g_pc=1.0, D=365)

        def delivery_cfg(name):
            return Configuration(
                name=name,
                collection_mode=CollectionMode.DELIVERY,
                acquisition=AcquisitionParams(delivery_shares={"S1": 0.8}),
                processing=ProcessingParams(
                    recovery_rates={"PET": 0.9},
                    reject_destinations={"controlled_landfill": 1.0},
                ),
                roles=[Role(id="r1", name="W", headcount=5)],
            )

        errors, _ = validate_simulation([src], [delivery_cfg("K1"), delivery_cfg("K2")])
        assert any("delivery" in e.lower() and "S1" in e for e in errors), errors

    def test_per_material_delivery_override(self):
        """
        Source-segregated delivery: a per-material δ override takes precedence over
        the commingled per-source share (Eq 7.21 with the full j index).
        """
        from engine.acquisition import compute_acquisition
        from engine.processing import compute_processing
        from engine.closure import compute_closure

        src = make_source(P=30_000, g_pc=1.0, D=365,
                          materials={"PET": 0.5, "Glass_Clear": 0.5})
        cfg = Configuration(
            name="MRF",
            collection_mode=CollectionMode.DELIVERY,
            acquisition=AcquisitionParams(
                delivery_shares={"S1": 0.3},                       # commingled fallback
                delivery_shares_by_material={"S1": {"PET": 1.0}},  # PET override
            ),
            processing=ProcessingParams(
                recovery_rates={"PET": 0.9, "Glass_Clear": 0.8},
                reject_destinations={"controlled_landfill": 1.0},
            ),
            buyers=[make_buyer(shares={"PET": 1.0, "Glass_Clear": 1.0},
                               prices={"PET": 1000.0, "Glass_Clear": 100.0})],
            roles=[Role(id="r1", name="W", headcount=5)],
        )
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, GlobalMarketParams(), ledger)
        closure = compute_closure(ledger, gen, proc)

        delivered = {r.material_j: r.mass_tpy for r in ledger.query(stage="delivery")}
        m_col = res.m_col["S1"]
        assert delivered["PET"] == pytest.approx(m_col["PET"], rel=1e-6)
        assert delivered["Glass_Clear"] == pytest.approx(0.3 * m_col["Glass_Clear"], rel=1e-6)
        assert closure.is_balanced

    def test_valid_delivery_split_accepted(self):
        """Σ_k δ_{k,s} ≤ 1 is fine and closes."""
        from engine.validators import validate_simulation

        src = make_source(P=10_000, g_pc=1.0, D=365)

        def delivery_cfg(name, delta):
            return Configuration(
                name=name,
                collection_mode=CollectionMode.DELIVERY,
                acquisition=AcquisitionParams(delivery_shares={"S1": delta}),
                processing=ProcessingParams(
                    recovery_rates={"PET": 0.9},
                    reject_destinations={"controlled_landfill": 1.0},
                ),
                buyers=[make_buyer()],
                roles=[Role(id="r1", name="W", headcount=5)],
            )

        errors, _ = validate_simulation([src], [delivery_cfg("K1", 0.5), delivery_cfg("K2", 0.5)])
        assert not any("delivery" in e.lower() for e in errors), errors


# ---------------------------------------------------------------------------
# PES (Eq 9.15-9.20)
# ---------------------------------------------------------------------------

class TestPES:
    def test_pes_tonne(self):
        """PES_tonne = lambda_t * M_recovered."""
        src = make_source(P=10_000, g_pc=1.0, D=365)
        buyer = make_buyer()
        ep = EconomicParams(pes_lambda_tonne=50.0, payment_rule=PaymentRule.EQUAL_SHARE)
        cfg = make_config("K1", N_cap=10, q_k=1.0, D_k=300, buyers=[buyer], economics=ep)
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        econ = compute_economics([cfg], proc, gp)
        ce = econ.by_config("K1")
        m_rec = sum(proc.recovery.m_rec.get("K1", {}).values())
        assert ce.PES_tonne == pytest.approx(50.0 * m_rec, rel=1e-4)

    def test_pes_cap(self):
        """PES total must not exceed PES_cap."""
        src = make_source(P=100_000, g_pc=1.0, D=365)
        buyer = make_buyer()
        ep = EconomicParams(
            pes_lambda_tonne=1000.0,  # would produce huge PES
            pes_cap=10_000.0,
            payment_rule=PaymentRule.EQUAL_SHARE,
        )
        cfg = make_config("K1", N_cap=100, q_k=1.0, D_k=300, buyers=[buyer], economics=ep)
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        econ = compute_economics([cfg], proc, gp)
        assert econ.by_config("K1").PES_total <= 10_000.0 + 1e-4


# ---------------------------------------------------------------------------
# Environment (Ch. 11)
# ---------------------------------------------------------------------------

class TestEnvironment:
    def test_channel2_nonzero_for_sold_mass(self):
        """Channel 2 substitution credit is non-zero when recovered mass is sold."""
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Aluminium": 1.0})
        buyer = BuyerAllocation(
            buyer_id="B1",
            material_shares={"Aluminium": 1.0},
            prices_obs={"Aluminium": 5000.0},
        )
        cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300,
                           selectivity={"Aluminium": 1.0},
                           recovery_rates={"Aluminium": 0.95},
                           buyers=[buyer])
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        env = compute_environment([cfg], cap, proc, ledger)

        la = env.layer_a[0]
        assert la.E2_substitution < 0.0, (
            f"Expected negative (avoided) Channel 2, got {la.E2_substitution}"
        )

    def test_channel1_nonzero_for_biodegradable(self):
        """Channel 1 must be non-zero for biodegradable materials."""
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Organic_Food": 1.0})
        buyer = BuyerAllocation(
            buyer_id="B1",
            material_shares={"Organic_Food": 1.0},
            prices_obs={"Organic_Food": 50.0},
        )
        cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300,
                           selectivity={"Organic_Food": 1.0},
                           recovery_rates={"Organic_Food": 0.7},
                           buyers=[buyer])
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        env = compute_environment([cfg], cap, proc, ledger)

        la = env.layer_a[0]
        assert la.E1_avoided_ch4 < 0.0, (
            f"Expected negative (avoided) Channel 1, got {la.E1_avoided_ch4}"
        )

    def test_channel1_matches_doc_formula(self):
        """
        Eq 11.4: L0 = MCF·DOC·DOC_f·F·(16/12); EF1 = L0·GWP_CH4.
        DOC_f is included and no oxidation term is applied.
        """
        # Paper: DOC=0.40, MCF=1.0, F=0.5, DOC_f=0.5, GWP=27.9
        expected = 0.40 * 0.5 * 1.0 * 0.5 * (16.0 / 12.0) * 27.9
        assert registry.ch1_ef("Paper") == pytest.approx(expected, rel=1e-9)
        # Non-biodegradable materials have no Channel-1 factor.
        assert registry.ch1_ef("PET") == pytest.approx(0.0)

    def test_efsub_matches_documented_values(self):
        """Eq 11.6: substitution factors are the WIEGO calculator's selected
        values (Emission Factors!B14:D26), stored negative = avoided, kg→t."""
        assert registry.efsub("Aluminium") == pytest.approx(-11.100, rel=1e-6)
        assert registry.efsub("PET") == pytest.approx(-2.192, rel=1e-6)
        assert registry.efsub("Steel") == pytest.approx(-0.862, rel=1e-6)
        assert registry.efsub("Glass_Clear") == pytest.approx(-0.480, rel=1e-6)
        # Textiles takes the tool value of 2181 (Turner 2015); this guards
        # against the digit transposition 2818.
        assert registry.efsub("Textiles") == pytest.approx(-2.181, rel=1e-6)
        # PS (absent from the tool) → WIEGO PDF Table 5, Progres 2008 = 1700.
        assert registry.efsub("PS") == pytest.approx(-1.700, rel=1e-6)
        # W1b: Wood has no virgin-substitution factor in WIEGO or SWEET → 0.
        assert registry.efsub("Wood") == pytest.approx(0.0, abs=1e-12)

    def test_rubber_leather_non_degradable(self):
        """W1b: both SWEET and WIEGO exclude rubber/leather from landfill DOC, so
        it earns no Channel-1 credit, while keeping its substitution factor."""
        assert registry.get("Rubber_Leather").is_biodegradable is False
        assert registry.ch1_ef("Rubber_Leather") == pytest.approx(0.0)
        assert registry.efsub("Rubber_Leather") == pytest.approx(-0.636, rel=1e-6)

    def test_channel5_open_burning_matches_wiego_method(self):
        """Eq 11.9 / W1b: EF_open_burning = per-material fossil CO2
        (dm·CF·FCF·OF·44/12) + flat CH4/N2O/BC, biogenic CO2 excluded.
        Recompute independently and compare."""
        flat = (6.5 * registry.GWP_CH4 + 0.15 * registry.GWP_N2O
                + 0.65 * registry.GWP_BC) / 1000.0
        k = registry.OF_OPEN_BURN * (44.0 / 12.0)
        # Plastic (per-polymer carbon): PVC must be lower than PE (chlorine).
        assert registry.ef_open_burning("PVC") == pytest.approx(0.384 * k + flat, rel=1e-6)
        assert registry.ef_open_burning("HDPE") == pytest.approx(0.857 * k + flat, rel=1e-6)
        assert registry.ef_open_burning("PVC") < registry.ef_open_burning("HDPE")
        # Paper: dm 0.9, CF 0.46, FCF 0.01 (mostly biogenic → near the flat term).
        assert registry.ef_open_burning("Paper") == pytest.approx(0.9 * 0.46 * 0.01 * k + flat, rel=1e-6)
        # Biogenic-only materials contribute only the flat combustion term.
        assert registry.ef_open_burning("Wood") == pytest.approx(flat, rel=1e-9)
        assert registry.ef_open_burning("Organic_Food") == pytest.approx(flat, rel=1e-9)
        # Non-combustibles are never burned → zero.
        assert registry.ef_open_burning("Aluminium") == pytest.approx(0.0)
        assert registry.ef_open_burning("Glass_Clear") == pytest.approx(0.0)

    def test_channel4_no_credit_without_differential(self):
        """W1b: a mechanised baseline with no ef_sorting_diff earns nothing
        (WIEGO defines no default sorting factor) and the validators warn."""
        from engine.validators import validate_simulation
        src = make_source(P=10_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300, buyers=[make_buyer()])
        cfg.environmental = EnvironmentalParams(has_mechanised_baseline=True)
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        env = compute_environment([cfg], cap, proc, ledger)
        assert env.layer_a[0].E4_sorting == pytest.approx(0.0)
        _, warnings = validate_simulation([src], [cfg])
        assert any("ef_sorting_diff" in w for w in warnings), warnings

    def test_channel4_credit_with_explicit_differential(self):
        """An explicit (sourced) differential does produce a Channel-4 credit."""
        src = make_source(P=10_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300, buyers=[make_buyer()])
        cfg.environmental = EnvironmentalParams(
            has_mechanised_baseline=True, ef_sorting_diff=-0.01)
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        env = compute_environment([cfg], cap, proc, ledger)
        assert env.layer_a[0].E4_sorting < 0.0

    def test_channel5_gated_off_by_default(self):
        """
        Eq 11.9: avoided open burning must not be credited unless the modeller
        declares an open-burning baseline - otherwise it double-counts the
        disposal counterfactual already credited by Channel 1.
        """
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Organic_Food": 1.0})
        buyer = BuyerAllocation(buyer_id="B1", material_shares={"Organic_Food": 1.0},
                                prices_obs={"Organic_Food": 50.0})
        base_kwargs = dict(N_cap=20, q_k=1.0, D_k=300,
                           selectivity={"Organic_Food": 1.0},
                           recovery_rates={"Organic_Food": 0.7}, buyers=[buyer])
        gp = GlobalMarketParams()

        def run(open_burn_baseline):
            cfg = make_config("K1", **base_kwargs)
            cfg.environmental = EnvironmentalParams(has_open_burning_baseline=open_burn_baseline)
            ledger = FlowLedger()
            gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
            proc = compute_processing([cfg], inflow, gp, ledger)
            return compute_environment([cfg], cap, proc, ledger).layer_a[0]

        assert run(False).E5_open_burning == pytest.approx(0.0)
        assert run(True).E5_open_burning < 0.0

    def test_layer_a_and_layer_b_are_separate(self):
        """Layer A and Layer B must be reported as separate objects."""
        src = make_source(P=5_000, g_pc=1.0, D=365)
        cfg = make_config("K1", buyers=[make_buyer()])
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        env = compute_environment([cfg], cap, proc, ledger)
        # Must have separate lists
        assert len(env.layer_a) == 1
        assert len(env.layer_b) == 1
        assert env.layer_a[0].config_name == env.layer_b[0].config_name


# ---------------------------------------------------------------------------
# Scientific-integrity checks: diversion basis, counterfactual exclusivity,
# LFG recovery, capacity enforcement, trade economics, and schema physical bounds.
# ---------------------------------------------------------------------------

class TestDiversionBasis:
    """Channels 1/5 must credit only mass that actually leaves the waste stream."""

    def _env(self, cfg, src):
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        env = compute_environment([cfg], cap, proc, ledger)
        return env.layer_a[0], ledger

    def test_no_sale_no_channel1_credit(self):
        """Captured biodegradable mass that is fully rejected/unsold back to
        landfill produces the same landfill CH4 as the counterfactual: zero credit."""
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Organic_Food": 1.0})
        cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300,
                          selectivity={"Organic_Food": 1.0},
                          recovery_rates={"Organic_Food": 0.7},
                          buyers=[])  # nothing sold
        la, _ = self._env(cfg, src)
        assert la.E1_avoided_ch4 == pytest.approx(0.0, abs=1e-9)

    def test_channel1_scales_with_sold_mass(self):
        """E1 = -m_sold * ch1_ef(j) when R = OX = 0."""
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Organic_Food": 1.0})
        buyer = BuyerAllocation(buyer_id="B1", material_shares={"Organic_Food": 1.0},
                                prices_obs={"Organic_Food": 50.0})
        cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300,
                          selectivity={"Organic_Food": 1.0},
                          recovery_rates={"Organic_Food": 0.7},
                          buyers=[buyer])
        la, ledger = self._env(cfg, src)
        m_sold = ledger.sum_mass(stage="sale", config_k="K1")
        expected = -m_sold * registry.ch1_ef("Organic_Food")
        assert la.E1_avoided_ch4 == pytest.approx(expected, rel=1e-9)

    def test_delivery_config_earns_channel1(self):
        """Delivered material that is recovered and sold is diverted from
        municipal disposal - delivery-mode actors must earn Channel 1 credit."""
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Paper": 1.0})
        cfg = Configuration(
            name="MRF",
            collection_mode=CollectionMode.DELIVERY,
            acquisition=AcquisitionParams(delivery_shares={"S1": 1.0}),
            processing=ProcessingParams(recovery_rates={"Paper": 0.5},
                                        reject_destinations={"controlled_landfill": 1.0}),
            buyers=[BuyerAllocation(buyer_id="Mill", material_shares={"Paper": 1.0},
                                    prices_obs={"Paper": 300.0})],
            roles=[Role(id="r1", name="W", headcount=5)],
        )
        la, _ = self._env(cfg, src)
        assert la.E1_avoided_ch4 < 0.0

    def test_counterfactual_exclusivity(self):
        """Declaring an open-burning baseline must disable Channel 1 - one tonne
        carries exactly one disposal counterfactual."""
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Organic_Food": 1.0})
        buyer = BuyerAllocation(buyer_id="B1", material_shares={"Organic_Food": 1.0},
                                prices_obs={"Organic_Food": 50.0})
        cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300,
                          selectivity={"Organic_Food": 1.0},
                          recovery_rates={"Organic_Food": 0.7},
                          buyers=[buyer])
        cfg.environmental = EnvironmentalParams(has_open_burning_baseline=True)
        la, _ = self._env(cfg, src)
        assert la.E1_avoided_ch4 == pytest.approx(0.0, abs=1e-9)
        assert la.E5_open_burning < 0.0

    def test_lfg_recovery_scales_credit(self):
        """Avoided CH4 = generated CH4 x (1-R) x (1-OX): a landfill capturing
        half its biogas halves the diversion credit."""
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Organic_Food": 1.0})
        buyer = BuyerAllocation(buyer_id="B1", material_shares={"Organic_Food": 1.0},
                                prices_obs={"Organic_Food": 50.0})

        def run(R, OX):
            cfg = make_config("K1", N_cap=20, q_k=1.0, D_k=300,
                              selectivity={"Organic_Food": 1.0},
                              recovery_rates={"Organic_Food": 0.7},
                              buyers=[buyer])
            cfg.environmental = EnvironmentalParams(
                landfill_gas_recovery_fraction=R, landfill_oxidation_factor=OX)
            la, _ = self._env(cfg, src)
            return la.E1_avoided_ch4

        base = run(0.0, 0.0)
        assert run(0.5, 0.0) == pytest.approx(0.5 * base, rel=1e-9)
        assert run(0.5, 0.1) == pytest.approx(0.5 * 0.9 * base, rel=1e-9)

    def test_layer_b_includes_municipal_system(self):
        """Formally collected mass that no config receives must appear in the
        whole-system operational inventory."""
        src = make_source(P=50_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=5, q_k=0.1, D_k=200, buyers=[make_buyer()])
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        env = compute_environment([cfg], cap, proc, ledger)
        names = [lb.config_name for lb in env.layer_b]
        assert "municipal_system" in names
        municipal = next(lb for lb in env.layer_b if lb.config_name == "municipal_system")
        m_formal = ledger.sum_mass(stage="formal_collection")
        assert municipal.B_total == pytest.approx(m_formal * (0.01 + 0.002), rel=1e-9)

    def test_layer_b_transport_covers_delivery_inflow(self):
        """The per-tonne transport EF applies to delivered mass too, not only
        to source-captured mass."""
        src = make_source(P=10_000, g_pc=1.0, D=365, materials={"Paper": 1.0})
        cfg = Configuration(
            name="MRF",
            collection_mode=CollectionMode.DELIVERY,
            acquisition=AcquisitionParams(delivery_shares={"S1": 1.0}),
            processing=ProcessingParams(recovery_rates={"Paper": 0.5},
                                        reject_destinations={"controlled_landfill": 1.0}),
            roles=[Role(id="r1", name="W", headcount=5)],
        )
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        env = compute_environment([cfg], cap, proc, ledger)
        lb = next(l for l in env.layer_b if l.config_name == "MRF")
        m_delivered = ledger.sum_mass(stage="delivery", config_k="MRF")
        assert lb.B_transport == pytest.approx(m_delivered * 0.01, rel=1e-9)


class TestFacilityCapacity:
    def test_capacity_caps_recovery_and_conserves_mass(self):
        """Inflow above the annual throughput capacity cannot be sorted: it
        leaves as reject, and the balance still closes."""
        src = make_source(P=100_000, g_pc=1.0, D=365)  # 36,500 t available
        cfg = make_config("K1", N_cap=100, q_k=1.0, D_k=300,  # wants 30,000 t
                          recovery_rates={"PET": 0.9},
                          buyers=[make_buyer()])
        cfg.processing.facility_capacity = 1000.0

        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        closure = compute_closure(ledger, gen, proc)

        m_rec = sum(proc.recovery.m_rec.get("K1", {}).values())
        # At most rho x capacity can be recovered.
        assert m_rec <= 0.9 * 1000.0 + 1e-6
        assert m_rec == pytest.approx(0.9 * 1000.0, rel=1e-6)
        assert closure.is_balanced, (
            f"Closure failed: Delta={closure.Delta_cl:.4f}, eps={closure.epsilon_cl:.4%}"
        )

    def test_unconstrained_capacity_unchanged(self):
        """Default (effectively infinite) capacity must not alter recovery."""
        src = make_source(P=10_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=10, q_k=0.5, D_k=300, buyers=[make_buyer()])
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        m_in = sum(inflow.m_in.get("K1", {}).values())
        m_rec = sum(proc.recovery.m_rec.get("K1", {}).values())
        assert m_rec == pytest.approx(0.9 * m_in, rel=1e-9)


class TestTradeEconomics:
    def _run_trade(self, price=2000.0, tau=0.95):
        src = make_source(P=20_000, g_pc=1.0, D=365, materials={"Aluminium": 1.0})
        seller = Configuration(
            name="Seller",
            collection_mode=CollectionMode.SOURCE_CAPTURE,
            acquisition=AcquisitionParams(N_cap=30, q_k=0.5, D_k=300,
                                          selectivity={"Aluminium": 1.0}),
            processing=ProcessingParams(recovery_rates={"Aluminium": 1.0},
                                        reject_destinations={"controlled_landfill": 1.0},
                                        tau_transfer=tau),
            buyers=[BuyerAllocation(buyer_id="Buyer", is_internal_trade=True,
                                    material_shares={"Aluminium": 1.0},
                                    prices_obs={"Aluminium": price})],
            roles=[Role(id="r1", name="W", headcount=5)],
        )
        buyer = Configuration(
            name="Buyer",
            collection_mode=CollectionMode.TRADE,
            processing=ProcessingParams(recovery_rates={"Aluminium": 0.9},
                                        reject_destinations={"controlled_landfill": 1.0}),
            buyers=[BuyerAllocation(buyer_id="Smelter", material_shares={"Aluminium": 1.0},
                                    prices_obs={"Aluminium": 5000.0})],
            roles=[Role(id="r1", name="W", headcount=5)],
        )
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [seller, buyer], ledger)
        proc = compute_processing([seller, buyer], inflow, gp, ledger)
        econ = compute_economics([seller, buyer], proc, gp, None, ledger)
        return econ, ledger

    def test_seller_earns_trade_revenue(self):
        """Mass sold through internal trade is a commercial sale (Eq 9.1):
        the seller's material revenue must be non-zero."""
        econ, ledger = self._run_trade(price=2000.0, tau=0.95)
        seller_ce = econ.by_config("Seller")
        m_received = ledger.sum_mass(stage="trade_inbound", config_k="Buyer")
        assert seller_ce.R_mat_trade == pytest.approx(m_received * 2000.0, rel=1e-6)
        assert seller_ce.R_mat == pytest.approx(seller_ce.R_mat_trade, rel=1e-6)

    def test_trade_money_conserved(self):
        """The buyer pays exactly what the seller earns: money is neither
        created nor destroyed by the transfer."""
        econ, _ = self._run_trade()
        seller_ce = econ.by_config("Seller")
        buyer_ce = econ.by_config("Buyer")
        assert buyer_ce.C_buy_trade == pytest.approx(seller_ce.R_mat_trade, rel=1e-9)
        assert buyer_ce.C_buy == pytest.approx(buyer_ce.C_buy_trade, rel=1e-9)

    def test_priced_trade_without_ledger_is_neutral(self):
        """Direct calls made without a ledger keep trade financially neutral."""
        src = make_source(P=20_000, g_pc=1.0, D=365, materials={"Aluminium": 1.0})
        cfg = make_config("K1", N_cap=10, q_k=0.5, D_k=300,
                          selectivity={"Aluminium": 1.0},
                          recovery_rates={"Aluminium": 1.0},
                          buyers=[])
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        econ = compute_economics([cfg], proc, gp)  # no ledger passed
        assert econ.by_config("K1").R_mat_trade == 0.0


class TestSchemaPhysicalBounds:
    def test_recovery_rate_above_one_rejected(self):
        """rho > 1 would create mass (Eq 8.1) - must be rejected at schema level."""
        with pytest.raises(Exception):
            ProcessingParams(recovery_rates={"PET": 1.2})

    def test_negative_recovery_rate_rejected(self):
        with pytest.raises(Exception):
            ProcessingParams(recovery_rates={"PET": -0.1})

    def test_transport_loss_above_one_rejected(self):
        with pytest.raises(Exception):
            AcquisitionParams(transport_loss_fraction=1.5)

    def test_tau_transfer_above_one_rejected(self):
        with pytest.raises(Exception):
            ProcessingParams(tau_transfer=1.1)

    def test_negative_buyer_share_rejected(self):
        with pytest.raises(Exception):
            BuyerAllocation(buyer_id="B", material_shares={"PET": -0.2})

    def test_impossible_operating_days_rejected(self):
        with pytest.raises(Exception):
            AcquisitionParams(D_k=400)
        with pytest.raises(Exception):
            Source(id="S", P=100, g_pc=1.0, D=400, f={"PET": 1.0})


# ---------------------------------------------------------------------------
# Input architecture: dual mass-specification modes, L0 pass-through semantics,
# identity uniqueness, and consistency warnings.
# ---------------------------------------------------------------------------

class TestSourceInputModes:
    def test_fixed_tonnage_mode(self):
        """M_fixed_tpy is the authoritative total: generation = M x f x (1-c_cont)."""
        src = Source(id="S1", M_fixed_tpy=1000.0, c_cont=0.1,
                     f={"PET": 0.6, "Paper": 0.4})
        ledger = FlowLedger()
        gen, *_ = compute_acquisition([src], [], ledger)
        assert gen.m_gen["S1"]["PET"] == pytest.approx(1000.0 * 0.6 * 0.9)
        assert gen.m_gen["S1"]["Paper"] == pytest.approx(1000.0 * 0.4 * 0.9)
        assert gen.m_cont["S1"] == pytest.approx(100.0)

    def test_fixed_tonnage_overrides_demographic(self):
        """When both modes are set, the measured tonnage wins."""
        src = Source(id="S1", P=50_000, g_pc=1.0, D=365,
                     M_fixed_tpy=500.0, f={"PET": 1.0})
        ledger = FlowLedger()
        gen, *_ = compute_acquisition([src], [], ledger)
        assert gen.m_gen["S1"]["PET"] == pytest.approx(500.0)

    def test_source_without_any_mass_mode_rejected(self):
        """A source with neither P/g_pc nor M_fixed_tpy has no defined mass."""
        with pytest.raises(Exception):
            Source(id="S1", f={"PET": 1.0})

    def test_fixed_tonnage_closure(self):
        src = Source(id="S1", M_fixed_tpy=2000.0, c_cont=0.05, f={"PET": 1.0})
        cfg = make_config("K1", N_cap=10, q_k=0.5, D_k=300, buyers=[make_buyer()])
        result = run_simulation([src], [cfg], GlobalMarketParams())
        assert result["summaries"]["closure"]["is_balanced"]


class TestCaptureCapabilityModes:
    def test_direct_capability_sets_demand(self):
        """capture_capacity_tpy replaces N_cap x q_k x D_k as the capability."""
        src = make_source(P=100_000, g_pc=1.0, D=365)  # 36,500 t available
        cfg = make_config("K1", N_cap=0, q_k=0.0, D_k=300)
        cfg.acquisition.capture_capacity_tpy = 5000.0
        ledger = FlowLedger()
        gen, cap, *_ = compute_acquisition([src], [cfg], ledger)
        assert cap.m_des["K1"]["PET"] == pytest.approx(5000.0)
        assert cap.m_cap["K1"]["PET"] == pytest.approx(5000.0)

    def test_direct_capability_takes_precedence(self):
        """When both bases are given, the direct annual capability wins."""
        src = make_source(P=100_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=100, q_k=1.0, D_k=300)  # 30,000 t bottom-up
        cfg.acquisition.capture_capacity_tpy = 1000.0
        ledger = FlowLedger()
        gen, cap, *_ = compute_acquisition([src], [cfg], ledger)
        assert cap.m_cap["K1"]["PET"] == pytest.approx(1000.0)


class TestL0PassThrough:
    def test_l0_defaults_to_pass_through(self):
        """An L0 (direct sale) actor that sets no recovery rate sells what it
        acquires instead of silently rejecting 100% of it."""
        src = make_source(P=10_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=10, q_k=0.5, D_k=300,
                          recovery_rates={},  # nothing declared
                          buyers=[make_buyer()])
        cfg.capability_level = CapabilityLevel.L0
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        m_in = sum(inflow.m_in.get("K1", {}).values())
        m_rec = sum(proc.recovery.m_rec.get("K1", {}).values())
        assert m_rec == pytest.approx(m_in, rel=1e-9)

    def test_l0_explicit_rate_takes_precedence(self):
        """Explicit handling-loss rates still apply at L0 (Sao Carlos waste pickers)."""
        src = make_source(P=10_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=10, q_k=0.5, D_k=300,
                          recovery_rates={"PET": 0.9},
                          buyers=[make_buyer()])
        cfg.capability_level = CapabilityLevel.L0
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        m_in = sum(inflow.m_in.get("K1", {}).values())
        m_rec = sum(proc.recovery.m_rec.get("K1", {}).values())
        assert m_rec == pytest.approx(0.9 * m_in, rel=1e-9)

    def test_l1_still_defaults_to_zero(self):
        """At L1+ recovery requires a declared sorting efficiency."""
        src = make_source(P=10_000, g_pc=1.0, D=365)
        cfg = make_config("K1", N_cap=10, q_k=0.5, D_k=300,
                          recovery_rates={}, buyers=[make_buyer()])
        assert cfg.capability_level in ("L1", CapabilityLevel.L1)
        gp = GlobalMarketParams()
        ledger = FlowLedger()
        gen, cap, res, inflow = compute_acquisition([src], [cfg], ledger)
        proc = compute_processing([cfg], inflow, gp, ledger)
        m_rec = sum(proc.recovery.m_rec.get("K1", {}).values())
        assert m_rec == pytest.approx(0.0, abs=MASS_TOL)


class TestIdentityAndConsistencyChecks:
    def test_duplicate_config_names_rejected(self):
        from engine.validators import validate_simulation
        src = make_source()
        errors, _ = validate_simulation(
            [src], [make_config("Same"), make_config("Same")])
        assert any("Duplicate configuration name" in e for e in errors)

    def test_duplicate_source_ids_rejected(self):
        from engine.validators import validate_simulation
        errors, _ = validate_simulation(
            [make_source(sid="S1"), make_source(sid="S1")], [make_config("K1")])
        assert any("Duplicate source id" in e for e in errors)

    def test_payment_rule_with_labour_cost_does_not_warn(self):
        """A member draw (salary rule) or a share distribution combined with a
        separate hired-labour cost is a valid cooperative arrangement, so the
        validator raises no warning for either combination."""
        from engine.validators import validate_simulation
        src = make_source()
        roles = [Role(id="r1", name="Staff", headcount=10, salary_monthly=2000.0)]
        cfg_salary = make_config("K1", roles=roles,
                                 economics=EconomicParams(payment_rule=PaymentRule.SALARY,
                                                          C_labour=0.0))
        _, warnings = validate_simulation([src], [cfg_salary])
        assert not any("salary bill" in w or "counted twice" in w for w in warnings)

        cfg_share = make_config("K2", roles=roles,
                                economics=EconomicParams(payment_rule=PaymentRule.EQUAL_SHARE,
                                                         C_labour=5000.0))
        _, warnings = validate_simulation([src], [cfg_share])
        assert not any("counted twice" in w for w in warnings)

    def test_ncap_exceeding_workforce_warns(self):
        from engine.validators import validate_simulation
        src = make_source()
        roles = [Role(id="r1", name="W", headcount=5)]
        cfg = make_config("K1", N_cap=20, q_k=0.5, D_k=300, roles=roles)
        _, warnings = validate_simulation([src], [cfg])
        assert any("N_cap" in w and "workforce" in w for w in warnings)

    def test_ghost_selectivity_warns(self):
        """Capture effort on materials no source generates is flagged."""
        from engine.validators import validate_simulation
        src = make_source(materials={"PET": 1.0})
        cfg = make_config("K1", N_cap=10, q_k=0.5, D_k=300,
                          selectivity={"PET": 1.0, "Aluminium": 1.0},
                          recovery_rates={"PET": 0.9, "Aluminium": 0.9})
        _, warnings = validate_simulation([src], [cfg])
        assert any("absent from every source" in w for w in warnings)


# ---------------------------------------------------------------------------
# Closure (Ch. 12)
# ---------------------------------------------------------------------------

class TestClosure:
    def test_closure_called_always(self):
        """Closure must execute and return a result."""
        src = make_source()
        cfg = make_config("K1", buyers=[make_buyer()])
        result = run_simulation([src], [cfg], GlobalMarketParams())
        assert "summaries" in result
        assert "closure" in result["summaries"]
        cl = result["summaries"]["closure"]
        assert "epsilon_cl" in cl

    def test_closure_balanced_for_basic_scenario(self):
        src = make_source(P=50_000, g_pc=1.0, D=365, c_cont=0.1)
        buyer = make_buyer(shares={"PET": 0.7}, prices={"PET": 800.0})
        cfg = make_config("K1", N_cap=30, q_k=0.8, D_k=300,
                           recovery_rates={"PET": 0.85}, buyers=[buyer])
        result = run_simulation([src], [cfg], GlobalMarketParams())
        cl = result["summaries"]["closure"]
        assert cl["is_balanced"], (
            f"Closure failed: Delta={cl['Delta_cl_tpy']:.4f}, "
            f"epsilon={cl['epsilon_cl']:.4%}"
        )


# ---------------------------------------------------------------------------
# Smoke test: full pipeline via run_simulation
# ---------------------------------------------------------------------------

class TestFullPipeline:
    def test_multi_source_multi_config(self):
        src1 = make_source(P=50_000, g_pc=1.2, D=365, sid="S1",
                           materials={"PET": 0.6, "Aluminium": 0.4})
        src2 = make_source(P=30_000, g_pc=0.8, D=365, sid="S2",
                           materials={"PET": 0.7, "Aluminium": 0.3})
        b1 = BuyerAllocation(
            buyer_id="Market1",
            material_shares={"PET": 1.0, "Aluminium": 1.0},
            prices_obs={"PET": 800.0, "Aluminium": 5000.0},
        )
        cfg_a = Configuration(
            name="Coop_A",
            org_form=OrgForm.OC,
            facility_type=FacilityType.SHED,
            capability_level=CapabilityLevel.L1,
            collection_mode=CollectionMode.SOURCE_CAPTURE,
            labour_arrangement=LabourArrangement.COOPERATIVE,
            fair_price_eligible=True,
            acquisition=AcquisitionParams(
                N_cap=20, q_k=0.5, D_k=280, priority=1,
                selectivity={"PET": 0.7, "Aluminium": 0.3},
            ),
            processing=ProcessingParams(
                recovery_rates={"PET": 0.88, "Aluminium": 0.95},
                reject_destinations={"controlled_landfill": 0.8, "composting": 0.2},
            ),
            buyers=[b1],
            roles=[
                Role(id="r1", name="Sorters", headcount=15, weight=1.0),
                Role(id="r2", name="Drivers", headcount=5, weight=1.5),
            ],
            economics=EconomicParams(
                R_contract=5000.0,
                C_labour=20_000.0,
                C_maintenance=2000.0,
                payment_rule=PaymentRule.WEIGHTED_SHARE,
                pes_lambda_tonne=30.0,
            ),
        )

        gp = GlobalMarketParams(
            fair_price_floors={"PET": 600.0},
            min_wage_monthly=1412.0,
        )
        result = run_simulation([src1, src2], [cfg_a], gp)

        assert result["errors"] == []
        cl = result["summaries"]["closure"]
        assert cl["is_balanced"], f"Closure failed: {cl}"
        assert result["summaries"]["closure"]["M_gen_tpy"] > 0
