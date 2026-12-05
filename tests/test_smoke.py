"""Import and numerical-helper smoke test for the engine package."""
from engine.math_utils import safe_divide


def test_safe_divide():
    assert safe_divide(10, 2) == 5.0
    assert safe_divide(10, 0) == 0.0
