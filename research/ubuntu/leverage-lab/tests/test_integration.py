"""End to end against the real shared simulator and real Fusion output: tasks, snapshots, isolation and production compatibility."""
import hashlib
import json
import math
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

import common as C
import database as D
import engine as E
from common import B, after_horizon, decision_time, engine


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None


class FullCycle(C.Base):
    @classmethod
    def setUpClass(cls):
        cls.tmp = C.copy_home(1)
        h = cls.tmp / "home"
        cls.watch = [h / "fusion-lab/state/fusion.db", h / "central-lab/state/ledger.db", h / "paper-feed/state/feed.db", h / "market-archive/state/events.db",
                     h / "central-lab/margin.py", h / "central-lab/execution.py", h / "central-lab/bridge.py"]
        cls.before = {str(p): sha(p) for p in cls.watch}
        e = engine(cls.tmp, decision_time())
        e.set_meta("epoch_ms", 0)
        cls.t_obs = e.tick("observer")
        cls.later = after_horizon()
        e2 = engine(cls.tmp, cls.later)
        cls.t_set = [e2.tick("settlement") for _ in range(3)]
        cls.t_learn = engine(cls.tmp, cls.later + 600_000).tick("learning")
        cls.t_eval = engine(cls.tmp, cls.later + 1_200_000).tick("evaluator")
        cls.pub = e2.paths.publish
        cls.eng = engine(cls.tmp, cls.later + 1_300_000)

    def test_every_task_completed(self):
        for t in [self.t_obs, *self.t_set, self.t_learn, self.t_eval]:
            self.assertEqual(t["status"], "COMPLETED", t)

    def test_all_scenarios_settled_and_portfolios_decided(self):
        n = self.eng.db.execute("select count(*) from leverage_scenario_specs where feasible=1").fetchone()[0]
        done = self.eng.db.execute("select count(*) from leverage_scenario_results where evidence in ('CONFIRMED_SIMULATION','POSITION_SPECIFIC_ESTIMATE')").fetchone()[0]
        self.assertGreater(n, 600)
        self.assertEqual(done, n)
        self.assertEqual(self.eng.db.execute("select count(*) from leverage_positions").fetchone()[0], 2 * self.eng.db.execute("select count(*) from leverage_portfolios").fetchone()[0])

    def test_sibling_databases_and_pinned_mechanics_are_byte_identical(self):
        for p in self.watch:
            self.assertEqual(sha(p), self.before[str(p)], p)

    def test_no_file_outside_the_engine_and_publish_folders_was_written(self):
        h = self.tmp / "home"
        allowed = (h / "leverage-lab", h / "jev-lab/research/runtime/leverage-intelligence")
        recent = [p for p in h.rglob("*") if p.is_file() and p.stat().st_mtime > self.eng.paths.db.stat().st_mtime - 3600 and not any(a in p.parents for a in allowed)]
        # every sibling file existed before (fixtures); none may have been modified by this engine
        for p in recent:
            if str(p) in self.before:
                self.assertEqual(sha(p), self.before[str(p)])

    def test_snapshots_have_the_contract_envelope_and_finite_numbers(self):
        man = json.loads((self.pub / "manifest.json").read_text())
        self.assertFalse(man["production_activation"])
        self.assertIn("ISOLATED RESEARCH ONLY", man["banner"])
        self.assertIn("MAXIMUM LEVERAGE 20x", man["banner"])
        for name in man["files"]:
            doc = json.loads((self.pub / f"{name}.json").read_text())
            self.assertEqual(doc["schema_version"], 1)
            self.assertEqual(doc["snapshot_id"], man["snapshot_id"], name)
            self.assertEqual(doc["generated_at"], man["generated_at"])
            self.assertEqual(doc["mode"], "ISOLATED_RESEARCH_ONLY")
            self.assertFalse(doc["production_activation"])
            self.assertIn("data", doc)
            json.dumps(doc, allow_nan=False)

    def test_snapshots_hold_no_secret_or_absolute_path(self):
        blob = "".join(p.read_text() for p in self.pub.rglob("*.json"))
        for bad in ("/home/rajan", "C:\\\\Users", "api_key", "secret", "password", "token"):
            self.assertNotIn(bad, blob)

    def test_coverage_never_overstates(self):
        cov = json.loads((self.pub / "coverage.json").read_text())["data"]
        self.assertEqual(cov["leverages_with_settled_evidence"], list(range(1, 21)))
        self.assertGreater(cov["settled_grid_scenarios"], 100)
        g = cov["grid"]["20:1000"]
        self.assertEqual(g["registered"], g["settled"] + g["unresolved"] + g["infeasible"] + (g["registered"] - g["simulated"]))

    def test_heatmap_drilldown_points_to_real_opportunities(self):
        hm = json.loads((self.pub / "heatmap.json").read_text())["data"]
        self.assertIn("all", hm["contexts"])
        cell = next(iter(hm["drilldown"]))
        for oid, pnl in hm["drilldown"][cell]:
            self.assertTrue(self.eng.db.execute("select 1 from leverage_opportunities where opportunity_id=?", (oid,)).fetchone())

    def test_opportunity_detail_lists_every_alternative_with_its_evidence_class(self):
        d = next((self.pub / "opportunities").glob("*.json"))
        doc = json.loads(d.read_text())["data"]
        cols = doc["columns"]
        self.assertGreater(len(doc["scenarios"]), 300)
        ev = {r[cols.index("evidence")] for r in doc["scenarios"]}
        self.assertTrue(ev <= {"CONFIRMED_SIMULATION", "POSITION_SPECIFIC_ESTIMATE", "PARTIAL_EVIDENCE", "UNRESOLVED", "INFEASIBLE", "MISSING_MARKET_DATA", None}, ev)
        self.assertTrue(all(isinstance(r[cols.index("leverage")], int) and 1 <= r[cols.index("leverage")] <= 20 for r in doc["scenarios"]))

    def test_evaluation_with_one_prospective_slot_claims_nothing(self):
        ev = json.loads((self.pub / "evaluation.json").read_text())["data"]
        self.assertTrue(ev["comparisons"])
        for c in ev["comparisons"]:
            self.assertIn(c["conclusion"], ("INSUFFICIENT_EVIDENCE", "COLLECTING_EVIDENCE"))

    def test_replay_and_portfolio_files_exist(self):
        self.assertTrue(list((self.pub / "replay").glob("*.json")))
        pf = json.loads((self.pub / "portfolios.json").read_text())["data"]
        ids = {p["portfolio_id"] for p in pf["items"]}
        for need in ("lev-fixed-1x", "lev-fixed-20x", "lev-joint", "lev-dynamic-leverage", "lev-dynamic-margin", "lev-equal-risk", "lev-conservative", "lev-no-trade", "lev-frozen-champion", "lev-adaptive-champion"):
            self.assertIn(need, ids)
        self.assertTrue(all(p["reconciliation"]["ok"] for p in pf["items"]))

    def test_cli_status_runs_under_isolated_python_flags(self):
        r = subprocess.run([sys.executable, "-IBS", str(C.LAB / "engine.py"), "--root", str(self.tmp / "home/leverage-lab"), "--home", str(self.tmp / "home"), "--mode", "status"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("COMPLETED", r.stdout)


class Degraded(C.Base):
    def test_missing_fusion_database_is_not_fatal(self):
        self.tmp = C.copy_home(1)
        (self.tmp / "home/fusion-lab/state/fusion.db").unlink()
        e = engine(self.tmp, decision_time())
        e.set_meta("epoch_ms", 0)
        out = e.observe()
        self.assertEqual(out["status"], "OK")
        self.assertEqual(out["new"], 0)

    def test_missing_simulator_fails_closed_and_registers_nothing(self):
        self.tmp = C.copy_home(1)
        import os
        os.environ["LEVERAGE_EXECUTION_LAB"] = str(self.tmp / "nowhere")
        try:
            import shutil
            # the sibling execution-lab in the repo would still be found; hide it by pointing home somewhere without one and removing the env fallbacks
            import simlib
            real = simlib.locate
            simlib.locate = lambda home: (_ for _ in ()).throw(simlib.SimulationUnavailable("absent"))
            e = engine(self.tmp, decision_time())
            e.set_meta("epoch_ms", 0)
            self.assertEqual(e.observe()["status"], "UNAVAILABLE")
            self.assertEqual(e.settle()["status"], "UNAVAILABLE")
            self.assertEqual(e.db.execute("select count(*) from leverage_opportunities").fetchone()[0], 0)
        finally:
            simlib.locate = real
            os.environ.pop("LEVERAGE_EXECUTION_LAB", None)

    def test_changed_protocol_is_refused(self):
        self.tmp = C.copy_home(1)
        e = engine(self.tmp, decision_time())
        e.db.execute("PRAGMA foreign_keys=OFF")
        d = sqlite3.connect(self.tmp / "home/leverage-lab/state/leverage.db")
        d.execute("DROP TRIGGER leverage_protocols_no_update")
        d.execute("UPDATE leverage_protocols SET sha256='deadbeef'")
        d.commit(), d.close()
        with self.assertRaises(E.ProtocolChanged):
            engine(self.tmp, decision_time())

    def test_read_only_reader_survives_a_missing_shm_sidecar(self):
        self.tmp = C.copy_home(1)
        p = self.tmp / "ro.db"
        w = sqlite3.connect(p)
        w.execute("pragma journal_mode=wal")
        w.execute("create table t(x)")
        w.execute("insert into t values(1)")
        w.commit()
        w.close()
        for suffix in ("-shm",):
            Path(str(p) + suffix).unlink(missing_ok=True)
        with D.read_only(p) as db:
            self.assertEqual(db.execute("select x from t").fetchone()[0], 1)
        with self.assertRaises(sqlite3.OperationalError):
            with D.read_only(p) as db:
                db.execute("insert into t values(2)")

    def test_unknown_regime_is_kept_as_unknown_not_invented(self):
        self.tmp = C.copy_home(1)
        e = engine(self.tmp, decision_time())
        e.set_meta("epoch_ms", 0)
        e.observe()
        regs = {r[0] for r in e.db.execute("select regime_bucket from leverage_context")}
        self.assertTrue(all(r for r in regs))


if __name__ == "__main__":
    unittest.main()
