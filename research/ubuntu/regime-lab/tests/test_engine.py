import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import configuration as C
import sources as S
from engine import Engine
from synth import B, T0, make_bars

CLOSE_DELAY = 120_000


def candle_rows(asset, bars):
    rows = []
    for b in bars:
        end = b["open_ms"] + B - 1
        rows.append((asset, "4h", b["open_ms"], b["open"], b["high"], b["low"], b["close"], b["volume"], 1, end, b["open_ms"] + B + 30_000, b["observed_ms"]))
    return rows


class Env:
    """A throw-away home with a production-shaped candle store."""

    def __init__(self, n=700, seed=1, regimes=None):
        self.dir = Path(tempfile.mkdtemp())
        self.home = self.dir / "home"
        self.root = self.home / "regime-lab"
        self.store = self.home / "jev-lab" / "research" / "storage" / "jev_market.db"
        self.store.parent.mkdir(parents=True)
        self.btc = make_bars(n, seed=seed, regimes=regimes, delay_ms=CLOSE_DELAY)
        self.eth = make_bars(n, seed=seed + 1, regimes=regimes, delay_ms=CLOSE_DELAY, price=50)
        S.make_test_store(str(self.store), candle_rows("BTC", self.btc) + candle_rows("ETH", self.eth))
        self.now = self.btc[-1]["observed_ms"] + 60_000
        self.engine = None

    def make(self, now=None):
        t = [now or self.now]
        self.clock = t
        self.engine = Engine(self.root, self.home, clock=lambda: t[0])
        return self.engine

    def close(self):
        if self.engine:
            self.engine.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.env = Env(700)
        self.addCleanup(self.env.close)

    def test_tick_classifies_stores_and_publishes_atomically(self):
        e = self.env.make()
        res = e.tick("light")
        self.assertEqual(res["status"], "OK")
        pub = e.paths.publish
        for name in ("labels", "current", "summary", "timeline", "transitions", "forecasts", "health", "integrations", "manifest"):
            doc = json.loads((pub / f"{name}.json").read_text())
            self.assertEqual(doc["schema_version"], 1)
            self.assertEqual(doc["mode"], "SHADOW_ONLY")
            self.assertFalse(doc["production_activation"])
            self.assertEqual(doc["generated_at"], json.loads((pub / "manifest.json").read_text())["generated_at"])
        n = e.db.execute("SELECT COUNT(*) FROM regime_classifications").fetchone()[0]
        self.assertEqual(n, 1400)

    def test_second_tick_is_idempotent(self):
        e = self.env.make()
        e.tick("light")
        before = e.db.execute("SELECT COUNT(*), SUM(classification_available_ms), SUM(registered_ms) FROM regime_classifications").fetchone()[:]
        e.tick("light")
        after = e.db.execute("SELECT COUNT(*), SUM(classification_available_ms), SUM(registered_ms) FROM regime_classifications").fetchone()[:]
        self.assertEqual(tuple(before), tuple(after))

    def test_history_is_historical_and_never_prospective(self):
        e = self.env.make()
        e.tick("light")
        prov = dict(e.db.execute("SELECT provenance, COUNT(*) FROM regime_classifications GROUP BY 1").fetchall())
        self.assertEqual(prov.get("PROSPECTIVE", 0) <= 4, True)             # at most the freshest closes can be prospective
        self.assertGreater(prov["HISTORICAL_RECONSTRUCTION"], 1300)

    def test_a_bar_seen_in_real_time_is_prospective_and_a_late_one_is_not(self):
        e = self.env.make(now=self.env.btc[-1]["observed_ms"] + 5 * 60_000)
        e.tick("light")
        last = e.db.execute("SELECT provenance FROM regime_classifications WHERE asset='BTC' ORDER BY open_ms DESC LIMIT 1").fetchone()[0]
        self.assertEqual(last, "PROSPECTIVE")
        e2 = Env(700)
        self.addCleanup(e2.close)
        eng = e2.make(now=e2.btc[-1]["observed_ms"] + 3 * 3_600_000)           # the engine was down for 3 hours
        eng.tick("light")
        last = eng.db.execute("SELECT provenance FROM regime_classifications WHERE asset='BTC' ORDER BY open_ms DESC LIMIT 1").fetchone()[0]
        self.assertEqual(last, "HISTORICAL_RECONSTRUCTION")

    def test_stored_classifications_are_immutable(self):
        e = self.env.make()
        e.tick("light")
        with self.assertRaises(sqlite3.DatabaseError):
            e.db.execute("UPDATE regime_classifications SET confirmed_regime='bullish_low'")
        with self.assertRaises(sqlite3.DatabaseError):
            e.db.execute("DELETE FROM regime_classifications")
        with self.assertRaises(sqlite3.DatabaseError):
            e.db.execute("UPDATE regime_transition_forecasts SET p_change=0.5")

    def test_candle_changed_at_source_is_an_incident_not_a_rewrite(self):
        e = self.env.make()
        e.tick("light")
        con = sqlite3.connect(str(self.env.store))
        con.execute("UPDATE candle_observations SET close = (high + low) / 2 WHERE symbol='BTC' AND open_time_ms=?", (self.env.btc[300]["open_ms"],))
        con.commit()
        con.close()
        stored = e.db.execute("SELECT raw_regime, confirmed_regime FROM regime_classifications WHERE asset='BTC' AND open_ms=?", (self.env.btc[300]["open_ms"],)).fetchone()[:]
        e.tick("light")
        again = e.db.execute("SELECT raw_regime, confirmed_regime FROM regime_classifications WHERE asset='BTC' AND open_ms=?", (self.env.btc[300]["open_ms"],)).fetchone()[:]
        self.assertEqual(tuple(stored), tuple(again))
        kinds = {r[0] for r in e.db.execute("SELECT kind FROM regime_incidents")}
        self.assertIn("BAR_CHANGED_AT_SOURCE", kinds)

    def test_partial_candle_snapshots_are_ignored(self):
        con = sqlite3.connect(str(self.env.store))
        t = self.env.btc[-1]["open_ms"] + B                      # a candle that has opened but not closed
        con.execute("INSERT INTO candle_observations VALUES('BTC','4h',?,100,101,99,100.5,10,1,?,?,?)", (t, t + B - 1, t + 1000, t + 2000))
        con.commit()
        con.close()
        e = self.env.make()
        e.tick("light")
        got = e.db.execute("SELECT COUNT(*) FROM regime_classifications WHERE asset='BTC' AND open_ms=?", (t,)).fetchone()[0]
        self.assertEqual(got, 0)
        self.assertIn("BAD_OBSERVATION", {r[0] for r in e.db.execute("SELECT kind FROM regime_incidents")})

    def test_future_dated_observations_are_ignored(self):
        con = sqlite3.connect(str(self.env.store))
        t = self.env.btc[-1]["open_ms"] + B
        con.execute("INSERT INTO candle_observations VALUES('BTC','4h',?,100,101,99,100.5,10,1,?,?,?)", (t, t + B - 1, t + B + 1000, self.env.now + 10 ** 9))
        con.commit()
        con.close()
        e = self.env.make()
        e.tick("light")
        self.assertIn("FUTURE_DATED_OBSERVATIONS", {r[0] for r in e.db.execute("SELECT kind FROM regime_incidents")})
        self.assertEqual(e.db.execute("SELECT COUNT(*) FROM regime_classifications WHERE asset='BTC' AND open_ms=?", (t,)).fetchone()[0], 0)

    def test_changed_protocol_is_refused(self):
        e = self.env.make()
        e.db.execute("UPDATE protocols SET sha256='deadbeef' WHERE 1") if False else None
        e.db.execute("DROP TRIGGER protocols_no_update")
        e.db.execute("UPDATE protocols SET sha256='deadbeef'")
        e.db.close()
        with self.assertRaises(RuntimeError):
            self.env.make()

    def test_missing_source_is_a_safe_empty_publication(self):
        self.env.store.unlink()
        e = self.env.make()
        res = e.tick("light")
        self.assertEqual(res["status"], "OK")
        labels = json.loads((e.paths.publish / "labels.json").read_text())
        self.assertEqual(labels["data"]["assets"]["BTC"]["labels"], [])

    def test_resource_pressure_defers_heavy_but_not_light(self):
        import resources
        orig = resources.sample
        resources.sample = lambda p: dict(loadavg=99.0, cpus=1, free_disk_mb=10 ** 6, free_mem_mb=10 ** 6, db_mb=0)
        try:
            e = self.env.make()
            self.assertEqual(e.tick("heavy")["status"], "DEFERRED")
            self.assertEqual(e.tick("light")["status"], "OK")
        finally:
            resources.sample = orig

    def test_heavy_analysis_runs_and_never_overstates_evidence(self):
        e = self.env.make()
        e.tick("light")
        res = e.tick("heavy")
        self.assertEqual(res["status"], "OK")
        ev = json.loads((e.paths.publish / "evaluation.json").read_text())["data"]
        self.assertEqual(ev["status"]["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(ev["status"]["required_weeks"], 16)
        pro = ev["reports"]["BTC"]["PROSPECTIVE"]
        self.assertLess(pro["classified_bars"], 6)
        summ = json.loads((e.paths.publish / "summary.json").read_text())["data"]
        self.assertEqual(summ["evidence_classes"]["INDEPENDENTLY_VALIDATED"], 0)

    def test_published_labels_never_leak_future_availability(self):
        e = self.env.make()
        e.tick("light")
        labels = json.loads((e.paths.publish / "labels.json").read_text())["data"]
        for asset, v in labels["assets"].items():
            for lab in v["labels"]:
                self.assertGreaterEqual(lab["available_ms"], lab["start_ms"])
                self.assertLessEqual(lab["available_ms"], self.env.now)
        self.assertLess((e.paths.publish / "labels.json").stat().st_size, 8 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
