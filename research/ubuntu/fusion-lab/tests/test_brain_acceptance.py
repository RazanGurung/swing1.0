"""Acceptance scenario for the Central Brain's learning loop, through the scheduled entry point only (brain_learning.run), on seeded synthetic populations in Fusion's real schema.

What it demonstrates, in order: decisions annotated at decision time; outcomes arrive; every resolved decision is reflected on with explicit open questions; specialists are scored; a
previously unnamed weakness and a repeatable strength are discovered from the numbers alone; each is validated on later independent data; the validated skills are matched prospectively
before outcomes and their prospective effect is measured; later deterioration suspends the skill with its history intact; a model replacement changes nothing JEV learned; and a
population with no signal yields REFUSAL: no skill, no fabricated explanation.

What it deliberately does NOT demonstrate (the corresponding capability is not built, and no test pretends otherwise): a Fusion correction proposal generated from a skill, a first correction
failing and being remembered, a materially different alternative succeeding, a shadow challenger competing with the frozen incumbent, the independent promotion gate, authorised promotion and
rollback of a policy. Skills are advisory in this build; the existing candidate/promotion lifecycle is not connected to them."""
import json
import tempfile
import unittest
from pathlib import Path

import brain_experience as BX
import brain_learning as BL
import brain_reflection as BR
import brain_skills as BS
import brain_synth as S
import common  # noqa: F401
import contract_runner as CRN
import reasoning_contract as RC
import reasoning_run as RR
from test_reasoning import GOOD, INSTALLED, Clock, answer, cfg, packet

