"""Reviews waiting for execution evidence are retried with bounded exponential backoff, are always finalised at the give-up time, and are classified by what blocks them. Synthetic databases only."""
import common as C
from common import Base
import evaluate as EV

MIN = 60_000


class Backoff(Base):
    def attempts(self, now, did):
        eng = self.engine(now)
        rid = __import__("registry").review_id("FUSION", "fusion-primary", did)
        row = eng.db.execute("SELECT status,attempts,reason FROM review_status WHERE review_id=?", (rid,)).fetchone()
        eng.db.close()
        return row

    def test_unchanged_waits_are_not_retried_every_tick_and_the_wait_is_bounded(self):
        did = self.w.fusion_decision("BTC", C.SLOT, action="TRADE", p=0.6)                # an accepted decision whose position never appears
        t0 = C.matured(C.SLOT) + 2 * 3_600_000
        seen = []
        for k in range(0, 40):
            self.tick(t0 + k * 10 * MIN)                                                   # a tick every ten minutes
            seen.append(self.attempts(t0 + k * 10 * MIN, did)["attempts"])
        self.assertEqual(seen[:2], [1, 2])                                                 # the first two attempts are immediate
        self.assertLess(seen[-1], 40)                                                      # far fewer attempts than ticks (it was 95 of ~96 before)
        self.assertGreaterEqual(seen[-1], 5)                                               # ...but it keeps trying: the wait is capped, not unbounded
        gaps = [i for i in range(1, len(seen)) if seen[i] > seen[i - 1]]
        widths = [b - a for a, b in zip(gaps, gaps[1:])]
        self.assertEqual(widths, sorted(widths))                                           # the interval between attempts never shrinks
        self.assertLessEqual(max(widths) * 10 * MIN, EV.RETRY_CAP_MS + 10 * MIN)           # and never exceeds the cap (plus one tick of granularity)

    def test_the_give_up_time_overrides_any_backoff(self):
        did = self.w.fusion_decision("BTC", C.SLOT, action="TRADE", p=0.6)
        t0 = C.matured(C.SLOT) + 2 * 3_600_000
        for k in range(6):
            self.tick(t0 + k * 10 * MIN)
        late = C.matured(C.SLOT) + 49 * 3_600_000 + 5 * MIN                                # immediately after the waiting window, inside what would be a long backoff
        self.tick(late)
        row = self.attempts(late, did)
        self.assertEqual(row["status"], "UNRESOLVED")
        self.assertTrue(row["reason"].startswith("UNRESOLVED_AFTER_48H"))

    def test_blockers_are_classified_and_permanent_candidates_are_reported_without_being_counted_as_evidence(self):
        self.w.fusion_decision("BTC", C.SLOT, action="TRADE", p=0.6)
        for slot in range(C.SLOT + 1, C.SLOT + 12):                                        # the source keeps publishing long after the decision
            self.w.leverage_opportunity("BTC", slot, side=1, nets={1: 1.0})
        now = C.matured(C.SLOT) + 2 * 3_600_000
        self.tick(now)
        eng = self.engine(now)
        import coverage
        wb = coverage.waiting_blockers(eng, now)
        self.assertEqual(wb["total"], 1)
        self.assertEqual(wb["by_blocker"], {"MISSING_SOURCE_RECORD": 1})
        self.assertEqual(EV.blocker_of("SETTLEMENT_PENDING"), "PENDING_SETTLEMENT")
        self.assertEqual(EV.blocker_of("something new"), "UNCLASSIFIED")


if __name__ == "__main__":
    import unittest
    unittest.main()
