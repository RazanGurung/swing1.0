"""Test-side access to the SAME migration authorisation that production uses, for tests that upgrade an older database in place.

There is no bypass here: no flag disables the guard and the guard contains no test branch. A test that needs an upgrade asks the coordinator's own create_authorization() (deploy/migration_orchestrator.py)
for a real, short-lived authorisation bound to THIS temporary database (path, device, inode, owner, versions), to THIS module's source file and to a journaled context in a private temporary state directory.
The authorisation is removed in `finally`. Tests that demonstrate refusal simply do not use it. WRITTEN, NOT RUN under the testing freeze."""
import contextlib
import importlib.util
import os
import shutil
import tempfile
from pathlib import Path

TEST_REVISION = "0123456789abcdef0123456789abcdef01234567"      # shape of a real revision; it is the journaled value that the guard compares, not this literal


def _orchestrator():
    for parent in Path(__file__).resolve().parents:
        cand = parent / "deploy" / "migration_orchestrator.py"
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("migration_orchestrator_for_tests", cand)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise unittest_skip("deploy/migration_orchestrator.py is not reachable from this layout")


def unittest_skip(msg):
    import unittest
    return unittest.SkipTest(msg)


@contextlib.contextmanager
def authorized(module, db_path, component, from_version, target, purpose="rehearse"):
    """Authorises exactly one migration of `db_path` from `from_version` to `target` by `module`, inside a private state directory that is deleted afterwards."""
    orch = _orchestrator()
    state = tempfile.mkdtemp(prefix="jev-migration-test-")
    add, files = orch.create_authorization(state, component, str(db_path), from_version, target, TEST_REVISION, "test-package-identity", "package",
                                           module.__file__, "test-%s-%s" % (purpose, component), purpose)
    saved = {k: os.environ.get(k) for k in add}
    os.environ.update(add)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        orch.discard(files)
        shutil.rmtree(state, ignore_errors=True)
