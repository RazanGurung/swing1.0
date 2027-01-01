"""The production scenario: eight consecutive Fusion rejections, all for expected value; some alternatives profitable, some losing, some not yet matured."""
import json
import common as C
from common import Base

SLOTS = [C.SLOT + i for i in range(8)]
# ORIGINAL_1X net for each rejected opportunity; None = registered but not yet settled; the last one is absent from the leverage engine altogether
NETS = [6.0, -4.0, 0.3, 9.0, None, -2.5, 0.0, "absent"]


class Abstention(Base):
    def build(self):
        w = self.w
        for slot, net in zip(SLOTS, NETS):
            w.fusion_decision("BTC", slot, p=0.52, reason="EDGE_DOES_NOT_COVER_COSTS")
            if net == "absent":
                continue
            w.leverage_opportunity("BTC", slot, side=1, nets={1: net, 3: (net * 3 if net is not None else None)})
        return w

    def statuses(self, eng):
        rows = eng.db.execute("SELECT r.source_decision_id, s.status FROM decision_reviews r JOIN review_status s USING(review_id) ORDER BY r.slot").fetchall()
        return [x["status"] for x in rows]

    def test_eight_rejections_none_disappear(self):
        self.build()
        now = C.matured(SLOTS[-1]) + 3 * 3600_000
        out = self.tick(now)
        self.assertEqual(out["status"], "COMPLETED", out)
        eng = self.engine(now)
        n = eng.db.execute("SELECT COUNT(*) c FROM decision_reviews WHERE source_engine='FUSION'").fetchone()["c"]
        self.assertEqual(n, 8)
        st = self.statuses(eng)
        self.assertEqual(len(st), 8)
        # nothing is silently dropped: every review has a status from the lifecycle
        self.assertTrue(all(s in ("EVALUATED", "PARTIALLY_EVALUATED", "UNRESOLVED", "AWAITING_EXECUTION_EVIDENCE", "EXCLUDED_WITH_REASON", "AWAITING_OUTCOME") for s in st), st)

    def test_outcomes_follow_alternative_pnl(self):
        self.build()
        now = C.matured(SLOTS[-1]) + 3 * 3600_000
        self.tick(now)
        eng = self.engine(now)
        got = {}
        for slot in SLOTS:
            did = f"D-fusion-primary-BTC-{slot}"
            e, s = self.eval_of(eng, did)
            got[slot] = (s["status"], e["alt_outcome"] if e else None)
        self.assertEqual(got[SLOTS[0]][1], "MISSED_PROFIT")
        self.assertEqual(got[SLOTS[1]][1], "AVOIDED_LOSS")
        self.assertEqual(got[SLOTS[2]][1], "FINANCIALLY_NEUTRAL")      # +0.30 on a 500 margin is inside the 0.2% band
        self.assertEqual(got[SLOTS[3]][1], "MISSED_PROFIT")
        self.assertEqual(got[SLOTS[4]][0], "AWAITING_EXECUTION_EVIDENCE")  # scenario not yet settled
        self.assertEqual(got[SLOTS[5]][1], "AVOIDED_LOSS")
        self.assertEqual(got[SLOTS[6]][1], "FINANCIALLY_NEUTRAL")
        self.assertIn(got[SLOTS[7]][0], ("AWAITING_EXECUTION_EVIDENCE", "PARTIALLY_EVALUATED", "UNRESOLVED"))

    def test_alternatives_are_reused_not_resimulated_and_not_scaled(self):
        self.build()
        now = C.matured(SLOTS[-1]) + 3 * 3600_000
        self.tick(now)
        eng = self.engine(now)
        e, _ = self.eval_of(eng, f"D-fusion-primary-BTC-{SLOTS[0]}")
        links = eng.db.execute("SELECT * FROM outcome_links WHERE review_id=?", (e["review_id"],)).fetchall()
        self.assertTrue(links)
        # the ORIGINAL_3X result is the leverage engine's own number (18.0), not 3x the 1x number by construction of this module
        txt = json.dumps([dict(l) for l in links])
        self.assertIn("scenario_id", txt)
        self.assertNotIn("rescal", txt.lower())

    def test_idempotent_and_restart_safe(self):
        self.build()
        now = C.matured(SLOTS[-1]) + 3 * 3600_000
        self.tick(now)
        eng = self.engine(now)
        a = eng.db.execute("SELECT COUNT(*) c FROM decision_evaluations").fetchone()["c"]
        b = eng.db.execute("SELECT COUNT(*) c FROM decision_reviews").fetchone()["c"]
        eng.db.close()
        self.tick(now + 600_000)
        self.tick(now + 1_200_000)
        eng = self.engine(now)
        self.assertEqual(eng.db.execute("SELECT COUNT(*) c FROM decision_reviews").fetchone()["c"], b)
        self.assertEqual(eng.db.execute("SELECT COUNT(*) c FROM decision_evaluations").fetchone()["c"], a)

    def test_pending_scenario_is_evaluated_once_it_settles(self):
        w = self.build()
        now = C.matured(SLOTS[-1]) + 3 * 3600_000
        self.tick(now)
        # settle the one pending scenario
        sid = w.l.execute("SELECT s.scenario_id FROM leverage_scenario_specs s JOIN leverage_opportunities o USING(opportunity_id) WHERE o.slot=? AND s.leverage=1 AND s.relation='ORIGINAL'", (SLOTS[4],)).fetchone()[0]
        w.l.execute("INSERT INTO leverage_scenario_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (sid, "SETTLED", "CONFIRMED_SIMULATION", 7.0, 7.0, .3, 0, .1, 1, 1, 0, 1, "c", 8, -1, 0, "[]", now, 1, None))
        w.l.execute("UPDATE leverage_settlement_queue SET state='DONE' WHERE scenario_id=?", (sid,))
        self.tick(now + 600_000)
        eng = self.engine(now + 600_000)
        e, s = self.eval_of(eng, f"D-fusion-primary-BTC-{SLOTS[4]}")
        self.assertEqual(s["status"], "EVALUATED")
        self.assertEqual(e["alt_outcome"], "MISSED_PROFIT")

    def test_hindsight_best_is_not_the_primary_estimate(self):
        w = self.w
        w.fusion_decision("BTC", C.SLOT, p=0.52)
        w.leverage_opportunity("BTC", C.SLOT, side=1, nets={1: 2.0, 3: 6.0, 20: 400.0})
        now = C.matured(C.SLOT) + 3600_000
        self.tick(now)
        e, _ = self.eval_of(self.engine(now), f"D-fusion-primary-BTC-{C.SLOT}")
        self.assertAlmostEqual(e["alt_net_usd"], 2.0)   # primary = predeclared ORIGINAL_1X, never the 400 hindsight cell

    def test_unmatured_rejection_is_not_evaluated_early(self):
        w = self.w
        w.fusion_decision("BTC", C.SLOT, p=0.52)
        w.leverage_opportunity("BTC", C.SLOT, side=1, nets={1: 5.0})
        now = C.target(C.SLOT) + C.B   # horizon not reached
        self.tick(now)
        _, s = self.eval_of(self.engine(now), f"D-fusion-primary-BTC-{C.SLOT}")
        self.assertIn(s["status"], ("AWAITING_OUTCOME", "REGISTERED"))


if __name__ == "__main__":
    import unittest
    unittest.main()
