"""Static and behavioural safety checks: no network, no process spawning, no dynamic code, no writes to protected sources."""
import ast
import json
import sys
import unittest
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LAB))
import configuration as C  # noqa: E402

FORBIDDEN_IMPORTS = {"subprocess", "socket", "urllib", "http", "requests", "ftplib", "smtplib", "ssl", "multiprocessing", "ctypes", "pickle", "marshal", "importlib"}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "system", "popen"}
OTHER_LABS = ("central", "execution", "bridge", "rehabilitation", "paper")


# The one reviewed exception: loading Central's own, hash-pinned settlement code so net paper performance reuses it instead of duplicating it.
IMPORTLIB_ALLOWED = {"mechanics.py"}


def sources():
    return [p for p in LAB.rglob("*.py") if "tests" not in p.parts]


class Static(unittest.TestCase):
    def test_no_network_process_or_dynamic_code(self):
        for p in sources():
            tree = ast.parse(p.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for a in node.names:
                        if p.name in IMPORTLIB_ALLOWED and a.name.split(".")[0] == "importlib":
                            continue
                        self.assertNotIn(a.name.split(".")[0], FORBIDDEN_IMPORTS, f"{p.name}: {a.name}")
                if isinstance(node, ast.ImportFrom) and node.module:
                    if p.name in IMPORTLIB_ALLOWED and node.module.split(".")[0] == "importlib":
                        continue
                    self.assertNotIn(node.module.split(".")[0], FORBIDDEN_IMPORTS, f"{p.name}: {node.module}")
                    self.assertNotIn(node.module.split(".")[0], OTHER_LABS, f"{p.name} imports another lab: {node.module}")
                if isinstance(node, ast.Call):
                    fn = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
                    self.assertNotIn(fn, FORBIDDEN_CALLS, f"{p.name}: {fn}()")

    def test_central_ledger_is_only_opened_through_the_read_only_helper(self):
        central = (LAB / "adapters" / "central.py").read_text()
        self.assertIn("read_only(self.paths.central_ledger)", central)
        for p in sources():
            if p.name in ("central.py", "configuration.py"):
                continue
            self.assertNotIn("central_ledger", p.read_text(), p.name)
        for p in sources():
            self.assertNotIn("sqlite3.connect(self.paths.central", p.read_text())

    def test_no_activation_flag_and_no_order_vocabulary(self):
        self.assertFalse(C.PRODUCTION_ACTIVATION)
        text = "".join(p.read_text() for p in sources()).lower()
        for word in ("place_order", "private_key", "api_secret", "exchange_key", "leverage ="):
            self.assertNotIn(word, text)

    def test_protocol_is_frozen_and_wellformed(self):
        proto, sha = C.load_protocol()
        self.assertEqual(proto["version"], "weighting-protocol-v1")
        self.assertEqual(proto["review"]["min_blocks"], 16)
        self.assertEqual(proto["incumbent_policy"], "central_replica@1")
        c = proto["constraints"]
        self.assertLess(c["max_member_weight"] * len(C.MEMBERS), 10)
        self.assertGreaterEqual(c["max_family_weight"], 0.5)
        self.assertEqual(len(sha), 64)

    def test_lock_is_exclusive_and_released(self):
        import resources
        import tempfile
        try:
            import fcntl  # noqa: F401
        except ImportError:
            import msvcrt  # noqa: F401  (Windows development box)
        p = Path(tempfile.mkdtemp()) / "l.lock"
        a, b = resources.Lock(p), resources.Lock(p)
        self.assertTrue(a.acquire())
        self.assertFalse(b.acquire())
        a.release()
        self.assertTrue(b.acquire())
        b.release()


if __name__ == "__main__":
    unittest.main()
