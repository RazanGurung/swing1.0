"""Recovery, idempotence, degraded inputs, resource deferral, locking, atomic publication and isolation."""
import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import resources  # noqa: E402
from tests import synth  # noqa: E402

LAB = Path(__file__).resolve().parent.parent


def counts(db):
    return {t: db.execute(f"select count(*) from {t}").fetchone()[0] for t in ("opportunities", "opportunity_outcomes", "shadow_decisions", "decision_outcomes", "leverage_candidates", "risk_policies", "replica_checks")}


def finish(h, n=14, **kw):
    last = h.populate(n, **kw)
    h.clock["now"] = last + 3600_000
    return last


NEEDS_CENTRAL_CODE = ("fixed_margin@1", "existing_adaptive@1")      # the incumbent only replays what Central recorded; these two call Central's own code


def stable(h, runs=3):
    """Run until the engine has nothing left to do (challengers backfilled), advancing the clock by seconds only."""
    for _ in range(runs):
        h.clock["now"] += 60_000
        h.run("light")
    return counts(h.engine().db)


class Recovery(unittest.TestCase):
    def test_running_rows_from_a_killed_run_become_abandoned(self):
        h = synth.Harness()
        try:
            finish(h)
            eng = h.engine()
            eng.db.execute("insert into engine_runs(started_ms,status,software,protocol_sha,trigger_source,mode) values(1,'RUNNING','x','y','timer','light')")
            r = h.run("light")
            self.assertEqual(r["status"], "COMPLETED")
            self.assertEqual(eng.db.execute("select status from engine_runs where run_id=1").fetchone()[0], "ABANDONED")
            self.assertTrue(eng.db.execute("select 1 from audit_events where kind='recovered_after_interruption'").fetchone())
        finally:
            h.close()

    def test_other_lanes_running_run_is_not_abandoned(self):
        h = synth.Harness()
        try:
            finish(h)
            eng = h.engine()
            eng.db.execute("insert into engine_runs(started_ms,status,software,protocol_sha,trigger_source,mode) values(1,'RUNNING','x','y','timer','heavy')")
            h.run("light")
            self.assertEqual(eng.db.execute("select status from engine_runs where run_id=1").fetchone()[0], "RUNNING")
        finally:
            h.close()

    def test_a_crash_inside_a_task_is_recorded_and_other_tasks_continue(self):
        h = synth.Harness()
        try:
            finish(h)
            eng = h.engine()
            eng.settle = lambda force=False, budget=None: (_ for _ in ()).throw(RuntimeError("boom"))
            r = h.run("light")
            self.assertEqual(r["status"], "COMPLETED")
            self.assertTrue(str(r["summary"]["settle"]).startswith("failed"))
            self.assertTrue(eng.db.execute("select 1 from incidents where kind='task_failed' and ref='settle'").fetchone())
            self.assertGreater(eng.db.execute("select count(*) from shadow_decisions").fetchone()[0], 0)
        finally:
            h.close()

    def test_a_restart_with_a_new_engine_instance_resumes_without_duplicates(self):
        h = synth.Harness()
        try:
            finish(h)
            before = stable(h)
            h.eng.close()
            h.eng = None
            self.assertEqual(stable(h, 1), before)
        finally:
            h.close()


