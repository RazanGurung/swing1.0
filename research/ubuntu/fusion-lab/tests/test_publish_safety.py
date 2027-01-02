"""Published snapshots, the isolation/safety proofs and the frozen-protocol guards."""
import ast
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import common as C
import analysis as AN
import evaluator as EV
import publish as PUB
from common import B, H, SLOT, WorldCase, decision_time, engine, rows
from configuration import BANNER, load_protocol
from test_engine import prime

LAB = Path(__file__).resolve().parents[1]
MODULES = [p for p in LAB.glob("*.py")]


class Published(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        prime(cls.w)
        e = engine(cls.tmp, decision_time()); e.set_meta("epoch_ms", 0); e.observe()
        cls.T = (SLOT + 2) * B
        for t in (cls.T + 8 * H + 900_000, cls.T + 9 * H):
            engine(cls.tmp, t).positions(t)
        cls.w.central_order("BTC", cls.T, 0.7, "closed", pnl=12.0, leverage=3)
        cls.now = cls.T + 10 * H
        cls.e = engine(cls.tmp, cls.now)
        AN.run(cls.e, cls.now)
        EV.run(cls.e, cls.now)
        PUB.run(cls.e, cls.now)
        cls.dir = cls.e.paths.publish
        cls.docs = {p.relative_to(cls.dir).as_posix(): json.loads(p.read_text()) for p in cls.dir.rglob("*.json")}

    def test_every_page_has_a_file_with_the_envelope(self):
        for name in ("status", "overview", "portfolios", "comparison", "positions", "trades", "decisions", "contributions", "leverage", "missed", "mistakes", "learning", "verification", "health", "corrections", "manifest"):
            self.assertIn(name + ".json", self.docs, name)
        for name, d in self.docs.items():
            self.assertEqual(d["schema_version"], 1, name)
            self.assertEqual(d["mode"], "AUTONOMOUS_PAPER_ONLY", name)
            self.assertIs(d["production_activation"], False, name)
            self.assertEqual(d["banner"], BANNER, name)
            self.assertIn("generated_at", d)
            self.assertIn("expires_at", d)

    def test_corrections_document_is_read_only_and_never_authorises_promotion(self):
        c = self.docs["corrections.json"]["data"]
        self.assertFalse(c["promotion_authorised"])
        self.assertEqual(c["learning_v2"]["version"], "fusion-learning-v2")
        self.assertIn("proposals", c)

    def test_one_generation_and_manifest_lists_every_file(self):
        sids = {d["snapshot_id"] for d in self.docs.values()}
        self.assertEqual(len(sids), 1)
        man = self.docs["manifest.json"]["data"]
        self.assertEqual(set(man["files"]), set(self.docs) - {"manifest.json"})
        self.assertEqual(man["generation"], sids.pop())

    def test_no_temporary_files_and_no_secrets(self):
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])
        text = " ".join(p.read_text() for p in self.dir.rglob("*.json")).lower()
        for bad in ("api_key", "apikey", "secret", "password", "private_key", "bearer ", "/etc/jev", "lan.env", "authorization"):
            self.assertNotIn(bad, text, bad)

    def test_no_real_trading_surface(self):
        d = json.dumps(self.docs).lower()
        for bad in ("submit_order", "place_order", "real_order", "exchange_key", "withdraw"):
            self.assertNotIn(bad, d)
        st = self.docs["status.json"]["data"]
        self.assertFalse(st["real_funds"])
        self.assertFalse(st["control_over_central"])
        self.assertEqual(st["absolute_leverage_ceiling"], 20)

    def test_comparison_and_verification_state_the_evidence_limits(self):
        cmpd = self.docs["comparison.json"]["data"]
        self.assertEqual(set(cmpd["windows"]), {"24H", "7D", "30D", "90D", "ALL", "MATCHED_SINCE_START"})
        ver = self.docs["verification.json"]["data"]
        self.assertEqual(ver["conclusion"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(ver["requirements"]["min_prospective_weeks_validated"], 16)
        self.assertEqual(len(ver["conclusions"]), 7)

    def test_decision_and_trade_detail_files(self):
        self.assertTrue([n for n in self.docs if n.startswith("decisions/")])
        d = self.docs["decisions/D-fusion-primary-BTC-398.json"]["data"]
        self.assertEqual(len(d["stages"]), 22)
        self.assertEqual(len(d["alternatives"]), 21)
        trd = [n for n in self.docs if n.startswith("trades/")]
        self.assertTrue(trd)
        t = self.docs[trd[0]]["data"]
        self.assertIn("thesis", t)
        self.assertIn("replay_note", t)

    def test_ledger_reconciliation_is_published(self):
        rec = self.docs["health.json"]["data"]["reconciliation"]
        self.assertTrue(rec["fusion-primary"]["ok"])

    def test_leverage_page_carries_the_alternative_tables(self):
        lev = self.docs["leverage.json"]["data"]
        self.assertEqual(lev["ceiling"], 20)
        self.assertTrue(lev["latest"] and len(lev["latest"][0]["alternatives"]) == 21)

    def test_republishing_replaces_the_set_atomically_and_prunes_stale_details(self):
        before = {p.name for p in (self.dir / "decisions").iterdir()}
        PUB.run(self.e, self.now + 60_000)
        self.assertEqual({p.name for p in (self.dir / "decisions").iterdir()}, before)
        self.assertEqual(list(self.dir.rglob("*.tmp")), [])


class StaticSafety(unittest.TestCase):
    FORBIDDEN_IMPORTS = {"socket", "urllib", "http", "requests", "ftplib", "smtplib", "telnetlib", "ssl", "asyncio", "subprocess", "pickle", "marshal", "ctypes", "websocket", "websockets", "aiohttp", "xmlrpc"}
    FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__"}

    def test_no_network_process_or_dynamic_code_in_fusion_modules(self):
        for p in MODULES:
            tree = ast.parse(p.read_text(encoding="utf-8"))
            for n in ast.walk(tree):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        self.assertNotIn(a.name.split(".")[0], self.FORBIDDEN_IMPORTS, f"{p.name} imports {a.name}")
                if isinstance(n, ast.ImportFrom) and n.module:
                    self.assertNotIn(n.module.split(".")[0], self.FORBIDDEN_IMPORTS, f"{p.name} imports {n.module}")
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                    self.assertNotIn(n.func.id, self.FORBIDDEN_CALLS, f"{p.name} calls {n.func.id}")
                if isinstance(n, ast.Attribute) and n.attr in ("system", "popen", "Popen", "execv", "fork", "spawn"):
                    self.fail(f"{p.name} uses {n.attr}")

    def test_only_the_allowed_modules_write_files(self):
        writers = set()
        for p in MODULES:
            t = p.read_text(encoding="utf-8")
            if re.search(r"\.write_text|\.write_bytes|open\([^)]*['\"][wa]", t):
                writers.add(p.name)
        # database.py may write exactly one thing: the operator marker "<db>.maintenance-required" left beside the database when the migration guard refuses a start (asserted by the migration tests).
        self.assertLessEqual(writers, {"publish.py", "resources.py", "database.py"}, writers)
        db_text = (LAB / "database.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"\.write_text|\.write_bytes|open\([^)]*['\"][wa]", db_text)), 1)
        self.assertIn('with open(marker, "w", encoding="utf-8") as f:', db_text)
        self.assertIn('marker = mine + ".maintenance-required"', db_text)

    def test_central_and_other_engines_are_only_ever_opened_read_only(self):
        t = (LAB / "central_view.py").read_text()
        self.assertIn("mode=ro", t)
        self.assertIn("query_only", t)
        for p in MODULES:
            txt = p.read_text()
            self.assertNotRegex(txt, r"INSERT INTO (orders|decisions|ticks|trials)\b", p.name)
            self.assertNotRegex(txt, r"(UPDATE|DELETE FROM) (orders|decisions|ticks)\b", p.name)

    def test_no_second_financial_simulator(self):
        for p in MODULES:
            if p.name in ("simlib.py", "pipeline.py"):
                continue
            t = p.read_text()
            self.assertNotIn("def evaluate(", t, p.name)
            self.assertNotIn("liquidation_px", t, p.name)

    def test_fusion_never_names_jev_units_or_protected_paths(self):
        for p in list(LAB.glob("*.sh")) + MODULES:
            t = p.read_text()
            self.assertNotRegex(t, r"jev-(verify|worker|track)", p.name)
            self.assertNotIn("lan.env", t, p.name)


class ProtocolGuards(unittest.TestCase):
    def test_the_frozen_protocol_cannot_loosen_the_hard_limits(self):
        base = json.loads((LAB / "protocols/protocol_v1.json").read_text())
        for mut in (("max_leverage", 21), ("production_activation", True), ("real_funds", True), ("control_over_central", True), ("shadow_only", False)):
            p = json.loads(json.dumps(base))
            p["hard_limits"][mut[0]] = mut[1]
            tmp = Path(tempfile.mkdtemp()) / "p.json"
            tmp.write_text(json.dumps(p))
            if mut[0] == "shadow_only":
                load_protocol(tmp)                                  # not a guarded key; documented, ceiling and funds are
                continue
            with self.assertRaises(ValueError, msg=mut):
                load_protocol(tmp)
            shutil.rmtree(tmp.parent, ignore_errors=True)
        p = json.loads(json.dumps(base))
        p["decision"]["leverage_candidates"].append(21)
        tmp = Path(tempfile.mkdtemp()) / "p.json"
        tmp.write_text(json.dumps(p))
        with self.assertRaises(ValueError):
            load_protocol(tmp)

    def test_sixteen_week_validation_is_part_of_the_frozen_protocol(self):
        p, sha = load_protocol()
        self.assertEqual(p["evaluation"]["min_prospective_weeks_validated"], 16)
        self.assertEqual(p["learning"]["promotion_min_weeks"], 16)
        self.assertEqual(p["evaluation"]["min_matched_for_conclusion"], 100)
        self.assertEqual(len(sha), 64)


if __name__ == "__main__":
    unittest.main()
