"""Point-in-time experience retrieval, evidence packets built from real records, reasoning-model accountability and the open-question summary."""
import json
import tempfile
import unittest
from pathlib import Path

import brain_experience as BX
import brain_reflection as BR
import brain_skills as BS
import brain_synth as S
import common  # noqa: F401
import contract_runner as CRN
import reasoning_contract as RC
import reasoning_packet as RP
import reasoning_run as RR
from test_brain_reflection import mk_reject, mk_trade
from test_reasoning import GOOD, INSTALLED, Clock, cfg, packet

NOW = S.T0 + 10 ** 10
PRIMARY = "fusion-primary"
CAU = dict(regime="bearish_high", families="DISAGREE")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = S.open_world(Path(self.tmp.name) / "f.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def world(self, slots=150, seed=1, effects=None):
        S.populate(self.db, slots=slots, seed=seed, effects=effects)
        S.reflect_all(self.db, NOW)

    def decision(self, slot, asset="BTC"):
        return dict(self.db.execute("SELECT * FROM fusion_decisions WHERE portfolio_id=? AND slot=? AND asset=?", (PRIMARY, slot, asset)).fetchone())


class Retrieval(Base):
    def test_experience_contains_only_outcomes_known_at_decision_time(self):
        self.world()
        d = self.decision(80)
        feats = BR.decision_features(self.db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (d["decision_id"],)).fetchone())
        ex = BX.retrieve(self.db, PRIMARY, feats, d["decided_ms"], min_match=2, k=1000)
        known = {r[0]: r[1] for r in self.db.execute("""SELECT d.decision_id, x.settled_ms FROM fusion_decisions d JOIN fusion_positions p ON p.decision_id=d.decision_id
                                                          JOIN fusion_position_results x ON x.position_id=p.position_id WHERE d.portfolio_id=?""", (PRIMARY,))}
        self.assertTrue(ex["neighbours"])
        for n in ex["neighbours"]:
            self.assertLessEqual(n["known_ms"], d["decided_ms"])
            self.assertLessEqual(known[n["decision_id"]], d["decided_ms"])
        # nothing that settled after the decision is in the neighbourhood, and nothing eligible before it is missing
        eligible = {k for k, v in known.items() if v <= d["decided_ms"]}
        self.assertTrue({n["decision_id"] for n in ex["neighbours"]} <= eligible)
        self.assertEqual(ex["neighbourhood"]["n"], len(ex["neighbours"]))
        self.assertTrue(all(self.db.execute("SELECT slot FROM fusion_decisions WHERE decision_id=?", (n["decision_id"],)).fetchone()[0] < 80 for n in ex["neighbours"]))

    def test_the_decision_itself_is_never_its_own_experience(self):
        self.world()
        d = self.decision(120)
        feats = BR.decision_features(self.db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (d["decision_id"],)).fetchone())
        ex = BX.retrieve(self.db, PRIMARY, feats, NOW, min_match=1, k=10 ** 4, exclude=d["decision_id"])
        self.assertNotIn(d["decision_id"], [n["decision_id"] for n in ex["neighbours"]])

    def test_a_thin_neighbourhood_is_shown_but_flagged_not_trusted(self):
        self.world(slots=30)
        d = self.decision(25)
        feats = BR.decision_features(self.db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (d["decision_id"],)).fetchone())
        ex = BX.retrieve(self.db, PRIMARY, feats, d["decided_ms"], min_match=5)
        self.assertEqual(ex["status"], "INSUFFICIENT")
        big = BX.retrieve(self.db, PRIMARY, feats, NOW, min_match=2)
        self.assertEqual(big["status"], "INFORMATIVE")

    def test_the_neighbourhood_is_read_against_the_base_rate_and_a_planted_pattern_shows_in_it(self):
        self.world(slots=500, effects=S.Effects(caution=CAU))
        feats = dict(asset="BTC", regime="bearish_high", side=1, leverage_band="4-8", families="DISAGREE", uncertainty="MID")
        ex = BX.retrieve(self.db, PRIMARY, feats, NOW, min_match=3)
        self.assertEqual(ex["status"], "INFORMATIVE")
        self.assertLess(ex["neighbourhood"]["mean_return_on_margin"], ex["base_rate"]["mean_return_on_margin"])

    def test_unconfirmed_evidence_is_never_experience(self):
        mk_trade(self.db, "U", flags=["STALE_QUOTE"], slot=1)
        BR.reflect(self.db, "U", NOW)
        self.assertEqual(BX._known(self.db, PRIMARY, NOW), [])


