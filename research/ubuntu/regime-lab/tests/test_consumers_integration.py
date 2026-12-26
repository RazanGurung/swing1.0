"""The ACTUAL sibling adapters (weighting-lab, risk-lab, execution-lab) read what MRI really publishes. Each runs in its own interpreter because every lab has
its own top-level `configuration` module."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env
from synth import B

UBUNTU = Path(__file__).resolve().parents[2]
LABS = ["weighting-lab", "risk-lab", "execution-lab"]

SCRIPT = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from adapters import regime
class P: pass
p = P(); p.regime_dir = sys.argv[2]
now, asset, at = int(sys.argv[3]), sys.argv[4], int(sys.argv[5])
lab = regime.load(p, now)
out = dict(status=lab.health["status"], detail=lab.health.get("detail"), available=lab.available, taxonomy=lab.taxonomy)
l = lab.label_at(asset, at, 12 * 3600 * 1000) if lab.available else None
out["label"] = l
out["count"] = {a: len(v) for a, v in lab.by_asset.items()}
print(json.dumps(out))
"""


def consume(lab, regime_dir, now_ms, asset="BTC", at_ms=0):
    r = subprocess.run([sys.executable, "-I", "-B", "-c", SCRIPT, str(UBUNTU / lab), str(regime_dir), str(now_ms), asset, str(at_ms)], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr[-800:])
    return json.loads(r.stdout)


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(700)
        self.addCleanup(self.env.close)
        self.e = self.env.make()
        self.e.tick("light")
        self.dir = self.e.paths.publish
        self.now = self.env.now
        self.labels = json.loads((self.dir / "labels.json").read_text())

    def test_every_consumer_accepts_the_published_snapshot(self):
        for lab in LABS:
            out = consume(lab, self.dir, self.now, at_ms=self.env.btc[-1]["open_ms"] + 2 * B)
            self.assertEqual(out["status"], "available", (lab, out))
            self.assertTrue(out["available"])
            self.assertEqual(out["taxonomy"]["version"], "regime-v1")
            self.assertEqual(len(out["taxonomy"]["regimes"]), 10)
            self.assertIn("unknown", out["taxonomy"]["regimes"])
            self.assertEqual(set(out["count"]), {"BTC", "ETH"})
            self.assertGreater(out["count"]["BTC"], 400)
            self.assertIsNotNone(out["label"], lab)

    def test_label_used_is_the_newest_available_one_at_decision_time(self):
        labs = self.labels["data"]["assets"]["BTC"]["labels"]
        last = labs[-1]
        for lab in LABS:
            before = consume(lab, self.dir, self.now, at_ms=last["available_ms"] - 1)
            after = consume(lab, self.dir, self.now, at_ms=last["available_ms"])
            self.assertLess(before["label"]["start_ms"], last["start_ms"], lab)           # not yet known: the previous label is used
            self.assertEqual(after["label"]["start_ms"], last["start_ms"], lab)

    def test_missing_snapshot_falls_back_without_error(self):
        (self.dir / "labels.json").unlink()
        for lab in LABS:
            out = consume(lab, self.dir, self.now)
            self.assertFalse(out["available"])
            self.assertEqual(out["status"], "not_connected")

    def test_expired_snapshot_is_not_used(self):
        for lab in LABS:
            out = consume(lab, self.dir, self.now + 13 * 3600 * 1000)
            self.assertFalse(out["available"], lab)
            self.assertEqual(out["status"], "stale")

    def test_unsupported_schema_and_malformed_taxonomy_are_rejected(self):
        doc = json.loads((self.dir / "labels.json").read_text())
        doc["schema_version"] = 2
        (self.dir / "labels.json").write_text(json.dumps(doc))
        for lab in LABS:
            self.assertEqual(consume(lab, self.dir, self.now)["status"], "unsupported_schema")
        doc["schema_version"] = 1
        doc["data"]["taxonomy"]["regimes"] = []
        (self.dir / "labels.json").write_text(json.dumps(doc))
        for lab in LABS:
            self.assertEqual(consume(lab, self.dir, self.now)["status"], "invalid")

    def test_unknown_regime_name_in_a_label_rejects_the_snapshot(self):
        doc = json.loads((self.dir / "labels.json").read_text())
        doc["data"]["assets"]["BTC"]["labels"][-1]["regime"] = "mystery_regime"
        (self.dir / "labels.json").write_text(json.dumps(doc))
        for lab in LABS:
            self.assertEqual(consume(lab, self.dir, self.now)["status"], "invalid", lab)

    def test_retroactively_available_label_rejects_the_snapshot(self):
        doc = json.loads((self.dir / "labels.json").read_text())
        l = doc["data"]["assets"]["BTC"]["labels"][-1]
        l["available_ms"] = l["start_ms"] - 1
        (self.dir / "labels.json").write_text(json.dumps(doc))
        for lab in LABS:
            self.assertEqual(consume(lab, self.dir, self.now)["status"], "invalid", lab)

    def test_label_older_than_twelve_hours_is_not_used(self):
        labs = self.labels["data"]["assets"]["BTC"]["labels"]
        for lab in LABS:
            out = consume(lab, self.dir, self.now, at_ms=labs[-1]["start_ms"] + 13 * 3600 * 1000)
            self.assertIsNone(out["label"], lab)

    def test_explicit_unknown_state_replaces_the_earlier_label(self):
        """After a data gap MRI publishes 'unknown'; a consumer must receive 'unknown', never the label from before the gap."""
        env = Env(50)
        self.addCleanup(env.close)
        from synth import make_bars
        from test_engine import candle_rows
        import sources as S
        import sqlite3
        full = make_bars(520, seed=9, delay_ms=60_000)
        gapped = full[:500] + full[505:]            # five 4h bars missing, then data resumes
        env.store.unlink() if env.store.exists() else None
        S.make_test_store(str(env.store), candle_rows("BTC", gapped) + candle_rows("ETH", full))
        env.btc, env.eth = gapped, full
        env.now = full[-1]["observed_ms"] + 60_000
        eng = env.make()
        eng.tick("light")
        labs = json.loads((eng.paths.publish / "labels.json").read_text())["data"]["assets"]["BTC"]["labels"]
        by_start = {l["start_ms"]: l for l in labs}
        after_gap = gapped[500]["open_ms"] + B                       # the first bar after the hole
        self.assertEqual(by_start[after_gap]["regime"], "unknown")
        for lab in LABS:
            out = consume(lab, eng.paths.publish, env.now, at_ms=by_start[after_gap]["available_ms"])
            self.assertEqual(out["label"]["regime"], "unknown", lab)


if __name__ == "__main__":
    unittest.main()
