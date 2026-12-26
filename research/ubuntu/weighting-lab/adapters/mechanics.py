"""Reuse of Central's own settlement mechanics (fees, slippage, hourly funding, margin and liquidation) for counterfactual net paper performance.

No second trading engine exists here. Central's unmodified `margin.py` and `execution.py` are loaded read-only from the Central lab directory and their functions
(`margin.evaluate`, `execution.fill`, `execution.FEE`) are called exactly as Central calls them. The loader is fail-closed: the files must match the
hashes pinned in extensions_v1.json (line endings normalised), otherwise net paper evaluation is disabled and reported, because a changed rule would
silently change what "net" means. Run only with read access to the Central code, the public paper feed and the archived books."""
import hashlib
import importlib.util
import sqlite3
import sys
import types
from contextlib import contextmanager
from pathlib import Path


class MechanicsUnavailable(Exception):
    pass


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load(paths, pinned):
    d = Path(paths.central_code)
    seen = {}
    for name, expected in pinned.items():
        f = d / name
        if not f.is_file():
            raise MechanicsUnavailable(f"{name} not found in the Central lab")
        seen[name] = file_sha(f)
        if seen[name] != expected:
            raise MechanicsUnavailable(f"{name} differs from the reviewed version (sha256 {seen[name][:12]}...); net paper evaluation is disabled until the pin is reviewed")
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
    if margin is None or not hasattr(margin, "evaluate") or not hasattr(mod, "fill"):
        raise MechanicsUnavailable("Central's settlement functions were not found")
    return dict(margin=margin, execution=mod, hashes=seen)


@contextmanager
def public_feeds(paths):
    """Short-lived read-only connections to the paper feed (marks/rates) and archived books, as Central's own cycle opens them. Never immutable mode."""
    feed = books = None
    try:
        feed = sqlite3.connect(f"file:{Path(paths.paper_feed_db).as_posix()}?mode=ro", uri=True, timeout=0.3)
        feed.execute("PRAGMA query_only=ON")
        feed.execute("BEGIN")
        books = sqlite3.connect(f"file:{Path(paths.books_db).as_posix()}?mode=ro", uri=True, timeout=0.3)
        books.execute("PRAGMA query_only=ON")
        yield feed, books
    finally:
        for c in (feed, books):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
