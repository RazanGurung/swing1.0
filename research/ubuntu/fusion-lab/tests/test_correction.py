"""Correction integration: causal decision-path analysis, universe screening, proposal contract, transferability, idempotent consumption and learning v2.

Decisions are produced by the real pipeline (`P.decide`). Where a test needs a decision the pipeline does not naturally produce (a positive-expectation edge shortfall)
the stored stage data of a real record is edited before it is recorded, and the test says so."""
import json
import unittest
from pathlib import Path

import common as C
import analysis as AN
import correction as CR
import database as D
import pipeline as P
from common import WorldCase, engine, rows
from test_pipeline import ctx as pctx

NOW = 1_000_000_000_000
CENTRAL_PROPOSAL = "C-76d7e23f35626886"            # the production proposal's identifier (sanitised content below)


def proposal(pid=CENTRAL_PROPOSAL, changes="default", **over):
    doc = dict(inbox_version=1, proposal_id=pid, created_ms=NOW - 3_600_000, target_engine="fusion", family="threshold", changes={"min_edge": [0.02, 0.015]} if changes == "default" else changes,
               within_authorised_bounds=True, status="OPEN", max_leverage=20,
               question=dict(kind="OVER_CONSERVATISM", recurring_pattern=dict(key="conservatism|CENTRAL", independent=26), proposed_explanation="rejected opportunities were profitable"))
    doc.update(over)
    return doc


def record(eng, slot, p, edit=None, asset="BTC"):
    c = pctx(p, asset=asset)
    c.update(slot=slot, target_ms=(slot + 2) * C.B, now=(slot + 1) * C.B + 900_000, issued_ms=(slot + 1) * C.B + 600_000)
    rec = P.decide(c, "primary@1", eng.params("primary@1"), eng.proto, eng.meta("primary_portfolio_id"))
    if edit:
        edit(rec)
    with D.tx(eng.db):
        eng.record(rec, NOW)
    return rec["decision_id"]


def positive_ev_shortfall(edge, ev_unit=0.0004):
    """Synthetic: a decision whose only blocker is the minimum-edge condition (positive expectation)."""
    def edit(rec):
        for s in rec["stages"]:
            if s["stage"] == "NO_TRADE_ASSESSMENT":
                s["data"].update(edge=edge, ev_unit=ev_unit)
        rec["no_trade_reason"] = "EDGE_BELOW_MINIMUM"
    return edit


