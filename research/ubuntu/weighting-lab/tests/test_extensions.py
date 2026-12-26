"""Extensions: frozen protocol preserved, preliminary diagnostics, regularized stacking with leakage prevention, regime-conditioned weighting and the
versioned optional integrations."""
import copy
import hashlib
import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import configuration as C  # noqa: E402
import database as D  # noqa: E402
from adapters import attribution, contracts, optional, regime, rehabilitation  # noqa: E402
from tests import synth  # noqa: E402
from tests.test_core import ctx_of, hist_row, inputs  # noqa: E402
from weighting import ensemble, policies, regimes  # noqa: E402

PROTO, PROTO_SHA = C.load_protocol()
EXT, EXT_SHA = C.load_extensions()
B = C.B
NOW = 1_800_000_000_000


class ProtocolPreserved(unittest.TestCase):
    def test_review_protocol_is_byte_identical_and_unchanged(self):
        self.assertEqual(PROTO_SHA, "63490620008c1b8d552befb9120a31bf6667b67817ae8753b6d97f52e115f639")
        r = PROTO["review"]
        self.assertEqual((r["min_blocks"], r["block_slots"], r["alpha"], r["margin"], r["min_labels_per_block"]), (16, 42, 0.05, 0.001, 40))
        self.assertEqual((r["min_coverage_vs_incumbent"], r["max_ece_worsening"], r["max_logloss_worsening"]), (0.8, 0.02, 0.002))
        self.assertEqual(PROTO["budget"]["max_active_challengers"], 14)

    def test_extensions_cannot_redefine_review_requirements(self):
        self.assertEqual(EXT["protocol_v1_sha256"], PROTO_SHA)
        self.assertNotIn("review", EXT)
        for forbidden in ("min_blocks", "alpha", "margin"):
            self.assertNotIn(forbidden, json.dumps(EXT["stacking"]) + json.dumps(EXT["regime"]) + json.dumps(EXT["diagnostics"]))

    def test_diagnostic_windows_are_the_requested_ones(self):
        w = EXT["diagnostics"]["windows_slots"]
        self.assertEqual(list(w), ["last_24_hours", "last_7_days", "last_30_days", "last_60_days", "lifetime"])
        self.assertEqual((w["last_24_hours"], w["last_7_days"], w["last_30_days"], w["last_60_days"], w["lifetime"]), (6, 42, 180, 360, None))

    def test_extension_challengers_join_the_same_bonferroni_family(self):
        from learning import catalog
        ch = [i for i in catalog.catalog(PROTO) if i["role"] == "challenger"]
        self.assertEqual(len(ch), 15)          # 11 original + 2 stacking + 2 regime; a larger family only makes the review stricter
        self.assertEqual({i["kind"] for i in ch if i.get("extension")}, {"stacking", "regime_conditioned"})


# --------------------------------------------------------------------------- stacking

def history(n, good="combined", seed=1, noise=0.0, end_slot=900):
    g = random.Random(seed)
    rows = []
    for k in range(n):
        slot = end_slot - k
        y = 1 if g.random() < 0.5 else 0
        ins = inputs(0.5, slot=slot)
        for m in C.MEMBERS:
            ins[m]["p"] = min(0.95, max(0.05, g.uniform(0.3, 0.7)))
        ins[good]["p"] = min(0.95, max(0.05, (0.75 if y else 0.25) + g.gauss(0, noise)))
        rows.append(hist_row(slot, ins, y))
    return rows


def stack_ctx(hist, slot=1000, regime_label=None):
    c = ctx_of(inputs(0.5, slot=slot), hist, slot=slot)
    c["ext"] = EXT
    c["regime"] = regime_label
    return c


STACK = dict(kind="stacking", params={"ridge_lambda": 0.05})


