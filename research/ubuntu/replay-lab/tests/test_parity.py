"""Historical-to-live parity: Modes A, B and C, classifications, gates, recording and independence. Synthetic data and a small deterministic decision procedure;
the real Fusion pipeline is exercised in test_integration."""
import copy
import re
import tempfile
import unittest
from pathlib import Path

import synth
from replaylab import config as C
from replaylab import db as DB
from replaylab import parity as P

PROTO, SHA = C.load_protocol()
T0, B = synth.EPOCH_4H, synth.B


class Stub:
    """A candle source over an explicit list of candle dicts."""

    def __init__(self, rows, venue="V1", market="PERPETUAL"):
        self.rows_ = rows
        self.venue, self.market_type = venue, market

    def rows(self, asset, interval, start=None, end=None):
        for r in self.rows_:
            if r["asset"] == asset and r["interval"] == interval:
                yield dict(r, venue=self.venue, market_type=self.market_type)


def candle_dicts(n=30, asset="BTC", interval="4h", seed=4):
    out = []
    for r in synth.candles(asset, interval, T0, n, seed=seed):
        out.append(dict(asset=asset, interval=interval, open_ms=r[0], close_ms=r[1], o=r[2], h=r[3], l=r[4], c=r[5], v=r[6], n=r[7], origin="hot", first_seen_ms=r[1] + 60_000, revision=0))
    return out


def modified(rows, idx, **kw):
    rows = copy.deepcopy(rows)
    rows[idx].update(kw)
    return rows


class ModeA(unittest.TestCase):
    def run_a(self, ref, cand, **kw):
        return P.market_data_parity(Stub(ref), Stub(cand, **{k: v for k, v in kw.items() if k in ("venue", "market")}), ["BTC"], ["4h"], PROTO)

    def test_identical_series_are_exact(self):
        rows = candle_dicts()
        t = self.run_a(rows, copy.deepcopy(rows))
        self.assertEqual(dict(t.counts["market_data"]), {"EXACT_MATCH": 30})
        self.assertEqual(t.findings, [])

    def test_price_count_and_timestamp_differences_are_caught_exactly(self):
        rows = candle_dicts()
        for kw, cls in ((dict(c=rows[3]["c"] + 0.01), "MARKET_DATA_MISMATCH"), (dict(n=rows[3]["n"] + 1), "MARKET_DATA_MISMATCH"), (dict(close_ms=rows[3]["close_ms"] - 1), "TIMESTAMP_MISMATCH"),
                        (dict(o=rows[3]["o"] * (1 + 1e-12)), "MARKET_DATA_MISMATCH")):
            t = self.run_a(rows, modified(rows, 3, **kw))
            self.assertEqual(t.counts["market_data"][cls], 1, kw)
            f = t.findings[0]
            self.assertEqual((f["stage"], f["earliest_divergent_stage"]), ("market_data", "market_data"))
            self.assertIsNotNone(f["evidence"]["differences"])

    def test_volume_noise_is_within_tolerance_but_real_differences_are_not(self):
        rows = candle_dicts()
        t = self.run_a(rows, modified(rows, 2, v=rows[2]["v"] * (1 + 1e-12)))
        self.assertEqual(t.counts["market_data"]["WITHIN_DECLARED_TOLERANCE"], 1)
        self.assertEqual(t.findings, [], "a tolerance match is counted, not reported as a finding")
        t = self.run_a(rows, modified(rows, 2, v=rows[2]["v"] * 1.001))
        self.assertEqual(t.counts["market_data"]["MARKET_DATA_MISMATCH"], 1)

    def test_a_different_venue_or_market_type_is_never_numerically_compared(self):
        rows = candle_dicts()
        other = modified(rows, 0, c=rows[0]["c"] * 2)
        t = P.market_data_parity(Stub(rows, venue="HL"), Stub(other, venue="OTHER"), ["BTC"], ["4h"], PROTO)
        self.assertEqual(t.counts["market_data"]["SOURCE_MISMATCH"], 30)
        self.assertNotIn("MARKET_DATA_MISMATCH", t.counts["market_data"], "different markets are not 'wrong prices'")
        t = P.market_data_parity(Stub(rows, market="PERPETUAL"), Stub(rows, market="SPOT"), ["BTC"], ["4h"], PROTO)
        self.assertEqual(t.counts["market_data"]["SOURCE_MISMATCH"], 30, "spot and perpetual are never conflated")
        t = P.market_data_parity(Stub(rows, venue="UNRECORDED"), Stub(rows, venue="HL"), ["BTC"], ["4h"], PROTO)
        self.assertEqual(t.counts["market_data"]["EXACT_MATCH"], 30, "an unrecorded venue cannot be shown to differ")

    def test_one_sided_observations_are_insufficient_evidence_not_agreement(self):
        rows = candle_dicts()
        t = self.run_a(rows, rows[:20])
        self.assertEqual(t.counts["market_data"]["INSUFFICIENT_EVIDENCE"], 10)
        self.assertEqual(t.comparable("market_data"), 20, "only paired observations count")

    def test_a_late_historical_observation_is_reported_as_delay_not_as_wrong_data(self):
        rows = candle_dicts()
        late = modified(rows, 5, first_seen_ms=rows[5]["close_ms"] + 1 + PROTO["availability"]["candle_available_delay_ms"] * 6)
        t = self.run_a(rows, late)
        self.assertEqual(t.counts["market_data"]["OBSERVATION_DELAY"], 1)

    def test_a_revision_is_reported_when_values_changed_between_versions(self):
        rows = candle_dicts()
        t = self.run_a(rows, modified(rows, 1, v=rows[1]["v"] * 2, revision=1))
        self.assertEqual(t.counts["market_data"]["REVISION_DIFFERENCE"], 1)

    def test_funding_and_marks_parity(self):
        class Feed:
            def __init__(self, rates, marks):
                self.r, self.m = rates, marks

            def rates(self, a, s=None, e=None, asof_ms=None):
                return iter([dict(asset=a, hour=h, rate=x) for h, x in self.r])

            def marks(self, a, s=None, e=None, asof_ms=None):
                return iter([dict(asset=a, t=t, mark=m, oracle=m) for t, m in self.m])
        ref = Feed([(1, 0.0001), (2, 0.0002), (3, 0.0003)], [(1, 100.0), (2, 100.0)])
        cand = Feed([(1, 0.0001), (2, 0.00021)], [(1, 100.0), (2, 100.00005)])
        t = P.market_data_parity(Stub([]), Stub([]), ["BTC"], ["4h"], PROTO, funding=(ref, cand), marks=(ref, cand))
        c = t.counts["market_data"]
        self.assertEqual((c["EXACT_MATCH"], c["MARKET_DATA_MISMATCH"], c["INSUFFICIENT_EVIDENCE"], c["WITHIN_DECLARED_TOLERANCE"]), (2, 1, 1, 1))


