"""Rejection replays are no longer silent: an attempt that cannot settle is recorded with its reason, retried a bounded number of times, and a run says why it settled nothing."""
import unittest
from types import SimpleNamespace

import common as C
import analysis as AN
import database as D
import pipeline as P
from common import WorldCase, engine, rows
from test_pipeline import ctx as pctx

NOW = 1_000_000_000_000


class AbstentionReplay(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)
        cls.primary = cls.eng.meta("primary_portfolio_id")
        for slot in range(100, 106):
            c = pctx(0.52)                       # barely off 0.5: Fusion rejects it (edge below the cost hurdle)
            c.update(slot=slot, target_ms=(slot + 2) * C.B, now=(slot + 1) * C.B + 900_000, issued_ms=(slot + 1) * C.B + 600_000)
            rec = P.decide(c, "primary@1", cls.eng.params("primary@1"), cls.eng.proto, cls.primary)
            with D.tx(cls.eng.db):
                cls.eng.record(rec, NOW)

    def run_replay(self, fake):
        orig = AN.cf_no_trade
        AN.cf_no_trade = fake
        try:
            with D.tx(self.eng.db):
                return AN.missed_opportunities(self.eng, None, NOW, 40)
        finally:
            AN.cf_no_trade = orig

    def test_unsettled_attempts_are_recorded_with_a_reason_and_bounded(self):
        n_rej = rows(self.eng, "select count(*) c from fusion_decisions where action='NO_TRADE' and p_fused is not null")[0]["c"]
        self.assertGreater(n_rej, 0)
        unavailable = lambda eng, market, d, now: SimpleNamespace(status="NOT_FILLED", net_pnl_usd=None, evidence="UNRESOLVED", flags=["ENTRY_QUOTE_UNAVAILABLE"])
        n, diag = self.run_replay(unavailable)
        self.assertEqual(n, 0)
        self.assertEqual(diag["simulated"], n_rej)
        self.assertEqual(diag["not_settled"], {"NOT_FILLED": n_rej})        # the cause is stated, not an opaque zero
        self.assertEqual(rows(self.eng, "select count(*) c from fusion_counterfactuals where kind='NO_TRADE_ALT_UNRESOLVED'")[0]["c"], n_rej)
        for _ in range(AN.MISSED_MAX_ATTEMPTS + 2):
            self.run_replay(unavailable)
        attempts = rows(self.eng, "select count(*) c from fusion_counterfactuals where kind='NO_TRADE_ALT_UNRESOLVED'")[0]["c"]
        self.assertEqual(attempts, n_rej * AN.MISSED_MAX_ATTEMPTS)          # bounded, never retried forever
        _, diag = self.run_replay(unavailable)
        self.assertEqual(diag["gave_up"], n_rej)

    def test_zz_a_later_success_still_records_the_alternative(self):
        ok = lambda eng, market, d, now: SimpleNamespace(status="SETTLED", net_pnl_usd=3.5, evidence="CONFIRMED_SIMULATION", flags=[])
        # decisions that gave up stay unresolved; none were settled, so a fresh engine world is needed for this case
        tmp2 = C.make_world()[0]
        try:
            eng = engine(tmp2, NOW)
            eng.set_meta("epoch_ms", 0)
            primary = eng.meta("primary_portfolio_id")
            c = pctx(0.52)
            c.update(slot=100, target_ms=102 * C.B, now=101 * C.B + 900_000, issued_ms=101 * C.B + 600_000)
            rec = P.decide(c, "primary@1", eng.params("primary@1"), eng.proto, primary)
            with D.tx(eng.db):
                eng.record(rec, NOW)
            orig = AN.cf_no_trade
            AN.cf_no_trade = ok
            try:
                with D.tx(eng.db):
                    n, diag = AN.missed_opportunities(eng, None, NOW, 40)
            finally:
                AN.cf_no_trade = orig
            self.assertEqual(n, diag["settled"])
            self.assertEqual(rows(eng, "select count(*) c from fusion_counterfactuals where kind='NO_TRADE_ALT'")[0]["c"], n)
        finally:
            import shutil
            shutil.rmtree(tmp2, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
