import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402
import configuration as C  # noqa: E402
from configuration import B, LAG  # noqa: E402
from engine import Engine  # noqa: E402

GOOD = lambda: dict(loadavg=0.1, cpus=4, free_disk_mb=50_000, free_mem_mb=4000, db_mb=1)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def tick_time(slot):
    return (slot + 1) * B + LAG + 10 * 60_000   # shortly after the candle's eligibility threshold, before its target opens


class LifecycleTests(unittest.TestCase):
    START = 1000

    def build(self, sharpen=3.0, n=1800, decision=None, history=1000):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = synth.test_paths(self.tmp.name)
        proto_path, self.proto = synth.test_protocol(self.tmp.name)
        self.rows, self.freq = synth.make_opps(n, start=self.START, seed=7, signal=0.4, sharpen=sharpen)
        self.clock = Clock(tick_time(self.START + history))
        self.src = synth.FakeSource(self.clock, self.rows, self.freq, decision=decision)
        self.engine = Engine(self.paths, {"ml": self.src}, now_fn=self.clock, readings_fn=GOOD, protocol_path=proto_path, export=False)
        self.addCleanup(self.engine.close)
        return self.engine

    def run_until(self, slots, step=1):
        out = None
        for k in range(slots):
            self.clock.t += B * step
            out = self.engine.run("cycle")
        return out

    def q(self, sql, args=()):
        return [dict(r) for r in self.engine.db.execute(sql, args)]

    # ------------------------------------------------------------------------------------------------
    def test_full_autonomous_lifecycle_to_research_acceptance(self):
        eng = self.build()
        r = eng.run("all", force=True)
        self.assertEqual(r["status"], "COMPLETED", r["error"])
        assess = self.q("SELECT classification FROM eligibility_assessments")
        self.assertIn(assess[-1]["classification"], (C.REHABILITATION_ELIGIBLE, C.REHABILITATION_IN_PROGRESS))
        cyc = self.q("SELECT * FROM rehabilitation_cycles")
        self.assertEqual(len(cyc), 1)
        self.assertTrue(self.q("SELECT 1 FROM diagnoses WHERE evidence_status='SUPPORTED'"))
        hyp = self.q("SELECT * FROM improvement_hypotheses")
        self.assertTrue(hyp)
        cands = self.q("SELECT * FROM candidates")
        self.assertTrue(1 <= len(cands) <= 3)
        # every candidate references its parent and was configured only from approved strategies
        for c in cands:
            self.assertIn(c["strategy"], C.APPROVED_STRATEGIES)
            self.assertTrue(self.q("SELECT 1 FROM candidate_lineage WHERE candidate_id=?", (c["candidate_id"],)))
        shadow = [c for c in cands if c["status"] == "SHADOW"]
        self.assertTrue(shadow, "at least one candidate should survive historical screening and enter shadow testing")
        self.assertEqual(self.q("SELECT stage FROM rehabilitation_cycles")[0]["stage"], "SHADOW_TEST")

        # time passes: opportunities arrive; predictions are registered before targets open, outcomes settle later
        self.run_until(6 * 95)
        regs = self.q("SELECT * FROM shadow_predictions")
        self.assertTrue(regs)
        self.assertTrue(all(r["registered_ms"] < r["target_open_ms"] for r in regs), "a registration after target open counted")
        outs = self.q("SELECT * FROM shadow_outcomes")
        self.assertTrue(outs)
        cyc = self.q("SELECT stage,outcome FROM rehabilitation_cycles")[0]
        self.assertEqual(cyc["stage"], "CLOSED", cyc)
        verdicts = {c["strategy"]: c["verdict"] for c in self.q("SELECT strategy,verdict FROM candidates")}
        self.assertIn(C.V_SUCCESS, verdicts.values(), verdicts)
        self.assertEqual(cyc["outcome"], C.V_SUCCESS)
        prom = self.q("SELECT level,decision,production_activation FROM promotion_decisions ORDER BY level")
        self.assertEqual([p["level"] for p in prom][:3], [1, 2, 3])
        self.assertTrue(all(p["production_activation"] == 0 for p in prom))
        self.assertEqual([p["decision"] for p in prom][-1], "NOT_ENABLED")
        self.assertTrue(self.q("SELECT 1 FROM research_memory WHERE status='CONFIRMED_IMPROVEMENT'"))
        # reviews are stored once per candidate window
        self.assertEqual(len(self.q("SELECT 1 FROM statistical_reviews")), len(self.q("SELECT DISTINCT candidate_id FROM statistical_reviews")))

    def test_interim_looks_never_produce_a_verdict(self):
        eng = self.build()
        eng.run("all", force=True)
        self.run_until(6 * 20)    # well inside the fixed window
        self.assertEqual(self.q("SELECT count(*) n FROM statistical_reviews")[0]["n"], 0)
        self.assertTrue(all(c["verdict"] != C.V_SUCCESS for c in self.q("SELECT verdict FROM candidates")))

    def test_restart_does_not_repeat_completed_experiments(self):
        eng = self.build()
        eng.run("all", force=True)
        before = {t: self.q(f"SELECT count(*) n FROM {t}")[0]["n"] for t in
                  ("diagnoses", "improvement_hypotheses", "candidates", "historical_backtests", "walk_forward_results")}
        # simulate a restart: new Engine objects on the same database, repeated runs at the same instant
        for _ in range(3):
            e2 = Engine(self.paths, {"ml": self.src}, now_fn=self.clock, readings_fn=GOOD,
                        protocol_path=Path(self.tmp.name) / "protocol_test.json", export=False)
            e2.run("all", force=True)
            e2.close() if _ < 2 else None
        eng2 = e2
        self.addCleanup(e2.close)
        after = {t: eng2.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in before}
        self.assertEqual(before, after)

    def test_repeated_execution_cannot_inflate_shadow_observations(self):
        eng = self.build()
        eng.run("all", force=True)
        self.run_until(6 * 5)
        n1 = self.q("SELECT count(*) n FROM shadow_predictions")[0]["n"]
        for _ in range(4):
            eng.run("all", force=True)
        self.assertEqual(self.q("SELECT count(*) n FROM shadow_predictions")[0]["n"], n1)

    def test_downtime_creates_missed_opportunities_never_reconstructed_forecasts(self):
        eng = self.build()
        eng.run("all", force=True)
        self.run_until(6 * 3)
        have = self.q("SELECT count(*) n FROM shadow_predictions")[0]["n"]
        self.clock.t += 6 * 5 * B       # power outage: five days without any execution
        eng.run("cycle")
        missed = self.q("SELECT count(*) n FROM missed_opportunities")[0]["n"]
        self.assertGreater(missed, 0)
        regs = self.q("SELECT registered_ms,target_open_ms FROM shadow_predictions")
        self.assertTrue(all(r["registered_ms"] < r["target_open_ms"] for r in regs))
        slots_missed = {r["slot"] for r in self.q("SELECT slot FROM missed_opportunities")}
        slots_reg = {r["slot"] for r in self.q("SELECT slot FROM shadow_predictions")}
        self.assertFalse(slots_missed & slots_reg)

    def test_insufficient_evidence_is_not_failure_and_opens_no_cycle(self):
        eng = self.build(history=60)
        eng.run("all", force=True)
        a = self.q("SELECT classification FROM eligibility_assessments")
        self.assertEqual(a[-1]["classification"], C.INSUFFICIENT_EVIDENCE)
        self.assertEqual(self.q("SELECT count(*) n FROM rehabilitation_cycles")[0]["n"], 0)
        self.assertEqual(self.q("SELECT count(*) n FROM candidates")[0]["n"], 0)

    def test_healthy_model_is_left_alone(self):
        eng = self.build(sharpen=1.0)
        eng.run("all", force=True)
        a = self.q("SELECT classification FROM eligibility_assessments")[-1]["classification"]
        self.assertIn(a, (C.HEALTHY, C.DECLINING, C.INSUFFICIENT_EVIDENCE))
        self.assertEqual(self.q("SELECT count(*) n FROM rehabilitation_cycles")[0]["n"], 0)

    def test_existing_rejection_is_preserved_with_its_meaning(self):
        dec = dict(version=1, selected="frequency", flags=["weak_vs_frequency"], challenger="combined", rejected=True)
        eng = self.build(sharpen=1.0, decision=dec, history=60)
        eng.run("all", force=True)
        a = self.q("SELECT classification,reason FROM eligibility_assessments")[-1]
        self.assertEqual(a["classification"], C.REJECTED)
        self.assertIn("existing engine rejected", a["reason"])

    def test_source_outage_defers_work_and_fabricates_nothing(self):
        eng = self.build()
        self.src.fail = True
        r = eng.run("all", force=True)
        self.assertEqual(r["status"], "COMPLETED")
        self.assertEqual(self.q("SELECT count(*) n FROM candidates")[0]["n"], 0)
        self.assertTrue(self.q("SELECT 1 FROM incidents WHERE kind='source_unavailable'"))
        self.assertEqual(self.q("SELECT count(*) n FROM shadow_predictions")[0]["n"], 0)

    def test_stale_source_waits_for_data(self):
        eng = self.build()
        self.src.latest = self.clock.t - 48 * 3_600_000
        eng.run("all", force=True)
        a = self.q("SELECT classification FROM eligibility_assessments")[-1]["classification"]
        self.assertEqual(a, C.WAITING_FOR_DATA)
        self.assertEqual(self.q("SELECT count(*) n FROM rehabilitation_cycles")[0]["n"], 0)

    def test_resource_pressure_defers_heavy_stages(self):
        eng = self.build()
        eng.readings = lambda: dict(loadavg=99.0, cpus=2, free_disk_mb=50_000, free_mem_mb=4000, db_mb=1)
        eng.run("all", force=True)
        self.assertEqual(self.q("SELECT count(*) n FROM diagnoses")[0]["n"], 0)
        self.assertTrue(self.q("SELECT 1 FROM resource_usage WHERE decision LIKE 'defer%'"))
        st = self.q("SELECT status FROM rehabilitation_cycles")
        self.assertEqual(st[0]["status"], "DEFERRED")
        eng.readings = GOOD
        self.clock.t += 2 * 3_600_000
        eng.run("all", force=True)
        self.assertGreater(self.q("SELECT count(*) n FROM diagnoses")[0]["n"], 0)

    def test_crash_mid_stage_is_recovered_without_duplicates(self):
        eng = self.build()
        eng.run("all", force=True)
        # simulate a process killed while a stage row said RUNNING and a run row said RUNNING
        eng.db.execute("UPDATE cycle_stages SET status='RUNNING' WHERE stage='SHADOW_TEST'")
        eng.db.execute("INSERT INTO engine_runs(started_ms,mode,status,software) VALUES(1,'cycle','RUNNING','x')")
        before = self.q("SELECT count(*) n FROM candidates")[0]["n"]
        eng.run("cycle")
        self.assertEqual(self.q("SELECT count(*) n FROM candidates")[0]["n"], before)
        self.assertEqual(self.q("SELECT status FROM engine_runs WHERE started_ms=1")[0]["status"], "ABANDONED")

    def test_low_disk_defers_everything(self):
        eng = self.build()
        eng.readings = lambda: dict(loadavg=.1, cpus=2, free_disk_mb=10, free_mem_mb=4000, db_mb=1)
        r = eng.run("all", force=True)
        self.assertIn("free disk", r["summary"]["deferred"])
        self.assertEqual(self.q("SELECT count(*) n FROM eligibility_assessments")[0]["n"], 0)
        self.assertEqual(self.q("SELECT status FROM engine_runs ORDER BY run_id DESC LIMIT 1")[0]["status"], "DEFERRED")

    def test_run_time_budget_exhaustion_defers_remaining_work(self):
        eng = self.build()
        old = C.RESOURCES["max_runtime_s"]
        C.RESOURCES["max_runtime_s"] = 0
        try:
            r = eng.run("all", force=True)
        finally:
            C.RESOURCES["max_runtime_s"] = old
        self.assertEqual(r["status"], "COMPLETED")
        self.assertTrue(all("budget" in str(v) for k, v in r["summary"].items() if k in ("monitor", "assess", "advance", "shadow", "review")))
        self.assertEqual(self.q("SELECT count(*) n FROM candidates")[0]["n"], 0)

    def test_corrupted_candidate_artifact_is_an_integrity_failure_not_a_prediction(self):
        eng = self.build()
        eng.run("all", force=True)
        cand = self.q("SELECT candidate_id FROM candidates WHERE status='SHADOW' LIMIT 1")[0]["candidate_id"]
        eng.db.execute("DROP TRIGGER candidate_artifacts_no_update")           # simulate on-disk corruption, bypassing the guard
        eng.db.execute("UPDATE candidate_artifacts SET body='{\"fitted\":{\"alpha\":1.0}}' WHERE candidate_id=? AND kind='fitted'", (cand,))
        self.run_until(2)
        v = self.q("SELECT verdict FROM candidates WHERE candidate_id=?", (cand,))[0]["verdict"]
        self.assertEqual(v, C.V_INTEGRITY)
        self.assertEqual(self.q("SELECT count(*) n FROM shadow_predictions WHERE candidate_id=?", (cand,))[0]["n"], 0)
        self.assertTrue(self.q("SELECT 1 FROM incidents WHERE kind='candidate_artifact_corrupt'"))

    def test_parent_prediction_revision_is_an_integrity_failure(self):
        eng = self.build()
        eng.run("all", force=True)
        self.run_until(40)
        row = self.src.rows[1038]       # a registered slot: the producer rewrites its forecast afterwards
        row["p"] = min(.99, row["p"] + .2)
        self.run_until(6 * 12)
        self.assertTrue(self.q("SELECT 1 FROM incidents WHERE kind='parent_prediction_revised'"))


if __name__ == "__main__":
    unittest.main()
