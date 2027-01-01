"""The 20x ceiling at every layer, isolation from protected systems and the absence of any trading or credential path."""
import json
import re
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
from leverage import candidates as cand  # noqa: E402
from policies import decide as dec  # noqa: E402
from risk_budget.limits import Limits, validate_decision  # noqa: E402
from tests import synth  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BAD = (20.01, 21, 50, 100, -1, -0.5, float("nan"), float("inf"), float("-inf"), "5", "", None, True, False, [3], 3.5, 1e9)


class Ceiling(unittest.TestCase):
    def test_constant_is_exactly_twenty_and_protocol_cannot_change_it(self):
        self.assertEqual(C.MAX_LEVERAGE, 20)
        proto, _ = C.load_protocol()
        self.assertEqual(proto["hard_limits"]["max_leverage"], 20)
        bad = dict(proto, hard_limits=dict(proto["hard_limits"], max_leverage=25))
        tmp = Path(__file__).parent / "_bad_protocol.json"
        tmp.write_text(json.dumps(bad))
        try:
            with self.assertRaises(C.LeverageError):
                C.load_protocol(tmp)
        finally:
            tmp.unlink()

    def test_every_invalid_value_is_rejected_never_clamped(self):
        for v in BAD:
            with self.assertRaises(C.LeverageError, msg=repr(v)):
                C.check_leverage(v)
        for v in (0, 1, 7, 20, 20.0, 5.0):
            self.assertEqual(C.check_leverage(v), int(v))

    def test_candidate_generation_never_exceeds_the_ceiling(self):
        proto, _ = C.load_protocol()
        lim = Limits(proto, 10000)
        ctx = dict(side=1, entry_px=50000, bid=49999, ask=50001, capacity=1e6, budget_usd=1e9, stress=1e-9)
        cs = cand.candidates(ctx, lambda l: 100.0, lim)
        self.assertEqual([c["leverage"] for c in cs], list(range(21)))
        self.assertTrue(all(0 <= c["leverage"] <= 20 for c in cs))
        self.assertLessEqual(cand.max_feasible(cs), 20)

    def test_policy_validation_rejects_over_ceiling_and_malformed(self):
        proto, _ = C.load_protocol()
        lim = Limits(proto, 10000)
        for v in BAD:
            self.assertTrue(validate_decision(v, 100.0, lim), repr(v))
        self.assertEqual(validate_decision(0, 0.0, lim), [])
        self.assertTrue(validate_decision(21, 100.0, lim))
        self.assertTrue(validate_decision(5, float("nan"), lim))
        self.assertTrue(validate_decision(5, -5.0, lim))

    def test_a_replica_that_returns_an_invalid_leverage_becomes_no_trade_with_a_violation(self):
        class FakeExec:
            FEE, SLIP = 0.0005, 0.0001

            @staticmethod
            def choose(cap, hist, edge, stress):
                return 25, {}
        proto, _ = C.load_protocol()
        opp = dict(asset="BTC", start_ms=1, side=1, p=0.6, entry_px=50000, bid=1, ask=2, capacity=1, budget_usd=10, stress=0.01, range_1h=0.004, central_cap=5, central_leverage=1,
                   central_margin_usd=500, central_policy="x", central_samples=0, context="('BTC', True, True, False)", provenance="PROSPECTIVE", entry_at_ms=2)
        d = dec.decide(dict(policy_id="existing_adaptive@1", kind="existing_adaptive", config={"margin_usd": 500}), opp, [], [], {}, proto, dict(execution=FakeExec))
        self.assertEqual(d["action"], "NO_TRADE")
        self.assertEqual(d["leverage"], 0)
        self.assertTrue(d["violations"])

    def test_database_refuses_leverage_above_twenty_and_inconsistent_notional(self):
        h = synth.Harness()
        try:
            db = h.engine().db
            now = 1
            db.execute("INSERT INTO opportunities(asset,start_ms,side,p,entry_at_ms,entry_px,central_leverage,central_margin_usd,ingested_ms,provenance) VALUES('BTC',1,1,.6,2,100,1,500,1,'PROSPECTIVE')")
            db.execute("INSERT INTO risk_policies(policy_id,kind,config,config_hash,created_ms,role) VALUES('p@1','adaptive','{}','h',1,'challenger')")
            base = "INSERT INTO shadow_decisions(policy_id,asset,start_ms,registered_ms,evidence_cutoff_ms,leverage,margin_usd,notional_usd,max_feasible,action,reason,evidence_status,explanation,provenance) VALUES('p@1','BTC',1,1,1,?,?,?,?,?,'r','s','{}','PROSPECTIVE')"
            for args in ((21, 100, 2100, 20, "TRADE"), (50, 100, 5000, 20, "TRADE"), (-1, 100, 100, 20, "TRADE"), (5, 100, 2100, 20, "TRADE"), (5, 100, 500, 21, "TRADE"),
                         (0, 100, 0, 20, "NO_TRADE"), (3, 0, 0, 20, "TRADE"), (2.5, 100, 250, 20, "TRADE")):
                with self.assertRaises(sqlite3.IntegrityError, msg=str(args)):
                    db.execute(base, args)
            db.execute(base, (20, 100, 2000, 20, "TRADE"))                      # exactly 20x is allowed
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO leverage_candidates VALUES('p@1','BTC',1,21,1,1,1,1,0,0,0,0,0,0,0,0,0,'[]')")
        finally:
            h.close()

    def test_integration_output_revalidates_leverage(self):
        src = (ROOT / "reporting" / "export.py").read_text()
        self.assertIn("C.check_leverage(d[\"leverage\"])", src)
        self.assertIn("production_activation=False", src)


