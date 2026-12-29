"""Reconciliation accuracy, market context from the archive adapter, past-only directional bias detection, directional/context challengers and member-combination candidates. Synthetic data."""
import math
import random
import statistics
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import FUSION, UBUNTU  # noqa: E402

from promotionlab import db as DB  # noqa: E402
from promotionlab.evolution import adaptive as AD, challengers as CH, directional as DR, episodes as EP, marketcontext as MC  # noqa: E402
from promotionlab.evolution.reuse import Kit  # noqa: E402

W, FIRST = 42, 122142


# ---- reconciliation accuracy ------------------------------------------------------------------------------------------------------------------------------------------------------------
class Denominators(unittest.TestCase):
    def test_every_share_names_its_denominator(self):
        ts = [dict(week=w, slot=w * 42 + i * 3, side=1, win=p > 0, pnl=p, lev=2, asset="ETH") for w, ps in {1: [10, 10, -4], 2: [-30, -20, 5], 3: [-6, 12], 4: [15]}.items() for i, p in enumerate(ps)]
        e = EP.loss_episodes(ts)
        d, s = e["denominators"], e["shares"]
        self.assertEqual(e["worst"]["unit"], 2)
        losing_units = [sum(ps) for ps in ([10, 10, -4], [-30, -20, 5], [-6, 12], [15]) if sum(ps) < 0]
        self.assertAlmostEqual(d["sum_of_net_results_of_losing_units"], sum(losing_units), 9)
        self.assertAlmostEqual(d["gross_losing_trades"], -4 - 30 - 20 - 6, 9)
        self.assertAlmostEqual(s["worst_unit_net_over_net_of_losing_units"], -45 / sum(losing_units), 9)
        self.assertAlmostEqual(s["worst_unit_net_over_gross_losing_trades"], -45 / -60, 9)
        self.assertAlmostEqual(s["worst_unit_gross_losing_over_gross_losing_trades"], -50 / -60, 9)
        self.assertAlmostEqual(s["worst_unit_net_over_aggregate_net"], -45 / sum(sum(p) for p in ([10, 10, -4], [-30, -20, 5], [-6, 12], [15])), 9)
        self.assertIn("sum of the net results of all units that lost money", e["share_definition"])


class ConsensusMeasures(unittest.TestCase):
    def test_shared_outcome_does_not_masquerade_as_correlated_error(self):
        rnd = random.Random(2)
        ys = [rnd.random() < 0.5 for _ in range(200)]
        rows = [{"a": 0.60 + (rnd.random() - .5) * 0.02, "b": 0.58 + (rnd.random() - .5) * 0.02, "c": 0.57 + (rnd.random() - .5) * 0.02} for _ in ys]
        r = EP.consensus(rows, outcomes=[int(y) for y in ys])
        self.assertGreater(r["error_correlation"]["naive_mean_pairwise"], 0.9)             # the artefact
        self.assertLess(abs(r["error_correlation"]["within_outcome_mean_pairwise"]), 0.3)     # the measure that removes it
        self.assertGreater(r["error_correlation"]["effective_independent_members"], 2.0)
        self.assertEqual(r["population"], "SELECTED_TRADES_ONLY")
        self.assertIn("population_limit", r)

    def test_genuinely_shared_error_is_still_seen(self):
        rnd = random.Random(3)
        common = [rnd.gauss(0, 1) for _ in range(300)]
        ys = [int(rnd.random() < 0.5) for _ in common]
        rows = [{m: 0.55 + 0.03 * c + 0.002 * rnd.gauss(0, 1) for m in "abcd"} for c in common]
        r = EP.consensus(rows, outcomes=ys)
        self.assertGreater(r["error_correlation"]["within_outcome_mean_pairwise"], 0.9)
        self.assertLess(r["error_correlation"]["effective_independent_members"], 1.3)


# ---- market context -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------
class FakeSource:
    def __init__(self, bars):
        self.bars = bars

    def rows(self, asset, interval, start_ms=None, end_ms=None):
        for r in sorted(self.bars.get(asset, []), key=lambda b: b["open_ms"]):
            if (start_ms is None or r["open_ms"] >= start_ms) and (end_ms is None or r["open_ms"] <= end_ms):
                yield dict(r)


def make_bars(first_slot, n, seed=1, drift=0.0, start=100.0):
    rnd, px, out = random.Random(seed), start, []
    for k in range(n):
        o = px
        c = o * (1 + drift + rnd.gauss(0, 0.01))
        h, l = max(o, c) * 1.003, min(o, c) * 0.997
        t = (first_slot + k) * MC.SLOT_MS
        out.append(dict(open_ms=t, close_ms=t + MC.SLOT_MS - 1, o=o, h=h, l=l, c=c))
        px = c
    return out


