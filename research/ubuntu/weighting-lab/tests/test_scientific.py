"""Scientific-integrity tests. Controlled synthetic shadow records are written straight into a temporary database so each scenario has a
known truth. None of this data can reach production reports (separate temporary directories, separate protocol version)."""
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
from evaluation import review as R  # noqa: E402
from learning import catalog  # noqa: E402
from tests import synth  # noqa: E402
from weighting import ensemble, replay  # noqa: E402
from weighting.history import settled_before  # noqa: E402

B = C.B
PROTO = json.loads(synth.small_protocol(tempfile.mkdtemp()).read_text())


def new_db():
    tmp = tempfile.mkdtemp(prefix="dmwe-sci-")
    db = D.open_engine_db(Path(tmp) / "w.db")
    now = 1
    for it in catalog.catalog(PROTO):
        db.execute("INSERT INTO weighting_policies(policy_id,kind,config,config_hash,created_ms,role) VALUES(?,?,?,?,?,?)", (it["id"], it["kind"], C.dump(it["config"]), it["config_hash"], now, it["role"]))
    return db


def seed(db, policy, gen, slots=range(1000, 1000 + 20 * 12), assets=C.ASSETS, seed_=0):
    """gen(rng, truth_q) -> (incumbent_p, policy_p, equal_p, action) with y drawn from truth_q."""
    g = random.Random(seed_)
    for slot in slots:
        for asset in assets:
            q = 0.5 + g.uniform(-0.2, 0.2)
            y = 1 if g.random() < q else 0
            ip, pp, ep, act = gen(g, q, y)
            at = B * (slot + 1) + 1_800_000
            db.execute("INSERT OR IGNORE INTO observations(asset,slot,at_ms,inputs,inputs_digest,central_p,central_decision,central_weights,central_samples,ingested_ms,y,scored_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (asset, slot, at, "{}", f"d{slot}{asset}", ip, "long" if ip > .5 else "short", "{}", "{}", at, y, B * (slot + 4) + 60_000))
            for pid, p, a in ((policy, pp, act), ("equal_family@1", ep, "long" if ep > .5 else "short")):
                db.execute("INSERT OR IGNORE INTO shadow_decisions(policy_id,asset,slot,registered_ms,evidence_cutoff_ms,weights,explanation,eligible,excluded,p_original,p_combined,action,family_p) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (pid, asset, slot, at, at, "{}", "{}", "[]", "{}", p, p, a, "{}"))


def clip(x):
    return min(0.97, max(0.03, x))


class Review(unittest.TestCase):
    def verdict(self, gen, policy="long_term_n32@1", family=11, **kw):
        db = new_db()
        self.addCleanup(db.close)
        seed(db, policy, gen, **kw)
        return R.review(db, 10 ** 13, PROTO, policy, family)

    def test_genuinely_better_policy_is_accepted(self):
        # incumbent uses a noisy view of the truth; the policy sees it much more clearly; equal-family is as noisy as the incumbent
        r = self.verdict(lambda g, q, y: (clip(q + g.gauss(0, 0.2)), clip(q + g.gauss(0, 0.01)), clip(q + g.gauss(0, 0.2)), "long" if q > .5 else "short"))
        self.assertTrue(r["final"])
        self.assertEqual(r["verdict"], C.V_ACCEPTED, r["reason"])
        self.assertGreater(r["summary"]["ci"][0], 0)

    def test_genuinely_worse_policy_is_degraded(self):
        r = self.verdict(lambda g, q, y: (clip(q + g.gauss(0, 0.01)), clip(q + g.gauss(0, 0.25)), clip(q + g.gauss(0, 0.01)), "long"))
        self.assertEqual(r["verdict"], C.V_DEGRADED, r["reason"])

    def test_equal_policy_is_not_accepted_and_false_positive_rate_is_controlled(self):
        accepted = 0
        trials = 30
        for s in range(trials):
            r = self.verdict(lambda g, q, y: (clip(q + g.gauss(0, 0.08)), clip(q + g.gauss(0, 0.08)), clip(q + g.gauss(0, 0.08)), "long"), seed_=s)
            accepted += r["verdict"] == C.V_ACCEPTED
            self.assertIn(r["verdict"], (C.V_NONE, C.V_DEGRADED, C.V_REJECTED, C.V_ACCEPTED))
        self.assertLessEqual(accepted / trials, 0.10, "luck must not be accepted more often than the family-adjusted alpha allows")

    def test_incomplete_window_is_not_a_verdict(self):
        db = new_db()
        self.addCleanup(db.close)
        seed(db, "recency_h24@1", lambda g, q, y: (clip(q + g.gauss(0, 0.1)), clip(q + g.gauss(0, 0.01)), clip(q), "long"), slots=range(1000, 1000 + 30))
        r = R.review(db, 10 ** 13, PROTO, "recency_h24@1", 11)
        self.assertFalse(r["final"])
        self.assertEqual(r["verdict"], C.V_SHADOW)
        self.assertIn("not a verdict", r["reason"])
        self.assertEqual(R.review(new_db(), 1, PROTO, "recency_h24@1", 1)["verdict"], C.V_INSUFFICIENT)

    def test_selective_coverage_cannot_fake_success(self):
        """Better Brier, but the policy abstains on most opportunities: coverage versus the incumbent must veto acceptance."""
        r = self.verdict(lambda g, q, y: (clip(q + g.gauss(0, 0.2)), clip(q + g.gauss(0, 0.01)), clip(q + g.gauss(0, 0.2)), "long" if g.random() < 0.3 else "abstain"))
        self.assertNotEqual(r["verdict"], C.V_ACCEPTED)
        self.assertTrue(r["summary"]["protected_failures"])
        self.assertEqual(r["verdict"], C.V_REJECTED)

    def test_beating_incumbent_but_not_equal_family_is_not_accepted(self):
        r = self.verdict(lambda g, q, y: (clip(q + g.gauss(0, 0.2)), clip(q + g.gauss(0, 0.06)), clip(q + g.gauss(0, 0.01)), "long" if q > .5 else "short"))
        self.assertNotEqual(r["verdict"], C.V_ACCEPTED)

    def test_financial_evidence_is_never_invented(self):
        r = self.verdict(lambda g, q, y: (clip(q), clip(q), clip(q), "long"))
        self.assertEqual(r["summary"]["financial"]["status"], "NOT_CONNECTED")


class Anti_Leakage(unittest.TestCase):
    def test_future_outcomes_cannot_change_an_earlier_weight(self):
        """Two ledgers are identical except for outcomes that had not settled when slot 1040 was decided; the stored outcome is immutable,
        so the comparison is made across two databases."""
        def build(flip_future):
            db = new_db()
            self.addCleanup(db.close)
            g = random.Random(2)
            for slot in range(1000, 1060):
                at = B * (slot + 1) + 1_800_000
                ins = {m: dict(p=clip(0.5 + g.gauss(0, 0.1)), v=1, issued=at - 60_000) for m in C.MEMBERS}
                y = g.randint(0, 1)
                if flip_future and slot >= 1038:       # slot 1037 settled before the decision at slot 1040; 1038 onward had not
                    y = 1 - y
                db.execute("INSERT INTO observations(asset,slot,at_ms,inputs,inputs_digest,central_p,central_decision,central_weights,central_samples,ingested_ms,y,scored_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           ("BTC", slot, at, json.dumps(ins), f"d{slot}", .5, "long", "{}", "{}", at, y, B * (slot + 4) + 60_000))
            probe = db.execute("SELECT * FROM observations WHERE slot=1040").fetchone()
            ctx = dict(asset="BTC", slot=1040, at=probe["at_ms"], inputs=json.loads(probe["inputs"]), history=settled_before(db, "BTC", probe["at_ms"]), proto=PROTO, prev=None)
            return ctx, probe
        (c1, probe), (c2, _) = build(False), build(True)
        for kind, params in (("recency", dict(half_life_slots=24, prior_n=32)), ("long_term", dict(prior_n=32)), ("online_hedge", dict(eta=2.0)),
                             ("diversity", dict(strength=1.0, prior_n=32)), ("hybrid", dict(blend=0.5))):
            cfg = dict(kind=kind, params=params, constrained=True)
            self.assertEqual(ensemble.decide(cfg, c1)["weights"], ensemble.decide(cfg, c2)["weights"], kind)
        ids = {h["slot"] for h in c1["history"]}
        self.assertTrue(all(sl + 4 <= probe["at_ms"] // B for sl in ids))
        self.assertNotIn(1040, ids)

    def test_replay_matches_stepwise_information_set(self):
        m = synth.Market(seed=9, signal=0.2)
        obs = []
        for slot in range(1000, 1220):
            at = B * (slot + 1) + 1_800_000
            f = m.forecasts("BTC", slot)
            obs.append(dict(asset="BTC", slot=slot, at=at, inputs={k: dict(p=v, v=1, issued=at - 60_000) for k, v in f.items()}, y=m.truth("BTC", slot)[1],
                            scored=B * (slot + 4) + 60_000, central_p=0.5, central_decision="long"))
        rows, state = replay.replay(obs, dict(kind="recency", params=dict(half_life_slots=24, prior_n=32), constrained=True), PROTO)
        self.assertEqual(state, "COMPLETE")
        self.assertGreater(len(rows), 50)
        first = rows[0]["slot"]
        self.assertGreaterEqual(first, 1000 + PROTO["replay"]["min_history_slots"])
        s = replay.summarize(rows, PROTO)
        self.assertEqual(s["provenance"], "HISTORICAL_RECONSTRUCTION")

    def test_new_model_version_inherits_nothing(self):
        at = B * 1001 + 1_800_000
        old = {m: dict(p=0.9, v=1, issued=at - 1) for m in C.MEMBERS}
        hist = [dict(slot=900 - k, at=0, inputs=old, y=1, scored=0) for k in range(100)]
        new = {m: dict(p=0.5, v=2, issued=at - 1) for m in C.MEMBERS}
        st = ensemble.eligibility(dict(asset="BTC", slot=1000, at=at, inputs=new, history=hist, proto=PROTO))
        self.assertTrue(all(v[0] == C.NEW_MODEL for v in st.values()))


class Scenarios(unittest.TestCase):
    def run_policy(self, market, policies_, slots=150):
        eng, ledger, clock, paths, tmp = synth.make_engine(market)
        self.addCleanup(eng.close)
        self.addCleanup(ledger.close)
        synth.run_slots(eng, ledger, clock, 1000, slots, step_min=240)
        out = {}
        for pid in policies_:
            rows = R.paired_rows(eng.db, pid)
            out[pid] = R.compare(rows, "ip", eng.proto) if rows else None
        return eng, out

    def test_no_signal_market_accepts_nothing(self):
        eng, out = self.run_policy(synth.Market(seed=21, signal=0.0), ["long_term_n32@1", "recency_h24@1"], slots=130)
        self.assertEqual(eng.db.execute("select count(*) from policy_status where verdict='RESEARCH_ACCEPTED'").fetchone()[0], 0)
        self.assertEqual(json.loads((eng.paths.publish / "performance.json").read_text())["data"]["conclusion"].split(":")[0] in ("RESEARCH ACCEPTED",), False)

    def test_deteriorating_model_is_flagged(self):
        from weighting import analysis
        g = random.Random(5)
        hist = []
        for k in range(300):
            y = g.randint(0, 1)
            good = clip(0.5 + (0.15 if y else -0.15) + g.gauss(0, 0.03)) if k < 200 else clip(0.5 + g.gauss(0, 0.15))
            ins = {m: dict(p=0.5, v=1, issued=1) for m in C.MEMBERS}
            ins["price"]["p"] = good
            hist.append(dict(slot=k, at=0, inputs=ins, y=y, scored=0))
        state, detail = analysis.deterioration(hist, "price", 1, PROTO)
        self.assertIn(state, ("DECLINING", "DEGRADED", "WATCHLIST"), detail)
        self.assertEqual(analysis.deterioration(hist[:20], "price", 1, PROTO)[0], "INSUFFICIENT_EVIDENCE")

    def test_all_models_poor_gives_no_special_trust(self):
        g = random.Random(6)
        hist = []
        for k in range(150):
            y = g.randint(0, 1)
            ins = {m: dict(p=clip(0.5 + g.gauss(0, 0.2)), v=1, issued=1) for m in C.MEMBERS}
            hist.append(dict(slot=800 - k, at=0, inputs=ins, y=y, scored=0))
        at = B * 1001 + 1_800_000
        cur = {m: dict(p=0.5, v=1, issued=at - 1) for m in C.MEMBERS}
        d = ensemble.decide(dict(kind="long_term", params={"prior_n": 32}, constrained=True), dict(asset="BTC", slot=1000, at=at, inputs=cur, history=hist, proto=PROTO, prev=None))
        self.assertLess(max(d["weights"].values()), 0.35, "no model earned concentrated trust")

    def test_overconfident_model_is_detected_by_calibration(self):
        from weighting import analysis
        g = random.Random(7)
        pairs = [(0.9 if g.random() < .5 else 0.1, g.randint(0, 1)) for _ in range(400)]       # extreme probabilities, coin-flip outcomes
        e = analysis.estimate(pairs, PROTO)
        self.assertTrue(e["overconfident"])
        self.assertGreater(e["ece"], 0.2)
        self.assertLess(e["skill_vs_coin"], 0)


if __name__ == "__main__":
    unittest.main()