NOW = S.T0 + 10 ** 10
PRIMARY = "fusion-primary"
CAU = dict(regime="bearish_high", families="DISAGREE")
STR = dict(asset="ETH", leverage_band="4-8")


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = S.open_world(Path(self.tmp.name) / "f.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def drain(self):
        n = 0
        while True:
            o = BL.run(self.db, PRIMARY, NOW)
            n += o["reflection"]["reflected"]
            if o["reflection"]["reflected"] == 0:
                return n

    def whens(self):
        return sorted(json.dumps(a["spec"]["when"], sort_keys=True) for a in BS.active(self.db))

    def test_a_weakness_nobody_named_is_found_validated_applied_prospectively_and_retired_when_it_stops_holding(self):
        eff = S.Effects(caution=CAU, strength=STR)
        # 1-3. history accrues through the scheduled loop; decisions are reflected on; specialists are scored
        S.populate(self.db, slots=500, seed=1, effects=eff)
        self.assertEqual(self.drain(), 1000)
        acc = BR.accountability(self.db, min_n=200)
        self.assertGreater(acc["price"]["brier_skill_vs_coin"], 0.02)
        self.assertLess(acc["structure"]["brier_skill_vs_coin"], 0.01)
        gaps = BX.open_questions(self.db)
        self.assertTrue(gaps["open"], "reflection states what it cannot answer")
        # 4-6. a weakness and a strength nobody described are discovered and validated on later data, by the loop alone
        self.assertEqual(self.whens(), sorted(json.dumps(x, sort_keys=True) for x in (CAU, STR)))
        for lib in BS.library(self.db):
            self.assertIn(lib["origin"], ("AUTONOMOUS_MINING",))
            val = [h for h in lib["history"] if h["state"] == "VALIDATED_SHADOW"][0]["evidence"]
            self.assertGreaterEqual(val["validation_starts_after_ms"], lib["history"][0]["evidence"]["dev_cutoff_ms"] + BS.PROTOCOL["embargo_ms"])
        # 7-9. new decisions are matched against the skills AT DECISION TIME; the outcomes arrive afterwards; the effect is measured prospectively
        S.populate(self.db, slots=500, seed=2, effects=eff, start_slot=500)
        dids = [r[0] for r in self.db.execute("SELECT decision_id FROM fusion_decisions WHERE slot>=500 AND portfolio_id=? ORDER BY target_ms", (PRIMARY,))]
        before = tuple(self.db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (dids[0],)).fetchone())
        for did in dids:
            BS.annotate(self.db, did, S.T0)
        self.assertEqual(tuple(self.db.execute("SELECT * FROM fusion_decisions WHERE decision_id=?", (dids[0],)).fetchone()), before, "annotation never changes a decision")
        self.drain()
        rep = BS.prospective_report(self.db, PRIMARY)
        measured = [v for v in rep.values() if v["status"] == "PROSPECTIVE_EVIDENCE"]
        self.assertEqual(len(measured), 2)
        self.assertTrue(any(v["matched_mean"] < v["unmatched_mean"] - 0.05 for v in measured), "the CAUTION skill's matched decisions did worse, measured on annotated decisions")
        self.assertTrue(any(v["matched_mean"] > v["unmatched_mean"] + 0.05 for v in measured), "the STRENGTH skill's matched decisions did better")
        # 10. replacing every reasoning model changes nothing JEV learned
        snap = json.dumps(BS.library(self.db), sort_keys=True)
        clock = Clock()
        for installed in (INSTALLED, dict(INSTALLED, **{"phi4-mini:3.8b": "sha-NEW"}), {}):
            prov = RC.ContractProvider(CRN.ReferenceRunner(installed, lambda m, s, p, lim: dict(text=answer())).handle)
            c = cfg()
            RR.run(self.db, RR.open_deliberation(self.db, c, packet(), clock(), prov), c, prov, lambda: GOOD, clock)
        self.assertEqual(json.dumps(BS.library(self.db), sort_keys=True), snap)
        # 11-12. later the world changes; the loop notices, suspends the skill and keeps its whole history
        S.populate(self.db, slots=500, seed=3, effects=S.Effects(caution=CAU, strength=STR, caution_shift=+0.12), start_slot=1000)
        self.drain()
        self.assertEqual(self.whens(), [json.dumps(STR, sort_keys=True)])
        susp = [l for l in BS.library(self.db) if l["state"] == "SUSPENDED"][0]
        states = [h["state"] for h in susp["history"]]
        self.assertEqual([x for x in states if x in ("PROPOSED", "VALIDATED_SHADOW", "SUSPENDED")], ["PROPOSED", "VALIDATED_SHADOW", "SUSPENDED"])
        self.assertEqual(states[-1], "SUSPENDED")
        # nothing in the decision record was ever altered along the way
        self.assertEqual(self.db.execute("SELECT count(*) FROM fusion_decisions").fetchone()[0], 3000)

    def test_with_no_genuine_signal_the_system_refuses_to_learn_anything(self):
        for i, start in enumerate((0, 500, 1000)):
            S.populate(self.db, slots=500, seed=40 + i, effects=S.Effects(), start_slot=start)
            self.drain()
        self.assertEqual(BS.library(self.db), [], "no skill proposed, validated or rejected: there was nothing to find")
        self.assertEqual(BS.active(self.db), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM brain_reflections").fetchone()[0], 3000)
        for r in self.db.execute("SELECT finding FROM brain_reflections"):
            self.assertNotIn("RULE", r[0].upper())
        acc = BR.accountability(self.db, min_n=200)
        for noise in ("structure", "levels", "volume_reference"):
            self.assertLess(acc[noise]["brier_skill_vs_coin"], 0.01, noise)

    def test_a_pattern_that_was_real_and_then_stops_is_retired_by_monitoring_not_left_active(self):
        """A burst that holds for a while is validated honestly on later data from that same stretch, and when it stops holding the loop suspends it."""
        burst = S.Effects(strength=dict(asset="BTC", regime="bullish_high"))
        S.populate(self.db, slots=500, seed=51, effects=burst)
        self.drain()
        self.assertTrue(BS.active(self.db), "it was real while it lasted, so it was validated")
        S.populate(self.db, slots=700, seed=52, effects=S.Effects(), start_slot=500)
        self.drain()
        self.assertEqual(BS.active(self.db), [], "once the pattern stopped holding nothing built on it is left active")
        self.assertTrue(all(l["state"] in ("SUSPENDED", "SUPERSEDED", "REJECTED") for l in BS.library(self.db)))
        self.assertTrue(any(l["state"] == "SUSPENDED" for l in BS.library(self.db)))


if __name__ == "__main__":
    unittest.main()