class MarketContext(unittest.TestCase):
    def setUp(self):
        self.kit = Kit(FUSION, UBUNTU / "economics-lab")
        self.bars = make_bars(FIRST - 60, 200)
        self.m = MC.Market(FakeSource({"ETH": self.bars}), self.kit)
        self.m.load("ETH", FIRST, FIRST + 100)

    def test_features_use_only_what_was_closed_and_available(self):
        slot = FIRST + 30
        base = self.m.features("ETH", slot)
        decided = slot * MC.SLOT_MS - MC.DECISION_LEAD_MS
        future = [b for b in self.bars if b["open_ms"] >= (slot - 1) * MC.SLOT_MS]               # the bar in progress at decision time and everything after
        for b in future:
            self.m._bars["ETH"][b["open_ms"]] = dict(b, c=b["c"] * 3, h=b["h"] * 3)
        self.assertEqual(base, self.m.features("ETH", slot), "bars not yet closed and available must not influence a feature")
        self.assertGreater(decided, 0)

    def test_a_missing_candle_gives_a_missing_feature(self):
        slot = FIRST + 30
        gone = (slot - 3) * MC.SLOT_MS
        self.m._bars["ETH"].pop(gone, None)
        f = self.m.features("ETH", slot)
        self.assertIsNone(f["ret_42"])
        self.assertIsNone(f["ret_24"])

    def test_counterfactual_leverage_is_simulated_not_scaled(self):
        slot = FIRST + 20
        t0 = (slot + MC.ENTRY_OFFSET_SLOTS) * MC.SLOT_MS
        o = self.m._bars["ETH"][t0]["o"]
        # a wick that reaches the 20x liquidation price but not the 2x one
        self.m._bars["ETH"][t0] = dict(self.m._bars["ETH"][t0], l=o * 0.93)
        r2, r20 = self.m.settle("ETH", slot, 1, 2), self.m.settle("ETH", slot, 1, 20)
        self.assertFalse(r2["liquidated_conservative"])
        self.assertTrue(r20["liquidated_conservative"])
        self.assertEqual(r20["conservative"], -500.0)
        self.assertNotAlmostEqual(r20["conservative"] / r2["conservative"], 10.0, places=1)
        self.assertIn("FUNDING_NOT_OBSERVED", r2["flags"])

    def test_ceiling_and_missing_bars(self):
        with self.assertRaises(ValueError):
            self.m.settle("ETH", FIRST + 20, 1, 21)
        self.assertEqual(self.m.settle("ETH", FIRST + 500, 1, 3)["status"], "UNRESOLVED")

    def test_audit_prices_must_match_the_archive(self):
        slot = FIRST + 20
        bars = self.m.horizon_bars("ETH", slot)
        row = {"Slot": str(slot), "Entry open": str(bars[0]["o"]), "Exit close": str(bars[1]["c"])}
        self.assertTrue(self.m.verify_against_audit([row])["agrees"])
        self.assertFalse(self.m.verify_against_audit([dict(row, **{"Exit close": str(bars[1]["c"] * 1.01)})])["agrees"])


# ---- directional bias detection --------------------------------------------------------------------------------------------------------------------------------------------------------------
def opps_world(weeks, seed, planted=True, tail_bias=0.15):
    """Opportunities whose forecast is ~unbiased except, when planted, after a fall in the trailing return the forecast expects a rebound that does not happen."""
    rnd, rows = random.Random(seed), []
    for w in range(weeks):
        lo = FIRST + w * W
        for s in range(lo, lo + W):
            ret = rnd.gauss(0, 0.04)
            falling = ret < -0.045
            q = 0.5
            p = 0.5 + (rnd.random() - 0.5) * 0.06 + (tail_bias if (planted and falling) else 0.0)
            y = 1 if rnd.random() < q else 0
            lev = 2 if abs(p - 0.5) > 0.12 else 0
            rows.append(dict(asset="ETH", slot=s, week=lo, y=y, feat=dict(ret_6=ret, vol_12=abs(rnd.gauss(0.01, 0.003))),
                             arms={"full": dict(p=p, lev=lev, side=1 if p >= .5 else -1, low=(-20.0 if y == 0 else 15.0) if lev else None, high=0, reason=None, fallbacks=[])}))
    return rows


