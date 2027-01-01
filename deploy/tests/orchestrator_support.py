"""Shared loading helpers for the migration-coordinator tests. WRITTEN, NOT RUN under the testing freeze."""
import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
UBUNTU = REPO / "research" / "ubuntu"


def load_orchestrator():
    spec = importlib.util.spec_from_file_location("migration_orchestrator_under_test", REPO / "deploy" / "migration_orchestrator.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# key -> (engine directory, module file, open function, migrate takes now_ms, component name)
ENGINES = {
    "fusion": ("fusion-lab", "database.py", "open_db", True, "fusion"),
    "decision-evaluation": ("decision-evaluation", "database.py", "open_db", True, "decision-evaluation"),
    "leverage": ("leverage-lab", "database.py", "open_db", True, "leverage"),
    "promotion": ("promotion-lab", "promotionlab/db.py", "open_db", True, "promotion"),
    "rehabilitation": ("rehabilitation-lab", "database.py", "open_engine_db", False, "rehabilitation"),
}


def load_engine(key):
    d, f, opener, takes_now, comp = ENGINES[key]
    root = UBUNTU / d
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))                                   # siblings such as rehabilitation's `configuration`
    spec = importlib.util.spec_from_file_location("engine_under_test_" + key.replace("-", "_"), root / f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, getattr(mod, opener), takes_now, comp


def migrations_upto(mod, version):
    m = mod.MIGRATIONS
    return {v: fn for v, fn in m.items() if v <= version} if isinstance(m, dict) else list(m[:version])