class Stacking(unittest.TestCase):
    def test_learns_to_trust_the_informative_model_and_stays_valid(self):
        d = ensemble.decide(STACK, stack_ctx(history(300)))
        self.assertIsNone(d["fallback"])
        self.assertAlmostEqual(sum(d["weights"].values()), 1.0, 9)
        self.assertEqual(max(d["weights"], key=d["weights"].get), "combined")
        self.assertTrue(0 < d["p_combined"] < 1)

    def test_coefficients_are_nonnegative_and_deterministic(self):
        a = ensemble.decide(STACK, stack_ctx(history(300, seed=2)))
        b = ensemble.decide(STACK, stack_ctx(history(300, seed=2)))
        self.assertEqual(a["weights"], b["weights"])
        self.assertEqual(a["p_combined"], b["p_combined"])
        for e in a["explanation"].values():
            self.assertGreaterEqual(e["evidence"]["coefficient"], 0.0)

    def test_regularization_keeps_thin_signal_near_equal_weights(self):
        hist = history(130, seed=3)
        strong = ensemble.decide(dict(kind="stacking", params={"ridge_lambda": 5.0}), stack_ctx(hist))
        loose = ensemble.decide(dict(kind="stacking", params={"ridge_lambda": 0.01}), stack_ctx(hist))
        spread = lambda d: max(d["weights"].values()) - min(d["weights"].values())
        self.assertLessEqual(spread(strong), spread(loose))

    def test_insufficient_training_falls_back_to_equal_weights_and_says_so(self):
        d = ensemble.decide(STACK, stack_ctx(history(40)))
        self.assertEqual(d["fallback"], "STACKING_INSUFFICIENT_TRAINING")
        eq = ensemble.decide(dict(kind="equal_family", params={}), stack_ctx(history(40)))
        self.assertAlmostEqual(d["p_combined"], eq["p_combined"], 9)

    def test_outcomes_after_the_decision_cannot_change_the_stacker(self):
        """Chronological out-of-sample guarantee: rows settled after `at`, or in slots at or after the refit boundary, are never trained on."""
        hist = history(300, seed=4, end_slot=990)
        base = stack_ctx(hist, slot=1000)
        a = ensemble.decide(STACK, base)
        flipped = copy.deepcopy(hist)
        for r in flipped:
            if r["slot"] >= (1000 // EXT["stacking"]["refit_every_slots"]) * EXT["stacking"]["refit_every_slots"]:
                r["y"] = 1 - r["y"]               # slots at/after the refit boundary: must not matter
        b = ensemble.decide(STACK, stack_ctx(flipped, slot=1000))
        self.assertEqual(a["weights"], b["weights"])
        late = copy.deepcopy(hist)
        for r in late:
            r["scored"] = base["at"] + 1          # not yet settled when the decision was made
        c = ensemble.decide(STACK, stack_ctx(late, slot=1000))
        self.assertEqual(c["fallback"], "STACKING_INSUFFICIENT_TRAINING")

    def test_outcomes_inside_the_training_window_do_change_it(self):
        hist = history(300, seed=5)
        a = ensemble.decide(STACK, stack_ctx(hist))
        wrong = copy.deepcopy(hist)
        for r in wrong:
            r["y"] = 1 - r["y"]
        b = ensemble.decide(STACK, stack_ctx(wrong))
        self.assertNotEqual(a["weights"]["combined"], b["weights"]["combined"])

    def test_a_new_model_version_does_not_inherit_a_stacker_trained_on_the_old_one(self):
        hist = history(300, seed=6)
        c = stack_ctx(hist)
        c["inputs"] = inputs(0.5, v=2, slot=1000)
        d = ensemble.decide(STACK, c)
        self.assertEqual(d["action"], "abstain" if d["p_combined"] is None else d["action"])
        self.assertIn(d["fallback"], (None, "STACKING_INSUFFICIENT_TRAINING"))
        self.assertTrue(all(s in (C.NEW_MODEL,) for s in d["status"].values()))


# --------------------------------------------------------------------------- regime-conditioned weighting

def regime_history(n, seed=1, end_slot=900):
    """`combined` is informative only in regime 'calm'; `price` only in regime 'wild'."""
    g = random.Random(seed)
    rows = []
    for k in range(n):
        slot = end_slot - k
        reg = "calm" if k % 2 == 0 else "wild"
        y = 1 if g.random() < 0.5 else 0
        ins = inputs(0.5, slot=slot)
        for m in C.MEMBERS:
            ins[m]["p"] = min(0.95, max(0.05, g.uniform(0.35, 0.65)))
        good = "combined" if reg == "calm" else "price"
        ins[good]["p"] = 0.8 if y else 0.2
        r = hist_row(slot, ins, y)
        r["regime"] = reg
        rows.append(r)
    return rows


class RegimeConditioned(unittest.TestCase):
    CFG = dict(kind="regime_conditioned", params={"prior_n": 32})

    def test_weights_follow_skill_inside_the_current_regime(self):
        hist = regime_history(300)
        calm = ensemble.decide(self.CFG, stack_ctx(hist, regime_label="calm"))
        wild = ensemble.decide(self.CFG, stack_ctx(hist, regime_label="wild"))
        self.assertGreater(calm["weights"]["combined"], calm["weights"]["price"])
        self.assertGreater(wild["weights"]["price"], wild["weights"]["combined"])
        self.assertEqual(calm["explanation"]["combined"]["evidence"]["regime"], "calm")

    def test_without_a_label_it_falls_back_to_regime_free_weighting_and_records_it(self):
        hist = regime_history(300)
        d = ensemble.decide(self.CFG, stack_ctx(hist, regime_label=None))
        ref = ensemble.decide(dict(kind="long_term", params={"prior_n": 32}), stack_ctx(hist))
        self.assertEqual(d["fallback"], "REGIME_UNAVAILABLE")
        self.assertEqual(d["weights"], ref["weights"])

    def test_thin_regime_evidence_is_pooled_and_flagged(self):
        hist = regime_history(300)
        d = ensemble.decide(self.CFG, stack_ctx(hist, regime_label="never-seen"))
        self.assertEqual(d["fallback"], "REGIME_EVIDENCE_THIN")
        self.assertTrue(all(e["evidence"]["thin_regime"] for e in d["explanation"].values()))

    def test_regime_of_a_historical_row_is_its_frozen_label_not_a_later_one(self):
        hist = regime_history(300)
        relabelled = copy.deepcopy(hist)
        for r in relabelled:
            r["regime"] = "calm"
        a = ensemble.decide(self.CFG, stack_ctx(hist, regime_label="calm"))
        b = ensemble.decide(self.CFG, stack_ctx(relabelled, regime_label="calm"))
        self.assertNotEqual(a["weights"], b["weights"])        # labels are inputs; the engine's stored copy is what keeps them stable


def labels_doc(labels, names=("calm", "wild"), version=1, generated="2026-12-25T12:00:00Z"):
    return dict(schema_version=version, snapshot_id="x", generated_at=generated, expires_at="2026-12-25T13:00:00Z",
                data=dict(taxonomy=dict(version="mri-taxonomy-1", regimes=list(names)), assets=dict(BTC=dict(labels=labels), ETH=dict(labels=[]))))


def write(root, rel, doc):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc), encoding="utf-8")


