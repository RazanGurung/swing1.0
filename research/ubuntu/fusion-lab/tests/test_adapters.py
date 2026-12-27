"""Every engine adapter against valid, missing, stale, future-dated, corrupt, unsupported, mismatched and non-prospective inputs."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import common  # noqa: F401
import adapters as A
import fixtures as F
from configuration import Paths, load_protocol

PROTO, _ = load_protocol()
B = F.B
SLOT, TARGET = 398, 400 * F.B
NOW = F.B * 399 + 900_000
AGE = PROTO["decision"]["engine_input_max_age_ms"]


class AdapterBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fusion-ad-"))
        self.home = self.tmp / "home"
        self.w = F.World.__new__(F.World)           # a bare world: only the published-snapshot helpers are needed
        self.w.home = self.home
        self.paths = Paths(self.home / "fusion-lab", self.home)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def corrupt(self, path, text="{not json"):
        path.write_text(text)


class Envelope(AdapterBase):
    def test_statuses(self):
        p = self.w.weighting(NOW, SLOT)
        self.assertEqual(A.read_envelope(p, NOW, AGE, "weighting").status, A.AVAILABLE)
        self.assertEqual(A.read_envelope(p.with_name("nope.json"), NOW, AGE, "weighting").status, A.MISSING)
        self.assertEqual(A.read_envelope(p, NOW + AGE + 3_600_000, AGE, "weighting").status, A.STALE)
        self.assertEqual(A.read_envelope(p, NOW - 2 * 3_600_000, AGE, "weighting").status, A.FUTURE)
        self.corrupt(p)
        self.assertEqual(A.read_envelope(p, NOW, AGE, "weighting").status, A.INVALID)
        p = self.w.weighting(NOW, SLOT)
        d = json.loads(p.read_text())
        d["schema_version"] = 2
        p.write_text(json.dumps(d))
        self.assertEqual(A.read_envelope(p, NOW, AGE, "weighting").status, A.INVALID)
        d.update(schema_version=1, production_activation=True)
        p.write_text(json.dumps(d))
        self.assertEqual(A.read_envelope(p, NOW, AGE, "weighting").status, A.INVALID, "a publication claiming production activation is refused")
        d.update(production_activation=False, mode="LIVE")
        p.write_text(json.dumps(d))
        self.assertEqual(A.read_envelope(p, NOW, AGE, "weighting").status, A.INVALID)

    def test_oversized_file_is_refused(self):
        p = self.w.weighting(NOW, SLOT)
        with open(p, "ab") as f:
            f.write(b" " * (A.MAX_BYTES + 1))
        self.assertEqual(A.read_envelope(p, NOW, AGE, "weighting").status, A.INVALID)


class Regime(AdapterBase):
    def at(self, **kw):
        self.w.regime_labels(NOW, **kw)
        return A.Regime(self.paths.engine_dirs["regime"]).at("BTC", NOW, NOW, AGE)

    def test_available_label_uses_only_published_labels(self):
        r = self.at()
        self.assertEqual((r.status, r.data["regime"]), (A.AVAILABLE, "sideways_normal"), "the newest label is not yet available 15 min after the candle closed")
        self.w.regime_labels(NOW + 3_600_000, regime="bullish_normal")
        r = A.Regime(self.paths.engine_dirs["regime"]).at("BTC", NOW + 3_600_000, NOW + 3_600_000, AGE)
        self.assertEqual(r.data["regime"], "bullish_normal")

    def test_future_available_label_is_never_used(self):
        r = self.at(avail_delay=3 * 3_600_000)               # the newest label becomes available three hours after `now`
        self.assertEqual((r.status, r.data["regime"]), (A.AVAILABLE, "sideways_normal"), "only the older, already-available label may be used")
        r = self.at(avail_delay=9 * 3_600_000)               # neither label is available yet
        self.assertEqual(r.status, A.MISSING)

    def test_unknown_is_an_abstention_not_a_label(self):
        r = self.at(regime="unknown", avail_delay=60_000)
        self.assertEqual(r.status, A.UNKNOWN_REGIME)
        self.assertIsNone(r.data["regime"])

    def test_stale_label_and_missing_file_and_bad_taxonomy(self):
        old = self.at(label_start=NOW - 30 * 3_600_000, avail_delay=1000)
        self.assertEqual(old.status, A.STALE)
        shutil.rmtree(self.paths.engine_dirs["regime"])
        self.assertEqual(A.Regime(self.paths.engine_dirs["regime"]).at("BTC", NOW, NOW, AGE).status, A.MISSING)
        p = self.w.regime_labels(NOW)
        d = json.loads(p.read_text())
        d["data"]["assets"]["BTC"]["labels"].append(dict(start_ms=NOW - 1, available_ms=NOW - 10, regime="made_up"))
        d["data"]["assets"]["BTC"]["labels"].append(dict(start_ms=NOW - 5, available_ms=NOW - 50_000_000, regime="bullish_low"))
        p.write_text(json.dumps(d))
        r = A.Regime(self.paths.engine_dirs["regime"]).at("BTC", NOW, NOW, AGE)
        self.assertEqual(r.data["regime"], "sideways_normal", "labels outside the taxonomy or available before they started are ignored")


class Weighting(AdapterBase):
    def get(self, slot=SLOT, **kw):
        self.w.weighting(NOW, SLOT, **kw)
        return A.weighting_input(self.paths.engine_dirs["weighting"], "BTC", slot, NOW, AGE, PROTO["decision"]["model_members"])

    def test_cases(self):
        self.assertEqual(self.get().status, A.AVAILABLE)
        self.assertEqual(self.get(slot=SLOT + 1).status, A.MISMATCH)
        self.assertEqual(self.get(fallback=True).status, A.FALLBACK)
        self.assertEqual(self.get(evidence="RECONSTRUCTED").status, A.INVALID)
        self.assertEqual(self.get(p=1.7).status, A.INVALID)
        self.assertEqual(self.get(weights={"price": 1.0}).status, A.INVALID)
        self.assertEqual(self.get(weights={m: -1.0 for m in PROTO["decision"]["model_members"]}).status, A.INVALID)
        self.assertEqual(self.get(weights={m: 0.0 for m in PROTO["decision"]["model_members"]}).status, A.INVALID)
        self.assertEqual(self.get(weights={**{m: 0.1 for m in PROTO["decision"]["model_members"]}, "price": float("nan")}).status, A.INVALID)


class Risk(AdapterBase):
    def get(self, target=TARGET, **kw):
        self.w.risk(NOW, TARGET, **kw)
        return A.risk_input(self.paths.engine_dirs["risk"], "BTC", target, NOW, AGE)

    def test_cases(self):
        r = self.get()
        self.assertEqual((r.status, r.data["maximum_feasible_leverage"]), (A.AVAILABLE, 12))
        self.assertEqual(self.get(target=TARGET + B).status, A.MISMATCH)
        self.assertEqual(self.get(rec=21).status, A.INVALID, "a recommendation above 20x is rejected, never clamped")
        self.assertEqual(self.get(feasible=100).status, A.INVALID)
        self.assertEqual(self.get(rec=-1).status, A.INVALID)
        self.assertEqual(self.get(evidence="HISTORICAL_RECONSTRUCTION").status, A.INVALID)
        self.assertEqual(self.get(decision="NO_TRADE", rec=0).data["decision"], "NO_TRADE")


class Execution(AdapterBase):
    def get(self, target=TARGET, **kw):
        self.w.execution(NOW, TARGET, **kw)
        return A.execution_input(self.paths.engine_dirs["execution"], "BTC", target, NOW, AGE)

    def test_cases(self):
        r = self.get(entry="staged", exit_="hybrid")
        self.assertEqual((r.status, r.data["entry_policy"], r.data["exit_policy"]), (A.AVAILABLE, "staged", "hybrid"))
        self.assertEqual(self.get(target=TARGET + B).status, A.MISMATCH)
        self.assertEqual(self.get(evidence="HISTORICAL_RECONSTRUCTION").status, A.INVALID)


class Rehab(AdapterBase):
    def test_levels(self):
        self.w.rehab(NOW, classifications={"price": "REJECTED", "activity": "UNDERPERFORMING", "combined": "REHABILITATION_IN_PROGRESS", "structure": "HEALTHY"}, outcomes={"levels": "REHABILITATION_SUCCESSFUL"})
        inp, lv = A.rehab_levels(self.paths.engine_dirs["rehabilitation"], "BTC", PROTO["decision"]["model_members"], NOW, AGE, PROTO)
        self.assertEqual(inp.status, A.AVAILABLE)
        self.assertEqual(lv["price"], "REJECTED")
        self.assertEqual(lv["activity"], "UNDER_REHABILITATION")
        self.assertEqual(lv["combined"], "UNDER_REHABILITATION")
        self.assertEqual(lv["structure"], "FUSION_RESEARCH_ELIGIBLE")
        self.assertEqual(lv["levels"], "PROSPECTIVELY_VALIDATED")
        self.assertEqual(lv["volume_reference"], "FUSION_RESEARCH_ELIGIBLE")

    def test_candidate_alone_never_restores_a_rejected_model(self):
        self.w.rehab(NOW, classifications={"price": "REJECTED"}, outcomes={"price": "REHABILITATION_REJECTED"})
        _, lv = A.rehab_levels(self.paths.engine_dirs["rehabilitation"], "BTC", ["price"], NOW, AGE, PROTO)
        self.assertEqual(lv["price"], "REJECTED")
        self.w.rehab(NOW, classifications={"price": "REJECTED"}, outcomes={"price": "REHABILITATION_SUCCESSFUL"})
        _, lv = A.rehab_levels(self.paths.engine_dirs["rehabilitation"], "BTC", ["price"], NOW, AGE, PROTO)
        self.assertEqual(lv["price"], "REJECTED", "a rejected model is not restored by a success claim in the same snapshot")

    def test_missing_snapshot_is_unavailable_not_healthy(self):
        inp, lv = A.rehab_levels(self.paths.engine_dirs["rehabilitation"], "BTC", ["price"], NOW, AGE, PROTO)
        self.assertEqual((inp.status, lv["price"]), (A.MISSING, "UNAVAILABLE"))


class Knowledge(AdapterBase):
    def test_veto_rules(self):
        pol = self.home / "knowledge-lab/state/public/policy.json"
        pol.parent.mkdir(parents=True)
        now = B * 399 + 900_000
        self.w.knowledge(now, SLOT, "BTC", "long")
        r = A.knowledge_input(pol, "BTC", SLOT, "long", now, B)
        self.assertEqual([x["test"] for x in r.data["active"]], ["trend_filter"])
        self.assertEqual(A.knowledge_input(pol, "BTC", SLOT, "short", now, B).data["active"], [])
        self.w.knowledge(now, SLOT, "BTC", "long", state="shadow")
        r = A.knowledge_input(pol, "BTC", SLOT, "long", now, B)
        self.assertEqual((r.data["active"], len(r.data["shadow"])), ([], 1), "shadow rules are informational, never a veto")
        self.assertEqual(A.knowledge_input(pol, "BTC", SLOT, "long", now + 10 * 60_000, B).status, A.STALE)
        pol.write_text("garbage")
        self.assertEqual(A.knowledge_input(pol, "BTC", SLOT, "long", now, B).status, A.MISSING)


class Gather(AdapterBase):
    def test_never_raises_and_reports_each_engine(self):
        got = A.gather(self.paths, PROTO, "BTC", SLOT, TARGET, NOW)
        self.assertEqual(set(got), {"regime", "weighting", "risk", "execution", "rehabilitation"})
        self.assertTrue(all(i.status == A.MISSING for i in got.values()))
        self.w.all_engines(NOW, SLOT)
        got = A.gather(self.paths, PROTO, "BTC", SLOT, TARGET, NOW)
        self.assertTrue(all(i.ok for i in got.values()), {k: (v.status, v.reason) for k, v in got.items()})


if __name__ == "__main__":
    unittest.main()

class RehabIdentity(AdapterBase):
    """Production model ids (Ubuntu compatibility): exact ids only, never a partial-token join with an adjusted or transition model."""

    def put(self, items):
        self.w.publish("rehabilitation", "models.json", None, NOW, 60_000, extra=dict(items=items))

    def levels(self, asset="BTC"):
        return A.rehab_levels(self.paths.engine_dirs["rehabilitation"], asset, PROTO["decision"]["model_members"], NOW, AGE, PROTO)[1]

    def test_exact_production_ids_match_and_lookalikes_do_not(self):
        self.put([dict(id="ml-direction-btc:price-adjusted", asset="BTC", classification="HEALTHY"), dict(id="ml-direction-btc:price", asset="BTC", classification="REJECTED"),
                  dict(id="analytical-volume-reference-btc", asset="BTC", classification="UNDERPERFORMING"), dict(id="analytical-levels-transition-btc", asset="BTC", classification="HEALTHY"),
                  dict(id="ml-direction-eth:activity", asset="ETH", classification="REJECTED")])
        lv = self.levels()
        self.assertEqual(lv["price"], "REJECTED")
        self.assertNotEqual(lv["volume_reference"], "UNAVAILABLE")
        self.assertEqual(lv["levels"], "UNAVAILABLE", "a transition model is a different model")
        self.assertEqual(lv["activity"], "UNAVAILABLE", "an ETH model is never used for BTC")
        self.assertEqual(self.levels("ETH")["activity"], "REJECTED")
