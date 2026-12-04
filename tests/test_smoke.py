# tests/test_smoke.py
from engine.math_utils import safe_divide

def test_safe_divide():
    assert safe_divide(10, 2) == 5.0
    assert safe_divide(10, 0) == 0.0
    print("Smoke test passed! The new setup is working perfectly.")

if __name__ == "__main__":
    test_safe_divide()