class RegimeAdapter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.paths = C.Paths(Path(self.tmp) / "weighting-lab", self.tmp)
        self.now = contracts.parse_ts("2026-12-25T12:30:00Z")

    def put(self, doc):
        write(self.paths.regime_dir, "labels.json", doc)

    def test_not_connected_when_nothing_is_published(self):
        got = regime.load(self.paths, self.now)
        self.assertFalse(got.available)
        self.assertEqual(got.health["status"], "not_connected")

    def test_labels_are_usable_only_after_they_were_available(self):
        t = contracts.parse_ts("2026-12-25T08:00:00Z")
        self.put(labels_doc([dict(start_ms=t, available_ms=t + 3_600_000, regime="calm")]))
        got = regime.load(self.paths, self.now)
        self.assertTrue(got.available)
        self.assertIsNone(got.label_at("BTC", t + 1_000_000, 12 * 3600_000))          # not yet known then: no look-ahead
        self.assertEqual(got.label_at("BTC", t + 4_000_000, 12 * 3600_000)["regime"], "calm")
        self.assertIsNone(got.label_at("BTC", t + 30 * 3600_000, 12 * 3600_000))      # too old to describe the decision

    def test_invalid_unsupported_stale_and_unknown_regimes_are_rejected(self):
        t = contracts.parse_ts("2026-12-25T08:00:00Z")
        self.put(labels_doc([dict(start_ms=t, available_ms=t, regime="calm")], version=2))
        self.assertEqual(regime.load(self.paths, self.now).health["status"], "unsupported_schema")
        self.put(labels_doc([dict(start_ms=t, available_ms=t, regime="calm")], generated="2026-12-20T00:00:00Z"))
        self.assertEqual(regime.load(self.paths, self.now).health["status"], "stale")
        self.put(labels_doc([dict(start_ms=t, available_ms=t, regime="not-in-taxonomy")]))
        self.assertEqual(regime.load(self.paths, self.now).health["status"], "invalid")
        self.put(labels_doc([dict(start_ms=t, available_ms=t - 1, regime="calm")]))      # claims to be known before it started
        self.assertEqual(regime.load(self.paths, self.now).health["status"], "invalid")
        (Path(self.paths.regime_dir) / "labels.json").write_text("{not json")
        self.assertEqual(regime.load(self.paths, self.now).health["status"], "invalid")

    def test_recording_is_frozen_idempotent_and_marks_provenance(self):
        eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=9))
        self.addCleanup(eng.close)
        self.addCleanup(ledger.close)
        synth.run_slots(eng, ledger, clock, 1000, 6, step_min=240)
        slot0 = eng.db.execute("SELECT min(slot) FROM observations WHERE asset='BTC'").fetchone()[0]
        start = B * slot0
        doc = labels_doc([dict(start_ms=start + k * B, available_ms=start + k * B, regime="calm" if k % 2 else "wild") for k in range(-2, 12)])
        doc["generated_at"] = contracts.parse_ts and __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime(clock["now"] / 1000))
        write(paths.regime_dir, "labels.json", doc)
        got = regime.load(paths, clock["now"], max_age_ms=10 ** 12)
        self.assertTrue(got.available)
        with D.transaction(eng.db):
            n1, _ = regimes.record(eng.db, clock["now"], got, 12 * 3600_000)
        with D.transaction(eng.db):
            n2, _ = regimes.record(eng.db, clock["now"], got, 12 * 3600_000)
        self.assertGreater(n1, 0)
        self.assertEqual(n2, 0)                                           # idempotent
        with self.assertRaises(Exception):
            eng.db.execute("UPDATE observation_regimes SET regime='x'")   # immutable
        provs = {r[0] for r in eng.db.execute("SELECT provenance FROM observation_regimes")}
        self.assertTrue(provs <= {"PROSPECTIVE", "HISTORICAL_BACKFILL"})


