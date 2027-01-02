"""Central orders that were never entered (for example 'already exposed') are not waited on, are reclassified append-only when an earlier release closed them as UNRESOLVED_AFTER_48H, and a genuinely open order
that never closes is still reported unresolved. Synthetic databases only."""
import common as C
from common import Base

HOUR = 3_600_000


class CentralNotEntered(Base):
    def review(self, eng, slot, asset="BTC"):
        rid = __import__("registry").review_id("CENTRAL", "central", f"C-{asset}-{slot}")
        row = eng.db.execute("SELECT status,reason,rev,attempts FROM review_status WHERE review_id=?", (rid,)).fetchone()
        revs = eng.db.execute("SELECT rev,financial_outcome,limitations FROM decision_evaluations WHERE review_id=? ORDER BY rev", (rid,)).fetchall()
        return row, revs

    def test_a_never_entered_order_is_evaluated_without_waiting_for_a_close(self):
        for reason in ("already exposed", "loss limit", "missed entry window"):
            with self.subTest(reason=reason):
                self.w.central_decision("BTC", C.SLOT, decision="long", order=dict(status=reason, pnl=None))
                now = C.matured(C.SLOT) + 2 * HOUR                      # far inside the 48 hour window: a real open order would still be awaited
                self.tick(now)
                row, revs = self.review(self.engine(now), C.SLOT)
                self.assertIn(row["status"], ("EVALUATED", "PARTIALLY_EVALUATED"))
                self.assertNotIn("Central order never closed", row["reason"] or "")
                self.assertIn(reason, revs[-1]["limitations"])
                self.w.c.execute("delete from orders"); self.w.c.execute("delete from decisions"); self.w.c.commit()
                self.w.cleanup(); self.setUp()

    def test_an_open_order_that_never_closes_is_still_unresolved_after_48_hours(self):
        self.w.central_decision("BTC", C.SLOT, decision="long", order=dict(status="open", pnl=None))
        self.tick(C.matured(C.SLOT) + 2 * HOUR)
        row, _ = self.review(self.engine(C.matured(C.SLOT) + 2 * HOUR), C.SLOT)
        self.assertEqual(row["status"], "AWAITING_EXECUTION_EVIDENCE")
        late = C.matured(C.SLOT) + 60 * HOUR
        self.tick(late)
        row, _ = self.review(self.engine(late), C.SLOT)
        self.assertEqual(row["status"], "UNRESOLVED")
        self.assertTrue((row["reason"] or "").startswith("UNRESOLVED_AFTER_48H: Central order never closed"))

    def test_records_an_earlier_release_closed_as_unresolved_are_reclassified_append_only_and_idempotently(self):
        self.w.central_decision("BTC", C.SLOT, decision="long", order=dict(status="open", pnl=None))
        late = C.matured(C.SLOT) + 60 * HOUR
        self.tick(C.matured(C.SLOT) + 2 * HOUR)
        self.tick(late)                                                   # the earlier release's behaviour: closed as UNRESOLVED_AFTER_48H
        row, revs = self.review(self.engine(late), C.SLOT)
        self.assertEqual(row["status"], "UNRESOLVED")
        before = len(revs)
        self.w.c.execute("update orders set status='already exposed'")     # Central's ledger says the order was never entered
        self.w.c.commit()
        self.tick(late + 600_000)
        row, revs = self.review(self.engine(late + 600_000), C.SLOT)
        self.assertIn(row["status"], ("EVALUATED", "PARTIALLY_EVALUATED"))
        self.assertEqual(len(revs), before + 1)                           # a new revision, the UNRESOLVED one is still there
        self.assertEqual(revs[before - 1]["financial_outcome"], "UNRESOLVED")
        self.assertIn("reclassified by reconciliation", revs[-1]["limitations"])
        self.tick(late + 1_200_000)                                       # idempotent: nothing more is written
        row2, revs2 = self.review(self.engine(late + 1_200_000), C.SLOT)
        self.assertEqual(len(revs2), len(revs))


if __name__ == "__main__":
    import unittest
    unittest.main()
