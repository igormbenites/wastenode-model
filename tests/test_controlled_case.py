"""
Controlled synthetic case: the engine must reproduce, exactly, the closed-form
hand calculation in examples/verify_controlled_case.py (88 checks spanning
acquisition, tiered competition, selectivity_default, recovery semantics,
markets, fair-price floors, internal trade, economics, income rules, both
environmental layers, and closure).
"""
from examples.verify_controlled_case import run_case, check


def test_controlled_case_matches_closed_form():
    res = run_case()
    mismatches = check(res)
    assert not mismatches, "\n".join(
        f"{label}: expected {exp!r}, engine {act!r}" for label, exp, act in mismatches
    )


def test_controlled_case_runs_clean():
    res = run_case()
    assert not res.get("errors")
    assert res["summaries"]["closure"]["is_balanced"]
