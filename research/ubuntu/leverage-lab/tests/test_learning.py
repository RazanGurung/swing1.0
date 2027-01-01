"""The interpretable learner on synthetic cases with a known right answer."""
import unittest

import common as C
import learn as LN
import portfolios as PF
from common import B

POL = dict(kappa=8.0, lambda_liq=1.0, lambda_dd=0.5, lambda_unc=1.0, hurdle=0.0, halflife_days=60, min_n_eff=3, family="grid")
REF = 10000.0


def cellset(f):
    return {f"G:{l}:{m}": (f(l, m)[0] / REF, f(l, m)[1]) for l in range(1, 21) for m in (50, 100, 250, 500)}


def feed(learner, n, f, asset="BTC", vol="MID", regime="trend", side=1, t0=1000 * B):
    for i in range(n):
        learner.add(LN.ctx_keys(asset, side, vol, regime), t0 + i * B, cellset(f))


def opp(asset="BTC", vol="MID", regime="trend", side=1):
    cells = {f"G:{l}:{m}": dict(scenario_id=f"S{l}-{m}", leverage=l, margin_usd=float(m), notional_usd=float(l * m)) for l in range(1, 21) for m in (50, 100, 250, 500)}
    return dict(asset=asset, side=side, vol=vol, regime=regime, cells=cells)


class Choice(unittest.TestCase):
    def test_learns_that_high_leverage_pays_when_it_always_does(self):
        L = LN.Learner(60, 1000 * B)
        feed(L, 40, lambda l, m: (m * l * 0.004, 0))              # every extra x of leverage earns more, nothing is ever liquidated
        d = LN.decide(L, POL, opp(), REF)
        self.assertEqual(d["action"], "TRADE")
        self.assertGreaterEqual(d["leverage"], 15)

    def test_learns_to_avoid_leverage_that_liquidates(self):
        L = LN.Learner(60, 1000 * B)
        feed(L, 40, lambda l, m: (m * l * 0.004, 0) if l <= 5 else (-m, 1))      # above 5x the position is always liquidated
        d = LN.decide(L, POL, opp(), REF)
        self.assertEqual(d["action"], "TRADE")
        self.assertLessEqual(d["leverage"], 5)

    def test_does_not_trade_when_every_alternative_loses(self):
        L = LN.Learner(60, 1000 * B)
        feed(L, 40, lambda l, m: (-m * l * 0.002, 0))
        d = LN.decide(L, POL, opp(), REF)
        self.assertEqual(d["action"], "NO_TRADE")

    def test_does_not_trade_without_enough_independent_evidence(self):
        L = LN.Learner(60, 1000 * B)
        feed(L, 1, lambda l, m: (m * l * 0.01, 0))                # one great example is not evidence
        d = LN.decide(L, POL, opp(), REF)
        self.assertEqual(d["action"], "NO_TRADE")
        self.assertIn("insufficient", d["reason"])

    def test_cells_are_not_samples_n_eff_counts_opportunities(self):
        L = LN.Learner(60, 1000 * B)
        feed(L, 5, lambda l, m: (10.0, 0))
        st = L.level_stats("*", "G:5:100")
        self.assertAlmostEqual(st["n"], 5.0, delta=0.5)           # 5 opportunities, not 5 x 80 cells

    def test_context_specific_evidence_beats_the_pooled_average(self):
        L = LN.Learner(60, 1000 * B)
        feed(L, 30, lambda l, m: (m * l * 0.004, 0), vol="LOW")
        feed(L, 30, lambda l, m: (-m * l * 0.004, 0), vol="HIGH", t0=1100 * B)
        self.assertEqual(LN.decide(L, POL, opp(vol="LOW"), REF)["action"], "TRADE")
        self.assertEqual(LN.decide(L, POL, opp(vol="HIGH"), REF)["action"], "NO_TRADE")

    def test_shrinkage_pulls_a_thin_context_toward_the_pooled_estimate(self):
        L = LN.Learner(60, 1000 * B)
        feed(L, 40, lambda l, m: (-m * l * 0.003, 0), vol="MID")                  # pooled evidence is negative
        feed(L, 2, lambda l, m: (m * l * 0.01, 0), vol="LOW", t0=1100 * B)        # two optimistic examples in a thin context
        keys = LN.ctx_keys("BTC", 1, "LOW", "trend")
        est = L.estimate(keys, "G:10:100", LN.prior_for(1000, REF, 10), 8.0, 1)
        thin = (100 * 10 * 0.01) / REF
        self.assertLess(est["mean"], thin)                                          # not taken at face value

    def test_recent_evidence_outweighs_old_evidence(self):
        L = LN.Learner(14, 1000 * B)
        feed(L, 30, lambda l, m: (-m * l * 0.004, 0), t0=1000 * B)
        feed(L, 30, lambda l, m: (m * l * 0.004, 0), t0=1000 * B + 200 * 6 * B)    # 200 days later
        est = L.estimate(LN.ctx_keys("BTC", 1, "MID", "trend"), "G:10:100", LN.prior_for(1000, REF, 10), 8.0, 3)
        self.assertGreater(est["mean"], 0)

    def test_no_overflow_over_many_half_lives(self):
        L = LN.Learner(14, 0)
        for i in range(5):
            L.add(LN.ctx_keys("BTC", 1, "MID", "x"), i * 365 * 86_400_000, {"G:1:100": (0.001, 0)})
        self.assertIsNotNone(L.level_stats("*", "G:1:100"))


class Leakage(C.Base):
    def test_a_decision_never_uses_an_outcome_that_was_not_yet_known(self):
        self.tmp, eng = C.fresh_engine()
        # an early opportunity whose (excellent) outcome becomes known only after the later opportunity's decision
        good = C.grid(lambda l, m: (m * l * 0.01, 0))
        for slot in range(100, 120):
            C.add_opp(eng, slot, good)
        PF.build_examples(eng, 10 ** 13)
        PF.run(eng, 10 ** 13)
        first = eng.db.execute("select p.action from leverage_positions p join leverage_opportunities o using(opportunity_id) where p.portfolio_id='lev-joint' order by o.decided_ms limit 1").fetchone()[0]
        self.assertEqual(first, "NO_TRADE")                                          # the very first decision has no history: it cannot trade
        # the second slot's decision predates the first's horizon, so it must also not have learned from it
        second = eng.db.execute("select p.action from leverage_positions p join leverage_opportunities o using(opportunity_id) where p.portfolio_id='lev-joint' order by o.decided_ms limit 1 offset 1").fetchone()[0]
        self.assertEqual(second, "NO_TRADE")

    def test_later_decisions_do_learn_from_settled_history(self):
        self.tmp, eng = C.fresh_engine()
        good = C.grid(lambda l, m: (m * l * 0.01, 0))
        for slot in range(100, 130):
            C.add_opp(eng, slot, good)
        PF.build_examples(eng, 10 ** 13)
        PF.run(eng, 10 ** 13)
        acts = [r[0] for r in eng.db.execute("select p.action from leverage_positions p join leverage_opportunities o using(opportunity_id) where p.portfolio_id='lev-joint' order by o.decided_ms")]
        self.assertEqual(acts[0], "NO_TRADE")
        self.assertIn("TRADE", acts[10:])


if __name__ == "__main__":
    unittest.main()