class Isolation(unittest.TestCase):
    def test_no_trading_network_or_credential_paths_in_source(self):
        forbidden = re.compile(r"\b(requests|urllib|http\.client|socket|websocket|ccxt|binance|hyperliquid|api_key|apikey|secret|passphrase|private_key|os\.system|subprocess|eval\(|exec\()", re.I)
        for f in ROOT.rglob("*.py"):
            if "tests" in f.parts or f.name == "test.py":
                continue
            for i, line in enumerate(f.read_text().splitlines(), 1):
                code = line.split("#")[0]
                if forbidden.search(code) and 'frozen' not in code:
                    # the sandbox launcher is a shell script; the mechanics loader's importlib/exec_module is the single permitted dynamic load
                    if "exec_module" in code or "spec.loader" in code:
                        continue
                    self.fail(f"{f.name}:{i}: {code.strip()}")

    def test_only_database_module_opens_sqlite_connections(self):
        for f in ROOT.rglob("*.py"):
            if "tests" in f.parts or f.name in ("test.py", "database.py", "mechanics.py"):
                continue
            self.assertNotIn("sqlite3.connect", f.read_text(), f.name)

    def test_engine_cannot_open_a_protected_database_for_writing(self):
        h = synth.Harness()
        try:
            with self.assertRaises(PermissionError):
                D.open_engine_db(h.paths.central_ledger, protected=h.paths.protected())
        finally:
            h.close()

    def test_central_ledger_bytes_are_unchanged_by_a_full_run(self):
        h = synth.Harness()
        try:
            h.populate(14)
            h.ledger.close()
            before = h.paths.central_ledger.read_bytes()
            h.ledger = synth.Ledger(h.home)
            h.ledger.db.close()
            h.clock["now"] = 10 ** 12
            r = h.run("light")
            self.assertEqual(r["status"], "COMPLETED")
            self.assertEqual(h.paths.central_ledger.read_bytes(), before)
        finally:
            h.close()

    def test_the_protected_connection_cannot_write(self):
        h = synth.Harness()
        try:
            h.populate(2)
            with D.read_only(h.paths.central_ledger) as db:
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("INSERT INTO ticks VALUES(1,'x')")
        finally:
            h.close()

    def test_no_activation_path_exists(self):
        h = synth.Harness()
        try:
            h.populate(14)
            h.clock["now"] = 10 ** 12
            h.run("light")
            db = h.engine().db
            self.assertEqual(db.execute("select count(*) from shadow_decisions where mode<>'SHADOW_ONLY'").fetchone()[0], 0)
            self.assertFalse(C.PRODUCTION_ACTIVATION)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO promotion_decisions(policy_id,level,decision,reason,decided_ms,production_activation) VALUES('central_incumbent@1',3,'x','y',1,1)")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO integration_exports(at_ms,policy_id,asset,start_ms,body,expires_ms,production_activation) VALUES(1,'p','BTC',1,'{}',2,1)")
        finally:
            h.close()


class FrozenProtocolPin(unittest.TestCase):
    def test_the_frozen_protocol_matches_its_published_hash(self):
        import hashlib
        raw = (Path(__file__).resolve().parent.parent / "protocols" / "protocol_v1.json").read_bytes()
        self.assertNotIn(b"\r", raw)                                              # line endings must never change the hash
        self.assertEqual(hashlib.sha256(raw).hexdigest(), "ea21928b4baf5973122cb45a004bd032bfae1eba5e62206e2f498cd6f6888e6b")


if __name__ == "__main__":
    unittest.main()