# ---- a small deterministic decision procedure standing in for the pipeline ---------------------------------------------------------------
STAGE_ORDER = ("INPUTS", "EDGE", "COST", "LEVERAGE")


def make_replay(min_edge=0.02, bias=0.0, leverage_cap=5):
    def replay(inputs):
        members = {m: min(1.0, max(0.0, p + bias)) for m, p in inputs["forecast"].items()}
        p = sum(members.values()) / len(members)
        edge = abs(p - 0.5)
        stages = [dict(stage="INPUTS", status="OK", data=dict(n=len(members))), dict(stage="EDGE", status="OK", data=dict(edge=edge, min_edge=min_edge)),
                  dict(stage="COST", status="OK", data=dict(cost=inputs["cost"])), dict(stage="LEVERAGE", status="OK", data=dict(cap=leverage_cap))]
        trade = edge >= min_edge and edge * 10 > inputs["cost"] * 10
        out = dict(forecast=members, stages=stages, decision=dict(action="TRADE" if trade else "NO_TRADE", no_trade_reason=None if trade else "EDGE_BELOW_MINIMUM"),
                   leverage=min(leverage_cap, 1 + int(edge * 100)) if trade else 0, margin_usd=500.0 if trade else None)
        if trade:
            out["execution"] = dict(entry_px=100.0 + p, net_pnl_usd=round(edge * 100, 6))
            out["portfolio"] = dict(equity=10000.0 + round(edge * 100, 6))
        return out
    return replay


VERS = dict(code="abc123", protocol_sha="p1", params_digest="d1", model_version="m1")