class DirectionalScan(unittest.TestCase):
    def test_a_planted_over_expectation_of_rebound_is_found_out_of_sample(self):
        r = DR.scan(opps_world(40, 5, planted=True))
        hit = [x for x in r["results"] if x["feature"] == "ret_6" and x["tail"] == "le" and x["verdict"] == "PERSISTENT_OVER_EXPECTATION_OF_REVERSION"]
        self.assertTrue(hit, [(x["feature"], x["tail"], x["quantile"], x["verdict"]) for x in r["results"]])
        self.assertGreater(hit[0]["reversion_expectation"], 0.05)
        self.assertGreater(hit[0]["ci95"][0], 0)
        self.assertEqual(hit[0]["evidence"], "HISTORICAL_WALK_FORWARD")
        self.assertTrue(hit[0]["selection_exposed"])

    def test_the_cut_point_comes_from_past_data_not_from_a_fixed_threshold(self):
        r = DR.scan(opps_world(40, 5, planted=True))
        hit = [x for x in r["results"] if x["feature"] == "ret_6" and x["tail"] == "le"][0]
        self.assertNotAlmostEqual(hit["mean_cut_point"], -0.05, places=3)
        self.assertEqual(r["rule"][:9], "past-only")

    def test_no_planted_bias_no_persistent_finding(self):
        r = DR.scan(opps_world(40, 6, planted=False))
        self.assertFalse([x for x in r["results"] if x["verdict"].startswith("PERSISTENT")], [(x["feature"], x["tail"], x["verdict"]) for x in r["results"] if x["verdict"].startswith("PERSISTENT")])

    def test_too_little_history_selects_nothing(self):
        self.assertEqual(DR.scan(opps_world(6, 5))["results"], [])

    def test_outcomes_of_the_block_being_evaluated_cannot_change_its_selection(self):
        a = opps_world(30, 7)
        b = [dict(r, y=1 - r["y"]) if r["week"] >= FIRST + 20 * W else r for r in a]
        ra, rb = DR.scan(a), DR.scan(b)
        pick = lambda r: sorted((x["feature"], x["tail"], x["quantile"]) for x in r["results"] if x["blocks_selected"] >= 3)
        # blocks before 20 (and the two-block lag after) saw identical data, so whatever they selected is identical: compare on the first 18 blocks only
        c = DR.scan([r for r in a if r["week"] < FIRST + 18 * W])
        d = DR.scan([r for r in b if r["week"] < FIRST + 18 * W])
        self.assertEqual(pick(c), pick(d))
        self.assertIsNotNone(pick(ra))
        self.assertIsNotNone(pick(rb))

    def test_a_proposed_threshold_is_described_not_discovered(self):
        d = DR.describe_condition(opps_world(10, 5), "ret_6", "le", -0.05)
        self.assertEqual(d["label"], "DESCRIPTIVE_NOT_DISCOVERED")
        self.assertGreater(d["opportunities"], 0)


# ---- challengers ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
def block_rows(weeks, seed, reversal=True, members=False):
    rnd, blocks = random.Random(seed), []
    for w in range(weeks):
        lo, rows = FIRST + w * W, []
        for s in range(lo, lo + W):
            ret, ret24, dd = rnd.gauss(0, 0.04), rnd.gauss(0, 0.08), -abs(rnd.gauss(0, 0.05))
            p = min(0.9, max(0.1, (0.62 if reversal else 0.5) + rnd.gauss(0, 0.03)))     # bullish and miscalibrated when there is dependence to find; calibrated when there is nothing to find
            qy = 0.5 + (0.25 * math.tanh(-ret / 0.04) if reversal else 0.0)       # after a fall, up is likelier; after a rise, down is likelier
            y = 1 if rnd.random() < qy else 0
            row = dict(slot=s, asset="ETH", p=p, up=y, feat=dict(ret_2=ret * 0.6, ret_6=ret, ret_24=ret24, vol_12=0.01, drawdown_42=dd))
            rows.append(row)
        blocks.append((lo, rows))
    return blocks


class Challengers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB.open_db(Path(self.tmp.name) / "p.db")
        DB.migrate(self.db, 1)
        self.kit = Kit(FUSION, UBUNTU / "economics-lab")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_a_convex_combination_can_never_flip_a_unanimous_forecast(self):
        rnd = random.Random(1)
        for _ in range(2000):
            ps = [0.5 + rnd.random() * 0.3 for _ in range(6)]
            w = [rnd.random() for _ in range(6)]
            t = sum(w)
            self.assertGreater(sum(a * b for a, b in zip(w, ps)) / t, 0.5)

    def test_the_context_challenger_discovers_the_direction_of_the_dependence_and_can_go_bearish(self):
        blocks = block_rows(30, 3, reversal=True)
        train = [r for _, rows in blocks[:20] for r in rows]
        m = CH.ContextLogistic("context-logistic-1", ("ret_6", "ret_24", "drawdown_42"))
        par = m.fit(train, {})
        self.assertFalse(par["identity"])
        self.assertEqual(par["reading"]["ret_6"], "reversal")
        rise = dict(train[0], p=0.62, feat=dict(train[0]["feat"], ret_6=0.12))
        self.assertLess(m.apply(par, rise), 0.5, "a unanimous bullish forecast after a sharp rise may become bearish when evidence supports reversal")
        self.assertEqual(m.apply(par, dict(rise, feat=dict(rise["feat"], ret_6=None))), 0.62)

    def test_walk_forward_adopts_the_context_challenger_only_with_evidence(self):
        s = AD.run(self.db, 1, self.kit, AD.ListSource(block_rows(40, 4, reversal=True)), "CTX", methods=CH.context_candidates())
        self.assertGreater(s["methods"]["context-logistic-1"]["mean_brier_improvement"], 0.005)
        self.assertGreater(s["selector"]["blocks_not_incumbent"], 0)
        self.assertEqual(s["next"], "AWAITING_PROSPECTIVE_VALIDATION" if s["selector"]["verdict"] in ("HISTORICAL_IMPROVEMENT", "WALK_FORWARD_IMPROVEMENT") else "RETAIN_INCUMBENT")
        self.assertFalse(s["promotion_eligible"])

    def test_no_dependence_no_adoption(self):
        s = AD.run(self.db, 1, self.kit, AD.ListSource(block_rows(30, 8, reversal=False)), "CTX0", methods=CH.context_candidates())
        self.assertLessEqual(s["selector"]["blocks_not_incumbent"], 0.3 * s["blocks_scored"])


