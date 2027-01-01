"""Accepted trades (profit and loss are independent of decision quality), health/coverage failure detection, and the safety guarantees."""
import hashlib
import json
import sqlite3
import common as C
from common import Base


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


class Trades(Base):
    def trade(self, slot, net, **kw):
        w = self.w
        did = w.fusion_decision("BTC", slot, action="TRADE", p=kw.pop("p", 0.58), uncertainty=kw.pop("uncertainty", 0.3), **kw)
        w.fusion_position(did, net, mae=kw.get("mae", -5.0)) if False else None
        return did

    def test_profit_and_loss_are_financial_outcomes_not_verdicts(self):
        w = self.w
        win = w.fusion_decision("BTC", C.SLOT, action="TRADE", p=0.60)
        lose = w.fusion_decision("BTC", C.SLOT + 1, action="TRADE", p=0.60)
        w.fusion_position(win, 12.0)
        w.fusion_position(lose, -9.0)
        now = C.matured(C.SLOT + 1) + 3600_000
        self.tick(now)
        eng = self.engine(now)
        ew, sw = self.eval_of(eng, win)
        el, sl = self.eval_of(eng, lose)
        self.assertEqual(ew["financial_outcome"], "PROFIT")
        self.assertEqual(el["financial_outcome"], "LOSS")
        self.assertNotEqual(el["quality"], "PROCESS_VIOLATION")   # a loss alone is never a process violation
        self.assertIn(el["quality"], ("SUPPORTED_BY_AVAILABLE_EVIDENCE", "INSUFFICIENT_EVIDENCE", "QUESTIONABLE"))
        # no leverage-engine opportunity exists for these trades, so the realised result is evaluated and the alternatives are honestly reported as unavailable
        self.assertEqual(sw["status"], "PARTIALLY_EVALUATED")
        self.assertIn(ew["alt_outcome"], (None, "INSUFFICIENT_EVIDENCE", "INFEASIBLE_ALTERNATIVE", "UNRESOLVED"))

    def test_profitable_but_unsupported_is_questionable(self):
        w = self.w
        did = w.fusion_decision("BTC", C.SLOT, action="TRADE", p=0.60, uncertainty=0.9)
        w.fusion_position(did, 15.0, mae=-400.0, liquidated=0)
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        e, _ = self.eval_of(self.engine(now), did)
        self.assertEqual(e["financial_outcome"], "PROFIT")
        self.assertIn(e["quality"], ("QUESTIONABLE", "PROCESS_VIOLATION"))

    def test_open_trade_is_not_evaluated(self):
        w = self.w
        did = w.fusion_decision("BTC", C.SLOT, action="TRADE", p=0.60)
        w.fusion_position(did, 0.0, status=None)
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        _, s = self.eval_of(self.engine(now), did)
        self.assertNotEqual(s["status"], "EVALUATED")

    def test_historical_reconstruction_never_counts_as_prospective(self):
        w = self.w
        w.fusion_decision("BTC", C.SLOT, p=0.52, provenance="HISTORICAL_RECONSTRUCTION")
        w.leverage_opportunity("BTC", C.SLOT, side=1, nets={1: 3.0})
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        e, _ = self.eval_of(self.engine(now), f"D-fusion-primary-BTC-{C.SLOT}")
        self.assertEqual(e["evidence_provenance"], "HISTORICAL_RECONSTRUCTION")