class Idempotence(unittest.TestCase):
    def test_repeated_runs_add_nothing_and_forced_runs_never_duplicate_evidence(self):
        h = synth.Harness()
        try:
            finish(h)
            first = stable(h)
            self.assertEqual(stable(h, 2), first)
            for _ in range(3):
                h.clock["now"] += 60_000
                h.run("light", force=True)
            db = h.engine().db
            now = counts(db)
            for key in ("opportunities", "opportunity_outcomes", "replica_checks"):
                self.assertEqual(now[key], first[key], key)
            dup = db.execute("select count(*) from (select policy_id,asset,start_ms,count(*) c from shadow_decisions group by 1,2,3 having c>1)").fetchone()[0]
            self.assertEqual(dup, 0)
            self.assertEqual(now["shadow_decisions"], now["decision_outcomes"])
            self.assertEqual(now["shadow_decisions"], now["risk_policies"] * now["opportunities"] - db.execute("select count(*) from opportunities o join risk_policies p where not exists (select 1 from shadow_decisions d where d.policy_id=p.policy_id and d.asset=o.asset and d.start_ms=o.start_ms)").fetchone()[0])
        finally:
            h.close()

    def test_a_new_opportunity_is_added_exactly_once(self):
        h = synth.Harness()
        try:
            finish(h)
            a = stable(h)
            h.ledger.add("BTC", 900, 1, 0.56, 5, 40.0, 0.012, synth.vector(__import__("random").Random(1), 1, 5, 40.0, 0.004, 0.003))
            h.clock["now"] += 3600_000 * 40
            h.run("light")
            h.run("light")
            b = counts(h.engine().db)
            self.assertEqual(b["opportunities"], a["opportunities"] + 1)
            self.assertEqual(b["opportunity_outcomes"], a["opportunity_outcomes"] + 1)
            self.assertEqual(h.engine().db.execute("select count(*) from shadow_decisions where asset='BTC' and start_ms=?", ((900 + 2) * synth.B,)).fetchone()[0], b["risk_policies"])
        finally:
            h.close()


class DegradedInputs(unittest.TestCase):
    def test_missing_central_ledger_is_reported_and_nothing_is_invented(self):
        h = synth.Harness()
        try:
            finish(h, 2)
            h.ledger.close()
            (h.home / "central-lab" / "state" / "ledger.db").unlink()
            r = h.run("light")
            self.assertEqual(r["status"], "COMPLETED")
            db = h.engine().db
            self.assertEqual(db.execute("select count(*) from opportunities").fetchone()[0], 0)
            self.assertEqual(db.execute("select count(*) from shadow_decisions").fetchone()[0], 0)
            self.assertEqual(db.execute("select status from source_health where source='central_ledger'").fetchone()[0], "unavailable")
        finally:
            h.close()

    def test_missing_mechanics_blocks_policies_that_need_them_without_inventing_decisions(self):
        h = synth.Harness(with_central_code=False)
        try:
            finish(h, 3)
            r = h.run("light")
            self.assertEqual(r["status"], "COMPLETED")
            db = h.engine().db
            marks = ",".join("?" * len(NEEDS_CENTRAL_CODE))
            self.assertEqual(db.execute(f"select count(*) from shadow_decisions where policy_id in ({marks})", NEEDS_CENTRAL_CODE).fetchone()[0], 0)   # nothing is invented for them
            self.assertGreater(db.execute("select count(*) from shadow_decisions").fetchone()[0], 0)                                                   # independent policies are unaffected
            self.assertTrue(db.execute("select 1 from incidents where kind='mechanics_unavailable'").fetchone())
            self.assertEqual(db.execute("select status from source_health where source='central_code'").fetchone()[0], "unavailable")
        finally:
            h.close()

    def test_tampered_mechanics_are_refused(self):
        h = synth.Harness()
        try:
            finish(h, 3)
            f = h.home / "central-lab" / "margin.py"
            f.write_bytes(f.read_bytes() + b"\n# tampered\n")
            h.run("light")
            db = h.engine().db
            marks = ",".join("?" * len(NEEDS_CENTRAL_CODE))
            self.assertEqual(db.execute(f"select count(*) from shadow_decisions where policy_id in ({marks})", NEEDS_CENTRAL_CODE).fetchone()[0], 0)
            self.assertTrue(db.execute("select 1 from incidents where kind='mechanics_unavailable'").fetchone())
        finally:
            h.close()

    def test_an_unreadable_optional_snapshot_is_ignored_not_fatal(self):
        h = synth.Harness()
        try:
            finish(h)
            d = h.paths.regime_dir
            d.mkdir(parents=True, exist_ok=True)
            (d / "manifest.json").write_text("{not json", encoding="utf-8")
            r = h.run("light")
            self.assertEqual(r["status"], "COMPLETED")
            self.assertGreater(h.engine().db.execute("select count(*) from shadow_decisions").fetchone()[0], 0)
        finally:
            h.close()


