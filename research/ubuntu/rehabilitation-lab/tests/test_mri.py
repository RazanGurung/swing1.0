"""Optional Market Regime Intelligence context in the rehabilitation engine: additive, causal, never required."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402
import configuration as C  # noqa: E402
from configuration import B, LAG  # noqa: E402
from diagnostics import diagnose, mri, regimes  # noqa: E402
from source_adapters.base import Stream  # noqa: E402

PROTO = C.load_protocol()[0]
FMT = "%Y-%m-%dT%H:%M:%SZ"


def iso(ms):
    import time
    return time.strftime(FMT, time.gmtime(ms / 1000))


def write_labels(directory, labels_by_asset, generated_ms, taxonomy=("bullish_normal", "bearish_high", "sideways_low", "unknown"), schema=1):
    doc = dict(schema_version=schema, snapshot_id="t", generated_at=iso(generated_ms), expires_at=iso(generated_ms + 3600_000),
               data=dict(taxonomy=dict(version="regime-v1", regimes=list(taxonomy)), assets={a: dict(labels=l) for a, l in labels_by_asset.items()}))
    Path(directory).mkdir(parents=True, exist_ok=True)
    (Path(directory) / "labels.json").write_text(json.dumps(doc))


def mixed_world(blocks=24, size=50):
    """Calibrated parent in 'bullish_normal' blocks, strongly overconfident parent in 'bearish_high' blocks."""
    good, f1 = synth.make_opps(blocks * size, seed=101, sharpen=1.0)
    bad, f2 = synth.make_opps(blocks * size, seed=102, sharpen=4.0)
    rows, labels = [], []
    for b in range(blocks):
        src = bad if b % 2 else good
        regime = "bearish_high" if b % 2 else "bullish_normal"
        for k in range(size):
            r = dict(src[b * size + k])
            r["slot"] = 1000 + b * size + k
            rows.append(r)
            start = (r["slot"] + 1) * B
            labels.append(dict(start_ms=start, available_ms=start + 120_000, regime=regime))
    return rows, (f1 + f2) / 2, labels


def stream_of(rows, freq):
    opps = synth.visible(rows, freq, (rows[-1]["slot"] + 10) * B)
    return Stream(model_id="m1", family="ml_direction", asset="BTC", source="ml", label="t", key="combined", version=1, opps=opps, latest_source_ms=1)


class MriDiagnosticsTests(unittest.TestCase):
    def tearDown(self):
        mri.refresh("/nonexistent", 0)

    def test_without_mri_the_tags_are_exactly_what_they_always_were(self):
        rows, f, labels = mixed_world()
        opps = synth.visible(rows, f, 10 ** 15)
        mri.refresh("/nonexistent", 0)
        self.assertEqual([o.regime for o in regimes.tag(opps, asset="BTC")], [o.regime for o in regimes.tag(opps)])
        self.assertEqual(mri.HEALTH["status"], "not_connected")
        self.assertTrue(all("mri_regime" not in o.regime for o in regimes.tag(opps, asset="BTC")))

    def test_labels_become_dimensions_only_when_they_were_available_at_issue_time(self):
        rows, f, labels = mixed_world()
        d = tempfile.mkdtemp()
        late = [dict(l) for l in labels]
        late[10]["available_ms"] = late[10]["start_ms"] + 5 * 86_400_000            # this label was only computed days later
        write_labels(d, {"BTC": late, "ETH": []}, (rows[-1]["slot"] + 10) * B)
        self.assertEqual(mri.refresh(d, (rows[-1]["slot"] + 11) * B)["status"], "available")
        tagged = regimes.tag(synth.visible(rows, f, 10 ** 15), asset="BTC")
        self.assertIn("mri_regime", tagged[20].regime)
        self.assertEqual(tagged[20].regime["mri_regime"], "BULLISH_NORMAL")
        # the opportunity of slot 10 was issued before its own label existed, so it can only see the previous label
        by_slot = {o.slot: o for o in tagged}
        self.assertEqual(by_slot[rows[10]["slot"]].regime.get("mri_regime"), by_slot[rows[9]["slot"]].regime.get("mri_regime"))

    def test_explicit_unknown_is_excluded_rather_than_carried_forward(self):
        rows, f, labels = mixed_world()
        labels = [dict(l) for l in labels]
        labels[30]["regime"] = "unknown"
        d = tempfile.mkdtemp()
        write_labels(d, {"BTC": labels, "ETH": []}, (rows[-1]["slot"] + 10) * B)
        mri.refresh(d, (rows[-1]["slot"] + 11) * B)
        tagged = {o.slot: o for o in regimes.tag(synth.visible(rows, f, 10 ** 15), asset="BTC")}
        self.assertEqual(tagged[rows[30]["slot"]].regime["mri_regime"], "UNKNOWN")

    def test_bad_snapshots_fall_back_and_are_reported(self):
        rows, f, labels = mixed_world()
        now = (rows[-1]["slot"] + 11) * B
        d = tempfile.mkdtemp()
        write_labels(d, {"BTC": labels, "ETH": []}, now - 13 * 3600 * 1000)
        self.assertEqual(mri.refresh(d, now)["status"], "stale")
        write_labels(d, {"BTC": labels, "ETH": []}, now, schema=2)
        self.assertEqual(mri.refresh(d, now)["status"], "unsupported_schema")
        write_labels(d, {"BTC": [dict(labels[0], regime="mystery")], "ETH": []}, now)
        self.assertEqual(mri.refresh(d, now)["status"], "invalid")
        write_labels(d, {"BTC": [dict(labels[0], available_ms=labels[0]["start_ms"] - 1)], "ETH": []}, now)
        self.assertEqual(mri.refresh(d, now)["status"], "invalid")
        self.assertEqual(mri.dimensions("BTC", now), {})

    def test_model_failing_in_one_regime_gets_a_regime_specific_diagnosis(self):
        rows, f, labels = mixed_world()
        d = tempfile.mkdtemp()
        write_labels(d, {"BTC": labels, "ETH": []}, (rows[-1]["slot"] + 10) * B)
        mri.refresh(d, (rows[-1]["slot"] + 11) * B)
        found = diagnose.diagnose(stream_of(rows, f), PROTO, 1)
        mri_hits = [x for x in found if x["measured"].get("dimension") == "mri_regime"]
        self.assertTrue(mri_hits, [x["code"] for x in found])
        hit = mri_hits[0]
        self.assertEqual(hit["affected_regime"], "BEARISH_HIGH")
        self.assertIn("regime_abstention", hit["interventions"])
        self.assertGreaterEqual(hit["sample_size"], PROTO["diagnosis"]["min_regime_n"])
        # and the same stream without MRI has no such finding: the existing diagnostics are unchanged
        mri.refresh("/nonexistent", 0)
        plain = diagnose.diagnose(stream_of(rows, f), PROTO, 1)
        self.assertFalse([x for x in plain if x["measured"].get("dimension") == "mri_regime"])

    def test_candidate_library_accepts_the_new_dimensions_only_through_the_existing_validation(self):
        from candidates import library
        library.validate({"strategy": "regime_abstention", "params": {"dimension": "mri_regime", "values": ["BEARISH_HIGH"]}}) if hasattr(library, "validate") else None
        self.assertIn("mri_regime", library.VOL_DIMENSIONS)
        self.assertIn("mri_transition", library.VOL_DIMENSIONS)
        self.assertNotIn("production", library.VOL_DIMENSIONS)


if __name__ == "__main__":
    unittest.main()
