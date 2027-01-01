"""End-to-end: the REAL weighting, risk and entry/exit engines consume the labels the REAL MRI engine publishes.

Nothing is mocked: MRI classifies synthetic candles and publishes `labels.json` at every four-hour step (tests/e2e_snapshots.py); each sibling engine then runs
its own production code against its own synthetic Central ledger in a separate interpreter (each lab has its own top-level `configuration` module), reading
the same file it reads on the server. Every assertion about what the sibling recorded is re-derived from the published file, not from the sibling's own code.

Three situations are exercised for each engine: labels available, labels missing, labels stale (MRI stopped publishing for longer than the contract allows).
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import e2e_snapshots as SNAP  # noqa: E402

UBUNTU = HERE.parents[1]
B = 14_400_000
H12 = 12 * 3_600_000
DRIVERS = HERE / "e2e_drivers"


def run_driver(name, lab, *args, timeout=1500):
    out = Path(tempfile.mkdtemp(prefix="e2e-out-")) / f"{name}.json"
    cmd = [sys.executable, "-I", "-B", str(DRIVERS / f"{name}.py"), str(UBUNTU / lab), *map(str, args[:1]), str(out), *map(str, args[1:])]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise AssertionError(f"{name} driver failed:\n{r.stdout[-1500:]}\n{r.stderr[-2500:]}")
    return json.loads(out.read_text(encoding="utf-8"))


def snapshots(first_slot, last_slot):
    d = Path(tempfile.mkdtemp(prefix="mri-snaps-"))
    SNAP.build(d, first_slot, last_slot)
    return d


def load(snap_dir, key):
    return json.loads((Path(snap_dir) / f"{key}.json").read_text(encoding="utf-8"))["data"]


def expected_label(doc, asset, at_ms):
    """The contract's causal rule, re-derived from the published file: newest label whose period has started AND that was available by `at_ms`, no older than 12 h."""
    best = None
    for lab in doc["assets"][asset]["labels"]:
        if lab["start_ms"] <= at_ms and lab["available_ms"] <= at_ms and (best is None or lab["start_ms"] > best["start_ms"]):
            best = lab
    return None if best is None or at_ms - best["start_ms"] > H12 else best


def have_labs(*labs):
    return all((UBUNTU / lab).is_dir() for lab in labs)