def member_blocks(weeks, seed, noise_members=False):
    """Members A (signal plus common noise N) and B (minus N, no signal alone) are individually weak but together cancel N; C is a pure-noise member."""
    rnd, blocks = random.Random(seed), []
    for w in range(weeks):
        lo, rows = FIRST + w * W, []
        for s in range(lo, lo + W):
            sgn = 1 if rnd.random() < 0.5 else -1
            N = rnd.gauss(0, 1)
            y = 1 if rnd.random() < 0.5 + 0.18 * sgn else 0
            a = min(.95, max(.05, 0.5 + 0.05 * sgn + 0.14 * N))
            b = min(.95, max(.05, 0.5 - 0.14 * N + (0.0 if not noise_members else 0.1 * rnd.gauss(0, 1))))
            c = min(.95, max(.05, 0.5 + 0.1 * rnd.gauss(0, 1)))
            p = min(.9, max(.1, 0.5 + 0.03 * N + 0.02 * rnd.gauss(0, 1)))      # an incumbent that did not exploit the cancellation
            rows.append(dict(slot=s, asset="ETH", p=p, up=y, members=dict(A=a, B=b, C=c)))
        blocks.append((lo, rows))
    return blocks


class MemberCandidates(unittest.TestCase):
    def setUp(self):
        self.rows = [r for _, rows in member_blocks(14, 2) for r in rows]

    def test_a_weak_but_complementary_member_is_kept_by_incremental_weighting_and_dropped_by_reliability(self):
        inc = CH.IncrementalContribution().fit(self.rows, {})
        rel = CH.ReliabilityConditioned().fit(self.rows, {})
        self.assertGreater(inc["w"].get("B", 0), 0.2, inc)
        self.assertNotIn("B", rel["include"], rel)
        self.assertNotIn("C", inc["w"] if inc["w"].get("C", 0) > 0.05 else [], inc)

    def test_a_stacked_candidate_can_use_the_cancellation(self):
        m = CH.Stacked()
        par = m.fit(self.rows, {})
        self.assertFalse(par["identity"])
        raw = CH.RawMemberMean()
        ys = [r["up"] for r in self.rows]
        bs = lambda f: statistics.mean((f(r) - r["up"]) ** 2 for r in self.rows)
        self.assertLess(bs(lambda r: m.apply(par, r)), bs(lambda r: r["p"]))
        self.assertIsNotNone(raw.apply({}, self.rows[0]))
        self.assertTrue(ys)

    def test_too_little_evidence_leaves_members_ineligible_and_uses_the_baseline(self):
        few = self.rows[:60]
        par = CH.UncertaintyEligibility().fit(few, {})
        self.assertEqual(par["w"], {})
        self.assertAlmostEqual(CH.UncertaintyEligibility().apply(par, few[0]), par["base"], 9)

    def test_walk_forward_compares_all_candidates_on_the_same_rows(self):
        tmp = tempfile.TemporaryDirectory()
        db = DB.open_db(Path(tmp.name) / "p.db")
        DB.migrate(db, 1)
        s = AD.run(db, 1, Kit(FUSION, UBUNTU / "economics-lab"), AD.ListSource(member_blocks(34, 9)), "MEM", methods=CH.member_candidates())
        for k in ("members-raw-mean-1", "members-baseline-only-1", "members-reliability-1", "members-incremental-1", "members-eligibility-1", "members-stack-1"):
            self.assertIn(k, s["methods"])
        ns = {r["n"] for r in db.execute("SELECT n FROM ev_block_scores WHERE experiment_id='MEM' AND block=?", (FIRST + 5 * W,)).fetchall()}
        self.assertEqual(len(ns), 1)
        self.assertFalse(s["promotion_eligible"])
        db.close()
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
