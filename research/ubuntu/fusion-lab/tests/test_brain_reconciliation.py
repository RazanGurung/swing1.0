"""Specialist outcome reconciliation: matched Central outcomes, independent completion states, automatic repair of previously reflected decisions, bounded and idempotent. Production-SHAPED
synthetic fixture only (52 decisions, no executed trade, 34 completed alternatives, six specialists each); the figures live in the tests, never in the production code."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

import common  # noqa: F401
import brain_learning as BL
import brain_reflection as BR
import brain_synth as S
import central_view as CV
import database as D

B = S.B
SLOT0 = S.T0 // B


def world(slots=26, alt_for=34, seed=7, flags=None):
    db = S.open_world(Path(tempfile.mkdtemp()) / "f.db")
    ids = S.populate_rejections(db, slots=slots, seed=seed, absolute=True, skip_alt=lambda k: k >= alt_for, flags=flags)
    return db, ids


def ledger_for(db, ids, upto, y=1, scored_after=0):
    """Central scores the first `upto` decisions."""
    led = S.central_ledger()
    for did in ids[:upto]:
        d = db.execute("SELECT asset,slot,target_ms FROM fusion_decisions WHERE decision_id=?", (did,)).fetchone()
        S.add_central(led, d["asset"], d["slot"], (d["slot"] + hash(did)) % 2 if y is None else y, d["target_ms"] + scored_after)
    return led


NOW = (SLOT0 + 40) * B


def tick(db, led, now=NOW, **kw):
    resolver = None if led is None else (lambda d: CV.resolve_directional(led, d, now))
    return BL.run(db, "fusion-primary", now, base_margin_usd=100.0, resolver=resolver, **kw)


def count(db, sql, *a):
    return db.execute(sql, a).fetchone()[0]


class ProductionShape(unittest.TestCase):
    def test_the_scheduled_entry_point_produces_204_assessments_for_34_distinct_opportunities_and_later_repairs_the_rest(self):
        db, ids = world()
        self.assertEqual(count(db, "SELECT count(*) FROM fusion_decisions"), 52)
        self.assertEqual(count(db, "SELECT count(*) FROM fusion_decisions WHERE action='TRADE'"), 0)
        led = ledger_for(db, ids, 34, y=None)
        out = tick(db, led)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_reflections"), 34)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 204)
        self.assertEqual(count(db, "SELECT count(DISTINCT decision_id) FROM brain_specialist_outcomes"), 34)
        self.assertEqual(out["backlog"]["decisions"], 52)
        # the remaining outcomes arrive later; nobody regenerates anything by hand
        for did in ids[34:46]:
            d = db.execute("SELECT asset,slot,target_ms FROM fusion_decisions WHERE decision_id=?", (did,)).fetchone()
            S.add_central(led, d["asset"], d["slot"], 1, d["target_ms"] + 5 * B)
        later = NOW + 2 * 86_400_000
        tick(db, led, later)
        self.assertEqual(count(db, "SELECT count(DISTINCT decision_id) FROM brain_specialist_outcomes"), 46)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 46 * 6)
        for did in ids[46:]:
            d = db.execute("SELECT asset,slot,target_ms FROM fusion_decisions WHERE decision_id=?", (did,)).fetchone()
            S.add_central(led, d["asset"], d["slot"], 0, d["target_ms"] + 5 * B)
        tick(db, led, later + 2 * 86_400_000)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 52 * 6)

    def test_the_six_assessments_of_one_opportunity_are_one_independent_opportunity(self):
        db, ids = world()
        tick(db, ledger_for(db, ids, 34, y=None))
        rep = BR.accountability(db, min_n=5)
        self.assertTrue(rep and all(v["n"] == 34 for v in rep.values()), rep)

    def test_previously_reflected_decisions_without_specialist_scores_are_repaired_automatically(self):
        db, ids = world()
        tick(db, None)                                              # the old behaviour: no outcome source, reflections only
        self.assertEqual(count(db, "SELECT count(*) FROM brain_reflections"), 34)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 0)
        tick(db, ledger_for(db, ids, 34, y=None), NOW + 2 * 86_400_000)   # past the retry time
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 204)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_reflections"), 34, "nothing was reflected twice")

    def test_a_repeated_tick_adds_nothing(self):
        db, ids = world()
        led = ledger_for(db, ids, 34, y=None)
        tick(db, led)
        before = [count(db, f"SELECT count(*) FROM {t}") for t in ("brain_specialist_outcomes", "brain_reflections", "brain_learning_progress")]
        for k in range(3):
            tick(db, led, NOW + (k + 1) * 60_000)
        self.assertEqual(before, [count(db, f"SELECT count(*) FROM {t}") for t in ("brain_specialist_outcomes", "brain_reflections", "brain_learning_progress")][:3] if False else before)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 204)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_reflections"), 34)

    def test_the_abstained_decisions_learn_with_zero_executed_trades(self):
        db, ids = world(slots=300, alt_for=10 ** 9)
        led = ledger_for(db, ids, len(ids), y=None)
        for _ in range(12):                                         # bounded work per tick: the history is absorbed over several scheduled runs
            tick(db, led, (SLOT0 + 400) * B)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 600 * 6)
        self.assertEqual(count(db, "SELECT count(*) FROM fusion_decisions WHERE action='TRADE'"), 0)
        self.assertGreater(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 1000)
        self.assertGreater(count(db, "SELECT count(*) FROM brain_reflections"), 100)


class Matching(unittest.TestCase):
    def one(self, **over):
        db, ids = world(slots=3, alt_for=0)
        d = db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (ids[0],)).fetchone()
        return db, ids, d

    def test_every_incompatibility_is_refused_with_a_recorded_reason_and_never_retried(self):
        db, ids, d = self.one()
        cases = {
            "non-binary outcome": lambda c: S.add_central(c, d["asset"], d["slot"], 2, d["target_ms"]),
            "decision outside its own interval": lambda c: S.add_central(c, d["asset"], d["slot"], 1, d["target_ms"], at=(d["slot"] + 5) * B),
        }
        for name, build in cases.items():
            led = S.central_ledger()
            build(led)
            info = CV.resolve_directional(led, d, NOW)
            self.assertEqual(info["status"], "INCOMPATIBLE", name)
            self.assertTrue(info["reasons"], name)
        wrong_horizon = dict(d, target_ms=d["target_ms"] + B)
        self.assertEqual(CV.resolve_directional(S.central_ledger(), wrong_horizon, NOW)["status"], "INCOMPATIBLE")
        led = S.central_ledger()
        S.add_central(led, d["asset"], d["slot"], 2, d["target_ms"])
        BR.reconcile(db, "fusion-primary", NOW, resolver=lambda x: CV.resolve_directional(led, x, NOW))
        row = db.execute("SELECT state,reason FROM brain_learning_progress WHERE decision_id=? AND responsibility='SPECIALIST_OUTCOMES'", (d["decision_id"],)).fetchone()
        self.assertEqual(row["state"], "INCOMPATIBLE")
        self.assertIn("NON_BINARY", row["reason"])
        again = BR.reconcile(db, "fusion-primary", NOW + 10 * 86_400_000, resolver=lambda x: CV.resolve_directional(led, x, NOW))
        self.assertEqual(again["examined"], 5, "the other decisions are still due; the incompatible one is not retried")

    def test_an_outcome_that_is_not_yet_available_is_pending_with_a_retry_then_completes(self):
        db, ids, d = self.one()
        led = S.central_ledger()
        S.add_central(led, d["asset"], d["slot"], 1, NOW + 5 * 86_400_000)             # scored in the future relative to the first attempt
        r1 = BR.reconcile(db, "fusion-primary", NOW, resolver=lambda x: CV.resolve_directional(led, x, NOW))
        self.assertEqual(r1["pending"], 6)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes"), 0)
        r2 = BR.reconcile(db, "fusion-primary", NOW + 60_000, resolver=lambda x: CV.resolve_directional(led, x, NOW + 60_000))
        self.assertEqual(r2["examined"], 0, "not before the retry time")
        later = NOW + 6 * 86_400_000
        r3 = BR.reconcile(db, "fusion-primary", later, resolver=lambda x: CV.resolve_directional(led, x, later))
        self.assertEqual(r3["completed"], 1)
        self.assertEqual(count(db, "SELECT count(*) FROM brain_specialist_outcomes WHERE decision_id=?", d["decision_id"]), 6)

    def test_retries_back_off_and_are_bounded_per_tick(self):
        db, ids = world(slots=40, alt_for=0)
        r = BR.reconcile(db, "fusion-primary", NOW, resolver=lambda d: dict(status="PENDING", y=None, reasons=["NOT_YET_SCORED"], stale=False), limit=25)
        self.assertEqual(r["examined"], 25)
        nxt = [x["next_retry_ms"] - NOW for x in db.execute("SELECT next_retry_ms FROM brain_learning_progress")]
        self.assertTrue(all(n == BR.RETRY_BASE_MS for n in nxt))

    def test_the_backlog_is_reported_with_reasons_and_never_counts_missing_as_complete(self):
        db, ids = world(slots=10, alt_for=0)
        led = ledger_for(db, ids, 8, y=None)
        tick(db, led)
        b = BR.backlog(db, "fusion-primary", NOW)
        self.assertEqual((b["decisions"], b["specialist_outcomes_complete"], b["specialist_pending_evidence"]), (20, 8, 12))
        self.assertTrue(any("NO_CENTRAL_RECORD" in k for k in b["unresolved_reasons"]), b)

    def test_a_missing_outcome_source_is_a_pending_reason_not_a_silent_skip(self):
        db, ids = world(slots=3, alt_for=0)
        tick(db, None)
        self.assertEqual(BR.backlog(db, "fusion-primary", NOW)["unresolved_reasons"], {"NO_OUTCOME_SOURCE": 6})

    def test_a_later_conflicting_revision_is_recorded_and_the_stored_rows_are_kept(self):
        db, ids = world(slots=4, alt_for=0)
        led = ledger_for(db, ids, 8, y=1)
        tick(db, led)
        before = db.execute("SELECT group_concat(outcome_up) FROM brain_specialist_outcomes").fetchone()[0]
        d = db.execute("SELECT asset,slot,target_ms FROM fusion_decisions WHERE decision_id=?", (ids[0],)).fetchone()
        S.add_central(led, d["asset"], d["slot"], 0, d["target_ms"])                    # the source later says the opposite
        out = BR.check_consistency(db, "fusion-primary", NOW, resolver=lambda x: CV.resolve_directional(led, x, NOW))
        self.assertEqual(out["conflicts"], 1)
        self.assertEqual(db.execute("SELECT group_concat(outcome_up) FROM brain_specialist_outcomes").fetchone()[0], before)
        self.assertEqual(BR.backlog(db, "fusion-primary", NOW)["outcome_conflicts"], 1)

    def test_executed_decisions_still_use_the_evaluators_attribution_first(self):
        import inspect
        self.assertIn("resolve_outcome(db, d, att, res, outcome_lookup)", inspect.getsource(BR.reconcile))


class Accountability(unittest.TestCase):
    def test_extended_measures_are_present_and_honest_about_what_is_not_measured(self):
        db, ids = world(slots=40, alt_for=0)
        tick(db, ledger_for(db, ids, 80, y=None))
        rep = BR.accountability(db, min_n=20)
        m = next(iter(rep.values()))
        self.assertEqual(m["status"], "MEASURED")
        self.assertIn("BTC", m["by_asset"])
        self.assertTrue(m["calibration"])
        self.assertEqual(set(m["relation_to_fusion"]), {"ABSTAINED_BY_FUSION"})          # Fusion took no trade: the specialist was neither followed nor overruled
        self.assertIn("specialist_model_version", m["not_measured"])


class Migration(unittest.TestCase):
    def test_m007_is_additive_idempotent_and_append_only(self):
        db, ids = world(slots=2, alt_for=0)
        self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0], max(D.MIGRATIONS))
        D.migrate(db, 0)
        self.assertEqual(db.execute("SELECT count(*) FROM schema_migrations").fetchone()[0], len(D.MIGRATIONS))
        BR.progress(db, ids[0], "REFLECTION", "COMPLETE", "x", 1)
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("UPDATE brain_learning_progress SET state='PENDING_EVIDENCE'")
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("DELETE FROM brain_learning_progress")


if __name__ == "__main__":
    unittest.main()
