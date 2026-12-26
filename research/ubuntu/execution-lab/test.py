"""Run every test:  python -IBS test.py   (from this directory; uses only the standard library and temporary databases, never production data)."""
import sys
import unittest
from pathlib import Path

root = str(Path(__file__).resolve().parent)
sys.path.insert(0, root)
suite = unittest.defaultTestLoader.discover(str(Path(root) / "tests"), top_level_dir=root)
res = unittest.TextTestRunner(verbosity=1).run(suite)
sys.exit(0 if res.wasSuccessful() else 1)