def case(i, p=0.58, cost=0.001, versions=None, inputs="auto", mutate=None):
    inp = dict(forecast={"price": p, "activity": p, "combined": p}, cost=cost)
    rec = make_replay()(inp)
    if mutate:
        mutate(rec)
    return P.RecordedCase(f"case-{i}", "BTC", f"D{i}", inp if inputs == "auto" else inputs, rec, dict(VERS, **(versions or {})))


class ModeB(unittest.TestCase):
    def run_b(self, cases, replay=None, versions=None):
        return P.recorded_input_parity(cases, replay or make_replay(), versions or VERS, STAGE_ORDER)

    def test_exact_reproduction_when_inputs_and_versions_match(self):
        t = self.run_b([case(i, p=0.5 + 0.01 * i) for i in range(1, 30)])
        self.assertEqual(t.findings, [])
        self.assertGreater(t.counts["decision"]["EXACT_MATCH"], 0)
        self.assertEqual(sum(v for c in t.counts.values() for k, v in c.items() if k not in ("EXACT_MATCH",)), 0)

    def test_a_changed_threshold_is_a_decision_mismatch_with_the_first_divergent_stage(self):
        t = self.run_b([case(1, p=0.54)], replay=make_replay(min_edge=0.05))
        classes = {f["classification"] for f in t.findings}
        self.assertIn("DECISION_MISMATCH", classes)
        f = next(f for f in t.findings if f["earliest_divergent_stage"] == "EDGE")
        self.assertEqual(f["affected_decision"], "D1")
        self.assertIn("EDGE", f["evidence"]["path"])

    def test_a_biased_member_is_a_prediction_mismatch_naming_the_model(self):
        replay = make_replay()

        def biased(inputs):
            out = replay(inputs)
            out["forecast"]["activity"] += 0.01
            return out
        t = self.run_b([case(1)], replay=biased)
        f = next(f for f in t.findings if f["classification"] == "PREDICTION_MISMATCH")
        self.assertEqual((f["affected_model"], f["stage"]), ("activity", "forecast"))
        self.assertAlmostEqual(f["abs_diff"], 0.01)

    def test_leverage_execution_portfolio_and_reason_mismatches_have_their_own_classes(self):
        c = case(1, p=0.6)
        t = self.run_b([c], replay=make_replay(leverage_cap=2))
        self.assertIn("LEVERAGE_MISMATCH", {f["classification"] for f in t.findings})
        e = case(2, p=0.6, mutate=lambda r: r["execution"].update(entry_px=1.0))
        self.assertIn("EXECUTION_MISMATCH", {f["classification"] for f in self.run_b([e]).findings})
        p = case(3, p=0.6, mutate=lambda r: r["portfolio"].update(equity=1.0))
        self.assertIn("PORTFOLIO_MISMATCH", {f["classification"] for f in self.run_b([p]).findings})
        r = case(4, p=0.5, mutate=lambda r: r["decision"].update(no_trade_reason="SOMETHING_ELSE"))
        self.assertEqual({f["classification"] for f in self.run_b([r]).findings}, {"REJECTION_REASON_MISMATCH"})

    def test_missing_inputs_or_versions_are_unverifiable_and_never_replayed_with_current_state(self):
        calls = []
        replay = make_replay()

        def spy(inputs):
            calls.append(1)
            return replay(inputs)
        cases = [case(1, inputs=None), case(2, versions=dict(params_digest=None)), case(3, versions=dict(code="old")), case(4, versions=dict(model_version="m0")), case(5)]
        t = self.run_b(cases, replay=spy)
        c = t.counts["decision"]
        self.assertEqual((c["UNVERIFIABLE"], c["MODEL_VERSION_MISMATCH"]), (2, 2))
        self.assertEqual(len(calls), 1, "only the one verifiable case was replayed; current weights were never substituted")
        self.assertEqual(t.comparable("decision"), 3, "two model-version mismatches are findings; one verified decision, none of the unverifiable ones")
        self.assertTrue(all(f["suspected_cause"] for f in t.findings))

    def test_an_irreproducible_portfolio_state_is_an_initial_state_mismatch(self):
        c = case(1, mutate=lambda r: r.update(initial_state_complete=False))
        t = self.run_b([c])
        self.assertEqual(t.counts["decision"]["INITIAL_STATE_MISMATCH"], 1)


