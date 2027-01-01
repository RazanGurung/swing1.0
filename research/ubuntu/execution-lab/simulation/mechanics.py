"""Central's own financial mechanics, loaded unmodified and only if their hashes match the pinned reviewed versions.

There is one implementation of margin, liquidation, funding and fees in JEV: Central's. This module loads it; it never copies or edits it. If a pinned
file changed, loading fails closed and callers report simulation as unavailable rather than silently using different rules."""
import hashlib
import importlib.util
import sqlite3
import sys
import types
from contextlib import contextmanager
from pathlib import Path


class MechanicsUnavailable(Exception):
    pass


PINS = {
    "margin.py": "b9120e4bffe218d287058a4800488bd4d0fb18894f99ffff1e6f7dc009fa6a75",
    "execution.py": "d8d61130106bfa7085c6c561f728f1e1f2271084fbf00e6ba939c3e62af85c5b",
    "bridge.py": "b4d4ebfdd4f39279f28e60d6a3b78a348d1ca6e49dcc6362566dd8a1afa46ae6",
}


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load(central_dir, pinned=None):
    d = Path(central_dir)
    pinned = pinned or PINS
    seen = {}
    for name, expected in pinned.items():
        f = d / name
        if not f.is_file():
            raise MechanicsUnavailable(f"{name} not found in the Central lab")
        seen[name] = file_sha(f)
        if seen[name] != expected:
            raise MechanicsUnavailable(f"{name} differs from the reviewed version (sha256 {seen[name][:12]}...); simulation is disabled until the pin is reviewed")
    stub = None
    try:
        import fcntl  # noqa: F401
    except ImportError:               # development machines only; Central's execution module imports it for its own locking
        stub = sys.modules["fcntl"] = types.ModuleType("fcntl")
    added = str(d)
    sys.path.insert(0, added)
    try:
        spec = importlib.util.spec_from_file_location("central_execution_reused", d / "execution.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as err:
        raise MechanicsUnavailable(f"could not load Central's execution module: {type(err).__name__}: {err}")
    finally:
        if added in sys.path:
            sys.path.remove(added)
        if stub is not None:
            sys.modules.pop("fcntl", None)
    margin = sys.modules.get("margin")
    if margin is None or not hasattr(margin, "evaluate") or not hasattr(mod, "fill") or not hasattr(mod, "quote"):
        raise MechanicsUnavailable("Central's settlement functions were not found")
    return dict(margin=margin, execution=mod, hashes=seen, fee=mod.FEE, slippage=mod.SLIP)


@contextmanager
def feeds(feed_db, books_db):
    """Short-lived read-only connections, opened the way Central opens them (never immutable mode)."""
    feed = books = None
    try:
        feed = sqlite3.connect(f"file:{Path(feed_db).as_posix()}?mode=ro", uri=True, timeout=0.3)
        feed.execute("PRAGMA query_only=ON")
        feed.execute("BEGIN")
        books = sqlite3.connect(f"file:{Path(books_db).as_posix()}?mode=ro", uri=True, timeout=0.3)
        books.execute("PRAGMA query_only=ON")
        yield feed, books
    finally:
        for c in (feed, books):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