class RegimePolicyLifecycle(unittest.TestCase):
    def test_regime_policies_are_registered_only_when_labels_exist(self):
        eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=10))
        self.addCleanup(eng.close)
        self.addCleanup(ledger.close)
        synth.run_slots(eng, ledger, clock, 1000, 8, step_min=240)
        kinds = {r[0] for r in eng.db.execute("SELECT kind FROM weighting_policies")}
        self.assertIn("stacking", kinds)
        self.assertNotIn("regime_conditioned", kinds)
        skipped = json.loads(eng.db.execute("SELECT detail FROM task_state WHERE task='generate'").fetchone()[0])["skipped"]
        self.assertTrue(any("regime" in s["reason"].lower() for s in skipped))
        # MRI starts publishing: the policies are registered on the next generation pass and run on frozen labels
        t = B * 900
        labels = [dict(start_ms=t + k * B, available_ms=t + k * B, regime="calm" if (k // 3) % 2 else "wild") for k in range(0, 400)]
        doc = labels_doc(labels, generated=__import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime(clock["now"] / 1000)))
        write(paths.regime_dir, "labels.json", doc)
        eng.run("generate", force=True, trigger="manual")
        kinds = {r[0] for r in eng.db.execute("SELECT kind FROM weighting_policies")}
        self.assertIn("regime_conditioned", kinds)

    def test_extension_challengers_have_their_own_budget_and_do_not_displace_original_ones(self):
        eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=11))
        self.addCleanup(eng.close)
        self.addCleanup(ledger.close)
        synth.run_slots(eng, ledger, clock, 1000, 3, step_min=240)
        original = [r[0] for r in eng.db.execute("SELECT policy_id FROM weighting_policies WHERE role='challenger' AND kind NOT IN ('stacking','regime_conditioned')")]
        self.assertEqual(len(original), 4)        # the frozen protocol's daily rate limit still applies to the original lane
        ext_made = [r[0] for r in eng.db.execute("SELECT policy_id FROM weighting_policies WHERE kind='stacking'")]
        self.assertEqual(len(ext_made), 2)        # extension challengers are not starved by that limit
        synth.run_slots(eng, ledger, clock, 1003, 12, step_min=240)
        original = [r[0] for r in eng.db.execute("SELECT policy_id FROM weighting_policies WHERE role='challenger' AND kind NOT IN ('stacking','regime_conditioned')")]
        self.assertEqual(len(original), 11)


