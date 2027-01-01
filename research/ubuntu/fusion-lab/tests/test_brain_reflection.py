"""Post-decision reflection and specialist accountability on recorded decisions. Profit and loss go through the same questions and the same evidence gate; a single trade never yields a
rule; unconfirmed evidence is kept out of learning; specialists are scored from recorded rows only, once per opportunity."""
import json
import tempfile
import unittest
from pathlib import Path

import brain_reflection as BR
import brain_synth as S
import common  # noqa: F401
import database as D
from configuration import dump


def mk_trade(db, did, *, side=1, lev=5, margin=100.0, net=10.0, gross=10.6, fees=0.3, slip=0.2, fund=0.1, entry=100.0, exit_=101.0, up=1, probs=None, weights=None, flags=None, evidence="PROSPECTIVE_SHADOW_EXECUTION",
             status="SETTLED", mfe=None, mae=None, one_x=None, entry_bps=1.0, portfolio="fusion-primary", slot=1, asset="BTC", regime="bullish_normal", conflict=False):
    probs = probs or dict(price=0.7, activity=0.7, combined=0.7, structure=0.6, levels=0.6, volume_reference=0.6)
    weights = weights or {m: 1 / 6 for m in S.MEMBERS}
    pf = sum(weights[m] * probs[m] for m in S.MEMBERS)
    t = S.T0 + (slot + 1) * S.B
    db.execute("INSERT INTO fusion_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (did, portfolio, "primary@1" if portfolio == "fusion-primary" else "frozen_baseline@1", asset, slot, t, t - 1000, t - 1000, "PROSPECTIVE_SHADOW", "TRADE", side, lev, margin, 5.0, pf, 0.3, 1.0, 1.0, regime, None,
                None, None, None, None, S.stages(conflict, 0.3), "{}"))
    for m in S.MEMBERS:
        db.execute("INSERT INTO fusion_decision_inputs VALUES(?,?,?,?,?,?,?,?)", (did, m, probs[m], 1, "ELIGIBLE", "NORMAL", weights[m], None))
    pos = "P-" + did
    db.execute("INSERT INTO fusion_positions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pos, did, portfolio, asset, side, lev, margin, 5.0, t, 4 * S.B, "{}", "{}", "{}", "{}", t))
    db.execute("INSERT INTO fusion_position_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (pos, status, net, gross, fees, fund, slip, entry, exit_, t, t + 4 * S.B, "HORIZON", mfe if mfe is not None else max(gross or 0, 0) + 0.5, mae if mae is not None else -abs(net or 0) * 0.3, 0, evidence,
                dump(flags or []), t + 4 * S.B, "{}"))
    if up is not None:
        db.execute("INSERT INTO fusion_attributions VALUES(?,?,?)", (pos, t + 4 * S.B, dump(dict(prediction=dict(actual_up=up, side=side), entry=dict(entry_cost_bps=entry_bps)))))
    if one_x is not None:
        db.execute("INSERT INTO fusion_counterfactuals VALUES(?,?,?,?,?,?,?)", (did, "LEVERAGE_1X", 1, one_x, "POSITION_SPECIFIC_SIMULATION", t, dump(dict(status="SETTLED", flags=[]))))