class Packets(Base):
    def test_a_pre_decision_packet_holds_only_what_was_known_and_never_the_outcome(self):
        self.world()
        d = self.decision(100)
        pk = BX.decision_packet(self.db, d["decision_id"], NOW, purpose="PRE_DECISION", expires_ms=NOW + 10 ** 6)
        ids = {f["id"] for f in pk["facts"]}
        self.assertTrue({"spec:price", "spec:combined", "ctx:regime", "exp:similar"} <= ids)
        self.assertFalse(any(i.startswith(("outcome:", "reflection:")) for i in ids))
        self.assertTrue(all(f["available_ts_ms"] <= d["decided_ms"] for f in pk["facts"]))
        self.assertEqual(pk["unavailable_information"], [])
        self.assertEqual(pk["decision_cutoff_ms"], d["decided_ms"])

    def test_the_post_decision_packet_adds_the_outcome_and_reflection_with_their_true_classes(self):
        self.world()
        d = self.decision(100)
        pk = BX.decision_packet(self.db, d["decision_id"], NOW, purpose="POST_DECISION_REFLECTION", expires_ms=NOW + 10 ** 6)
        by = {f["id"]: f for f in pk["facts"]}
        self.assertEqual(by["outcome:result"]["evidence_class"], "MATURED_OUTCOME")
        self.assertEqual(by["reflection:finding"]["evidence_class"], "DISCOVERED_AFTER_DECISION")
        self.assertGreater(by["outcome:result"]["available_ts_ms"], d["decided_ms"])

    def test_the_same_facts_offered_to_a_pre_decision_packet_are_excluded_by_the_builder(self):
        self.world()
        d = self.decision(100)
        post = BX.decision_packet(self.db, d["decision_id"], NOW, purpose="POST_DECISION_REFLECTION", expires_ms=NOW + 10 ** 6)
        leaked = [dict(f, source="x") for f in post["facts"]]
        pre = RP.build_packet("PRE_DECISION", leaked, asset="BTC", opportunity_id="o", decision_id=d["decision_id"], decision_cutoff_ms=d["decided_ms"], analysis_cutoff_ms=NOW, policy_version="p",
                              expires_ms=NOW + 10 ** 6, max_input_tokens=2048)
        self.assertFalse(any(f["id"].startswith(("outcome:", "reflection:")) for f in pre["facts"]))
        self.assertEqual({u["id"] for u in pre["unavailable_information"]}, {"outcome:result", "reflection:finding"})

    def test_a_post_decision_packet_needs_a_recorded_reflection(self):
        S.populate(self.db, slots=3, seed=3)
        d = self.decision(1)
        with self.assertRaises(ValueError):
            BX.decision_packet(self.db, d["decision_id"], NOW, purpose="POST_DECISION_REFLECTION", expires_ms=NOW + 1)

    def test_skills_in_a_packet_are_those_active_at_the_decision_not_those_learned_later(self):
        eff = S.Effects(caution=CAU)
        S.populate(self.db, slots=500, seed=1, effects=eff)
        S.reflect_all(self.db, NOW)
        cut = max(o["target_ms"] for o in BS.observations(self.db, PRIMARY))
        BS.discover(self.db, PRIMARY, NOW, cut)
        S.populate(self.db, slots=500, seed=2, effects=eff, start_slot=500)
        S.reflect_all(self.db, NOW)
        BS.validate(self.db, PRIMARY, NOW)
        self.assertEqual(len(BS.active(self.db)), 1)
        S.populate(self.db, slots=2, seed=9, start_slot=2000)                       # decisions made after the skill was validated
        early, late = self.decision(100), self.decision(2000)
        ids = lambda dd: {f["id"] for f in BX.decision_packet(self.db, dd["decision_id"], NOW, purpose="PRE_DECISION", expires_ms=NOW + 1)["facts"]}
        self.assertFalse(any(i.startswith("skill:") for i in ids(early)))
        self.assertTrue(any(i.startswith("skill:") for i in ids(late)))

    def test_a_real_packet_drives_a_deliberation_and_the_validator_accepts_citations_of_it(self):
        self.world()
        d = self.decision(100)
        pk = BX.decision_packet(self.db, d["decision_id"], NOW, purpose="PRE_DECISION", expires_ms=NOW + 10 ** 9)
        good = json.dumps(dict(market_interpretation="mixed", observations=[dict(claim="the price specialist and the combined specialist disagree with the structure specialist",
                                                                                evidence_ids=["spec:price", "ctx:regime"], classification="SUPPORTED"),
                                                                           dict(claim="a fabricated source says up", evidence_ids=["spec:nonexistent"], classification="SUPPORTED")], uncertainty="high"))
        prov = RC.ContractProvider(CRN.ReferenceRunner(INSTALLED, lambda m, s, p, lim: dict(text=good)).handle)
        c, clock = cfg(), Clock(S.T0)
        did = RR.open_deliberation(self.db, c, pk, clock(), prov)
        self.assertEqual(RR.run(self.db, did, c, prov, lambda: GOOD, clock), "COMPLETE")
        obs = json.loads(self.db.execute("SELECT body FROM brain_assessments WHERE deliberation_id=? LIMIT 1", (did,)).fetchone()[0])["observations"]
        self.assertEqual([o["classification"] for o in obs], ["SUPPORTED", "HYPOTHESIS"])
        self.assertEqual(obs[1]["downgrade_reason"], "FABRICATED_REFERENCE")