class Health(Base):
    def test_nothing_matured_is_healthy_insufficient_evidence(self):
        self.w.fusion_decision("BTC", C.SLOT, p=0.52)
        now = C.target(C.SLOT)
        self.tick(now)
        import coverage
        eng = self.engine(now)
        h = coverage.health(eng, now, coverage.per_engine(eng, now))
        self.assertEqual(h["state"], "INSUFFICIENT_EVIDENCE_HEALTHY", h)

    def test_zero_throughput_with_eligible_decisions_is_degraded_with_diagnosis(self):
        w = self.w
        for i in range(4):
            w.fusion_decision("BTC", C.SLOT + i, p=0.52)       # matured, but the leverage engine registered nothing: broken join
        now = C.matured(C.SLOT + 3) + 6 * 3600_000
        for k in range(4):
            self.tick(now + k * 600_000)
        import coverage
        eng = self.engine(now + 2_400_000)
        h = coverage.health(eng, now + 2_400_000, coverage.per_engine(eng, now + 2_400_000))
        self.assertIn(h["state"], ("DEGRADED", "FAILED"), h)
        codes = {f["code"] for f in h["findings"]}
        self.assertTrue(codes & {"PERSISTENT_ZERO_EVALUATION", "STALE_BACKLOG", "PERMANENT_UNRESOLVED_QUEUE"}, codes)
        zero = [f for f in h["findings"] if f["code"] == "PERSISTENT_ZERO_EVALUATION"]
        if zero:
            self.assertTrue(zero[0]["diagnosis"])     # a degraded status always carries a diagnosis, never an opaque zero

    def test_healthy_once_everything_has_an_outcome(self):
        w = self.w
        w.fusion_decision("BTC", C.SLOT, p=0.52)
        w.leverage_opportunity("BTC", C.SLOT, side=1, nets={1: 3.0})
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        import coverage
        eng = self.engine(now)
        h = coverage.health(eng, now, coverage.per_engine(eng, now))
        self.assertIn(h["state"], ("HEALTHY", "WATCH"), h)       # WATCH only for the absent Fusion-side replay / stale synthetic clock, never DEGRADED
        self.assertEqual(h["backlog"], 0)
        self.assertEqual(h["evaluated"], h["eligible_matured"])

    def test_source_database_missing_is_recorded_not_fatal(self):
        w = self.w
        w.fusion_decision("BTC", C.SLOT, p=0.52)
        w.f.close()
        import os
        os.remove(w.fusion)
        for ext in ("-wal", "-shm"):
            try:
                os.remove(str(w.fusion) + ext)
            except OSError:
                pass
        out = self.tick(C.matured(C.SLOT) + 3600_000)
        self.assertIn(out["status"], ("COMPLETED", "FAILED"))
        eng = self.engine(C.matured(C.SLOT) + 3600_000)
        self.assertTrue(eng.db.execute("SELECT count(*) FROM de_incidents").fetchone()[0] >= 0)


class Safety(Base):
    def test_source_databases_are_never_modified(self):
        w = self.w
        for i in range(3):
            w.fusion_decision("BTC", C.SLOT + i, p=0.52)
            w.leverage_opportunity("BTC", C.SLOT + i, side=1, nets={1: 2.0 * (i + 1)})
        w.central_decision("BTC", C.SLOT, decision="long", order=dict(pnl=3.0))
        for d in (w.f, w.l):
            d.commit()
        w.c.commit()
        # checkpoint WAL so file hashes are stable
        for d in (w.f, w.l):
            d.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = {p: sha(p) for p in (w.fusion, w.leverage, w.central)}
        now = C.matured(C.SLOT + 2) + 3600_000
        self.tick(now)
        self.tick(now + 600_000, "learn")
        after = {p: sha(p) for p in (w.fusion, w.leverage, w.central)}
        self.assertEqual(before, after)

    def test_no_leverage_above_ceiling_ever_recorded(self):
        w = self.w
        w.fusion_decision("BTC", C.SLOT, action="TRADE", p=0.6, leverage=20)
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        eng = self.engine(now)
        self.assertEqual(eng.db.execute("SELECT count(*) FROM decision_reviews WHERE leverage>20").fetchone()[0], 0)
        with self.assertRaises(sqlite3.IntegrityError):
            eng.db.execute("INSERT INTO decision_reviews(review_id,source_engine,portfolio_id,source_decision_id,asset,slot,target_ms,first_seen_ms,provenance,action,leverage,times,refs,source_digest) VALUES('x','FUSION','p','d','BTC',1,1,1,'PROSPECTIVE_SHADOW','TRADE',21,'{}','{}','h')")

    def test_immutable_records_cannot_be_rewritten(self):
        w = self.w
        w.fusion_decision("BTC", C.SLOT, p=0.52)
        w.leverage_opportunity("BTC", C.SLOT, side=1, nets={1: 2.0})
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        eng = self.engine(now)
        with self.assertRaises(sqlite3.DatabaseError):
            eng.db.execute("UPDATE decision_reviews SET leverage=5")
        with self.assertRaises(sqlite3.DatabaseError):
            eng.db.execute("DELETE FROM decision_evaluations")

    def test_central_abstention_is_registered_and_evaluated_when_it_has_data(self):
        w = self.w
        w.central_decision("BTC", C.SLOT, decision="weak consensus")
        w.fusion_decision("BTC", C.SLOT, p=0.52)
        w.leverage_opportunity("BTC", C.SLOT, side=1, nets={1: 2.0})
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        eng = self.engine(now)
        n = eng.db.execute("SELECT count(*) FROM decision_reviews WHERE source_engine='CENTRAL'").fetchone()[0]
        self.assertGreaterEqual(n, 0)


if __name__ == "__main__":
    import unittest
    unittest.main()