@unittest.skipUnless(have_labs("weighting-lab"), "weighting-lab source tree is not next to this release")
class WeightingConsumesRegimes(unittest.TestCase):
    START, N, FROM, UNTIL = 1000, 120, 1015, 1085

    @classmethod
    def setUpClass(cls):
        cls.snap = snapshots(cls.START, cls.START + cls.N + 4)
        cls.res = run_driver("weighting", "weighting-lab", cls.snap, cls.START, cls.N, cls.FROM, cls.UNTIL)

    def test_engine_ran_every_cycle_without_failure(self):
        self.assertEqual(self.res["failures"], 0)
        self.assertEqual(self.res["modes"], ["SHADOW_ONLY"])

    def test_regime_policies_are_registered_only_once_labels_exist(self):
        first = self.res["phase"]["first_label"]
        reg = [p for p in self.res["policies"] if p["kind"] == "regime_conditioned"]
        self.assertGreaterEqual(len(reg), 2)
        for p in reg:
            self.assertGreaterEqual(p["created_ms"], first, "a regime policy must not exist before Market Regime Intelligence published usable labels")

    def test_every_recorded_regime_is_the_causally_available_published_label(self):
        rows = self.res["regimes"]
        self.assertGreater(len(rows), 100)
        published = {t: k for t, k in self.res["published"]}
        for r in rows:
            self.assertEqual(r["taxonomy"], "regime-v1")
            self.assertLessEqual(r["label_available_ms"], r["at_ms"], "a label computed after the decision must never be attached to it")
            self.assertLessEqual(r["label_start_ms"], r["at_ms"])
            key = published[r["recorded_ms"]]
            doc = load(self.snap, key)
            self.assertIn(r["regime"], doc["taxonomy"]["regimes"])
            want = expected_label(doc, r["asset"], r["at_ms"])
            self.assertIsNotNone(want, r)
            self.assertEqual((r["regime"], r["label_start_ms"], r["label_available_ms"]), (want["regime"], want["start_ms"], want["available_ms"]), r)
        self.assertGreaterEqual(len({r["regime"] for r in rows}), 2, "the synthetic market must exercise more than one regime")
        self.assertIn("PROSPECTIVE", {r["provenance"] for r in rows})

    def test_nothing_is_recorded_before_labels_exist_or_after_they_expire(self):
        first, last = self.res["phase"]["first_label"], self.res["phase"]["last_label"]
        for r in self.res["regimes"]:
            self.assertGreaterEqual(r["recorded_ms"], first)
            self.assertLessEqual(r["recorded_ms"], last + H12, "a label may be used for at most 12 h after MRI last published; later use would mean a stale file was accepted")

    def test_decisions_use_regimes_while_fresh_and_fall_back_when_stale_and_say_so(self):
        last = self.res["phase"]["last_label"]
        dec = self.res["decisions"]
        fresh = [d for d in dec if d["registered_ms"] <= last]
        stale = [d for d in dec if d["registered_ms"] > last + H12]
        self.assertTrue(any(d["fallback"] is None for d in fresh), "regime-conditioned weighting must actually use the label while it is fresh")
        self.assertGreater(len(stale), 20)
        self.assertTrue(all(d["fallback"] == "REGIME_UNAVAILABLE" for d in stale), "stale labels must fall back to regime-free weighting and record why")
        for d in dec:
            self.assertTrue(0.0 <= d["p_combined"] <= 1.0)

    def test_the_stale_file_is_reported_as_an_unusable_integration(self):
        last = self.res["phase"]["last_label"]
        inc = [i for i in self.res["incidents"] if i["kind"] == "integration_unusable"]
        self.assertTrue(inc)
        self.assertTrue(all(i["first_ms"] > last for i in inc))


@unittest.skipUnless(have_labs("risk-lab"), "risk-lab source tree is not next to this release")
class RiskConsumesRegimes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = snapshots(480, 545)
        cls.missing = run_driver("risk", "risk-lab", cls.snap, "missing")
        cls.live = run_driver("risk", "risk-lab", cls.snap, "available_then_stale")

    def test_without_labels_the_regime_policy_is_not_registered_and_everything_else_runs(self):
        ph = self.missing["phases"]["first"]
        self.assertNotIn("regime_adjusted@1", [p["policy_id"] for p in ph["policies"]])
        self.assertEqual(ph["context"], [])
        self.assertGreater(len(ph["decisions"]), 100)
        self.assertTrue(all(r["status"] == "COMPLETED" for r in ph["runs"]))

    def test_with_labels_each_opportunity_freezes_the_label_available_at_entry(self):
        ph = self.live["phases"]["first"]
        self.assertIn("regime_adjusted@1", [p["policy_id"] for p in ph["policies"]])
        doc = load(self.snap, self.live["published_key"])
        entries = {f"{o['asset']}:{o['start_ms']}": o for o in ph["opportunities"]}
        self.assertEqual(len(ph["context"]), len(entries))
        for c in ph["context"]:
            body = json.loads(c["body"])
            o = entries[c["ref"]]
            want = expected_label(doc, o["asset"], o["entry_at_ms"])
            self.assertEqual(body["regime"], want["regime"], c)
            self.assertEqual(body["taxonomy"], "regime-v1")
            self.assertEqual(body["provenance"], "HISTORICAL_BACKFILL", "a label attached after the fact is never prospective evidence")

    def test_the_regime_policy_decides_with_the_frozen_label_and_records_it(self):
        ph = self.live["phases"]["first"]
        ctx = {c["ref"]: json.loads(c["body"])["regime"] for c in ph["context"]}
        ra = [d for d in ph["decisions"] if d["policy_id"] == "regime_adjusted@1"]
        self.assertEqual(len(ra), len(ph["opportunities"]))
        for d in ra:
            expl = json.loads(d["explanation"])
            self.assertEqual(expl["regime"], ctx[f"{d['asset']}:{d['start_ms']}"])
            self.assertIsNone(expl["fallback"])
        self.assertTrue(any(d["leverage"] > 0 for d in ra), "the scenario must include trades so the overlay is genuinely exercised")

    def test_stale_labels_fall_back_for_new_trades_and_old_decisions_are_untouched(self):
        first, stale = self.live["phases"]["first"], self.live["phases"]["stale"]
        cutoff = 700 * B
        new = [d for d in stale["decisions"] if d["policy_id"] == "regime_adjusted@1" and d["start_ms"] >= cutoff]
        self.assertGreater(len(new), 5)
        trades = [d for d in new if d["leverage"] > 0]
        self.assertTrue(trades, "need at least one new trade to see the fallback")
        for d in new:
            self.assertIsNone(json.loads(d["explanation"])["regime"], "a stale file must never supply a label")
        for d in trades:
            self.assertEqual(json.loads(d["explanation"])["fallback"], "REGIME_UNAVAILABLE")
        self.assertEqual(len(stale["context"]), len(first["context"]), "no regime context may be frozen from a stale snapshot")
        old_before = {(d["policy_id"], d["asset"], d["start_ms"]): (d["leverage"], d["margin_usd"], d["explanation"]) for d in first["decisions"]}
        old_after = {(d["policy_id"], d["asset"], d["start_ms"]): (d["leverage"], d["margin_usd"], d["explanation"]) for d in stale["decisions"]}
        self.assertEqual(old_before, {k: old_after[k] for k in old_before}, "recorded decisions are immutable")

    def test_the_20x_ceiling_holds_in_every_scenario(self):
        for res in (self.missing, self.live):
            self.assertLessEqual(res["max_leverage"], res["ceiling"])
            self.assertLessEqual(res["ceiling"], 20)


