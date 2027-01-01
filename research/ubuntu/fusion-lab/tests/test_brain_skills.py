"""Persistent, evolving, JEV-owned skills: autonomous discovery of structure nobody told the miner about, a negative control with no structure, independent one-shot validation, remembered
failures, refinement with lineage, suspension on reversal or decay, annotation before outcomes, independence from reasoning models, and the scheduled learning loop end to end."""
import json
import tempfile
import unittest
from pathlib import Path

import brain_learning as BL
import brain_reflection as BR
import brain_skills as BS
import brain_synth as S
import common  # noqa: F401
import database as D
import reasoning_packet as RP

NOW = S.T0 + 10 ** 10
CAU = dict(regime="bearish_high", families="DISAGREE")
STR = dict(asset="ETH", leverage_band="4-8")
PRIMARY = "fusion-primary"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = S.open_world(Path(self.tmp.name) / "f.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def tranche(self, seed, start, slots, effects=None, **kw):
        S.populate(self.db, slots=slots, seed=seed, effects=effects, start_slot=start, **kw)
        S.reflect_all(self.db, NOW)
        if kw.get("frozen_duplicates"):
            S.reflect_all(self.db, NOW, portfolio="fusion-frozen-baseline")

    def cut(self):
        return max(o["target_ms"] for o in BS.observations(self.db, PRIMARY))

    def states(self):
        return {(l["skill_id"], l["version"]): l["state"] for l in BS.library(self.db)}

    def whens(self, state=None):
        return sorted(json.dumps(l["spec"]["when"], sort_keys=True) for l in BS.library(self.db) if state is None or l["state"] == state)

    def discover_validate(self, effects, dev=500, val=500, seed=1):
        self.tranche(seed, 0, dev, effects)
        d = BS.discover(self.db, PRIMARY, NOW, self.cut())
        self.tranche(seed + 1000, dev, val, effects)
        return d, BS.validate(self.db, PRIMARY, NOW)


class Spec(unittest.TestCase):
    def test_a_skill_is_data_over_a_closed_vocabulary(self):
        s = BS.make_spec("CAUTION", dict(regime="bearish_high", families="DISAGREE"))
        self.assertTrue(s["advisory_only"])
        self.assertEqual(s["measure"], "return_on_margin")
        self.assertIn("lower than comparable", s["statement"])
        for bad in (dict(price_model="up"), dict(regime=["a"]), dict(code="import os"), {}):
            with self.assertRaises(BS.SkillError):
                BS.make_spec("CAUTION", bad)
        with self.assertRaises(BS.SkillError):
            BS.make_spec("BUY", dict(asset="BTC"))
        with self.assertRaises(BS.SkillError):
            BS.make_spec("CAUTION", dict(asset="BTC"), within=dict(shell="rm"))

    def test_the_digest_ignores_wording_and_distinguishes_meaning(self):
        a = BS.make_spec("CAUTION", dict(asset="BTC", regime="x"))
        b = BS.make_spec("CAUTION", dict(regime="x", asset="BTC"))
        c = BS.make_spec("STRENGTH", dict(asset="BTC", regime="x"))
        self.assertEqual(BS.spec_digest(a), BS.spec_digest(b))
        self.assertNotEqual(BS.spec_digest(a), BS.spec_digest(c))


class Discovery(Base):
    def test_it_finds_the_structure_nobody_told_it_about_and_nothing_else(self):
        d, v = self.discover_validate(S.Effects(caution=CAU, strength=STR))
        self.assertEqual(self.whens("VALIDATED_SHADOW"), sorted(json.dumps(x, sort_keys=True) for x in (CAU, STR)))
        kinds = {json.dumps(l["spec"]["when"], sort_keys=True): l["kind"] for l in BS.library(self.db)}
        self.assertEqual(kinds[json.dumps(CAU, sort_keys=True)], "CAUTION")
        self.assertEqual(kinds[json.dumps(STR, sort_keys=True)], "STRENGTH")
        self.assertEqual(len(BS.library(self.db)), 2, "no diluted or redundant slice of a stronger skill was proposed")

    def test_a_population_with_no_structure_produces_no_skill(self):
        for seed in (21, 22, 23, 24):
            self.tearDown(); self.setUp()
            d, v = self.discover_validate(S.Effects(), dev=300, val=300, seed=seed)
            self.assertEqual(d["proposed"], [], seed)
            self.assertEqual(BS.active(self.db), [], seed)

    def test_searching_more_makes_passing_harder_not_easier(self):
        self.tranche(1, 0, 500, S.Effects(caution=CAU))
        d = BS.discover(self.db, PRIMARY, NOW, self.cut())
        ev = d["proposed"][0]["evidence"]
        self.assertGreater(ev["candidates_tested"], 50)
        self.assertLessEqual(ev["p_holm"], 0.05)
        self.assertGreaterEqual(ev["p_holm"], ev["p_screen"])

    def test_frozen_portfolio_duplicates_are_not_extra_evidence(self):
        self.tranche(1, 0, 400, S.Effects(caution=CAU))
        a = BS.observations(self.db, PRIMARY)
        self.tearDown(); self.setUp()
        self.tranche(1, 0, 400, S.Effects(caution=CAU), frozen_duplicates=True)
        b = BS.observations(self.db, PRIMARY)
        self.assertEqual(len(a), len(b))
        self.assertEqual([o["y"] for o in a], [o["y"] for o in b])

    def test_unconfirmed_evidence_cannot_create_a_skill(self):
        flags = lambda f: ["STALE_QUOTE"] if all(f.get(k) == v for k, v in CAU.items()) else []
        self.tranche(1, 0, 500, S.Effects(caution=CAU), flags=flags)
        unconf = self.db.execute("SELECT count(*) FROM brain_reflections WHERE evidence_confirmed=0").fetchone()[0]
        self.assertGreater(unconf, 50)
        d = BS.discover(self.db, PRIMARY, NOW, self.cut())
        self.assertNotIn(CAU, [p["spec"]["when"] for p in d["proposed"]])
        self.assertEqual([p for p in d["proposed"] if p["spec"]["kind"] == "CAUTION" and p["spec"]["when"].get("regime") == "bearish_high"], [])

    def test_the_miner_is_deterministic(self):
        self.tranche(1, 0, 500, S.Effects(caution=CAU))
        c = self.cut()
        d1 = BS.discover(self.db, PRIMARY, NOW, c)
        self.tearDown(); self.setUp()
        self.tranche(1, 0, 500, S.Effects(caution=CAU))
        d2 = BS.discover(self.db, PRIMARY, NOW, c)
        self.assertEqual([(p["skill_id"], p["evidence"]["effect"], p["evidence"]["ci"]) for p in d1["proposed"]], [(p["skill_id"], p["evidence"]["effect"], p["evidence"]["ci"]) for p in d2["proposed"]])


class Validation(Base):
    def test_validation_uses_only_later_data_after_an_embargo_at_a_preset_size(self):
        d, v = self.discover_validate(S.Effects(caution=CAU))
        prop = json.loads(self.db.execute("SELECT evidence FROM brain_skill_events WHERE state='PROPOSED'").fetchone()[0])
        val = json.loads(self.db.execute("SELECT evidence FROM brain_skill_events WHERE state='VALIDATED_SHADOW'").fetchone()[0])
        self.assertGreaterEqual(val["validation_starts_after_ms"], prop["dev_cutoff_ms"] + BS.PROTOCOL["embargo_ms"])
        self.assertEqual(val["n_match"], BS.PROTOCOL["min_val_n"])
        self.assertTrue(val["same_sign"] and val["ci_excludes_zero_in_direction"])
        # recompute independently from the raw rows: no observation inside the discovery window or embargo is used
        used = [o for o in BS.observations(self.db, PRIMARY, after_ms=val["validation_starts_after_ms"]) if o["target_ms"] <= val["validation_end_ms"] and BS.matches(CAU, o["features"])]
        self.assertEqual(len(used), BS.PROTOCOL["min_val_n"])

    def test_too_little_later_data_gives_insufficient_evidence_exactly_once_and_no_verdict(self):
        self.tranche(1, 0, 500, S.Effects(caution=CAU))
        BS.discover(self.db, PRIMARY, NOW, self.cut())
        self.tranche(2, 500, 40, S.Effects(caution=CAU))
        for _ in range(3):
            v = BS.validate(self.db, PRIMARY, NOW)
        self.assertTrue(all(x[2] == "INSUFFICIENT_EVIDENCE" for x in v))
        n = self.db.execute("SELECT count(*) FROM brain_skill_events WHERE state='INSUFFICIENT_EVIDENCE'").fetchone()[0]
        self.assertEqual(n, 1)
        self.assertEqual(BS.active(self.db), [])
        self.tranche(3, 540, 500, S.Effects(caution=CAU))
        self.assertEqual([x[2] for x in BS.validate(self.db, PRIMARY, NOW)], ["VALIDATED_SHADOW"])

    def test_a_pattern_that_existed_only_in_the_discovery_window_is_rejected_and_never_proposed_again(self):
        d, v = self.discover_validate_split(S.Effects(caution=CAU), S.Effects())
        self.assertTrue(d["proposed"])
        self.assertEqual({x[2] for x in v}, {"REJECTED"})
        self.assertEqual(BS.active(self.db), [])
        spec = d["proposed"][0]["spec"]
        self.assertEqual(BS.known_digest(self.db, spec)[2], "REJECTED")
        again = BS.discover(self.db, PRIMARY, NOW, self.cut())
        self.assertEqual([p for p in again["proposed"] if p["spec"]["when"] == spec["when"]], [])

    def discover_validate_split(self, dev_effects, val_effects, dev=500, val=500):
        self.tranche(1, 0, dev, dev_effects)
        d = BS.discover(self.db, PRIMARY, NOW, self.cut())
        self.tranche(2, dev, val, val_effects)
        return d, BS.validate(self.db, PRIMARY, NOW)

    def test_a_verdict_is_final_later_favourable_data_cannot_reverse_a_rejection(self):
        self.discover_validate_split(S.Effects(caution=CAU), S.Effects())
        self.tranche(3, 1000, 600, S.Effects(caution=CAU))
        self.assertEqual(BS.validate(self.db, PRIMARY, NOW), [])
        self.assertEqual(set(self.states().values()), {"REJECTED"})

    def test_a_rejection_does_not_hide_the_reason(self):
        self.discover_validate_split(S.Effects(caution=CAU), S.Effects())
        rej = [l for l in BS.library(self.db) if l["state"] == "REJECTED"][0]
        ev = rej["history"][-1]["evidence"]
        self.assertFalse(ev["ci_excludes_zero_in_direction"] and ev["same_sign"])
        self.assertIn("p_one_sided", ev)


class Evolution(Base):
    def validated_parent(self, effects):
        self.tranche(1, 0, 500, effects)
        BS.discover(self.db, PRIMARY, NOW, self.cut())
        self.tranche(2, 500, 500, effects)
        BS.validate(self.db, PRIMARY, NOW)

    def test_a_real_nested_effect_becomes_a_refinement_with_lineage_and_supersedes_its_parent(self):
        eff = S.Effects(caution=CAU, nested=dict(CAU, asset="BTC"), nested_shift=-0.15)
        self.validated_parent(eff)
        made = BS.refine(self.db, PRIMARY, NOW, self.cut())
        self.assertEqual([(m["spec"]["when"], m["spec"]["within"]) for m in made], [(dict(asset="BTC"), dict(CAU))])
        self.assertEqual(BS.active(self.db)[0]["version"], 1)                       # the parent stays active until the child validates
        self.tranche(3, 1000, 900, eff)
        self.assertEqual([x[2] for x in BS.validate(self.db, PRIMARY, NOW)], ["VALIDATED_SHADOW"])
        lib = {l["version"]: l for l in BS.library(self.db)}
        self.assertEqual((lib[1]["state"], lib[2]["state"], lib[2]["parent_version"]), ("SUPERSEDED", "VALIDATED_SHADOW", 1))
        self.assertEqual([a["version"] for a in BS.active(self.db)], [2])
        self.assertEqual(lib[1]["skill_id"], lib[2]["skill_id"])

    def test_without_a_nested_effect_nothing_is_refined_and_the_parent_is_untouched(self):
        self.validated_parent(S.Effects(caution=CAU))
        self.assertEqual(BS.refine(self.db, PRIMARY, NOW, self.cut()), [])
        self.assertEqual(list(self.states().values()), ["VALIDATED_SHADOW"])

    def test_a_failed_refinement_is_remembered_and_leaves_the_parent_active(self):
        eff = S.Effects(caution=CAU, nested=dict(CAU, asset="BTC"), nested_shift=-0.15)
        self.validated_parent(eff)
        made = BS.refine(self.db, PRIMARY, NOW, self.cut())
        self.tranche(3, 1000, 900, S.Effects(caution=CAU))                          # the nested effect does not continue
        self.assertEqual([x[2] for x in BS.validate(self.db, PRIMARY, NOW)], ["REJECTED"])
        st = self.states()
        self.assertEqual(st[(made[0]["skill_id"], 1)], "VALIDATED_SHADOW")
        self.assertEqual(BS.refine(self.db, PRIMARY, NOW, self.cut()), [], "the same refinement is not tried again")

    def test_a_reversal_suspends_the_skill_and_keeps_its_history(self):
        self.validated_parent(S.Effects(caution=CAU))
        self.tranche(4, 1000, 500, S.Effects(caution=CAU, caution_shift=+0.12))
        self.assertEqual([o[2] for o in BS.monitor(self.db, PRIMARY, NOW)], ["SUSPENDED"])
        lib = BS.library(self.db)[0]
        self.assertEqual(lib["state"], "SUSPENDED")
        self.assertEqual([h["state"] for h in lib["history"]], ["PROPOSED", "VALIDATED_SHADOW", "SUSPENDED"])
        self.assertEqual(lib["history"][-1]["evidence"]["reason"], "REVERSED")
        self.assertEqual(BS.active(self.db), [])

    def test_a_skill_whose_effect_disappears_is_suspended_as_decayed(self):
        self.validated_parent(S.Effects(caution=CAU))
        self.tranche(5, 1000, 600, S.Effects())
        out = BS.monitor(self.db, PRIMARY, NOW)
        self.assertEqual([o[2] for o in out], ["SUSPENDED"])
        self.assertEqual(BS.library(self.db)[0]["history"][-1]["evidence"]["reason"], "DECAYED")

    def test_a_stable_skill_is_never_suspended(self):
        self.validated_parent(S.Effects(caution=CAU))
        self.tranche(6, 1000, 600, S.Effects(caution=CAU))
        self.assertEqual(BS.monitor(self.db, PRIMARY, NOW), [])
        self.assertEqual([a["version"] for a in BS.active(self.db)], [1])

    def test_a_small_later_sample_never_suspends(self):
        self.validated_parent(S.Effects(caution=CAU))
        self.tranche(7, 1000, 40, S.Effects())
        self.assertEqual(BS.monitor(self.db, PRIMARY, NOW), [])

    def test_only_validated_or_suspended_versions_can_be_retired(self):
        self.validated_parent(S.Effects(caution=CAU))
        sid = BS.active(self.db)[0]["skill_id"]
        BS.retire(self.db, sid, 1, NOW, "operator decision")
        self.assertEqual(self.states()[(sid, 1)], "RETIRED")
        with self.assertRaises(BS.SkillError):
            BS.retire(self.db, sid, 1, NOW, "again")


class Independence(Base):
    def setUp(self):
        super().setUp()
        self.discover_validate(S.Effects(caution=CAU, strength=STR))

    def snapshot(self):
        return json.dumps(BS.library(self.db), sort_keys=True)

    def test_replacing_disabling_or_removing_reasoning_models_changes_no_skill(self):
        import contract_runner as CRN
        import reasoning_contract as RC
        import reasoning_run as RR
        from test_reasoning import GOOD, INSTALLED, Clock, answer, cfg, packet
        before = self.snapshot()
        clock = Clock()
        for installed in (INSTALLED, dict(INSTALLED, **{"qwen3.5:4b": "sha-NEW"}), {}):
            prov = RC.ContractProvider(CRN.ReferenceRunner(installed, lambda m, s, p, lim: dict(text=answer())).handle)
            c = cfg()
            did = RR.open_deliberation(self.db, c, packet(), clock(), prov)
            RR.run(self.db, did, c, prov, lambda: GOOD, clock)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(BS.active(self.db)), 2)

    def test_active_skills_reach_a_reasoning_packet_as_labelled_advisory_facts(self):
        facts = BS.packet_facts(self.db, NOW)
        self.assertEqual(len(facts), 2)
        pk = RP.build_packet("PRE_DECISION", facts, asset="BTC", opportunity_id="O", decision_id="D", decision_cutoff_ms=NOW + 1, analysis_cutoff_ms=NOW, policy_version="p", expires_ms=NOW + 10 ** 6, max_input_tokens=2048)
        self.assertEqual(len(pk["facts"]), 2)
        self.assertTrue(all("ACTIVE_SKILL (advisory, shadow only)" in f["text"] for f in pk["facts"]))
        self.assertEqual(pk["unavailable_information"], [])

    def test_annotation_is_recorded_before_the_outcome_and_never_changes_the_decision(self):
        S.populate(self.db, slots=3, seed=77, start_slot=2000, effects=S.Effects())
        did = self.db.execute("SELECT decision_id FROM fusion_decisions WHERE slot>=2000 AND portfolio_id=? ORDER BY target_ms LIMIT 1", (PRIMARY,)).fetchone()[0]
        row0 = tuple(self.db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (did,)).fetchone())
        self.assertEqual(BS.annotate(self.db, did, S.T0 + 1), 2)
        self.assertEqual(BS.annotate(self.db, did, S.T0 + 2), 0)                      # idempotent
        self.assertEqual(tuple(self.db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (did,)).fetchone()), row0)
        self.assertEqual({r[0] for r in self.db.execute("SELECT state FROM brain_skill_applications WHERE decision_id=?", (did,))}, {"VALIDATED_SHADOW"})

    def test_prospective_evidence_is_only_what_was_annotated_before_the_result(self):
        S.populate(self.db, slots=500, seed=88, start_slot=3000, effects=S.Effects(caution=CAU, strength=STR))
        for did in [r[0] for r in self.db.execute("SELECT decision_id FROM fusion_decisions WHERE slot>=3000 AND portfolio_id=?", (PRIMARY,))]:
            BS.annotate(self.db, did, S.T0 + 5)                                      # at decision time, before any reflection exists
        S.reflect_all(self.db, NOW)
        rep = BS.prospective_report(self.db, PRIMARY)
        caution = [v for k, v in rep.items() if v["matched_n"] and v["matched_mean"] < v["unmatched_mean"]][0]
        self.assertEqual(caution["status"], "PROSPECTIVE_EVIDENCE")
        self.assertLess(caution["matched_mean"], caution["unmatched_mean"] - 0.05)
        # annotations made AFTER the reflection exist do not count as prospective
        self.db.execute("DELETE FROM brain_skill_applications") if False else None
        late = self.db.execute("SELECT count(*) FROM brain_skill_applications a JOIN brain_reflections f ON f.decision_id=a.decision_id WHERE a.at_ms > f.at_ms").fetchone()[0]
        self.assertEqual(late, 0)

    def test_every_skill_table_is_append_only(self):
        S.populate(self.db, slots=1, seed=99, start_slot=4000, effects=S.Effects())
        BS.annotate(self.db, self.db.execute("SELECT decision_id FROM fusion_decisions WHERE slot=4000 AND portfolio_id=?", (PRIMARY,)).fetchone()[0], NOW)
        self.assertGreater(self.db.execute("SELECT count(*) FROM brain_skill_applications").fetchone()[0], 0)
        for sql in ("UPDATE brain_skills SET kind='CAUTION'", "DELETE FROM brain_skills", "UPDATE brain_skill_versions SET spec='{}'", "DELETE FROM brain_skill_versions",
                    "UPDATE brain_skill_events SET state='RETIRED'", "DELETE FROM brain_skill_events", "UPDATE brain_skill_applications SET matched=1", "DELETE FROM brain_skill_applications"):
            with self.assertRaises(Exception, msg=sql):
                self.db.execute(sql)

    def test_an_identical_specification_cannot_be_registered_twice(self):
        spec = BS.active(self.db)[0]["spec"]
        self.assertIsNone(BS.propose(self.db, spec, "AUTONOMOUS_MINING", NOW, {}))


