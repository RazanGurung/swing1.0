"""The controller never writes to a source, never gains a way to edit a policy, and can never exceed the safety limits, however its inputs look."""
import hashlib
import re
import unittest
from pathlib import Path

import harness as H

PKG = Path(H.LAB) / "promotionlab"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


class Isolation(unittest.TestCase):
    def test_a_controller_tick_changes_no_source_database(self):
        lab = H.Lab()
        self.addCleanup(lab.close)
        lab.ctl.set_mode("SHADOW_ONLY", "t", "r")
        lab.validated(1)
        fdb = lab.home / "fusion-lab" / "state"
        watched = [fdb / n for n in ("fusion.db", "fusion.db-wal", "evaluator.db")]
        lab.fusion.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = [sha(p) for p in watched]
        for _ in range(3):
            lab.tick()
        self.assertEqual([sha(p) for p in watched], before)

    def test_every_open_of_a_foreign_database_is_read_only(self):
        for f in PKG.glob("*.py"):
            if f.name in ("db.py", "controller.py", "cli.py"):
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if "open_db(" in line and "def open_db" not in line:
                    self.assertIn("readonly=True", line, f"{f.name}:{i} opens a database writable")

    def test_no_module_executes_generated_code_or_shell(self):
        banned = re.compile(r"\b(eval|exec|compile|__import__|subprocess|os\.system|importlib)\b")
        for f in PKG.glob("*.py"):
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#")[0]
                self.assertIsNone(banned.search(code), f"{f.name}:{i}: {line.strip()}")

    def test_nothing_in_the_controller_can_raise_the_ceiling_or_enable_real_trading(self):
        from promotionlab.config import MAX_LEVERAGE
        self.assertEqual(MAX_LEVERAGE, 20)
        txt = "".join(f.read_text(encoding="utf-8") for f in PKG.glob("*.py"))
        self.assertNotIn("real_trading=True", txt)
        self.assertEqual(len(re.findall(r"max_leverage=MAX_LEVERAGE", txt)), 2, "both request kinds are pinned to the ceiling")

    def test_the_controller_writes_requests_only_into_its_request_folder(self):
        lab = H.Lab()
        self.addCleanup(lab.close)
        lab.ctl.set_mode("AUTOMATIC_PAPER_PROMOTION", "t", "r", track_a_verified=True, deployment_verified=True)
        lab.validated(1)
        lab.tick()
        written = {p.parent for p in lab.requests()}
        self.assertEqual(written, {lab.home / "jev-lab" / "research" / "runtime" / "promotion" / "requests"})
        doc = __import__("json").loads(lab.requests()[0].read_text())
        self.assertEqual((doc["max_leverage"], doc["real_trading"], doc["kind"]), (20, False, "AUTHORISE_PROMOTION"))


if __name__ == "__main__":
    unittest.main()
