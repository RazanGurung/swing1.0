"""Failure-memory synchronisation (promotionlab/evolution/sync.py) and the bounded read-only snapshot (db.py).

The scenarios reproduce the SHAPE of the audited situation (16 recorded failures that are really three distinct changes, a workspace that held 14 of them). The counts are fixture parameters here and
appear nowhere in the code under test. Everything is synthetic and labelled so; it is evidence that the mechanism works, not that JEV improves."""
import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import harness as H
from promotionlab import db as DB
from promotionlab.config import dump
from promotionlab.evolution import sync as SYNC

HOUR = 3_600_000
CHANGES = (("min_edge", 0.02, 0.015), ("hurdle_usd", 0.5, 0.375), ("disagreement_penalty", 1.0, 0.75))
SPEC = (7, 6, 3)                                                      # attempts per distinct change: 16 failures, 3 distinct changes


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Upstream:
    """A production-shaped promotion database, built through the real migrations, with a finished controller run so that it is fresh."""

    def __init__(self, now, tmp, run_age_ms=30_000):
        self.path = Path(tmp) / "up" / "promotion.db"
        self.path.parent.mkdir(parents=True)
        self.db = DB.migrate(DB.open_db(self.path), now)
        self.now, self.n = now, 0
        self.db.execute("INSERT INTO pm_runs(started_ms,finished_ms,mode,status,summary,error,software) VALUES(?,?,?,?,?,?,?)", (now - run_age_ms - 30_000, now - run_age_ms, "OBSERVE_ONLY", "OK", "{}", None, "t"))

    def failure(self, spec_index, prefix="PC-C-", with_finding=False, classification="NO_BEHAVIORAL_EFFECT", changes=None, cid=None):
        param, old, new = CHANGES[spec_index]
        ch = changes or {param: [old, new]}
        self.n += 1
        cid = cid or f"{prefix}{0xabc000 + self.n * 7919:016x}"
        fid = None
        if with_finding:
            fid = f"F-{self.n:04d}"
            self.db.execute("INSERT INTO pm_findings(finding_id,producer,origin_engine,origin_version,origin_policy,source_database,source_record,source_digest,source_protocol,candidate_ref,hypothesis_id,correction_id,"
                            "parent_ref,asset,regime,decision_cutoff,training_cutoff,outcome_maturity,evidence_class,independent_count,evaluation_period,evaluation_result,limitations,category,body,first_seen_ms) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (fid, "decision-evaluation", "decision-evaluation", None, None, "x", cid, f"dig{self.n}", None, None, None, None, None, "BTC", None,
                                                                                         None, None, None, "SYNTHETIC", 8, None, None, "[]", "EDGE", "{}", self.now))
        self.db.execute("INSERT INTO pm_candidates VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (cid, fid, "EDGE", "fusion", "bundle", dump(ch), None, None, "AUTONOMOUS", H_family(ch), None, self.now - 5 * HOUR))
        for i, (a, b, why) in enumerate((("DISCOVERED", None, "d"), ("EVIDENCE_SCREENING", "DISCOVERED", "s"), ("CANDIDATE_CREATED", "EVIDENCE_SCREENING", "c"),
                                         ("HISTORICAL_SCREENING", "CANDIDATE_CREATED", "h"), ("HISTORICAL_REJECTED", "HISTORICAL_SCREENING", "r"))):
            self.db.execute("INSERT INTO pm_transitions(candidate_id,from_state,to_state,at_ms,engine,reason,evidence,protocol,blockers,idem) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (cid, b, a, self.now - 5 * HOUR + i, "promotion-lab", why, None, "p", "[]", f"{a}:{i}"))
        self.db.execute("INSERT INTO pm_failures(candidate_id,classification,analysis,follow_up,follow_up_ref,at_ms) VALUES(?,?,?,?,?,?)",
                        (cid, classification, dump(dict(decisions_examined=26, by_classification={"NO_DECISION_EFFECT": 21})), "NEW_CANDIDATE", None, self.now - 4 * HOUR + self.n))
        return cid

    def full(self, n=None):
        ids = []
        for idx, count in enumerate(SPEC):
            for _ in range(count):
                if n is not None and len(ids) >= n:
                    return ids
                ids.append(self.failure(idx))
        return ids

    def seal(self):
        self.db.commit() if self.db.in_transaction else None
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.close()
        self.db = None

    def reopen(self):
        self.db = DB.open_db(self.path)


def H_family(ch):
    from promotionlab.evolution import store as ST
    return ST.family_of(ch)


class Workspace:
    """The correction workspace: the real controller and a real Fusion engine in a temporary home."""

    def __init__(self):
        self.lab = H.Lab(with_candidates=0)
        self.addr = self.lab.ctl

    def configure(self, up_path):
        DB.set_meta(self.lab.ctl.db, "sync_upstream_db", str(up_path))

    def local(self):
        return [dict(r) for r in self.lab.ctl.db.execute("SELECT candidate_id,classification,analysis,follow_up FROM pm_failures ORDER BY candidate_id")]


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace()
        self.addCleanup(self.ws.lab.close)
        self.now = self.ws.lab.ctl.now
        self.tmp = Path(tempfile.mkdtemp(prefix="sync-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def upstream(self, n=None):
        up = Upstream(self.now, self.tmp)
        ids = up.full(n)
        up.seal()
        return up, ids

    def sync(self, **kw):
        return SYNC.run(self.ws.lab.ctl, **kw)


class Reconciliation(Base):
    def test_a_workspace_holding_14_of_16_learns_the_other_two_through_the_scheduled_tick(self):
        up, ids = self.upstream(14)
        self.ws.configure(up.path)
        out = self.ws.lab.tick()
        first = out["evolution"]["failure_sync"]
        self.assertEqual((first["status"], first["upstream_failure_count"], first["missing_count"]), ("SYNCED", 14, 0))
        self.assertEqual(len(self.ws.local()), 14)
        up.reopen()
        up.failure(2)
        up.failure(2)
        up.seal()
        before = sha(up.path)
        out = self.ws.lab.tick()
        rep = out["evolution"]["failure_sync"]
        self.assertEqual(rep["status"], "SYNCED")
        self.assertEqual((rep["upstream_failure_count"], rep["locally_recognised_count"], rep["mirrored_this_pass"], rep["missing_count"]), (16, 16, 2, 0))
        self.assertEqual(len(self.ws.local()), 16)
        self.assertEqual(sha(up.path), before, "the upstream database must not change")
        self.assertIsNotNone(rep["last_successful_reconciliation_ms"])

    def test_sixteen_failures_are_three_unique_changes(self):
        up, ids = self.upstream()
        self.ws.configure(up.path)
        rep = self.sync()
        self.assertEqual((rep["upstream_failure_count"], rep["unique_failure_count"], rep["duplicate_failures"]), (16, 3, 13))
        self.assertEqual(rep["status"], "SYNCED")

    def test_repeating_the_pass_creates_no_duplicate_and_changes_nothing(self):
        up, ids = self.upstream()
        self.ws.configure(up.path)
        self.sync()
        snap = self.ws.local()
        maps = self.ws.lab.ctl.db.execute("SELECT count(*) FROM ev_sync_failures").fetchone()[0]
        for _ in range(3):
            rep = self.sync()
            self.assertEqual((rep["mirrored_this_pass"], rep["status"]), (0, "SYNCED"))
        self.assertEqual(self.ws.local(), snap)
        self.assertEqual(self.ws.lab.ctl.db.execute("SELECT count(*) FROM ev_sync_failures").fetchone()[0], maps)
        self.assertEqual(self.ws.lab.ctl.db.execute("SELECT count(*) FROM pm_failures").fetchone()[0], 16)

    def test_an_interruption_halfway_leaves_a_consistent_prefix_and_the_resume_matches_a_clean_run(self):
        up, ids = self.upstream()
        self.ws.configure(up.path)
        real, calls = SYNC._mirror_one, [0]

        def dies(*a, **k):
            calls[0] += 1
            if calls[0] == 9:
                raise RuntimeError("process killed")
            return real(*a, **k)
        with mock.patch.object(SYNC, "_mirror_one", dies):
            with self.assertRaises(RuntimeError):
                self.sync()
        self.assertEqual(len(self.ws.local()), 8)                                       # eight whole failures, the ninth rolled back completely
        self.assertEqual(self.ws.lab.ctl.db.execute("SELECT count(*) FROM ev_sync_failures").fetchone()[0], 8)
        for r in self.ws.lab.ctl.db.execute("SELECT candidate_id FROM pm_candidates"):
            self.assertTrue(self.ws.lab.ctl.db.execute("SELECT 1 FROM pm_failures WHERE candidate_id=?", (r[0],)).fetchone(), "no candidate without its failure")
        rep = self.sync()
        self.assertEqual((rep["status"], rep["mirrored_this_pass"], rep["missing_count"]), ("SYNCED", 8, 0))
        other = Workspace()
        self.addCleanup(other.lab.close)
        other.configure(up.path)
        SYNC.run(other.lab.ctl)
        self.assertEqual(self.ws.local(), other.local(), "an interrupted-and-resumed run ends identical to a clean one")

    def test_a_pass_cut_short_by_its_budget_is_reported_incomplete_and_finished_by_the_next(self):
        up, ids = self.upstream()
        self.ws.configure(up.path)
        rep = self.sync(limits=dict(max_per_run=5))
        self.assertEqual((rep["status"], rep["mirrored_this_pass"], rep["deferred_by_limit"], rep["missing_count"]), ("INCOMPLETE", 5, 11, 11))
        self.assertEqual(rep["backlog"], 11 + rep["unresolved_failures"])
        rep = self.sync(limits=dict(max_per_run=50))
        self.assertEqual((rep["status"], rep["missing_count"]), ("SYNCED", 0))

    def test_the_upstream_findings_and_transitions_travel_with_the_failure_and_stay_inert(self):
        up = Upstream(self.now, self.tmp)
        cid = up.failure(0, with_finding=True)
        up.seal()
        self.ws.configure(up.path)
        self.sync()
        db = self.ws.lab.ctl.db
        self.assertTrue(db.execute("SELECT 1 FROM pm_findings WHERE source_record=?", (cid,)).fetchone())
        self.assertEqual(db.execute("SELECT to_state FROM pm_transitions WHERE candidate_id=? ORDER BY event_id DESC LIMIT 1", (cid,)).fetchone()[0], "HISTORICAL_REJECTED")
        self.assertEqual(db.execute("SELECT count(*) FROM pm_requests").fetchone()[0], 0)

    def test_the_synchronised_failures_are_then_investigated_by_the_existing_follow_up(self):
        up, ids = self.upstream()
        self.ws.configure(up.path)
        out = self.ws.lab.tick()
        evo = out["evolution"]
        self.assertEqual(evo["failure_sync"]["mirrored_this_pass"], 16)
        self.assertEqual(evo["failures"], 16)                                           # the follow-up that already existed now sees all sixteen


class Identity(Base):
    def test_the_same_change_under_a_different_candidate_prefix_is_a_duplicate_not_a_conflict(self):
        up = Upstream(self.now, self.tmp)
        up.failure(0, prefix="PC-C-")
        up.failure(0, prefix="cand-")
        up.seal()
        self.ws.configure(up.path)
        rep = self.sync()
        self.assertEqual((rep["status"], rep["upstream_failure_count"], rep["unique_failure_count"], rep["duplicate_failures"], rep["quarantined_conflicts"]), ("SYNCED", 2, 1, 1, 0))

    def test_a_conflicting_revision_is_quarantined_and_never_merged(self):
        up = Upstream(self.now, self.tmp)
        cid = up.failure(0)
        up.seal()
        self.ws.configure(up.path)
        self.sync()
        db = self.ws.lab.ctl.db
        # the source is replaced by one that reuses the candidate id for a DIFFERENT change under the same classification: a revised or substituted record
        other = Upstream(self.now, self.tmp / "o")
        other.failure(1, cid=cid)
        other.seal()
        shutil.copy(other.path, up.path)
        rep = self.sync()
        self.assertEqual(rep["status"], "SYNCED_WITH_CONFLICTS")
        self.assertEqual(rep["quarantined_conflicts"], 1)
        self.assertTrue(rep["source_replaced"])
        row = db.execute("SELECT * FROM ev_sync_conflicts").fetchone()
        self.assertEqual(row["upstream_candidate_id"], cid)
        self.assertNotEqual(row["local_digest"], row["upstream_digest"])
        self.assertEqual(json.loads(db.execute("SELECT changes FROM pm_candidates WHERE candidate_id=?", (cid,)).fetchone()[0]), {"min_edge": [0.02, 0.015]})
        self.assertEqual(len(self.ws.local()), 1)

    def test_ids_alone_never_establish_completeness(self):
        """A higher upstream id does not make the workspace complete: identity is the candidate, the classification and the content, so a delayed record is found."""
        up = Upstream(self.now, self.tmp)
        up.failure(0), up.failure(1), up.failure(2)
        up.seal()
        self.ws.configure(up.path)
        self.sync()
        up.reopen()
        up.failure(0)                                                                  # a delayed record with a later id but the same change as an earlier one
        up.seal()
        rep = self.sync()
        self.assertEqual((rep["status"], rep["upstream_failure_count"], rep["missing_count"], rep["mirrored_this_pass"]), ("SYNCED", 4, 0, 1))


class Honesty(Base):
    def test_a_stale_source_is_never_reported_as_synced(self):
        up = Upstream(self.now, self.tmp, run_age_ms=48 * HOUR)
        up.failure(0)
        up.seal()
        self.ws.configure(up.path)
        rep = self.sync()
        self.assertEqual(rep["status"], "STALE_SOURCE")
        self.assertEqual(rep["source_freshness"]["state"], "STALE")
        self.assertEqual(len(self.ws.local()), 1)                                        # what it could learn it learned, but it does not claim to be current
        self.assertIsNone(rep["last_successful_reconciliation_ms"])

    def test_an_unreadable_source_changes_nothing_and_says_why(self):
        up, ids = self.upstream(3)
        self.ws.configure(up.path)
        self.sync()
        with mock.patch.object(DB, "open_db", side_effect=DB.SnapshotLimitExceeded("snapshot limit: x is 9 bytes, the bounded snapshot ceiling is 1", size=9, limit=1, source="x")):
            rep = SYNC.run(self.ws.lab.ctl)
        self.assertEqual(rep["status"], "SOURCE_UNAVAILABLE")
        self.assertEqual((rep["kind"], rep["recoverable"], rep["detail"]["limit"]), ("SNAPSHOT_LIMIT_EXCEEDED", True, 1))
        self.assertEqual(len(self.ws.local()), 3)
        self.assertEqual(SYNC.summary(self.ws.lab.ctl.db)["status"], "SOURCE_UNAVAILABLE")
        self.assertIsNotNone(SYNC.summary(self.ws.lab.ctl.db)["last_successful_reconciliation_ms"])

    def test_a_missing_configured_source_is_recorded_not_ignored_and_an_unconfigured_one_is_silent(self):
        rep = SYNC.run(self.ws.lab.ctl)                                                 # nothing configured and the standard live location is this controller's own database
        self.assertEqual(rep["status"], "SAME_SOURCE")
        self.assertEqual(self.ws.lab.ctl.db.execute("SELECT count(*) FROM ev_sync_runs").fetchone()[0], 0)
        self.ws.configure(self.tmp / "nowhere.db")
        self.assertEqual(SYNC.run(self.ws.lab.ctl)["status"], "SOURCE_UNAVAILABLE")

    def test_the_workspace_is_its_own_source_when_it_is_the_upstream(self):
        self.ws.configure(self.ws.lab.ctl.paths.db)
        self.assertEqual(SYNC.run(self.ws.lab.ctl)["status"], "SAME_SOURCE")

    def test_every_pass_is_recorded_append_only(self):
        up, ids = self.upstream(2)
        self.ws.configure(up.path)
        self.sync()
        with self.assertRaises(sqlite3.DatabaseError):
            self.ws.lab.ctl.db.execute("UPDATE ev_sync_runs SET status='SYNCED'")
        with self.assertRaises(sqlite3.DatabaseError):
            self.ws.lab.ctl.db.execute("DELETE FROM ev_sync_failures")


class BoundedSnapshot(unittest.TestCase):
    """The read-only fallback snapshot keeps its ceiling, is explicit per source, and fails as a named RECOVERABLE condition rather than an unexplained interruption."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="snap-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def make(self, name, rows=50):
        p = self.tmp / name
        c = sqlite3.connect(p)
        c.execute("CREATE TABLE t(a)")
        c.executemany("INSERT INTO t VALUES(?)", [("x" * 200,)] * rows)
        c.commit()
        c.close()
        return p

    def test_the_ceilings_are_explicit_and_the_leverage_source_is_not_forced_back_to_32_mib(self):
        self.assertEqual(DB.snapshot_limit("a/other.db"), 32 * 1024 ** 2)
        self.assertEqual(DB.snapshot_limit("a/leverage.db"), 128 * 1024 ** 2)
        self.assertEqual(DB.snapshot_limit("a/other.db", override=5), 5)

    def test_an_oversized_source_is_a_named_recoverable_condition_with_its_numbers(self):
        p = self.make("big.db")
        with self.assertRaises(DB.SnapshotLimitExceeded) as cm:
            DB.snapshot(p, p.resolve().as_uri() + "?mode=ro", 1024)
        self.assertEqual((cm.exception.kind, cm.exception.detail["limit"]), ("SNAPSHOT_LIMIT_EXCEEDED", 1024))
        self.assertGreater(cm.exception.detail["size"], 1024)
        self.assertIn("snapshot limit", str(cm.exception))                              # the established message is preserved
        self.assertIsInstance(cm.exception, sqlite3.OperationalError)

    def test_a_pending_journal_or_wal_is_deferred_not_silently_dropped(self):
        p = self.make("j.db")
        Path(str(p) + "-wal").write_bytes(b"pending frames")
        with self.assertRaises(DB.SourceNotQuiescent) as cm:
            DB.snapshot(p, p.resolve().as_uri() + "?mode=ro", 10 ** 8)
        self.assertEqual(cm.exception.kind, "PENDING_JOURNAL_OR_WAL")
        self.assertIn("pending journal", str(cm.exception))

    def test_a_small_clean_source_is_snapshotted_exactly_and_the_source_is_untouched(self):
        p = self.make("ok.db", rows=7)
        before = sha(p)
        mem = DB.snapshot(p, p.resolve().as_uri() + "?mode=ro", 10 ** 8)
        self.assertEqual(mem.execute("SELECT count(*) FROM t").fetchone()[0], 7)
        self.assertEqual(sha(p), before)

    def test_a_source_that_changes_while_it_is_copied_is_refused(self):
        p = self.make("c.db")
        real = DB.sqlite3.connect
        state = dict(n=0)

        def tamper(*a, **k):
            state["n"] += 1
            if state["n"] == 2:                                                        # the :memory: target is opened after the source: change the source now
                with open(p, "ab") as f:
                    f.write(b"\0" * 8)
            return real(*a, **k)
        with mock.patch.object(DB.sqlite3, "connect", tamper):
            with self.assertRaises(DB.SourceChanged):
                DB.snapshot(p, p.resolve().as_uri() + "?mode=ro", 10 ** 8)


if __name__ == "__main__":
    unittest.main()