def mk_reject(db, did, *, alt=5.0, ev=0.0, flags=None, evidence="POSITION_SPECIFIC_SIMULATION", reason="EDGE_BELOW_THRESHOLD", slot=1, asset="BTC", with_cf=True):
    t = S.T0 + (slot + 1) * S.B
    stg = dump([dict(stage="EXPECTED_VALUE", status="OK", data=dict(ev_unit=ev)), dict(stage="DISAGREEMENT_AND_UNCERTAINTY", status="OK", data=dict(family_conflict=False))])
    db.execute("INSERT INTO fusion_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (did, "fusion-primary", "primary@1", asset, slot, t, t - 1000, t - 1000, "PROSPECTIVE_SHADOW", "NO_TRADE", None, 0, None, None, 0.55, 0.3, ev, 0, "bullish_normal", None, None, None, None, reason, stg, "{}"))
    for m in S.MEMBERS:
        db.execute("INSERT INTO fusion_decision_inputs VALUES(?,?,?,?,?,?,?,?)", (did, m, 0.55, 1, "ELIGIBLE", "NORMAL", 1 / 6, None))
    if with_cf:
        db.execute("INSERT INTO fusion_counterfactuals VALUES(?,?,?,?,?,?,?)", (did, "NO_TRADE_ALT", 1, alt, evidence, t, dump(dict(status="SETTLED", flags=flags or []))))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = S.open_world(Path(self.tmp.name) / "f.db")
        self.now = S.T0 + 10 ** 9

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def reflect(self, did, **kw):
        return BR.reflect(self.db, did, self.now, **kw)

    def answered(self, r):
        return {q["question"]: q["status"] for q in r["questions"]}


class Reflection(Base):
    def test_profit_and_loss_are_asked_the_same_questions_and_pass_the_same_gate(self):
        mk_trade(self.db, "W", net=12.0, gross=12.6, up=1, one_x=3.0)
        mk_trade(self.db, "L", net=-12.0, gross=-11.4, up=0, one_x=-3.0, slot=2, probs=dict(price=0.7, activity=0.7, combined=0.7, structure=0.6, levels=0.6, volume_reference=0.6))
        w, l = self.reflect("W"), self.reflect("L")
        self.assertEqual(w["kind"], "PROFITABLE_TRADE")
        self.assertEqual(l["kind"], "LOSING_TRADE")
        self.assertEqual([q["question"] for q in w["questions"]], [q["question"] for q in l["questions"]])
        self.assertEqual([e["hypothesis"] for e in w["explanations"]], [e["hypothesis"] for e in l["explanations"]])
        self.assertTrue(w["evidence_confirmed"] and l["evidence_confirmed"])

    def test_incomplete_evidence_blocks_learning_for_a_profit_and_a_loss_alike(self):
        for did, net, slot in (("WS", 12.0, 1), ("LS", -12.0, 2)):
            mk_trade(self.db, did, net=net, gross=net + 0.6, flags=["STALE_QUOTE"], slot=slot, up=1 if net > 0 else 0)
        for did in ("WS", "LS"):
            r = self.reflect(did)
            self.assertFalse(r["evidence_confirmed"], did)
            self.assertEqual(r["finding"], "INSUFFICIENT_EVIDENCE")
            self.assertTrue(any("FLAG_STALE_QUOTE" in x for x in r["evidence_reasons"]))
        mk_trade(self.db, "HX", net=5.0, evidence="HISTORICAL_APPROXIMATION", slot=3)
        self.assertFalse(self.reflect("HX")["evidence_confirmed"])

    def test_a_profit_inside_the_cost_band_is_not_credited_to_the_forecast(self):
        mk_trade(self.db, "N", net=0.5, gross=1.1, fees=0.3, slip=0.2, fund=0.1, entry=100.0, exit_=100.03, up=1, lev=5)
        r = self.reflect("N")
        self.assertEqual(r["kind"], "PROFITABLE_TRADE")
        x = {e["hypothesis"]: e["status"] for e in r["explanations"]}
        self.assertEqual(x["OUTCOME_UNINFORMATIVE"], "CONSISTENT")
        self.assertNotEqual(x["SIGNAL_CONSISTENT"], "CONSISTENT")
        self.assertEqual(r["finding"], "OUTCOME_UNINFORMATIVE")

    def test_a_profit_with_a_large_correct_move_is_consistent_with_the_signal(self):
        mk_trade(self.db, "S", net=20.0, gross=20.6, entry=100.0, exit_=103.0, up=1, lev=5)
        r = self.reflect("S")
        self.assertEqual(r["finding"], "SIGNAL_CONSISTENT")

    def test_a_loss_on_a_large_wrong_move_is_a_direction_error_and_the_specialists_are_marked(self):
        mk_trade(self.db, "E", net=-30.0, gross=-29.4, entry=100.0, exit_=97.0, up=0, lev=5)
        r = self.reflect("E")
        self.assertEqual(r["finding"], "DIRECTION_ERROR")
        self.assertEqual(r["measures"]["specialists"]["weight_correct"], 0.0)
        self.assertTrue(all(p["correct"] is False for p in r["measures"]["specialists"]["per_member"]))

    def test_costs_can_decide_the_sign(self):
        mk_trade(self.db, "C", net=-0.4, gross=0.6, fees=0.7, slip=0.2, fund=0.1, entry=100.0, exit_=103.0, up=1)
        r = self.reflect("C")
        self.assertEqual({e["hypothesis"]: e["status"] for e in r["explanations"]}["COST_DRIVEN"], "CONSISTENT")

    def test_leverage_effect_comes_only_from_a_usable_one_x_counterfactual(self):
        mk_trade(self.db, "NO1X", net=20.0, gross=20.6, entry=100.0, exit_=103.0)
        r = self.reflect("NO1X")
        q = {x["question"]: x for x in r["questions"]}["Did leverage change the result compared with 1x?"]
        self.assertEqual(q["status"], "OPEN")
        self.assertIn("no usable 1x counterfactual", q["open_reason"])
        mk_trade(self.db, "WITH1X", net=20.0, gross=20.6, entry=100.0, exit_=103.0, one_x=4.0, slot=2)
        r2 = self.reflect("WITH1X")
        self.assertEqual(r2["measures"]["leverage_effect_usd"], 16.0)
        self.db.execute("DELETE FROM fusion_counterfactuals WHERE decision_id='WITH1X'") if False else None

    def test_a_one_x_counterfactual_with_blocking_flags_is_not_used(self):
        mk_trade(self.db, "G", net=20.0, gross=20.6, entry=100.0, exit_=103.0, slot=4)
        t = S.T0
        self.db.execute("INSERT INTO fusion_counterfactuals VALUES(?,?,?,?,?,?,?)", ("G", "LEVERAGE_1X", 1, 4.0, "POSITION_SPECIFIC_SIMULATION", t, dump(dict(flags=["QUOTE_GAP"]))))
        self.assertIsNone(self.reflect("G")["measures"]["leverage_effect_usd"])

    def test_unanswerable_questions_are_open_with_the_missing_input_named(self):
        mk_trade(self.db, "OQ", net=5.0, up=None)
        r = self.reflect("OQ", outcome_lookup=None)
        self.assertEqual(r["measures"]["outcome_source"], "POSITION_PATH")             # no ledger outcome: the weaker price-path direction, labelled as such
        mk_trade(self.db, "OQ2", net=5.0, up=None, entry=100.0, exit_=100.0, slot=2)
        r2 = self.reflect("OQ2")
        self.assertEqual(r2["measures"]["outcome_source"], "UNAVAILABLE")
        q = {x["question"]: x for x in r2["questions"]}["Was the direction call right?"]
        self.assertEqual(q["status"], "OPEN")
        self.assertIn("no recorded price direction", q["open_reason"])

    def test_the_ledger_outcome_wins_over_the_position_path(self):
        mk_trade(self.db, "LD", net=5.0, up=None, entry=100.0, exit_=101.0)
        r = self.reflect("LD", outcome_lookup=lambda d: 0)
        self.assertEqual((r["measures"]["outcome_up"], r["measures"]["outcome_source"]), (0, "LEDGER"))

    def test_abstentions_are_reflected_with_the_same_rigour(self):
        mk_reject(self.db, "RP", alt=8.0, ev=0.0)
        mk_reject(self.db, "AL", alt=-6.0, ev=0.02, slot=2)
        mk_reject(self.db, "RT", alt=8.0, ev=0.03, slot=3)
        rp, al, rt = self.reflect("RP", base_margin_usd=100.0), self.reflect("AL"), self.reflect("RT")
        self.assertEqual((rp["kind"], rp["finding"]), ("REJECTED_PROFITABLE", "ABSTENTION_CORRECT_EX_ANTE"))
        self.assertEqual(rp["measures"]["alternative_return_on_margin"], 0.08)
        self.assertEqual(al["kind"], "AVOIDED_LOSS")
        self.assertEqual((rt["kind"], rt["finding"]), ("REJECTED_PROFITABLE", "THRESHOLD_CONSTRAINED_MISS"))

    def test_an_incomplete_counterfactual_never_becomes_a_missed_opportunity(self):
        mk_reject(self.db, "IN", alt=9.0, flags=["QUOTE_GAP"])
        r = self.reflect("IN")
        self.assertEqual((r["kind"], r["evidence_confirmed"], r["finding"]), ("INCONCLUSIVE", False, "INSUFFICIENT_EVIDENCE"))

    def test_not_filled_and_unresolved_are_recorded_but_never_learned_from(self):
        mk_trade(self.db, "NF", status="NOT_FILLED", net=None, gross=None, slot=1)
        mk_trade(self.db, "UR", status="UNRESOLVED", net=None, gross=None, slot=2)
        a, b = self.reflect("NF"), self.reflect("UR")
        self.assertEqual((a["kind"], a["evidence_confirmed"]), ("NOT_FILLED", False))
        self.assertEqual((b["kind"], b["evidence_confirmed"]), ("INCONCLUSIVE", False))

    def test_a_decision_without_a_recorded_outcome_is_not_reflected_on(self):
        t = S.T0 + 2 * S.B
        mk_trade(self.db, "PEND", slot=1)
        self.db.execute("PRAGMA foreign_keys=OFF")
        self.assertEqual(BR.pending(self.db, "fusion-primary"), ["PEND"])
        mk_reject(self.db, "NOCF", with_cf=False, slot=2)
        self.assertEqual(BR.pending(self.db, "fusion-primary"), ["PEND"])
        self.assertIsNone(self.reflect("NOCF"))

    def test_a_reflection_states_that_one_case_proves_nothing(self):
        mk_trade(self.db, "X", net=20.0, gross=20.6, entry=100.0, exit_=103.0)
        r = self.reflect("X")
        self.assertIn("weak evidence", r["single_case_note"])
        self.assertNotIn("rule", r["finding"].lower())

    def test_reflection_is_idempotent_append_only_and_changes_no_decision(self):
        mk_trade(self.db, "I", net=20.0, gross=20.6, entry=100.0, exit_=103.0)
        before = {t: self.db.execute(f"SELECT count(*), sum(rowid) FROM {t}").fetchone()[:] for t in ("fusion_decisions", "fusion_positions", "fusion_position_results", "fusion_decision_inputs")}
        a = self.reflect("I")
        b = self.reflect("I")
        self.assertEqual(a["reflection_id"], b["reflection_id"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_reflections").fetchone()[0], 1)
        after = {t: self.db.execute(f"SELECT count(*), sum(rowid) FROM {t}").fetchone()[:] for t in before}
        self.assertEqual(before, after)
        with self.assertRaises(Exception):
            self.db.execute("UPDATE brain_reflections SET finding='X'")
        with self.assertRaises(Exception):
            self.db.execute("DELETE FROM brain_reflections")

    def test_a_new_reflection_version_writes_beside_the_old_one(self):
        mk_trade(self.db, "V", net=20.0, gross=20.6, entry=100.0, exit_=103.0)
        BR.reflect(self.db, "V", self.now, version="reflection-v1")
        BR.reflect(self.db, "V", self.now + 1, version="reflection-v2")
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_reflections").fetchone()[0], 2)

    def test_run_is_bounded_oldest_first_and_resumable(self):
        for i in range(7):
            mk_trade(self.db, f"R{i}", slot=i + 1, net=5.0, gross=5.6, entry=100.0, exit_=101.0)
        a = BR.run(self.db, "fusion-primary", self.now, limit=3)
        self.assertEqual(a["reflected"], 3)
        done = [r[0] for r in self.db.execute("SELECT decision_id FROM brain_reflections ORDER BY at_ms, decision_id")]
        self.assertEqual(sorted(done), ["R0", "R1", "R2"])
        b = BR.run(self.db, "fusion-primary", self.now, limit=100)
        self.assertEqual(b["reflected"], 4)
        self.assertEqual(BR.run(self.db, "fusion-primary", self.now)["reflected"], 0)

    def test_only_the_requested_portfolio_is_reflected(self):
        mk_trade(self.db, "P1", portfolio="fusion-primary", slot=1)
        mk_trade(self.db, "F1", portfolio="fusion-frozen-baseline", slot=1)
        BR.run(self.db, "fusion-primary", self.now)
        self.assertEqual([r[0] for r in self.db.execute("SELECT decision_id FROM brain_reflections")], ["P1"])


class Accountability(Base):
    def probs(self, **kw):
        p = dict(price=0.7, activity=0.7, combined=0.7, structure=0.3, levels=0.3, volume_reference=0.3)
        p.update(kw)
        return p

    def test_leave_one_out_flips_are_computed_from_the_forecast_only(self):
        # weights 0.5/0.5 between two members that disagree: removing either flips the fused side
        w = {m: 0.0 for m in S.MEMBERS}
        w["price"], w["structure"] = 0.5, 0.5
        mk_trade(self.db, "LOO", probs=self.probs(price=0.9, structure=0.45), weights=w, up=1, side=1)
        BR.record_specialist_outcomes(self.db, "LOO", self.now)
        rows = {r["member"]: r for r in self.db.execute("SELECT * FROM brain_specialist_outcomes WHERE decision_id='LOO'")}
        self.assertEqual(rows["price"]["flips_side"], 1)         # fused 0.675 is up; without price only structure (0.45, down) remains, so price decides the side
        self.assertEqual(rows["structure"]["flips_side"], 0)     # without structure, price alone (0.9) is still up

    def test_a_decisive_specialist_is_scored_for_being_decisive_and_right_or_wrong(self):
        w = {m: 0.0 for m in S.MEMBERS}
        w["price"], w["structure"], w["levels"] = 0.4, 0.3, 0.3
        # fused = .4*.9 + .3*.35 + .3*.35 = .57 (up). Without price: .35 -> down: price is decisive. Outcome up: price decisive and correct.
        mk_trade(self.db, "DEC", probs=self.probs(price=0.9, structure=0.35, levels=0.35), weights=w, up=1, side=1)
        BR.record_specialist_outcomes(self.db, "DEC", self.now)
        r = {x["member"]: x for x in self.db.execute("SELECT * FROM brain_specialist_outcomes WHERE decision_id='DEC'")}
        self.assertEqual((r["price"]["flips_side"], r["price"]["correct"]), (1, 1))
        self.assertEqual(r["structure"]["flips_side"], 0)

    def test_without_a_realised_direction_no_specialist_row_is_written(self):
        mk_trade(self.db, "NOD", up=None, entry=100.0, exit_=100.0)
        self.assertEqual(BR.record_specialist_outcomes(self.db, "NOD", self.now), 0)

    def populate_scored(self, n=300, frozen=False):
        S.populate(self.db, slots=n, seed=11, frozen_duplicates=frozen)
        BR.run(self.db, "fusion-primary", self.now, limit=10 ** 6)
        if frozen:
            BR.run(self.db, "fusion-frozen-baseline", self.now, limit=10 ** 6)

    def test_informative_specialists_beat_the_coin_and_noise_does_not(self):
        self.populate_scored()
        acc = BR.accountability(self.db, min_n=50)
        self.assertEqual(acc["price"]["status"], "MEASURED")
        self.assertGreater(acc["price"]["brier_skill_vs_coin"], 0.02)
        self.assertGreater(acc["combined"]["brier_skill_vs_coin"], 0.02)
        for noise in ("structure", "levels", "volume_reference"):
            self.assertLess(acc[noise]["brier_skill_vs_coin"], 0.0 + 0.02, noise)
            self.assertLess(acc[noise]["brier_skill_vs_coin"], acc["price"]["brier_skill_vs_coin"])
            self.assertAlmostEqual(acc[noise]["hit_rate"], 0.5, delta=0.09)
        self.assertIn("does not by itself show", acc["price"]["note"])

    def test_too_few_outcomes_are_never_ranked(self):
        self.populate_scored(n=10)
        acc = BR.accountability(self.db, min_n=50)
        self.assertTrue(all(v["status"] == "INSUFFICIENT" for v in acc.values()))

    def test_frozen_portfolio_duplicates_are_not_counted_as_more_evidence(self):
        self.populate_scored(n=120)
        one = BR.accountability(self.db, min_n=10)["price"]["n"]
        self.tearDown(); self.setUp()
        self.populate_scored(n=120, frozen=True)
        both = BR.accountability(self.db, min_n=10)["price"]["n"]
        self.assertEqual(one, both)

    def test_position_path_outcomes_are_excluded_by_default(self):
        mk_trade(self.db, "PP", up=None, entry=100.0, exit_=101.0)
        BR.record_specialist_outcomes(self.db, "PP", self.now)
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_specialist_outcomes WHERE outcome_source='POSITION_PATH'").fetchone()[0], 6)
        acc = BR.accountability(self.db, min_n=1)
        self.assertEqual(acc, {})
        self.assertIn("price", BR.accountability(self.db, min_n=1, sources=("LEDGER", "POSITION_PATH")))

    def test_specialist_outcomes_are_append_only(self):
        mk_trade(self.db, "AO")
        BR.record_specialist_outcomes(self.db, "AO", self.now)
        with self.assertRaises(Exception):
            self.db.execute("UPDATE brain_specialist_outcomes SET correct=1")


if __name__ == "__main__":
    unittest.main()
