import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402
import configuration as C  # noqa: E402
import resources  # noqa: E402
from engine import Engine  # noqa: E402
from reporting import export  # noqa: E402
from test_lifecycle import Clock, GOOD, tick_time  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [p for p in ROOT.rglob("*.py") if "tests" not in p.parts]


class SafetyTests(unittest.TestCase):
    def test_source_has_no_process_network_or_dynamic_execution_capability(self):
        banned = re.compile(r"\b(subprocess|os\.system|os\.popen|socket|urllib|http\.client|requests|ctypes|pickle|marshal|importlib|__import__)\b|"
                            r"(?<![\w.])(eval|exec)\(")
        offenders = []
        for p in SOURCES:
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#")[0]
                if banned.search(code) and "the engine can" not in code:
                    offenders.append(f"{p.relative_to(ROOT)}:{n}: {line.strip()}")
        self.assertEqual(offenders, [])

    def test_no_trading_exchange_or_other_lab_imports(self):
        pat = re.compile(r"^\s*(from|import)\s+(central|paper|execution|margin|bridge|trackb|hyperliquid|exchange|knowledge_lab)\b", re.M)
        text = "\n".join(p.read_text(encoding="utf-8") for p in SOURCES)
        self.assertIsNone(pat.search(text))
        for word in ("api_key", "private_key", "secret", "place_order", "submit_order"):
            self.assertNotIn(word, text.lower(), word)

    def test_only_the_database_module_opens_connections(self):
        for p in SOURCES:
            if p.name != "database.py":
                self.assertNotIn("sqlite3.connect", p.read_text(encoding="utf-8"), p.name)

    def test_overlapping_service_execution_is_prevented(self):
        with tempfile.TemporaryDirectory() as t:
            a, b = resources.Lock(Path(t) / "x.lock"), resources.Lock(Path(t) / "x.lock")
            self.assertTrue(a.acquire())
            self.assertFalse(b.acquire())
            a.release()
            self.assertTrue(b.acquire())
            b.release()

    def test_resource_pressure_and_low_disk_decisions(self):
        ok = dict(loadavg=.2, cpus=4, free_disk_mb=9000, free_mem_mb=4000)
        self.assertTrue(resources.decide(ok)[0])
        self.assertFalse(resources.decide(dict(ok, loadavg=10))[0])
        self.assertFalse(resources.decide(dict(ok, free_mem_mb=100))[0])
        self.assertFalse(resources.decide(dict(ok, free_disk_mb=100), heavy=False)[0])
        self.assertTrue(resources.decide(dict(ok, loadavg=None, free_mem_mb=None))[0])      # unavailable readings are not invented

    def test_protocol_changes_cannot_silently_replace_the_frozen_copy(self):
        with tempfile.TemporaryDirectory() as t:
            paths = synth.test_paths(t)
            p1, body = synth.test_protocol(t)
            e = Engine(paths, {}, now_fn=lambda: 1, readings_fn=GOOD, protocol_path=p1, export=False)
            e.close()
            body["margin"] = 0.5
            p1.write_text(json.dumps(body))
            e2 = Engine(paths, {}, now_fn=lambda: 2, readings_fn=GOOD, protocol_path=p1, export=False)
            self.assertEqual(e2.proto["margin"], 0.001)
            self.assertTrue(e2.db.execute("select 1 from incidents where kind='protocol_file_changed'").fetchone())
            e2.close()


class ExportTests(unittest.TestCase):
    def build_engine(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        paths = synth.test_paths(t.name)
        p, proto = synth.test_protocol(t.name)
        rows, f = synth.make_opps(1800, start=1000, seed=7, sharpen=3.0)
        clock = Clock(tick_time(2000))
        eng = Engine(paths, {"ml": synth.FakeSource(clock, rows, f)}, now_fn=clock, readings_fn=GOOD, protocol_path=p, export=True)
        self.addCleanup(eng.close)
        return eng, paths, clock

    def test_snapshot_is_complete_versioned_and_honest(self):
        eng, paths, clock = self.build_engine()
        r = eng.run("all", force=True)
        self.assertEqual(r["status"], "COMPLETED", r["error"])
        out = paths.publish
        for name in ("status", "summary", "models", "candidates", "learning", "incidents", "performance", "manifest"):
            doc = json.loads((out / f"{name}.json").read_text())
            self.assertEqual(doc["schema_version"], 1)
            self.assertIn("snapshot_id", doc)
            self.assertIn("generated_at", doc)
            self.assertIn("source_freshness", doc)
        perf = json.loads((out / "performance.json").read_text())["data"]
        self.assertEqual(perf["conclusion"], "NO CONFIRMED IMPROVEMENT")
        self.assertGreater(perf["lifetime"]["candidates_created"], 0)         # activity is reported but is not improvement
        self.assertEqual(perf["lifetime"]["statistically_supported_improvements"], 0)
        self.assertEqual(len(perf["questions"]), 14)
        models = json.loads((out / "models.json").read_text())["items"]
        self.assertEqual(len(models), 1)
        detail = json.loads((out / "models" / f"{export.SAFE.sub('_', models[0]['id'])}.json").read_text())["data"]
        self.assertTrue(detail["candidates"])
        self.assertTrue(all(c["historical"] is None or "not prospective" in c["historical"]["note"] for c in detail["candidates"]))
        blob = "".join(p.read_text() for p in out.rglob("*.json"))
        for leak in ("/home/", "C:\\\\", "rehabilitation.db", "sqlite", "Traceback"):
            self.assertNotIn(leak, blob, leak)
        self.assertNotIn("NaN", blob)

    def test_failed_export_keeps_last_good_snapshot(self):
        eng, paths, clock = self.build_engine()
        eng.run("all", force=True)
        good = (paths.publish / "summary.json").read_text()
        orig = export.model_rows
        export.model_rows = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            msg = export.publish(eng.db, paths, clock.t + 1, eng.proto, {})
        finally:
            export.model_rows = orig
        self.assertIn("previous snapshot retained", msg)
        self.assertEqual((paths.publish / "summary.json").read_text(), good)

    def test_missing_values_stay_null_never_zero(self):
        eng, paths, clock = self.build_engine()
        eng.run("all", force=True)
        models = json.loads((paths.publish / "models.json").read_text())["items"]
        self.assertIsNone(models[0]["improvement"])           # no review exists -> unavailable, not 0
        for c in json.loads((paths.publish / "candidates.json").read_text())["items"]:
            self.assertIsNone(c["review"])


if __name__ == "__main__":
    unittest.main()