class DecisionPath(WorldCase):
    """Finding G: why did Fusion reject opportunities, and would the proposed change have mattered?"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)

    def d(self, p=0.52, **kw):
        c = pctx(p, **kw)
        rec = P.decide(c, "primary@1", self.eng.params("primary@1"), self.eng.proto, "fusion-primary")
        return dict(rec, stages=json.dumps(rec["stages"]))

    def test_production_shape_edge_cleared_but_expectation_still_negative(self):
        # edge 0.019 < 0.02 and ev_unit < 0: the proposed min_edge 0.020 -> 0.015 clears one blocker, not the other
        r = CR.decision_path(self.d(0.52), {"min_edge": [0.02, 0.015]}, self.eng.proto)
        self.assertEqual(r["classification"], CR.PARTIAL)
        self.assertIsNone(r["effect"])
        self.assertIn("non-positive", r["explanation"])
        names = {c["name"]: c["passes"] for c in r["after"]}
        self.assertTrue(names["EDGE_AT_LEAST_MINIMUM"])
        self.assertFalse(names["EXPECTED_VALUE_POSITIVE"])

    def test_threshold_change_cannot_affect_a_decision_that_failed_on_expectation_alone(self):
        r = CR.decision_path(self.d(0.55), {"min_edge": [0.02, 0.015]}, self.eng.proto)
        self.assertEqual(r["classification"], CR.NO_EFFECT)

    def test_edge_only_shortfall_is_a_confirmed_stop_removal_with_downstream_unknown(self):
        d = self.d(0.52)
        by = json.loads(d["stages"])
        for s in by:
            if s["stage"] == "NO_TRADE_ASSESSMENT":
                s["data"].update(edge=0.017, ev_unit=0.0004)
        d.update(stages=json.dumps(by), no_trade_reason="EDGE_BELOW_MINIMUM")
        r = CR.decision_path(d, {"min_edge": [0.02, 0.015]}, self.eng.proto)
        self.assertEqual(r["classification"], CR.UNKNOWN_DOWNSTREAM, "risk, capital and leverage were never evaluated, so the effect is not claimed as confirmed")
        self.assertEqual(r["effect"], CR.ADDS)

    def test_parameter_of_an_unreached_stage_has_no_effect(self):
        r = CR.decision_path(self.d(0.51), {"risk_aversion": [1.0, 0.9]}, self.eng.proto)
        self.assertEqual(r["classification"], CR.NO_EFFECT)
        self.assertIn("never reached", r["explanation"])

    def test_missing_stage_inputs_are_reported_never_guessed(self):
        d = self.d(0.52)
        by = json.loads(d["stages"])
        for s in by:
            if s["stage"] == "NO_TRADE_ASSESSMENT":
                s["data"] = {}
        d["stages"] = json.dumps(by)
        r = CR.decision_path(d, {"min_edge": [0.02, 0.015]}, self.eng.proto)
        self.assertEqual(r["classification"], CR.INSUFFICIENT)

    def test_a_tighter_threshold_removes_exposure_from_an_executed_trade(self):
        d = self.d(0.9)
        self.assertEqual(d["action"], "TRADE")
        edge = json.loads(d["stages"])
        asm = [s for s in edge if s["stage"] == "NO_TRADE_ASSESSMENT"][0]["data"]
        r = CR.decision_path(d, {"min_edge": [0.02, 0.06]}, self.eng.proto)
        self.assertEqual(r["effect"], CR.REMOVES if asm["edge"] < 0.06 else None)


class ProductionShaped(WorldCase):
    """Sanitised equivalents of the audited production findings (Finding G): three missed opportunities that stopped on EDGE_DOES_NOT_COVER_COSTS with the edge between the
    old and the proposed minimum, and one rejection for insufficient market evidence. Original outcomes are never rewritten; only what a change WOULD have done is computed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)

    def shaped(self, edge, ev_unit):
        def edit(rec):
            for s in rec["stages"]:
                if s["stage"] == "NO_TRADE_ASSESSMENT":
                    s["data"].update(edge=edge, ev_unit=ev_unit)
            rec["no_trade_reason"] = "EDGE_DOES_NOT_COVER_COSTS"
        return edit

    def test_the_three_missed_opportunities_are_partial_and_the_insufficient_data_rejection_is_unaffected(self):
        cases = [("BTC", 0.015508, -0.001014), ("ETH", 0.017369, -0.000954), ("BTC", 0.018704, -0.000970)]
        proto = self.eng.proto
        ids = []
        for i, (asset, edge, ev) in enumerate(cases):
            ids.append(record(self.eng, 500 + i, 0.52, edit=self.shaped(edge, ev), asset=asset))
        for did in ids:
            d = rows(self.eng, "select * from fusion_decisions where decision_id=?", did)[0]
            r = CR.decision_path(d, {"min_edge": [0.02, 0.015]}, proto)
            self.assertEqual(r["classification"], CR.PARTIAL, did)
            self.assertIn("non-positive", r["explanation"])
        # the audited insufficient-liquidity style rejection stops long before any threshold is read
        c = pctx(0.55, market=dict(sigma_1h=0.003, mark=60000.0, maximum=40, funding_rate=0.00001, bid=None, ask=None, samples=0, reason="NO_BOOK"))
        c.update(slot=600, target_ms=602 * C.B, now=601 * C.B + 900_000, issued_ms=601 * C.B + 600_000)
        rec = P.decide(c, "primary@1", self.eng.params("primary@1"), proto, "fusion-primary")
        self.assertEqual(rec["action"], "NO_TRADE")
        d = dict(rec, stages=json.dumps(rec["stages"]))
        r = CR.decision_path(d, {"min_edge": [0.02, 0.015]}, proto)
        self.assertEqual(r["classification"], CR.NO_EFFECT, rec["no_trade_reason"])

    def test_the_whole_universe_screen_rejects_the_proposal_without_inventing_a_gain(self):
        for i, (asset, edge, ev) in enumerate([("BTC", 0.015508, -0.001014), ("ETH", 0.017369, -0.000954), ("BTC", 0.018704, -0.000970)]):
            record(self.eng, 700 + i, 0.52, edit=self.shaped(edge, ev), asset=asset)
        with D.tx(self.eng.db):
            u = CR.universe(self.eng, {"min_edge": [0.02, 0.015]}, NOW)
        self.assertEqual(u["verdict"], "INEFFECTIVE")
        self.assertEqual(u["gain_usd_from_settled_evidence"], 0.0)
        self.assertEqual(u["adds_confirmed_settled"], 0)
        self.assertIn("not applied by this screen", u["portfolio_realism"])