class Resources(unittest.TestCase):
    def test_a_nearly_full_disk_defers_the_whole_run(self):
        h = synth.Harness()
        try:
            finish(h)
            eng = h.engine()
            eng.readings = lambda: dict(loadavg=0.1, cpus=4, free_disk_mb=5, free_mem_mb=4000, db_mb=1)
            r = h.run("light")
            self.assertIn("deferred", r["summary"])
            self.assertEqual(eng.db.execute("select count(*) from shadow_decisions").fetchone()[0], 0)
            self.assertEqual(eng.db.execute("select status from engine_runs order by run_id desc limit 1").fetchone()[0], "DEFERRED")
        finally:
            h.close()

    def test_heavy_work_defers_under_load_but_light_work_continues(self):
        h = synth.Harness()
        try:
            finish(h)
            eng = h.engine()
            eng.readings = lambda: dict(loadavg=40.0, cpus=4, free_disk_mb=50000, free_mem_mb=4000, db_mb=1)
            r = h.run("cycle")
            self.assertTrue(str(r["summary"]["market"]).startswith("deferred"))
            self.assertGreater(eng.db.execute("select count(*) from shadow_decisions").fetchone()[0], 0)
        finally:
            h.close()

    def test_the_lock_admits_one_instance_and_releases_it(self):
        f = Path(os.environ.get("TEMP", "/tmp")) / f"risk-lock-{os.getpid()}.lock"
        a, b = resources.Lock(f), resources.Lock(f)
        try:
            self.assertTrue(a.acquire())
            self.assertFalse(b.acquire())
            a.release()
            self.assertTrue(b.acquire())
        finally:
            a.release()
            b.release()
            f.unlink(missing_ok=True)

    def test_the_command_line_refuses_a_second_instance_of_the_same_lane(self):
        h = synth.Harness()
        try:
            h.paths.ensure()
            held = resources.Lock(h.paths.locks / "engine-light.lock")
            self.assertTrue(held.acquire())
            try:
                p = subprocess.run([sys.executable, "-IBS", str(LAB / "engine.py"), "--root", str(h.paths.root), "--home", str(h.home), "--mode", "light"], capture_output=True, text=True, timeout=120, cwd=str(LAB))
                self.assertEqual(p.returncode, 0)
                self.assertIn("another light instance is running", p.stderr)
            finally:
                held.release()
        finally:
            h.close()

    def test_the_two_lanes_use_different_locks(self):
        import engine
        self.assertEqual(engine.lanes_for("light"), ["light"])
        self.assertEqual(engine.lanes_for("market"), ["heavy"])
        self.assertEqual(engine.lanes_for("cycle"), ["light", "heavy"])


class Publication(unittest.TestCase):
    def test_every_document_validates_and_the_manifest_is_complete(self):
        h = synth.Harness()
        try:
            finish(h, 20)
            h.run("light")
            out = h.paths.publish
            man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            names = man["data"]["files"] if "data" in man else man["files"]
            self.assertGreaterEqual(len(names), 12)
            for n in names:
                doc = json.loads((out / n).read_text(encoding="utf-8"))
                for key in ("generated_at", "expires_at", "schema_version", "snapshot_id", "data"):
                    self.assertIn(key, doc, n)
                self.assertEqual(doc["mode"], "SHADOW_ONLY")
                self.assertIs(doc["production_activation"], False)
            self.assertTrue((out / "integration" / "central-risk-shadow.json").exists())
        finally:
            h.close()

    def test_nothing_published_exceeds_the_ceiling_or_claims_activation(self):
        h = synth.Harness()
        try:
            finish(h, 20)
            h.run("light")
            doc = json.loads((h.paths.publish / "integration" / "central-risk-shadow.json").read_text(encoding="utf-8"))
            text = json.dumps(doc)
            body = doc.get("data", doc)
            self.assertIs(body.get("production_activation", False), False)
            self.assertEqual(body.get("mode", "SHADOW_ONLY"), "SHADOW_ONLY")
            for rec in body.get("recommendations", []):
                self.assertLessEqual(rec["recommended_leverage"], 20)
            self.assertNotIn("NaN", text)
        finally:
            h.close()

    def test_a_failure_while_publishing_keeps_the_previous_snapshot(self):
        h = synth.Harness()
        try:
            finish(h, 20)
            h.run("light")
            f = h.paths.publish / "status.json"
            before = f.read_bytes()
            from reporting import export
            original = export.current_doc
            export.current_doc = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("render failure"))
            try:
                h.clock["now"] += 3600_000
                r = h.run("light", force=True)
            finally:
                export.current_doc = original
            self.assertEqual(r["status"], "COMPLETED")
            self.assertIn("error", r["summary"]["export"])
            self.assertEqual(f.read_bytes(), before)
            self.assertFalse(list(h.paths.publish.glob("*.tmp")))
        finally:
            h.close()

    def test_republishing_unchanged_data_is_stable_apart_from_timestamps(self):
        h = synth.Harness()
        try:
            finish(h, 20)
            h.run("light")
            a = json.loads((h.paths.publish / "portfolios.json").read_text(encoding="utf-8"))
            h.clock["now"] += 60_000
            h.run("light")
            b = json.loads((h.paths.publish / "portfolios.json").read_text(encoding="utf-8"))
            h.clock["now"] += 60_000
            h.run("light")
            c = json.loads((h.paths.publish / "portfolios.json").read_text(encoding="utf-8"))
            self.assertEqual(b["data"], c["data"])                                # unchanged inputs give an identical published document
            self.assertEqual(a["schema_version"], c["schema_version"])
        finally:
            h.close()


