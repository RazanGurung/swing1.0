"""Loads the Central Decision Fusion implementation UNMODIFIED so the replay runs the same 22-stage decision, the same portfolio ledger and the same position manager as the live shadow
engine. Fusion's modules import each other by bare name, so its directory stays on `sys.path` for the life of the replay process (a dedicated process; the Track B engines the member
provider needs are loaded under private names and are not affected)."""
import sys
from pathlib import Path
from types import SimpleNamespace


class FusionUnavailable(Exception):
    pass


def locate(home, repo_root):
    for c in (Path(home) / "fusion-lab" / "current", Path(home) / "fusion-lab", Path(repo_root) / "fusion-lab"):   # the ACTIVE release first (deployed layout), then the older locations
        if (c / "pipeline.py").is_file() and (c / "engine.py").is_file():
            return c
    raise FusionUnavailable("fusion-lab was not found; the replay cannot run the real decision pipeline")


def load(fusion_dir):
    d = str(Path(fusion_dir).resolve())
    if d not in sys.path:
        sys.path.insert(0, d)
    try:
        import adapters
        import central_view
        import configuration
        import database
        import engine
        import pipeline
        import portfolio
        import simlib
    except ImportError as e:
        raise FusionUnavailable(f"fusion-lab could not be imported: {e}")
    return SimpleNamespace(dir=Path(d), adapters=adapters, cv=central_view, configuration=configuration, database=database, engine=engine, pipeline=pipeline, PF=portfolio, simlib=simlib)
