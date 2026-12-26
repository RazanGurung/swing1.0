import hashlib
import json
import shutil
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
from engine import Engine  # noqa: E402
from tests import synth  # noqa: E402

B = C.B


def fresh(**kw):
    eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=kw.pop("seed", 5), signal=kw.pop("signal", 0.2)), **kw)
    return eng, ledger, clock, paths, tmp


class Lifecycle(unittest.TestCase):
    def tearDown(self):
        for e in getattr(self, "_engines", []):
            e.close()

    def engine(self, **kw):
        e = fresh(**kw)
        self._engines = getattr(self, "_engines", []) + [e[0]]
        self.addCleanup(e[1].close)
        return e

    def test_shadow_decisions_precede_their_target_and_are_immutable(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 12, step_min=120)
        rows = eng.db.execute("SELECT * FROM shadow_decisions").fetchall()
        self.assertGreater(len(rows), 100)
        for r in rows:
            self.assertLess(r["registered_ms"], B * (r["slot"] + 2), "registered before the target opened")
            self.assertLessEqual(r["evidence_cutoff_ms"], r["registered_ms"])
            self.assertEqual(r["mode"], "SHADOW_ONLY")
        for sql in ("UPDATE shadow_decisions SET p_combined=0.5", "DELETE FROM shadow_decisions", "UPDATE observations SET inputs='{}'", "DELETE FROM observations",
                    "UPDATE weighting_policies SET kind='x'", "DELETE FROM weighting_policies", "DELETE FROM protocols"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                eng.db.execute(sql)
        with self.assertRaises(sqlite3.IntegrityError):
            eng.db.execute("INSERT INTO promotion_decisions(policy_id,level,decision,reason,decided_ms,production_activation) VALUES('central_replica@1',3,'x','x',1,1)")

    def test_restart_does_not_duplicate_or_double_count(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 8, step_min=120)
        before = {t: eng.db.execute(f"select count(*) from {t}").fetchone()[0] for t in ("observations", "shadow_decisions", "missed_opportunities", "weighting_policies")}
        eng.close()
        eng2 = Engine(paths, now_fn=lambda: clock["now"], readings_fn=synth.readings(), protocol_path=synth.small_protocol(tmp))
        self._engines.append(eng2)
        for _ in range(3):
            eng2.run("cycle", True, "timer")
        after = {t: eng2.db.execute(f"select count(*) from {t}").fetchone()[0] for t in before}
        self.assertEqual(before, after)

    def test_downtime_records_missed_opportunities_and_never_reconstructs(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 6, step_min=120)
        n_before = eng.db.execute("select count(*) from shadow_decisions").fetchone()[0]
        clock["now"] += 8 * B                      # engine is down for eight slots while Central keeps deciding
        ledger.advance(clock["now"])
        eng.run("cycle", False, "timer")
        late = eng.db.execute("select count(*) from missed_opportunities").fetchone()[0]
        self.assertGreater(late, 0)
        for r in eng.db.execute("select * from shadow_decisions where registered_ms>=?", (clock["now"] - 1,)).fetchall():
            self.assertLess(r["registered_ms"], B * (r["slot"] + 2))
        missed = {(r["asset"], r["slot"], r["policy_id"]) for r in eng.db.execute("select * from missed_opportunities")}
        shadow = {(r["asset"], r["slot"], r["policy_id"]) for r in eng.db.execute("select asset,slot,policy_id from shadow_decisions")}
        self.assertFalse(missed & shadow, "a missed opportunity is never filled in afterwards")
        self.assertGreaterEqual(eng.db.execute("select count(*) from shadow_decisions").fetchone()[0], n_before)

    def test_central_ledger_is_never_modified(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 4, step_min=120)
        ledger.db.commit()
        h = hashlib.sha256(paths.central_ledger.read_bytes()).hexdigest()
        for _ in range(3):
            eng.run("cycle", True, "timer")
        self.assertEqual(h, hashlib.sha256(paths.central_ledger.read_bytes()).hexdigest())
        with self.assertRaises(PermissionError):
            D.open_engine_db(paths.central_ledger, paths.protected())

    def test_source_missing_corrupt_or_changed_is_reported_not_fabricated(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 4, step_min=120)
        obs = eng.db.execute("select count(*) from observations").fetchone()[0]
        ledger.close()
        paths.central_ledger.unlink()
        res = eng.run("cycle", True, "timer")
        self.assertEqual(res["status"], "COMPLETED")
        self.assertEqual(eng.db.execute("select count(*) from observations").fetchone()[0], obs)
        self.assertEqual(eng.db.execute("select status from source_health where source='central'").fetchone()[0], "unavailable")
        self.assertTrue(eng.db.execute("select 1 from incidents where kind='source_unavailable'").fetchone())
        db = sqlite3.connect(paths.central_ledger)                      # same table, different schema
        db.execute("create table decisions(a,b)")
        db.commit()
        db.close()
        eng.run("cycle", True, "timer")
        self.assertEqual(eng.db.execute("select status from source_health where source='central'").fetchone()[0], "schema_changed")

    def test_invalid_decisions_are_skipped_with_incident(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 3, step_min=120)
        ledger.db.execute("insert into decisions values('BTC',5000,?,?,null,null)", (B * 5001 + 1, json.dumps(dict(inputs={"price": {"p": 2.0, "v": 1, "issued": 1}}, p=0.5, weights={}, samples={}, decision="long"))))
        ledger.db.execute("insert into decisions values('ETH',5000,?,?,null,null)", (B * 5001 + 1, "not json"))
        ledger.db.commit()
        eng.run("cycle", True, "timer")
        self.assertFalse(eng.db.execute("select 1 from observations where slot=5000").fetchone())
        self.assertGreaterEqual(eng.db.execute("select count(*) from incidents where kind='source_decision_skipped'").fetchone()[0], 2)

    def test_outcome_recorded_once_and_conflict_flagged(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 8, step_min=120)
        row = eng.db.execute("select asset,slot,y,scored_ms from observations where y is not null limit 1").fetchone()
        ledger.db.execute("update decisions set y=? where c=? and i=?", (1 - row["y"], row["asset"], row["slot"]))
        ledger.db.commit()
        eng.run("cycle", True, "timer")
        again = eng.db.execute("select y from observations where asset=? and slot=?", (row["asset"], row["slot"])).fetchone()[0]
        self.assertEqual(again, row["y"])
        self.assertTrue(eng.db.execute("select 1 from incidents where kind='source_changed_outcome'").fetchone())

    def test_resource_pressure_and_low_disk(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 3, step_min=120)
        eng.readings = lambda: dict(loadavg=9.0, cpus=4, free_disk_mb=1e5, free_mem_mb=4000, db_mb=1)
        clock["now"] += 7 * 24 * 60 * 60_000
        ledger.advance(clock["now"])
        res = eng.run("cycle", True, "timer")
        self.assertFalse(res["summary"]["heavy_allowed"])
        self.assertIn("deferred", str(res["summary"]["reliability"]))
        self.assertIsInstance(res["summary"]["observe"], dict)             # light work still ran
        eng.readings = lambda: dict(loadavg=0.1, cpus=4, free_disk_mb=10, free_mem_mb=4000, db_mb=1)
        res = eng.run("cycle", True, "timer")
        self.assertIn("deferred", res["summary"])
        self.assertTrue(eng.db.execute("select 1 from incidents where kind='resource_deferral'").fetchone())

    def test_crash_recovery_and_trigger_provenance(self):
        eng, ledger, clock, paths, tmp = self.engine()
        eng.db.execute("INSERT INTO engine_runs(started_ms,status,software,protocol_sha,trigger_source) VALUES(1,'RUNNING','x','x','timer')")
        clock["now"] = B * 1001
        res = eng.run("cycle", False, "timer")
        self.assertEqual(eng.db.execute("select status from engine_runs where run_id=1").fetchone()[0], "ABANDONED")
        self.assertEqual(eng.db.execute("select trigger_source from engine_runs where run_id=?", (res["run_id"],)).fetchone()[0], "timer")

    def test_changed_protocol_file_cannot_replace_the_frozen_one(self):
        eng, ledger, clock, paths, tmp = self.engine()
        eng.close()
        other = synth.small_protocol(tmp, review={"margin": 0.5})
        eng2 = Engine(paths, now_fn=lambda: clock["now"], readings_fn=synth.readings(), protocol_path=other)
        self._engines.append(eng2)
        self.assertEqual(eng2.proto["review"]["margin"], 0.001)
        self.assertTrue(eng2.db.execute("select 1 from incidents where kind='protocol_file_changed'").fetchone())

    def test_no_activation_path_exists(self):
        eng, ledger, clock, paths, tmp = self.engine()
        synth.run_slots(eng, ledger, clock, 1000, 4, step_min=120)
        self.assertEqual(eng.db.execute("select count(*) from promotion_decisions where production_activation<>0").fetchone()[0], 0)
        self.assertEqual(eng.db.execute("select count(*) from shadow_decisions where mode<>'SHADOW_ONLY'").fetchone()[0], 0)
        self.assertFalse(C.PRODUCTION_ACTIVATION)

    def test_challenger_budget_and_memory_gate(self):
        eng, ledger, clock, paths, tmp = self.engine()
        clock["now"] = B * 1001
        eng.generate(True)
        n1 = eng.db.execute("select count(*) from weighting_policies where role='challenger'").fetchone()[0]
        self.assertEqual(n1, eng.proto["budget"]["max_new_challengers_per_day"])
        eng.generate(True)                                                    # same day: the budget holds
        self.assertEqual(eng.db.execute("select count(*) from weighting_policies where role='challenger'").fetchone()[0], n1)
        clock["now"] += C.DAY + 1
        eng.generate(True)
        self.assertEqual(eng.db.execute("select count(*) from weighting_policies where role='challenger'").fetchone()[0], 2 * n1)
        from learning import memory
        for k in range(3):
            eng.db.execute("INSERT INTO research_memory(memory_id,kind,finding,config_hash,outcome,evidence_n,conclusion,status,policy_id,created_ms) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (f"M{k}", "recency", f"f{k}", f"h{k}", "NO_MEASURABLE_IMPROVEMENT", 100, "c", "CONFIRMED_NO_BENEFIT", f"p{k}", 1))
        self.assertFalse(memory.consult(eng.db, "recency", 120)[0])
        self.assertTrue(memory.consult(eng.db, "recency", 400)[0])
        self.assertTrue(memory.consult(eng.db, "hybrid", 120)[0])


class ExportHonesty(unittest.TestCase):
    def test_snapshot_is_complete_atomic_and_honest(self):
        eng, ledger, clock, paths, tmp = fresh()
        self.addCleanup(eng.close)
        synth.run_slots(eng, ledger, clock, 1000, 6, step_min=120)
        pub = paths.publish
        man = json.loads((pub / "manifest.json").read_text())
        for f in man["data"]["files"]:
            doc = json.loads((pub / f).read_text())
            self.assertEqual(doc["schema_version"], 1)
            self.assertEqual(doc["snapshot_id"], man["snapshot_id"])
            self.assertIn("generated_at", doc)
        status = json.loads((pub / "status.json").read_text())["data"]
        self.assertEqual(status["mode"], "SHADOW_ONLY")
        self.assertEqual(status["production_activation"], "disabled by design (level 3)")
        self.assertEqual(json.loads((pub / "regimes.json").read_text())["data"]["status"], "NOT_CONNECTED")
        self.assertEqual(json.loads((pub / "performance.json").read_text())["data"]["conclusion"], "INSUFFICIENT_EVIDENCE")
        self.assertIsNone(json.loads((pub / "integration" / "central-weighting-shadow.json").read_text())["data"]["champion"])
        text = "".join(p.read_text() for p in pub.rglob("*.json"))
        self.assertNotIn("NaN", text)
        self.assertNotIn(str(paths.home), text.replace("\\\\", "/").replace("\\", "/") if str(paths.home) in text else "")
        self.assertFalse(list(pub.rglob("*.tmp")))
        cmp_doc = json.loads((pub / "comparisons.json").read_text())["data"]
        self.assertEqual(cmp_doc["financial"]["status"], "NOT_CONNECTED")

    def test_failed_export_keeps_previous_snapshot(self):
        from reporting import export
        eng, ledger, clock, paths, tmp = fresh()
        self.addCleanup(eng.close)
        synth.run_slots(eng, ledger, clock, 1000, 3, step_min=120)
        before = (paths.publish / "manifest.json").read_text()
        orig = export.current_doc
        export.current_doc = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        self.addCleanup(setattr, export, "current_doc", orig)
        msg = export.publish(eng.db, paths, clock["now"] + 1, eng.proto, {}, {"regime": {"detail": ""}})
        self.assertIn("previous snapshot retained", msg)
        self.assertEqual(before, (paths.publish / "manifest.json").read_text())


if __name__ == "__main__":
    unittest.main()