class ModeC(unittest.TestCase):
    def test_attribution_separates_replay_defects_from_historical_data_limits(self):
        good, defect, limited, unreconstructable = case(1, p=0.58), case(2, p=0.6), case(3, p=0.62), case(4, p=0.57)
        defect.recorded["decision"]["action"] = "NO_TRADE"                    # the recording disagrees with a faithful replay of its own inputs
        replay = make_replay()

        def source_fn(c):
            if c.decision_id == "D4":
                return None
            out = replay(c.inputs)
            if c.decision_id == "D3":
                out = replay(dict(c.inputs, forecast={k: v - 0.02 for k, v in c.inputs["forecast"].items()}))
            return out
        t, attr = P.source_replay_fidelity([good, defect, limited, unreconstructable], replay, source_fn, VERS, STAGE_ORDER)
        self.assertEqual(attr, {"EXACT": 1, "REPLAY_IMPLEMENTATION_DEFECT": 1, "HISTORICAL_DATA_LIMITATION": 1, "SOURCES_CANNOT_RECONSTRUCT_INPUTS": 1})
        causes = {f["suspected_cause"].split(":")[0] for f in t.findings if f["suspected_cause"]}
        self.assertIn("REPLAY_IMPLEMENTATION_DEFECT", causes)
        self.assertIn("HISTORICAL_DATA_LIMITATION", causes)


class Gates(unittest.TestCase):
    def tally(self, **stages):
        t = P.Tally()
        for stage, spec in stages.items():
            for cls, n in spec.items():
                for i in range(n):
                    t.add(stage, cls, P.finding(stage, cls, f"{stage}-{cls}-{i}") if cls not in ("EXACT_MATCH", "WITHIN_DECLARED_TOLERANCE") else None)
        return t

    def test_candle_parity_alone_never_grants_execution_or_decision_eligibility(self):
        g = P.gates(self.tally(market_data={"EXACT_MATCH": 500}), PROTO)
        self.assertEqual(g["MARKET_DATA_RESEARCH"]["status"], "ELIGIBLE")
        for name in ("MODEL_FORECASTING_RESEARCH", "DECISION_RESEARCH", "LEVERAGE_RESEARCH", "EXECUTION_RESEARCH", "PORTFOLIO_PERFORMANCE_RESEARCH", "AUTONOMOUS_CORRECTION_RESEARCH"):
            self.assertEqual(g[name]["status"], "NOT_ELIGIBLE", name)

    def test_full_agreement_everywhere_makes_every_capability_eligible(self):
        g = P.gates(self.tally(**{s: {"EXACT_MATCH": 25} for s in P.STAGES}), PROTO)
        self.assertTrue(all(v["status"] == "ELIGIBLE" for v in g.values()), g)

    def test_a_critical_mismatch_quarantines_every_capability_that_depends_on_its_stage(self):
        stages = {s: {"EXACT_MATCH": 40} for s in P.STAGES}
        stages["execution"] = {"EXACT_MATCH": 39, "EXECUTION_MISMATCH": 1}
        g = P.gates(self.tally(**stages), PROTO)
        for name in ("EXECUTION_RESEARCH", "PORTFOLIO_PERFORMANCE_RESEARCH", "AUTONOMOUS_CORRECTION_RESEARCH"):
            self.assertEqual(g[name]["status"], "QUARANTINED", name)
        self.assertEqual(g["MARKET_DATA_RESEARCH"]["status"], "ELIGIBLE")
        self.assertEqual(g["MODEL_FORECASTING_RESEARCH"]["status"], "ELIGIBLE")
        self.assertEqual(g["DECISION_RESEARCH"]["status"], "ELIGIBLE", "decision research does not depend on execution parity")

    def test_unverifiable_and_insufficient_observations_do_not_count_as_agreement(self):
        g = P.gates(self.tally(market_data={"EXACT_MATCH": 5, "INSUFFICIENT_EVIDENCE": 500}, forecast={"UNVERIFIABLE": 300}), PROTO)
        self.assertEqual(g["MARKET_DATA_RESEARCH"]["status"], "NOT_ELIGIBLE")
        self.assertEqual(g["MODEL_FORECASTING_RESEARCH"]["comparable"], {"market_data": 5, "forecast": 0})

    def test_a_non_critical_mismatch_blocks_nothing_by_itself(self):
        g = P.gates(self.tally(market_data={"EXACT_MATCH": 60, "OBSERVATION_DELAY": 3, "REVISION_DIFFERENCE": 2}), PROTO)
        self.assertEqual(g["MARKET_DATA_RESEARCH"]["status"], "ELIGIBLE")