class Contract(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)

    def ok(self, **over):
        return CR.normalise(proposal(**over), self.eng.proto, NOW)

    def test_a_valid_proposal_normalises_and_keeps_its_source_engine(self):
        canon, errs = self.ok()
        self.assertEqual(errs, [])
        self.assertEqual(canon["source_engine"], "CENTRAL")
        self.assertEqual(canon["changes"], {"min_edge": [0.02, 0.015]})
        self.assertEqual(canon["independent_opportunities"], 26)

    def test_invalid_contracts_are_refused_with_reasons(self):
        cases = [dict(proposal_id="C-xyz"), dict(target_engine="central"), dict(max_leverage=25), dict(inbox_version=9), dict(changes={"min_edge": [0.02, 0.0001]}),
                 dict(changes={"min_edge": [0.02, 0.05]}), dict(changes={"max_leverage": [20, 25]}), dict(changes={}), dict(changes={"min_edge": ["a", "b"]})]
        for over in cases:
            canon, errs = self.ok(**over)
            self.assertIsNone(canon, over)
            self.assertTrue(errs, over)

    def test_the_leverage_ceiling_cannot_be_proposed_away(self):
        _, errs = self.ok(max_leverage=21)
        self.assertTrue(any("20" in e for e in errs))

    def test_non_objects_are_refused(self):
        self.assertEqual(CR.normalise([1, 2], self.eng.proto, NOW)[0], None)


class Consumption(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)
        cls.eng.paths.inbox_dir = Path(cls.tmp) / "inbox"
        cls.eng.paths.inbox_dir.mkdir()
        for i in range(6):                                   # the production shape: edge shortfall AND negative expectation
            record(cls.eng, 100 + i, 0.52, asset="BTC" if i % 2 == 0 else "ETH")

    def put(self, doc):
        (self.eng.paths.inbox_dir / f"{doc['proposal_id']}.json").write_text(json.dumps(doc), encoding="utf-8")

    def states(self, pid):
        return [r["state"] for r in rows(self.eng, "select state from fusion_proposal_events where proposal_id=? order by event_id", pid)]

    def test_aa_production_proposal_is_reviewed_not_auto_accepted_and_changes_nothing_active(self):
        before = self.eng.params("primary@1")
        self.put(proposal())
        with D.tx(self.eng.db):
            out = CR.consume(self.eng, NOW)
        self.assertEqual(out["new"], 1)
        st = self.states(CENTRAL_PROPOSAL)
        self.assertEqual(st[:2], ["DISCOVERED", "UNDER_REVIEW"])
        self.assertEqual(st[-1], "REJECTED_WITH_REASON", "the change would not alter any recorded Fusion decision, because expected value is negative")
        reason = rows(self.eng, "select reason from fusion_proposal_events where proposal_id=? and state='REJECTED_WITH_REASON'", CENTRAL_PROPOSAL)[0]["reason"]
        self.assertIn("would not alter any", reason)
        self.assertEqual(self.eng.params("primary@1"), before, "the active threshold is untouched")
        self.assertEqual(rows(self.eng, "select count(*) n from fusion_candidates")[0]["n"], 0)

    def test_ab_consumption_is_idempotent(self):
        self.put(proposal())
        with D.tx(self.eng.db):
            CR.consume(self.eng, NOW)
            n1 = rows(self.eng, "select count(*) n from fusion_proposal_events")[0]["n"]
            again = CR.consume(self.eng, NOW + 10)
            n2 = rows(self.eng, "select count(*) n from fusion_proposal_events")[0]["n"]
        self.assertEqual(n1, n2)
        self.assertEqual(again["new"], 0)

    def test_ac_decision_effects_are_recorded_per_decision(self):
        self.put(proposal())
        with D.tx(self.eng.db):
            CR.consume(self.eng, NOW)
        cls = {r["classification"] for r in rows(self.eng, "select classification from fusion_decision_effects")}
        self.assertEqual(cls, {CR.PARTIAL})

    def test_ad_invalid_documents_are_rejected_with_a_recorded_reason(self):
        bad = proposal(pid="C-aaaaaaaaaaaaaaaa", max_leverage=50)
        self.put(bad)
        with D.tx(self.eng.db):
            out = CR.consume(self.eng, NOW)
        self.assertEqual(out["rejected"], 1)
        self.assertEqual(self.states("C-aaaaaaaaaaaaaaaa")[-1], "REJECTED_WITH_REASON")

    def test_ae_stale_parent_is_incompatible(self):
        self.put(proposal(pid="C-bbbbbbbbbbbbbbbb", changes={"min_edge": [0.025, 0.02]}))
        with D.tx(self.eng.db):
            CR.consume(self.eng, NOW)
        self.assertEqual(self.states("C-bbbbbbbbbbbbbbbb")[-1], "INCOMPATIBLE")

    def test_af_expired_proposal_is_not_started(self):
        self.put(proposal(pid="C-cccccccccccccccc", created_ms=NOW - 90 * 86_400_000))
        with D.tx(self.eng.db):
            CR.consume(self.eng, NOW)
        self.assertEqual(self.states("C-cccccccccccccccc")[-1], "EXPIRED")