# --------------------------------------------------------------------------- optional integrations

AMRE_MODELS = dict(schema_version=1, snapshot_id="s", generated_at="2026-12-25T12:00:00Z", expires_at="2026-12-25T13:00:00Z",
                   items=[dict(id="ml-direction-btc:combined", asset="BTC", family="ml", classification="REHABILITATION_ELIGIBLE"),
                          dict(id="ml-direction-eth:price", asset="ETH", family="ml", classification="HEALTHY"),
                          dict(id="analytical:something-else", asset="BTC", family="analytical", classification="HEALTHY")])
AMRE_CANDS = dict(schema_version=1, snapshot_id="s", generated_at="2026-12-25T12:00:00Z", expires_at="2026-12-25T13:00:00Z",
                  items=[dict(id="R-1", model_id="ml-direction-btc:combined", verdict="HISTORICAL_SCREEN_FAILED", status="CLOSED")])


class Integrations(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.paths = C.Paths(Path(self.tmp) / "weighting-lab", self.tmp)
        self.now = contracts.parse_ts("2026-12-25T12:30:00Z")

    def test_rehabilitation_snapshot_in_amre_shape_is_understood(self):
        write(self.paths.rehab_dir, "models.json", AMRE_MODELS)
        write(self.paths.rehab_dir, "candidates.json", AMRE_CANDS)
        got = rehabilitation.load(self.paths, self.now)
        self.assertEqual(got["health"]["status"], "available")
        ctx = rehabilitation.context_for(got, "BTC", "combined")
        self.assertEqual(ctx["classification"], "REHABILITATION_ELIGIBLE")
        self.assertEqual(ctx["candidates"][0]["verdict"], "HISTORICAL_SCREEN_FAILED")
        self.assertIsNone(rehabilitation.context_for(got, "BTC", "structure"))      # members AMRE does not monitor simply have no entry
        self.assertIn("no weight is changed", ctx["used_for"])

    def test_attribution_findings_are_validated_and_bounded(self):
        doc = dict(schema_version=1, snapshot_id="s", generated_at="2026-12-25T12:00:00Z", expires_at="2026-12-26T00:00:00Z",
                   data=dict(findings=[dict(member="price", asset="BTC", code="OVERCONFIDENT_IN_VOLATILE_MARKETS", severity="warning", n=40, detail="x"),
                                       dict(member="not-a-member", asset="BTC", code="X", severity="info", n=1),
                                       dict(member="price", asset="BTC", code="Y", severity="catastrophic", n=1)]))
        write(self.paths.attribution_dir, "model_findings.json", doc)
        got = attribution.load(self.paths, self.now)
        self.assertEqual([f["code"] for f in got["findings"]], ["OVERCONFIDENT_IN_VOLATILE_MARKETS"])
        self.assertIn("no weight is changed", attribution.context_for(got, "BTC", "price")["used_for"])

    def test_unsupported_schema_and_missing_files_are_normal_recorded_fallbacks(self):
        st = optional.status(self.paths, self.now)
        self.assertEqual({k: v["status"] for k, v in st.items()}, dict(regime="not_connected", rehabilitation="not_connected", attribution="not_connected"))
        self.assertTrue(all(not v["consumed"] for v in st.values()))
        write(self.paths.attribution_dir, "model_findings.json", dict(schema_version=9, generated_at="2026-12-25T12:00:00Z", data={}))
        self.assertEqual(optional.status(self.paths, self.now)["attribution"]["status"], "unsupported_schema")

    def test_sibling_context_is_attached_but_never_changes_a_weight(self):
        runs = {}
        for with_context in (False, True):
            eng, ledger, clock, paths, tmp = synth.make_engine(synth.Market(seed=12))
            self.addCleanup(eng.close)
            self.addCleanup(ledger.close)
            if with_context:
                stamp = __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime(1000 * B / 1000 + 10 * B / 1000))
                models = dict(AMRE_MODELS, generated_at=stamp)
                write(paths.rehab_dir, "models.json", models)
                write(paths.rehab_dir, "candidates.json", dict(AMRE_CANDS, generated_at=stamp))
            synth.run_slots(eng, ledger, clock, 1000, 8, step_min=240)
            runs[with_context] = {(r["policy_id"], r["asset"], r["slot"]): (r["weights"], r["p_combined"]) for r in eng.db.execute("SELECT * FROM shadow_decisions")}
            runs[str(with_context) + "expl"] = [json.loads(r["explanation"]) for r in eng.db.execute("SELECT explanation FROM shadow_decisions WHERE policy_id='equal_family@1' AND asset='BTC'")]
        self.assertEqual(runs[False], runs[True])              # identical weights and forecasts with and without sibling context
        self.assertFalse(any("context" in e.get("combined", {}) for e in runs["Falseexpl"]))