class Review(unittest.TestCase):
    def test_the_frozen_review_cannot_run_without_enough_prospective_blocks_and_never_twice(self):
        h = synth.Harness()
        try:
            finish(h, 30)
            h.run("light")
            h.clock["now"] += 3600_000 * 24 * 7
            h.run("light", force=True)
            db = h.engine().db
            self.assertEqual(db.execute("select count(*) from statistical_reviews").fetchone()[0], 0)
            self.assertFalse(db.execute("select 1 from policy_status where verdict='STATISTICALLY_SUPPORTED'").fetchone())
            with self.assertRaises(Exception):
                db.execute("insert into promotion_decisions(policy_id,level,decision,decided_ms,production_activation) values('adaptive_leverage@1',3,'ACTIVATE',1,1)")
        finally:
            h.close()

    def test_challenger_generation_is_bounded_and_idempotent(self):
        h = synth.Harness()
        try:
            finish(h, 20)
            h.run("light")
            n1 = h.engine().db.execute("select count(*) from risk_policies").fetchone()[0]
            for _ in range(6):
                h.clock["now"] += 3600_000 * 30
                h.run("light", force=True)
            n2 = h.engine().db.execute("select count(*) from risk_policies").fetchone()[0]
            self.assertLessEqual(n2 - n1, 3 * 6)
            self.assertLessEqual(h.engine().db.execute("select count(*) from risk_policies where role='challenger'").fetchone()[0], 40)
            hashes = [r[0] for r in h.engine().db.execute("select config_hash from risk_policies")]
            self.assertEqual(len(hashes), len(set(hashes)))
        finally:
            h.close()


class Isolation(unittest.TestCase):
    def test_protected_files_are_byte_identical_after_every_mode(self):
        h = synth.Harness()
        try:
            finish(h, 14)
            watched = [h.home / "central-lab" / n for n in ("margin.py", "execution.py", "bridge.py")] + [h.home / "central-lab" / "state" / "ledger.db"]
            sums = lambda: [hashlib.sha256(p.read_bytes()).hexdigest() for p in watched]
            before = sums()
            for mode in ("light", "heavy", "cycle", "export"):
                h.clock["now"] += 3600_000
                h.run(mode, force=True)
            self.assertEqual(before, sums())
        finally:
            h.close()

    def test_the_engine_writes_only_beneath_its_own_directories(self):
        h = synth.Harness()
        try:
            finish(h, 14)
            snapshot = lambda root: {str(p.relative_to(root)): p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}
            before = snapshot(h.home / "central-lab")
            h.run("cycle", force=True)
            self.assertEqual(before, snapshot(h.home / "central-lab"))
        finally:
            h.close()

    def test_the_cli_status_mode_runs_with_the_isolated_interpreter_flags(self):
        h = synth.Harness()
        try:
            p = subprocess.run([sys.executable, "-IBS", str(LAB / "engine.py"), "--root", str(h.paths.root), "--home", str(h.home), "--mode", "status"], capture_output=True, text=True, timeout=120, cwd=str(LAB))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout)["mode"], "SHADOW_ONLY")
        finally:
            h.close()


if __name__ == "__main__":
    unittest.main()