class ModelAccountability(Base):
    def run_with(self, scripts):
        clock = Clock(S.T0)
        c = cfg()
        for i, (script, ids) in enumerate(scripts):
            facts = [dict(id=x, source="fusion_record", source_ts_ms=S.T0, available_ts_ms=S.T0, evidence_class="KNOWN_BEFORE_DECISION", quality="GOOD", text=f"fact {x} says nothing numeric") for x in ids]
            pk = RP.build_packet("PRE_DECISION", facts, asset="BTC", opportunity_id=f"o{i}", decision_id=f"d{i}", decision_cutoff_ms=S.T0 + 5, analysis_cutoff_ms=S.T0, policy_version="p",
                                 expires_ms=10 ** 13, max_input_tokens=2048)
            prov = RC.ContractProvider(CRN.ReferenceRunner(INSTALLED, script).handle)
            did = RR.open_deliberation(self.db, c, pk, clock(), prov)
            RR.run(self.db, did, c, prov, lambda: GOOD, clock)

    @staticmethod
    def say(ids, cls="SUPPORTED"):
        return json.dumps(dict(market_interpretation="m", observations=[dict(claim=f"fact {i} says nothing numeric", evidence_ids=[i], classification=cls) for i in ids], uncertainty="u"))

    def test_reliability_unique_contribution_and_the_honest_gap_are_reported(self):
        def script(m, s, p, lim):
            if "qwen3.5:4b" == m:
                return dict(text=self.say(["e1", "e2"]), seconds=70.0)
            if m == "phi4-mini:3.8b":
                return dict(text=self.say(["e1", "e3"]), seconds=50.0)
            return dict(text="not json at all", seconds=54.0)
        self.run_with([(script, ["e1", "e2", "e3"])] * 1 + [(lambda m, s, p, lim: script(m, s, p + str(len(p)), lim), ["e1", "e2", "e3", "e4"])])
        acc = BX.model_accountability(self.db, min_n=2)
        q = acc["qwen35_4b@sha-a|analyst"]
        self.assertEqual((q["status"], q["usable_rate"], q["unique_evidence_ids"]), ("MEASURED", 1.0, 2))
        self.assertEqual(acc["phi4_mini@sha-b|critic"]["unique_evidence_ids"], 2)
        bad = acc["qwen35_2b@sha-c|investigator"]
        self.assertEqual((bad["usable_rate"], bad["format_failure_rate"]), (0.0, 1.0))
        for v in acc.values():
            self.assertEqual(v["value_added"], "NOT_MEASURED")

    def test_too_few_assessments_are_not_ranked(self):
        self.run_with([(lambda m, s, p, lim: dict(text=self.say(["e1"])), ["e1"])])
        self.assertTrue(all(v["status"] == "INSUFFICIENT" for v in BX.model_accountability(self.db, min_n=5).values()))

    def test_fabricated_references_and_downgrades_are_counted_per_model(self):
        self.run_with([(lambda m, s, p, lim: dict(text=self.say(["ghost"])), ["e1"])] * 1)
        acc = BX.model_accountability(self.db, min_n=1)
        self.assertTrue(all(v["fabricated_references"] >= 1 and v["downgraded_claims"] >= 1 for v in acc.values()))

    def test_a_replaced_model_version_is_accounted_separately(self):
        self.run_with([(lambda m, s, p, lim: dict(text=self.say(["e1"])), ["e1"])])
        installed2 = dict(INSTALLED, **{"qwen3.5:4b": "sha-NEW"})
        clock, c = Clock(S.T0 + 5), cfg()
        facts = [dict(id="e1", source="fusion_record", source_ts_ms=S.T0, available_ts_ms=S.T0, evidence_class="KNOWN_BEFORE_DECISION", quality="GOOD", text="fact e1 says nothing numeric")]
        pk = RP.build_packet("PRE_DECISION", facts, asset="BTC", opportunity_id="o2", decision_id="d2", decision_cutoff_ms=S.T0 + 5, analysis_cutoff_ms=S.T0, policy_version="p", expires_ms=10 ** 13, max_input_tokens=2048)
        prov = RC.ContractProvider(CRN.ReferenceRunner(installed2, lambda m, s, p, lim: dict(text=self.say(["e1"]))).handle)
        did = RR.open_deliberation(self.db, c, pk, clock(), prov)
        RR.run(self.db, did, c, prov, lambda: GOOD, clock)
        keys = {v["model_key"] for v in BX.model_accountability(self.db, min_n=1).values()}
        self.assertTrue({"qwen35_4b@sha-a", "qwen35_4b@sha-NEW"} <= keys)


class OpenQuestions(Base):
    def test_the_record_names_what_it_cannot_answer_and_how_often(self):
        self.world(slots=40)
        oq = BX.open_questions(self.db)
        self.assertEqual(oq["reflections"], 80)
        top = oq["open"][0]
        self.assertEqual(top["question"], "Did leverage change the result compared with 1x?")
        self.assertIn("no usable 1x counterfactual", top["missing"])
        self.assertEqual((top["count"], top["share_of_reflections"]), (80, 1.0))

    def test_answering_the_gap_removes_it_from_the_agenda(self):
        mk_trade(self.db, "A", net=20.0, gross=20.6, entry=100.0, exit_=103.0, one_x=4.0)
        BR.reflect(self.db, "A", NOW)
        self.assertEqual([o for o in BX.open_questions(self.db)["open"] if o["question"].startswith("Did leverage")], [])

    def test_abstention_gaps_are_included(self):
        mk_reject(self.db, "R", alt=5.0, ev=None if False else 0.0)
        BR.reflect(self.db, "R", NOW)
        self.assertEqual(BX.open_questions(self.db)["reflections"], 1)


if __name__ == "__main__":
    unittest.main()
