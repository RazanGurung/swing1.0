"""Release self-test entry point: runs the engine's own tests (synthetic candles, temporary databases only).
The consumer-integration tests execute the sibling engines' REAL adapters and skip themselves when the sibling source trees are not next to this one.

The end-to-end consumer tests (tests/test_e2e_consumers.py) drive the real weighting, risk, entry/exit and rehabilitation engines against MRI's real
published labels. They take several minutes, so the installer's self-test leaves them out; run them explicitly with:   python -B test.py --e2e"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tests"))

if __name__ == "__main__":
    only_e2e = "--e2e" in sys.argv
    loader = unittest.defaultTestLoader
    if only_e2e:
        suite = loader.loadTestsFromName("test_e2e_consumers")
    else:
        suite = unittest.TestSuite(t for t in loader.discover(str(HERE / "tests"), pattern="test_*.py") if "test_e2e_consumers" not in repr(t))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