class LearningLoop(Base):
    """Through the scheduled entry point only: BL.run is the one call the analysis task makes. One tick is bounded (50 reflections), so a run of ticks is how history is absorbed."""

    def tick(self):
        return BL.run(self.db, PRIMARY, NOW)

    def drain(self):
        outs = []
        while True:
            o = self.tick()
            outs.append(o)
            if o["reflection"]["reflected"] == 0:
                return outs

    def active_whens(self):
        return sorted(json.dumps(a["spec"]["when"], sort_keys=True) for a in BS.active(self.db))

    def test_the_loop_discovers_validates_and_later_suspends_across_phases(self):
        eff = S.Effects(caution=CAU, strength=STR)
        self.assertEqual(self.tick()["discovery"], "SKIPPED_TOO_FEW_OBSERVATIONS")
        S.populate(self.db, slots=500, seed=1, effects=eff)
        outs = self.drain()
        self.assertEqual(sum(o["reflection"]["reflected"] for o in outs), 1000)
        self.assertEqual(self.active_whens(), sorted(json.dumps(x, sort_keys=True) for x in (CAU, STR)))
        # every verdict used only data that did not exist when the skill was discovered
        for lib in BS.library(self.db):
            prop = lib["history"][0]["evidence"]
            val = [h for h in lib["history"] if h["state"] == "VALIDATED_SHADOW"][0]["evidence"]
            self.assertGreaterEqual(val["validation_starts_after_ms"], prop["dev_cutoff_ms"] + BS.PROTOCOL["embargo_ms"])
        # the same data again produces no new events, and mining does not re-run on the same evidence
        n = self.db.execute("SELECT count(*) FROM brain_skill_events").fetchone()[0]
        self.assertTrue(all(o["discovery"] in ("SKIPPED_NO_NEW_EVIDENCE", "SKIPPED_PENDING_VALIDATION") for o in self.drain()))
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_skill_events").fetchone()[0], n)
        # the world changes: the CAUTION pattern reverses, the STRENGTH pattern continues
        S.populate(self.db, slots=500, seed=3, effects=S.Effects(caution=CAU, strength=STR, caution_shift=+0.12), start_slot=500)
        self.drain()
        self.assertEqual(self.active_whens(), [json.dumps(STR, sort_keys=True)])
        suspended = [l for l in BS.library(self.db) if l["state"] == "SUSPENDED"]
        self.assertEqual([l["spec"]["when"] for l in suspended], [CAU])
        ev = suspended[0]["history"][-1]["evidence"]
        self.assertIn(ev["reason"], ("REVERSED", "DECAYED"))                         # which one depends on how much pre-change data the monitoring window still holds
        self.assertGreater(ev["effect"], ev["threshold_half_effect"])               # the later effect is no longer at least half the validated one

    def test_with_no_structure_the_loop_reflects_and_measures_but_creates_no_skill(self):
        for i, start in enumerate((0, 400, 800)):
            S.populate(self.db, slots=400, seed=30 + i, effects=S.Effects(), start_slot=start)
            self.drain()
        self.assertEqual(BS.library(self.db), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_reflections").fetchone()[0], 2400)
        acc = BR.accountability(self.db, min_n=100)
        self.assertGreater(acc["price"]["brier_skill_vs_coin"], 0.02)
        for noise in ("structure", "levels", "volume_reference"):
            self.assertLess(acc[noise]["brier_skill_vs_coin"], 0.01, noise)         # a noise forecast is not better than a coin, and the books say so

    def test_the_loop_is_idempotent_when_nothing_changes(self):
        S.populate(self.db, slots=300, seed=5, effects=S.Effects(caution=CAU))
        self.drain()
        counts = {t: self.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("brain_reflections", "brain_specialist_outcomes", "brain_skill_versions", "brain_skill_events")}
        self.drain()
        self.assertEqual(counts, {t: self.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in counts})

    def test_a_failing_tick_leaves_nothing_half_written(self):
        S.populate(self.db, slots=100, seed=6, effects=S.Effects())
        real = BS.validate
        BS.validate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            with self.assertRaises(RuntimeError):
                self.tick()
        finally:
            BS.validate = real
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_reflections").fetchone()[0], 0)
        self.assertFalse(self.db.in_transaction)

    def test_inside_the_engines_transaction_the_loop_uses_it_rather_than_opening_its_own(self):
        S.populate(self.db, slots=60, seed=7, effects=S.Effects())
        with D.tx(self.db):
            BL.run(self.db, PRIMARY, NOW)
            self.assertTrue(self.db.in_transaction)
        self.assertGreater(self.db.execute("SELECT count(*) FROM brain_reflections").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
