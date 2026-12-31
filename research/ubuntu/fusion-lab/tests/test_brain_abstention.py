"""Learning from rejected opportunities with zero executed trades, through the same evidence gate and validation as executed-trade learning."""
import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import brain_synth as S, brain_learning as BL, brain_skills as BS, brain_experience as BX

NOW = S.T0 + 10 ** 10
MISS = dict(reason="EDGE_BELOW_THRESHOLD", regime="bullish_normal")
JUST = dict(reason="NEGATIVE_EV", families="DISAGREE")


def drain(db, limit=40):
    """Run the scheduled learning entry point until it stops changing anything."""
    last = None
    for _ in range(limit):
        o = BL.run(db, "fusion-primary", NOW, base_margin_usd=100.0)
        state = (o["reflection"]["reflected"], db.execute("SELECT count(*) FROM brain_skill_events").fetchone()[0])
        if state[0] == 0 and state == last:
            break
        last = state


def world(seed, structure, slots=600, flags=None):
    db = S.open_world(Path(tempfile.mkdtemp()) / "f.db")
    S.populate_rejections(db, slots=slots, seed=seed, structure=structure, flags=flags)
    drain(db)
    return db


class Abstention(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = world(1, S.Abstain(missed=MISS, justified=JUST))

    def test_zero_trades_still_learns(self):
        self.assertEqual(self.db.execute("SELECT count(*) FROM fusion_decisions WHERE action='TRADE'").fetchone()[0], 0)
        lib = [l for l in BS.library(self.db) if l["state"] == "VALIDATED_SHADOW"]
        strengths = [l for l in lib if l["kind"] == "STRENGTH" and l["spec"]["population"] == "ABSTAINED"]
        cautions = [l for l in lib if l["kind"] == "CAUTION" and l["spec"]["population"] == "ABSTAINED"]
        self.assertTrue(any(l["spec"]["when"].get("reason") == "EDGE_BELOW_THRESHOLD" for l in strengths), lib)
        self.assertTrue(any(l["spec"]["when"].get("reason") == "NEGATIVE_EV" for l in cautions), lib)
        self.assertFalse([l for l in lib if l["spec"]["population"] == "EXECUTED"])

    def test_report_names_the_planted_reason_and_not_the_null_ones(self):
        r = BX.abstention_report(self.db, "fusion-primary")
        self.assertEqual(r["completed_trades"], 0)
        self.assertEqual(r["abstention_rate"], 1.0)
        v = {k: x["verdict"] for k, x in r["by_reason"].items()}
        self.assertEqual(v["EDGE_BELOW_THRESHOLD"], "EXCESSIVE_ABSTENTION_CANDIDATE")
        self.assertEqual(v["NEGATIVE_EV"], "ABSTENTION_JUSTIFIED")
        self.assertEqual(v["RISK_CAP"], "NO_DETECTABLE_COST")

    def test_executed_digests_unchanged_by_population_field(self):
        a = BS.make_spec("CAUTION", dict(regime="bearish_high"))
        self.assertEqual(BS.spec_digest(a), BS.spec_digest(BS.make_spec("CAUTION", dict(regime="bearish_high"), population="EXECUTED")))
        self.assertNotEqual(BS.spec_digest(a), BS.spec_digest(BS.make_spec("CAUTION", dict(regime="bearish_high"), population="ABSTAINED")))


class NullAndEvidence(unittest.TestCase):
    def test_no_structure_proposes_nothing(self):
        for seed in (11, 12, 13):
            db = world(seed, S.Abstain(), slots=450)
            self.assertEqual([l for l in BS.library(db) if l["state"] == "VALIDATED_SHADOW"], [], seed)
            rep = BX.abstention_report(db, "fusion-primary")
            self.assertFalse([k for k, x in rep["by_reason"].items() if x["verdict"] == "EXCESSIVE_ABSTENTION_CANDIDATE"], seed)

    def test_unreliable_counterfactuals_teach_nothing(self):
        db = world(2, S.Abstain(missed=MISS), slots=450, flags=["GAP_MISSING_BARS"])
        self.assertEqual([l for l in BS.library(db) if l["state"] == "VALIDATED_SHADOW"], [])
        rep = BX.abstention_report(db, "fusion-primary")
        self.assertEqual(rep["evidence_gap"]["share"], 1.0)
        self.assertTrue(all(x["verdict"] == "INSUFFICIENT_EVIDENCE" for x in rep["by_reason"].values()))

    def test_too_few_rejections_is_insufficient_not_a_verdict(self):
        db = world(3, S.Abstain(missed=MISS), slots=8)
        rep = BX.abstention_report(db, "fusion-primary")
        self.assertTrue(all(x["verdict"] == "INSUFFICIENT_EVIDENCE" for x in rep["by_reason"].values()))

    def test_report_changes_nothing(self):
        db = world(4, S.Abstain(missed=MISS), slots=200)
        before = [db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("fusion_decisions", "brain_reflections", "brain_skills", "brain_skill_events")]
        BX.abstention_report(db, "fusion-primary")
        after = [db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("fusion_decisions", "brain_reflections", "brain_skills", "brain_skill_events")]
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
