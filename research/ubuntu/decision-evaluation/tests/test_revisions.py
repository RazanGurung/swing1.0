"""Semantic revision detection: a retry that finds the same evidence is an attempt, not a revision; a genuine change is a revision; the recurring-weakness overlay and the retry never take turns."""
import registry as R
import common as C
from common import Base


class Revisions(Base):
    def revs(self, did):
        rid = R.review_id("FUSION", "fusion-primary", did)
        eng = self.engine(C.matured(C.SLOT) + 10**9)
        try:
            rows = [dict(r) for r in eng.db.execute("SELECT rev,quality,evaluated_ms FROM decision_evaluations WHERE review_id=? ORDER BY rev", (rid,))]
            st = dict(eng.db.execute("SELECT * FROM review_status WHERE review_id=?", (rid,)).fetchone())
        finally:
            eng.db.close()
        return rows, st

    def trade(self, slot=C.SLOT, net=-9.0):
        did = self.w.fusion_decision("BTC", slot, action="TRADE", p=0.60)
        self.w.fusion_position(did, net)
        return did

    def test_one_hundred_identical_attempts_make_one_revision_and_are_counted(self):
        did = self.trade()
        now = C.matured(C.SLOT) + 3600_000
        for i in range(100):
            self.tick(now + i * 60_000)
        rows, st = self.revs(did)
        self.assertEqual(len(rows), 1)
        self.assertEqual(st["status"], "PARTIALLY_EVALUATED")             # still retryable: alternatives may yet arrive
        self.assertGreaterEqual(st["attempts"], 100)                       # the retries stay observable

    def test_a_genuine_change_is_a_new_revision_and_the_old_one_is_untouched(self):
        did = self.trade(net=-9.0)
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        first, _ = self.revs(did)
        self.w.leverage_opportunity("BTC", C.SLOT, nets={1: 4.0, 2: 8.0})  # the comparable alternatives become available
        self.tick(now + 60_000)
        rows, _ = self.revs(did)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], first[0])
        self.tick(now + 120_000)
        self.assertEqual(len(self.revs(did)[0]), 2)

    def test_the_recurring_overlay_and_the_retry_do_not_take_turns(self):
        did = self.trade()
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        rid = R.review_id("FUSION", "fusion-primary", did)
        eng = self.engine(now)
        e = eng.db.execute("SELECT * FROM decision_evaluations WHERE review_id=? ORDER BY rev DESC LIMIT 1", (rid,)).fetchone()
        eng.db.execute("""INSERT INTO decision_evaluations SELECT review_id,?,?,financial_outcome,alt_outcome,realized_net_usd,alt_name,alt_net_usd,alt_margin_usd,alt_evidence,alt_mae_usd,hindsight_cell,
                          hindsight_net_usd,'RECURRING_WEAKNESS','INVESTIGATE_CORRECTION',root_causes,supporting,limitations,evidence_provenance FROM decision_evaluations WHERE review_id=? AND rev=?""",
                       (e["rev"] + 1, now, rid, e["rev"]))
        eng.db.execute("UPDATE review_status SET rev=? WHERE review_id=?", (e["rev"] + 1, rid))
        eng.db.commit()
        eng.db.close()
        for i in range(30):
            self.tick(now + (i + 1) * 60_000)
        rows, _ = self.revs(did)
        self.assertEqual([r["quality"] for r in rows][-1], "RECURRING_WEAKNESS")   # the overlay stays the effective revision
        self.assertEqual(len(rows), 2)                                             # 30 retries wrote nothing


if __name__ == "__main__":
    import unittest
    unittest.main()