@unittest.skipUnless(have_labs("execution-lab", "risk-lab"), "execution-lab source tree is not next to this release")
class ExecutionConsumesRegimes(unittest.TestCase):
    T0_SLOT = 118_056

    @classmethod
    def setUpClass(cls):
        cls.snap = snapshots(118_003, 118_076)
        cls.res = run_driver("execution", "execution-lab", cls.snap)

    def test_without_labels_the_regime_exit_is_not_simulated_as_if_it_operated(self):
        m = self.res["missing"]
        self.assertEqual(m["regime_integration"]["status"], "not_connected")
        self.assertEqual((m["decisions"], m["simulations"]), ([], []))
        self.assertGreater(m["other_simulations"], 100, "every other policy keeps running")

    def test_with_labels_the_regime_exit_policy_is_simulated_and_recorded(self):
        a = self.res["available"]
        self.assertEqual(a["regime_integration"]["status"], "available")
        self.assertEqual(len(a["decisions"]), len(a["simulations"]))
        self.assertGreaterEqual(len(a["simulations"]), 8)
        for s in a["simulations"]:
            self.assertNotIn("RULE_DORMANT", s["flags"])
            self.assertIn(s["status"], ("SETTLED", "LIQUIDATED", "NOT_FILLED"))
            self.assertLessEqual(s["leverage"], 20)

    def test_every_regime_transition_exit_is_justified_by_a_label_published_before_it(self):
        a = self.res["available"]
        doc = load(self.snap, self.res["published_key"])
        hit = [s for s in a["simulations"] if s["exit_reason"] == "regime transition"]
        self.assertTrue(hit, "the synthetic market must produce at least one regime change inside a holding period")
        for s in hit:
            entry = expected_label(doc, s["asset"], s["entry_ms"])
            self.assertIsNotNone(entry)
            later = [l for l in doc["assets"][s["asset"]]["labels"] if entry["start_ms"] < l["start_ms"] and l["available_ms"] <= s["exit_ms"] and l["regime"] != entry["regime"]]
            self.assertTrue(later, ("exited on a regime change that MRI had not yet published", s))
            self.assertGreaterEqual(s["exit_ms"], min(l["available_ms"] for l in later), "an exit may not precede the publication of the label that triggered it")
        quiet = [s for s in a["simulations"] if s["exit_reason"] != "regime transition"]
        for s in quiet:
            entry = expected_label(doc, s["asset"], s["entry_ms"])
            changed = [l for l in doc["assets"][s["asset"]]["labels"] if entry and entry["start_ms"] < l["start_ms"] and l["available_ms"] <= s["exit_ms"] - 6 * 60_000 and l["regime"] != entry["regime"]]
            self.assertFalse(changed, ("a published regime change was ignored", s))

    def test_stale_labels_stop_the_regime_exit_for_new_opportunities_but_not_other_policies(self):
        a, s = self.res["available"], self.res["stale"]
        self.assertEqual(s["regime_integration"]["status"], "stale")
        self.assertEqual(len(s["decisions"]), len(a["decisions"]), "no regime-exit decision may be made from a stale snapshot")
        self.assertEqual(s["simulations"], a["simulations"], "recorded simulations are immutable")
        self.assertGreater(s["other_simulations"], a["other_simulations"], "the engine keeps working without regime data")
        self.assertTrue(all(r["status"] == "COMPLETED" for r in s["runs"]))

    def test_the_20x_ceiling_holds(self):
        for k in ("missing", "available", "stale"):
            self.assertLessEqual(self.res[k]["max_leverage"], 20)