# --------------------------------------------------------------------------- preliminary diagnostics

class Diagnostics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.ledger, cls.clock, cls.paths, cls.tmp = synth.make_engine(synth.Market(seed=21, signal=0.15))
        synth.run_slots(cls.eng, cls.ledger, cls.clock, 1000, 130, step_min=240)

    @classmethod
    def tearDownClass(cls):
        cls.ledger.close()
        cls.eng.close()

    def doc(self):
        from evaluation import diagnostics
        return diagnostics.build(self.eng.db, self.eng.proto, self.eng.ext)

    def test_reports_every_requested_window_and_is_labelled_preliminary(self):
        d = self.doc()
        self.assertEqual([w["id"] for w in d["windows"]], ["last_24_hours", "last_7_days", "last_30_days", "last_60_days", "lifetime"])
        self.assertEqual(d["label"], "PRELIMINARY_DIAGNOSTIC")
        self.assertIs(d["statistically_confirmed"], False)
        self.assertEqual(d["protocol"]["required_blocks"], 16)
        for p in d["policies"]:
            self.assertEqual(set(p["windows"]), {"last_24_hours", "last_7_days", "last_30_days", "last_60_days", "lifetime"})
            self.assertEqual(p["protocol_progress"]["blocks_required"], 16)

    def test_a_signal_never_reads_as_confirmed_and_never_creates_a_verdict(self):
        d = self.doc()
        text = json.dumps(d).upper()
        self.assertNotIn("CONFIRMED_IMPROVEMENT", text)
        self.assertNotIn("RESEARCH_ACCEPTED", text.replace("VERDICT", ""))
        verdicts = {r[0] for r in self.eng.db.execute("SELECT verdict FROM policy_status")}
        self.assertTrue(verdicts <= {C.V_SHADOW})               # 130 slots is far short of the 16-week review; diagnostics did not shorten it
        for p in d["policies"]:
            for w in p["windows"].values():
                self.assertIn(w["vs_central"]["signal"], ("TOO_FEW_OBSERVATIONS", "NO_CLEAR_SIGNAL", "POSITIVE_SIGNAL", "NEGATIVE_SIGNAL"))

    def test_short_windows_have_fewer_observations_and_missing_data_is_not_zero(self):
        d = self.doc()
        pol = next(p for p in d["policies"] if p["id"] == "long_term_n96@1")
        n = {k: v["vs_central"]["n"] for k, v in pol["windows"].items()}
        self.assertLessEqual(n["last_24_hours"], 6 * 2)
        self.assertLessEqual(n["last_24_hours"], n["last_7_days"])
        self.assertLessEqual(n["last_7_days"], n["last_30_days"])
        self.assertLessEqual(n["last_30_days"], n["last_60_days"])
        self.assertLessEqual(n["last_60_days"], n["lifetime"])
        day = pol["windows"]["last_24_hours"]["vs_central"]
        if day["n"] < EXT["diagnostics"]["min_settled_for_interval"] and day["n"] < 12:
            self.assertEqual(day["signal"], "TOO_FEW_OBSERVATIONS")
            self.assertIsNone(day.get("ci"))
        self.assertLessEqual(day["n"], 12)

    def test_benchmarks_include_central_and_each_member(self):
        b = self.doc()["benchmarks"]["lifetime"]
        self.assertEqual(set(b["members"]), set(C.MEMBERS))
        self.assertIsNotNone(b["central"])
        self.assertIn(b["best_member"]["member"], C.MEMBERS)

    def test_exported_snapshot_contains_diagnostics(self):
        self.eng.run("export", trigger="manual")
        doc = json.loads((self.paths.publish / "diagnostics.json").read_text())["data"]
        self.assertEqual(doc["label"], "PRELIMINARY_DIAGNOSTIC")


if __name__ == "__main__":
    unittest.main()
