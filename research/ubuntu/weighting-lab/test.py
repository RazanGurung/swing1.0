"""Runs every test with isolation flags matching production: python3 -IBS test.py"""
import sys
import unittest
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
sys.dont_write_bytecode = True
suite = unittest.defaultTestLoader.discover(str(here / "tests"), pattern="test_*.py", top_level_dir=str(here))
result = unittest.TextTestRunner(verbosity=1).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