class AcceptedProposal(WorldCase):
    """A proposal that does alter Fusion's own decisions becomes a bounded challenger and can never self-promote."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)
        cls.eng.paths.inbox_dir = Path(cls.tmp) / "inbox"
        cls.eng.paths.inbox_dir.mkdir()
        for i in range(6):
            record(cls.eng, 200 + i, 0.52, edit=positive_ev_shortfall(0.017))      # synthetic: a threshold-constrained shortfall

    def test_accepted_proposal_becomes_a_challenger_with_proposal_origin(self):
        pid = "C-dddddddddddddddd"
        (self.eng.paths.inbox_dir / f"{pid}.json").write_text(json.dumps(proposal(pid=pid, source_engine="FUSION")), encoding="utf-8")
        with D.tx(self.eng.db):
            CR.consume(self.eng, NOW)
        st = [r["state"] for r in rows(self.eng, "select state from fusion_proposal_events where proposal_id=? order by event_id", pid)]
        self.assertIn("ACCEPTED_FOR_EXPERIMENT", st)
        before = self.eng.params("primary@1")
        with D.tx(self.eng.db):
            acts = AN.lifecycle(self.eng, NOW + 1)
        self.assertEqual(self.eng.params("primary@1"), before)
        origin = rows(self.eng, "select * from fusion_candidate_origin where proposal_id=?", pid)
        self.assertEqual(len(origin), 1)
        self.assertEqual(origin[0]["origin"], "PROPOSAL")
        cand = rows(self.eng, "select * from fusion_candidates where candidate_id=?", origin[0]["candidate_id"])[0]
        self.assertEqual(json.loads(cand["mutation"]), {"min_edge": [0.02, 0.015]})
        self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-primary")
        with D.tx(self.eng.db):
            AN.lifecycle(self.eng, NOW + 2)                                    # restart: nothing is created twice
        self.assertEqual(rows(self.eng, "select count(*) n from fusion_candidate_origin where proposal_id=?", pid)[0]["n"], 1)

    def test_proposal_derived_challenger_never_self_promotes(self):
        import evaluator as EV
        origin = rows(self.eng, "select * from fusion_candidate_origin where origin='PROPOSAL'")
        if not origin:
            self.skipTest("candidate not created in this ordering")
        cid = origin[0]["candidate_id"]
        pf = "fusion-challenger-" + cid.split("-")[1]
        if not rows(self.eng, "select 1 from fusion_portfolios where portfolio_id=?", pf):
            self.skipTest("the candidate was rejected at the historical screen")
        orig = EV.latest_reports
        try:
            EV.latest_reports = lambda p: {("MATCHED_SINCE_START", pf, "fusion-primary"): dict(at_ms=NOW, conclusion="VALIDATED_IMPROVEMENT",
                                                                                                body=dict(matched=500, prospective_weeks=30.0, mean_difference=5.0, interval=[1.0, 9.0]))}
            with D.tx(self.eng.db):
                AN.lifecycle(self.eng, NOW + 5)
        finally:
            EV.latest_reports = orig
        self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-primary")
        self.assertEqual(rows(self.eng, "select status from fusion_candidates where candidate_id=?", cid)[0]["status"], "PROMOTION_ELIGIBLE")


class LearningV2(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.eng.set_meta("epoch_ms", 0)

    def test_negative_ev_abstentions_are_separated_from_threshold_constrained_ones(self):
        ids = [record(self.eng, 300 + i, 0.52) for i in range(6)]
        with D.tx(self.eng.db):
            for did in ids:
                self.eng.db.execute("insert into fusion_counterfactuals(decision_id,kind,leverage,net_pnl_usd,evidence,at_ms,body) values(?,?,?,?,?,?,?)",
                                    (did, "NO_TRADE_ALT", 5, 12.0, "POSITION_SPECIFIC_SIMULATION", NOW, "{}"))
        with D.tx(self.eng.db):
            n = CR.mistakes_v2(self.eng, NOW)
        self.assertEqual(n, 6)
        cats = {r["category"] for r in rows(self.eng, "select category from fusion_mistakes_v2")}
        self.assertEqual(cats, {"MISSED_NEGATIVE_EV"}, "the stored expectation was negative, so the abstention was correct ex ante")
        pats = CR.patterns_v2(self.eng)
        self.assertTrue(pats and pats[0]["category"] == "MISSED_NEGATIVE_EV")
        self.assertEqual(CR.route(pats[0])["route"], "PRESERVE_ABSTENTION")
        with D.tx(self.eng.db):
            self.assertEqual(CR.mistakes_v2(self.eng, NOW + 1), 0, "idempotent")

    def test_v1_review_is_untouched(self):
        self.assertEqual(rows(self.eng, "select count(*) n from fusion_mistakes where category='OPPORTUNITY'")[0]["n"], 0, "v2 writes only to its own versioned table")


class Migration(WorldCase):
    def test_m002_tables_are_append_only(self):
        eng = engine(self.tmp, NOW)
        with D.tx(eng.db):
            CR.event(eng.db, NOW, "C-eeeeeeeeeeeeeeee", "DISCOVERED")
        with self.assertRaises(Exception):
            with D.tx(eng.db):
                eng.db.execute("update fusion_proposal_events set state='X'")
        with self.assertRaises(Exception):
            with D.tx(eng.db):
                eng.db.execute("delete from fusion_proposal_events")

    def test_policy_never_raises_the_ceiling(self):
        pol = CR.load_policy()
        self.assertNotIn("max_leverage", json.dumps(pol).replace("a proposal may never", ""))
        self.assertEqual(CR.MAX_LEVERAGE, 20)


def hurdle_shortfall(score=0.42, hurdle=0.5):
    """Synthetic: a decision stopped by the score hurdle after leverage selection ran, so the downstream stages ARE evaluated (classification CONFIRMED)."""
    def edit(rec):
        for s in rec["stages"]:
            if s["stage"] == "LEVERAGE_SELECTION":
                s["status"] = "OK"
                s["data"] = dict(best=dict(score_usd=score, leverage=3), hurdle=hurdle)
        rec["no_trade_reason"] = "SCORE_BELOW_HURDLE"
    return edit


def add_counterfactual(eng, did, pnl, evidence, flags=(), approximate=False, kind="NO_TRADE_ALT"):
    with D.tx(eng.db):
        eng.db.execute("insert into fusion_counterfactuals(decision_id,kind,leverage,net_pnl_usd,evidence,at_ms,body) values(?,?,?,?,?,?,?)",
                       (did, kind, 1, pnl, evidence, NOW, json.dumps(dict(flags=list(flags), approximate=approximate))))


class EvidenceGate(WorldCase):
    """Audit of 7f340b7: a counterfactual with incomplete market evidence and unknown downstream constraints was counted as confirmed settled evidence.
    Profit and loss follow identical rules; incomplete evidence is kept as diagnostics with reasons, never confirmed and never dropped."""

    def fresh(self, name):
        """Every test gets its own database so decisions recorded by one test never change another's counts."""
        eng = engine(self.tmp / name, NOW)
        eng.set_meta("epoch_ms", 0)
        return eng

    def test_the_gate_is_sign_blind_and_names_every_reason(self):
        for pnl in (10.0, -10.0, 0.0):
            ok, why = CR.evidence_gate(pnl, "POSITION_SPECIFIC_SIMULATION", [])
            self.assertEqual((ok, why), (True, []), pnl)
            ok, why = CR.evidence_gate(pnl, "INCOMPLETE_EVIDENCE", ["PATH_COVERAGE_GAP"])
            self.assertFalse(ok)
            self.assertEqual(why, ["EVIDENCE_CLASS_INCOMPLETE_EVIDENCE", "FLAG_PATH_COVERAGE_GAP"], pnl)
        for flag in ("PATH_COVERAGE_GAP", "ENTRY_QUOTE_UNAVAILABLE", "STALE_SETTLEMENT_QUOTE", "MISSING_FUNDING", "AMBIGUOUS_STOP_TARGET_ORDER", "MULTI_TRANCHE_LIQUIDATION_BOUNDED",
                     "ENTRY_PENDING", "UNVERIFIED_MARGIN"):
            self.assertFalse(CR.evidence_gate(5.0, "POSITION_SPECIFIC_SIMULATION", [flag])[0], flag)
        for ev in ("SCALED_MARGIN_ESTIMATE", "CONSERVATIVE_BOUNDED_ESTIMATE", "INCOMPLETE_EVIDENCE", "UNRESOLVED", "SIMULATED_SETTLED", None):
            self.assertFalse(CR.evidence_gate(5.0, ev, [])[0], ev)
        self.assertFalse(CR.evidence_gate(None, "POSITION_SPECIFIC_SIMULATION", [])[0])
        self.assertFalse(CR.evidence_gate(float("nan"), "POSITION_SPECIFIC_SIMULATION", [])[0])
        self.assertFalse(CR.evidence_gate(5.0, "POSITION_SPECIFIC_SIMULATION", [], approximate=True)[0])
        self.assertTrue(CR.evidence_gate(5.0, "POSITION_SPECIFIC_SIMULATION", ["EXIT_TOP_OF_BOOK_ONLY"])[0], "a disclosed depth limitation is not missing evidence")

    def test_the_confirmable_classes_track_the_simulator(self):
        import importlib.util
        path = Path(__file__).resolve().parents[2] / "execution-lab" / "simulation" / "evidence.py"
        if not path.exists():
            self.skipTest("execution-lab is not beside this release")
        spec = importlib.util.spec_from_file_location("exec_evidence_for_gate", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(CR.CONFIRMABLE_EVIDENCE - {"CONFIRMED_SIMULATION"}, set(mod.CONFIRMABLE))

    def test_the_audited_case_is_diagnostic_only_for_both_signs(self):
        """Codex audit_screen.py scenario, reproduced against the real engine schema: incomplete path, downstream unknown."""
        eng = self.fresh("audited")
        for i, pnl in enumerate((10.0, -10.0)):
            did = record(eng, 800 + i, 0.52, edit=positive_ev_shortfall(0.018), asset="ETH")
            add_counterfactual(eng, did, pnl, "INCOMPLETE_EVIDENCE", ["PATH_COVERAGE_GAP"])
        with D.tx(eng.db):
            u = CR.universe(eng, {"min_edge": [0.02, 0.015]}, NOW, record=False)
        self.assertEqual(u["by_classification"].get(CR.UNKNOWN_DOWNSTREAM), 2)
        self.assertEqual(u["adds_confirmed_settled"], 0)
        self.assertEqual(u["gain_usd_from_settled_evidence"], 0.0)
        self.assertEqual(u["confirmed_effective_decisions"], 0)
        dg = u["diagnostic_only"]
        self.assertEqual(dg["adds_downstream_unknown"], 2)
        self.assertEqual(dg["gain_usd_not_confirmed"], 0.0, "+10 and -10 are both preserved, they cancel only in the diagnostic sum")
        self.assertEqual(dg["reasons"]["DOWNSTREAM_CONSTRAINT_UNKNOWN"], 2)
        self.assertEqual(dg["reasons"]["FLAG_PATH_COVERAGE_GAP"], 2)

    def test_complete_evidence_does_not_rescue_an_unknown_downstream(self):
        eng = self.fresh("rescue")
        did = record(eng, 810, 0.52, edit=positive_ev_shortfall(0.018))
        add_counterfactual(eng, did, 7.0, "POSITION_SPECIFIC_SIMULATION", [])
        with D.tx(eng.db):
            u = CR.universe(eng, {"min_edge": [0.02, 0.015]}, NOW, record=False)
        row = [r for r in u["examples"] if r["decision_id"] == did]
        self.assertEqual(u["adds_confirmed_settled"], 0, "complete simulation but risk, margin, exposure and execution were never evaluated for this decision")
        self.assertGreaterEqual(u["diagnostic_only"]["adds_downstream_unknown"], 1)
        self.assertTrue(row)

    def test_a_fully_evaluated_downstream_with_complete_evidence_is_confirmed_for_every_sign(self):
        eng = self.fresh("confirmed")
        for i, pnl in enumerate((6.0, -4.0)):
            did = record(eng, 820 + i, 0.52, edit=hurdle_shortfall(), asset="BTC")
            add_counterfactual(eng, did, pnl, "POSITION_SPECIFIC_SIMULATION", ["EXIT_TOP_OF_BOOK_ONLY"])
        with D.tx(eng.db):
            u = CR.universe(eng, {"hurdle_usd": [0.5, 0.375]}, NOW, record=False)
        confirmed = [e for e in u["examples"] if e["classification"] == CR.CONFIRMED]
        self.assertEqual(u["by_classification"].get(CR.CONFIRMED), 2, u["examples"])
        self.assertEqual(u["adds_confirmed_settled"], 2, "a loss counts exactly like a profit")
        self.assertAlmostEqual(u["gain_usd_from_settled_evidence"], 2.0)
        self.assertEqual(u["confirmed_effective_decisions"], 2)
        self.assertTrue(confirmed)

    def test_a_fully_evaluated_downstream_with_incomplete_evidence_is_diagnostic_for_every_sign(self):
        eng = self.fresh("incomplete")
        for i, (pnl, ev, fl) in enumerate(((9.0, "POSITION_SPECIFIC_SIMULATION", ["PATH_COVERAGE_GAP"]), (-9.0, "POSITION_SPECIFIC_SIMULATION", ["PATH_COVERAGE_GAP"]),
                                           (9.0, "SCALED_MARGIN_ESTIMATE", []), (-9.0, "INCOMPLETE_EVIDENCE", []), (9.0, "POSITION_SPECIFIC_SIMULATION", ["STALE_SETTLEMENT_QUOTE"]))):
            add_counterfactual(eng, record(eng, 830 + i, 0.52, edit=hurdle_shortfall(), asset="BTC"), pnl, ev, fl)
        with D.tx(eng.db):
            u = CR.universe(eng, {"hurdle_usd": [0.5, 0.375]}, NOW, record=False)
        self.assertEqual(u["adds_confirmed_settled"], 0)
        self.assertEqual(u["gain_usd_from_settled_evidence"], 0.0)
        self.assertEqual(u["diagnostic_only"]["adds_incomplete_evidence"], 5, "none of them is discarded")
        self.assertAlmostEqual(u["diagnostic_only"]["gain_usd_not_confirmed"], 9.0 - 9.0 + 9.0 - 9.0 + 9.0)
        self.assertEqual(u["diagnostic_only"]["reasons"]["FLAG_PATH_COVERAGE_GAP"], 2)
        self.assertEqual(u["diagnostic_only"]["reasons"]["EVIDENCE_CLASS_SCALED_MARGIN_ESTIMATE"], 1)
        self.assertEqual(u["diagnostic_only"]["reasons"]["FLAG_STALE_SETTLEMENT_QUOTE"], 1)

    def test_an_executed_result_with_incomplete_evidence_cannot_confirm_a_removal(self):
        """The removal branch uses the same gate. The decision path is forced to REMOVES/CONFIRMED so only the evidence of the executed result varies."""
        from unittest import mock
        for n, (ev, flags, pnl, expect_confirmed) in enumerate((("PROSPECTIVE_SHADOW_EXECUTION", None, 5.0, True), ("PROSPECTIVE_SHADOW_EXECUTION", None, -5.0, True),
                                                 ("INCOMPLETE_EVIDENCE", None, 5.0, False), ("PROSPECTIVE_SHADOW_EXECUTION", '["PATH_COVERAGE_GAP"]', -5.0, False))):
            eng = self.fresh("removal%d" % n)
            did = record(eng, 880, 0.52)
            with D.tx(eng.db):
                eng.db.execute("insert into fusion_positions(position_id,decision_id,portfolio_id,asset,side,leverage,margin_usd,entry_ms,horizon_ms,exit_policy,entry_plan,thesis,spec,opened_ms) "
                               "values('pos',?,'fusion-primary','BTC',1,2,500,1,2,'x','x','x','x',1)", (did,))
                eng.db.execute("insert into fusion_position_results(position_id,status,net_pnl_usd,liquidated,evidence,flags,settled_ms,body) values('pos','SETTLED',?,0,?,?,1,'{}')", (pnl, ev, flags))
            forced = dict(classification=CR.CONFIRMED, effect=CR.REMOVES, first_blocker=None, original=[], after=[], unreached_stages=[], explanation="forced")
            with mock.patch.object(CR, "decision_path", return_value=forced), D.tx(eng.db):
                u = CR.universe(eng, {"min_edge": [0.02, 0.015]}, NOW, record=False)
            self.assertEqual(u["removes"], 1)
            self.assertEqual(u["removes_confirmed"], 1 if expect_confirmed else 0, (ev, flags, pnl))
            self.assertAlmostEqual(u["gain_usd_from_settled_evidence"], -pnl if expect_confirmed else 0.0)
            self.assertEqual(u["diagnostic_only"]["removes_incomplete_evidence"], 0 if expect_confirmed else 1)

    def test_transfer_screening_does_not_count_unknown_downstream_decisions(self):
        eng = self.fresh("transfer")
        for i in range(6):
            record(eng, 850 + i, 0.52, edit=positive_ev_shortfall(0.018))
        canon, errs = CR.normalise(proposal(), eng.proto, NOW)
        self.assertEqual(errs, [])
        state, why, ev = CR.review(eng, canon, NOW)
        self.assertEqual(state, "INCOMPATIBLE", why)
        self.assertEqual(ev["effect"]["by_classification"].get(CR.UNKNOWN_DOWNSTREAM), 6)
        self.assertIn("never evaluated", why)
        self.assertEqual(ev["effect"]["confirmed_effective_decisions"], 0)

    def test_missed_opportunities_without_complete_evidence_are_kept_as_unconfirmed_diagnostics(self):
        eng = self.fresh("missed")
        ids = [record(eng, 870 + i, 0.52) for i in range(4)]
        for did, (pnl, ev, fl) in zip(ids, ((12.0, "POSITION_SPECIFIC_SIMULATION", []), (12.0, "POSITION_SPECIFIC_SIMULATION", ["PATH_COVERAGE_GAP"]),
                                            (12.0, "INCOMPLETE_EVIDENCE", []), (-12.0, "INCOMPLETE_EVIDENCE", ["PATH_COVERAGE_GAP"]))):
            add_counterfactual(eng, did, pnl, ev, fl)
        with D.tx(eng.db):
            CR.mistakes_v2(eng, NOW)
        got = {r["decision_id"]: r["category"] for r in rows(eng, "select decision_id,category from fusion_mistakes_v2")}
        self.assertEqual(got[ids[0]], "MISSED_NEGATIVE_EV", "complete evidence keeps its original classification")
        self.assertEqual({got[i] for i in ids[1:3]}, {"UNCONFIRMED_OPPORTUNITY"})
        self.assertNotIn(ids[3], got, "a loss avoided is below the opportunity threshold and was never a missed opportunity, with or without complete evidence")
        self.assertEqual(CR.route(dict(category="UNCONFIRMED_OPPORTUNITY"))["route"], "COMPLETE_EVIDENCE")


if __name__ == "__main__":
    unittest.main()
