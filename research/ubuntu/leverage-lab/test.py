"""Run the leverage-exploration engine's tests:  python -B test.py   (add -v for detail)."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tests"))

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(str(HERE / "tests"), pattern="test_*.py")
    res = unittest.TextTestRunner(verbosity=2 if "-v" in sys.argv else 1).run(suite)
    sys.exit(0 if res.wasSuccessful() else 1)