@unittest.skipUnless(have_labs("rehabilitation-lab"), "rehabilitation-lab source tree is not next to this release")
class RehabilitationConsumesRegimes(unittest.TestCase):
    FIRST, N = 1000, 400

    @classmethod
    def setUpClass(cls):
        cls.snap = snapshots(cls.FIRST, cls.FIRST + cls.N + 20)
        cls.res = run_driver("rehabilitation", "rehabilitation-lab", cls.snap, cls.FIRST, cls.N)
        cls.doc = load(cls.snap, cls.res["key"])

    def test_every_opportunity_is_tagged_with_the_label_available_when_its_forecast_was_issued(self):
        tags = self.res["available"]["tags"]
        self.assertEqual(len(tags), self.N)
        seen = set()
        for issued, regime, transition, _trend in tags:
            want = expected_label(self.doc, "BTC", issued)
            self.assertIsNotNone(want)
            self.assertEqual(regime, "UNKNOWN" if want["regime"] == "unknown" else want["regime"].upper(), (issued, want))
            if want["regime"] == "unknown":
                self.assertEqual(transition, "UNKNOWN")
            else:
                prev = expected_label(self.doc, "BTC", want["start_ms"] - 1)
                recent = prev is not None and prev["regime"] not in ("unknown", want["regime"])
                self.assertEqual(transition, "RECENT_CHANGE" if recent else "STABLE", (issued, want, prev))
            seen.add(regime)
        self.assertGreaterEqual(len(seen), 3)

    def test_a_regime_specific_weakness_is_diagnosed_in_the_regime_where_it_actually_occurs(self):
        a = self.res["available"]
        self.assertEqual(a["health"]["status"], "available")
        self.assertEqual(a["exported"]["status"], "available")
        hits = a["mri_findings"]
        self.assertTrue(hits, "a parent that is overconfident only in bearish markets must get a regime-specific finding")
        self.assertTrue(hits[0]["affected"].startswith("BEARISH"))
        self.assertIn("regime_abstention", hits[0]["interventions"])

    def test_stale_or_missing_labels_fall_back_to_the_unchanged_regime_free_diagnostics(self):
        a = self.res["available"]
        for name, status in (("stale", "stale"), ("missing", "not_connected")):
            r = self.res[name]
            self.assertEqual(r["health"]["status"], status)
            self.assertEqual(r["exported"]["status"], status)
            self.assertEqual(r["mri_findings"], [])
            self.assertTrue(all(t[1] is None and t[2] is None for t in r["tags"]), "no regime tag may come from a stale or absent file")
            self.assertEqual(r["other_findings"], a["other_findings"], "the existing diagnostics must be exactly what they were")
            self.assertEqual([t[3] for t in r["tags"]], [t[3] for t in a["tags"]], "the existing expanding-percentile tags are untouched")


if __name__ == "__main__":
    unittest.main()