class Recording(unittest.TestCase):
    def db(self):
        return DB.migrate(DB.open_db(Path(tempfile.mkdtemp()) / "r.db"), T0)

    def test_run_records_findings_gates_and_has_no_aggregate_score(self):
        db = self.db()
        t = P.recorded_input_parity([case(i, p=0.5 + 0.005 * i) for i in range(1, 25)] + [case(99, p=0.6)], make_replay(min_edge=0.05), VERS, STAGE_ORDER)
        run_id, g = P.record_run(db, "B", t, SHA, PROTO, T0, T0, code_commit="abc123")
        again, _ = P.record_run(db, "B", t, SHA, PROTO, T0 + 1, T0, code_commit="abc123")
        self.assertEqual(run_id, again)
        self.assertEqual(db.execute("select count(*) from rp_parity_runs").fetchone()[0], 1)
        n = db.execute("select count(*) from rp_parity_findings").fetchone()[0]
        self.assertEqual(n, len(t.findings))
        self.assertGreater(n, 0)
        self.assertEqual(db.execute("select count(*) from rp_parity_gates").fetchone()[0], 7)
        import json
        s = json.loads(db.execute("select summary from rp_parity_runs").fetchone()[0])
        self.assertNotIn("score", " ".join(s.keys()))
        self.assertNotIn("percent", " ".join(s.keys()))
        self.assertEqual(s["protocol_sha"], SHA)
        f = db.execute("select * from rp_parity_findings where classification='DECISION_MISMATCH' limit 1").fetchone()
        self.assertIsNotNone(f["earliest_divergent_stage"])
        self.assertIsNotNone(f["affected_decision"])
        with self.assertRaises(Exception):
            db.execute("update rp_parity_gates set status='ELIGIBLE'")

    def test_recurring_patterns_and_degradation_after_a_software_change(self):
        db = self.db()
        good = P.recorded_input_parity([case(i, p=0.5 + 0.01 * i) for i in range(1, 30)], make_replay(), VERS, STAGE_ORDER)
        P.record_run(db, "B", good, SHA, PROTO, T0, T0, code_commit="v1")
        self.assertEqual(P.degradation(db, "B")["status"], "NO_BASELINE")
        bad = P.recorded_input_parity([case(i, p=0.5 + 0.01 * i) for i in range(1, 30)], make_replay(leverage_cap=2), VERS, STAGE_ORDER)
        P.record_run(db, "B", bad, SHA, PROTO, T0 + B, T0 + B, code_commit="v2")
        d = P.degradation(db, "B")
        self.assertEqual((d["status"], d["code_changed"], d["code_before"], d["code_after"]), ("DEGRADED", True, "v1", "v2"))
        self.assertGreater(d["critical_after"], d["critical_before"])
        pat = P.recurring_patterns(db)
        self.assertTrue(any(x["classification"] == "LEVERAGE_MISMATCH" and x["n"] >= 3 for x in pat), pat)


class Independence(unittest.TestCase):
    def test_the_parity_module_does_not_import_the_engines_it_judges(self):
        src = (Path(__file__).resolve().parents[1] / "replaylab" / "parity.py").read_text()
        imports = set(re.findall(r"^\s*(?:from|import)\s+\.?\s*([a-zA-Z_\.]+)", src, re.M))
        for forbidden in ("runner", "learning", "improvement", "portfolios", "knowledge", "holdout", "publish", "members", "backends"):
            self.assertFalse(any(forbidden in i for i in imports), forbidden)

    def test_gate_thresholds_come_from_the_frozen_protocol_only(self):
        weak = copy.deepcopy(PROTO)
        weak["parity"]["min_comparisons_for_eligibility"] = 1
        t = Gates().tally(market_data={"EXACT_MATCH": 3})
        self.assertEqual(P.gates(t, weak)["MARKET_DATA_RESEARCH"]["status"], "ELIGIBLE")
        self.assertEqual(P.gates(t, PROTO)["MARKET_DATA_RESEARCH"]["status"], "NOT_ELIGIBLE")
        self.assertIsNotNone(SHA)
        self.assertTrue(PROTO["parity"]["min_comparisons_for_eligibility"] >= 20, "a change is a new protocol version with a new sha, visible in every recorded run")


if __name__ == "__main__":
    unittest.main()
