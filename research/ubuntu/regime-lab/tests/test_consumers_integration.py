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


REHAB = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from diagnostics import mri
h = mri.refresh(sys.argv[2], int(sys.argv[3]))
dims = mri.dimensions("BTC", int(sys.argv[4]))
print(json.dumps(dict(health=dict(h), dims=dims)))
"""


def rehab(regime_dir, now_ms, at_ms):
    r = subprocess.run([sys.executable, "-I", "-B", "-c", REHAB, str(UBUNTU / "rehabilitation-lab"), str(regime_dir), str(now_ms), str(at_ms)], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr[-800:])
    return json.loads(r.stdout)


WEIGHT = r"""
import json, sys, tempfile
sys.path.insert(0, sys.argv[1])
import configuration as C
import database as D
from adapters import regime as RG
from weighting import regimes as W
regime_dir, now, at_a, at_b = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
class P: pass
p = P(); p.regime_dir = regime_dir
db = D.open_engine_db(tempfile.mkdtemp() + "/w.db")
D.migrate(db)
for slot, at in ((10, at_a), (11, at_b)):
    db.execute("INSERT INTO observations(asset,slot,at_ms,inputs,inputs_digest,central_p,central_decision,central_weights,central_samples,ingested_ms) VALUES(?,?,?,?,?,?,?,?,?,?)",
               ("BTC", slot, at, "{}", "d", 0.5, "x", "{}", "{}", now))
labels = RG.load(p, now)
done, missing = W.record(db, now, labels, 12 * 3600 * 1000)
rows = [dict(r) for r in db.execute("SELECT slot, regime, taxonomy, label_start_ms, label_available_ms, provenance FROM observation_regimes ORDER BY slot")]
print(json.dumps(dict(done=done, missing=missing, rows=rows)))
"""


def weighting_record(regime_dir, now_ms, at_a, at_b):
    r = subprocess.run([sys.executable, "-I", "-B", "-c", WEIGHT, str(UBUNTU / "weighting-lab"), str(regime_dir), str(now_ms), str(at_a), str(at_b)], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr[-1200:])
    return json.loads(r.stdout)


@unittest.skipUnless(all((UBUNTU / lab).is_dir() for lab in LABS + ["rehabilitation-lab"]), "sibling engine source trees are not next to this release")
class ConsumerTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(700)
        self.addCleanup(self.env.close)
        # The live feed carries PROSPECTIVE labels only (historical reconstruction never enters it), so the feed is built the way production builds it:
        # one tick per candle close, each at that candle's own observation time. The older bars are classified as reconstruction and stay out of the feed.
        self.PROSPECTIVE_BARS = 40
        first = self.env.btc[-self.PROSPECTIVE_BARS]["observed_ms"] + 60_000
        self.e = self.env.make(first)
        self.e.tick("light")
        for b in self.env.btc[-self.PROSPECTIVE_BARS + 1:]:
            self.e.db.close()
            self.e = self.env.make(b["observed_ms"] + 60_000)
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
            self.assertGreaterEqual(out["count"]["BTC"], self.PROSPECTIVE_BARS - 2)
            self.assertIsNotNone(out["label"], lab)

    def test_rehabilitation_reader_accepts_the_published_snapshot_and_tags_opportunities(self):
        out = rehab(self.dir, self.now, self.env.btc[-1]["open_ms"] + 2 * B)
        self.assertEqual(out["health"]["status"], "available")
        self.assertEqual(out["health"]["taxonomy"], "regime-v1")
        self.assertIn("mri_regime", out["dims"])
        self.assertRegex(out["dims"]["mri_regime"], r"^(BULLISH|BEARISH|SIDEWAYS)_(LOW|NORMAL|HIGH)$|^UNKNOWN$")
        (self.dir / "labels.json").unlink()
        self.assertEqual(rehab(self.dir, self.now, self.now)["health"]["status"], "not_connected")

    def test_weighting_engine_freezes_the_label_that_was_available_at_each_observation(self):
        labs = self.labels["data"]["assets"]["BTC"]["labels"]
        last, prev = labs[-1], labs[-2]
        out = weighting_record(self.dir, self.now, last["available_ms"] + 1, last["available_ms"] - 1)
        self.assertEqual((out["done"], out["missing"]), (2, 0))
        by_slot = {r["slot"]: r for r in out["rows"]}
        self.assertEqual(by_slot[10]["regime"], last["regime"])
        self.assertEqual(by_slot[11]["regime"], prev["regime"])                 # known one tick earlier: never the label computed afterwards
        self.assertTrue(all(r["taxonomy"] == "regime-v1" and r["label_available_ms"] <= (last["available_ms"] + 1) for r in out["rows"]))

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
        # Production publishes one prospective label per candle close; replay the closes around the gap (older bars are reconstruction and never enter the feed).
        eng = env.make(gapped[495]["observed_ms"] + 60_000)
        eng.tick("light")
        for b in gapped[496:]:
            eng.db.close()
            eng = env.make(b["observed_ms"] + 60_000)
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
