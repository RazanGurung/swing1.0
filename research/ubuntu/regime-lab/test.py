"""Release self-test entry point: runs the engine's own tests (synthetic candles, temporary databases only).
The consumer-integration tests execute the sibling engines' REAL adapters and skip themselves when the sibling source trees are not next to this one."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tests"))

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(str(HERE / "tests"), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
