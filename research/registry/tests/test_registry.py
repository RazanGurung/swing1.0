import hashlib, json, os, shutil, sqlite3, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import compose, export_registry as ex, sources  # noqa: E402

NOW = datetime(2026, 12, 24, 22, 0, tzinfo=timezone.utc)
BAR = sources.BAR


def fold_metrics(brier):
    return {k: dict(brier=b, bias=0.01, offsets=[b, b], logloss=0.69, false_up=3, false_down=4) for k, b in brier.items()}


def body(n=4977, last=124866, flags=("weak_vs_coin",), selected="frequency", challenger="combined_adjusted", reason="initial", first_issue=1):
    keys = ["frequency", "coin", "price", "price_adjusted", "activity", "activity_adjusted", "combined", "combined_adjusted"]
    br = {k: 0.25 for k in keys}
    br.update(frequency=0.2505, combined_adjusted=0.2427, price=0.2471)
    fold = lambda: dict(first_issue=first_issue, last_maturity=1, train=fold_metrics(br), test=fold_metrics(br), models={})
    return dict(challenger=challenger, flags=list(flags), folds=[fold(), fold(), fold()], last=last, n=n, models={}, ranking={k: br[k] for k in keys},
                reason=reason, selected=selected, shifts=[0.1, 0.1, 0.1, 0.1, 0.9], training_digest="d" * 64)


def make_ml(root, outcomes=False, versions=1):
    (root / "state").mkdir(parents=True); (root / "ml").mkdir()
    st = {a: dict(version=versions, eligible=4977, new_rows=0, live=dict(scored=0, degraded=False), choice="frequency", challenger="combined_adjusted",
                  flags=["weak_vs_coin"], forecast="already_issued", latest_close="2026-12-24T20:00:00+00:00", late=2, gaps=0, pending=1, test_brier={})
          for a in ("BTC", "ETH")}
    st.update(asof="2026-12-24T21:23:03.341000+00:00", slot="2026-12-24T20:00:00+00:00", production=False, manifest_sha256="m")
    (root / "state" / "status.json").write_text(json.dumps(st))
    (root / "ml" / "design.json").write_text(json.dumps(dict(version="direction-v1", assets=["BTC", "ETH"], families={}, selection="s", drift="d", retrain="r", correction="c", features=[], target="t", production=False)))
    (root / "ml" / "crontab").write_text("23 * * * * /bin/sh /x/ml/launch.sh\n34 0,4,8,12,16,20 * * * /bin/sh /x/ml/launch.sh\n")
    db = sqlite3.connect(root / "state" / "research.sqlite")
    db.executescript("""CREATE TABLE bars(a TEXT,i INTEGER,seen INTEGER,bar TEXT,PRIMARY KEY(a,i));
    CREATE TABLE versions(a TEXT,v INTEGER,created INTEGER,body TEXT,PRIMARY KEY(a,v));
    CREATE TABLE forecasts(a TEXT,i INTEGER,v INTEGER,issued INTEGER,choice TEXT,p TEXT,PRIMARY KEY(a,i));
    CREATE TABLE outcomes(a TEXT,i INTEGER,y INTEGER,loss TEXT,PRIMARY KEY(a,i));
    CREATE TABLE runs(at INTEGER PRIMARY KEY,report TEXT);""")
    created = int(datetime(2026, 12, 24, 21, 21, tzinfo=timezone.utc).timestamp() * 1000)
    for a in ("BTC", "ETH"):
        for v in range(1, versions + 1):
            db.execute("insert into versions values(?,?,?,?)", (a, v, created + v * 1000, json.dumps(body(reason="initial" if v == 1 else "scheduled"))))
        for k, i in enumerate((100, 101)):
            p = {"frequency": 0.52, "coin": 0.5, "price": 0.55}
            db.execute("insert into forecasts values(?,?,?,?,?,?)", (a, i, 1, created + k, "frequency", json.dumps(p)))
            if outcomes and i == 100:
                db.execute("insert into outcomes values(?,?,?,?)", (a, i, 0, json.dumps({k2: (q - 0) ** 2 for k2, q in p.items()})))
    db.execute("insert into runs values(?,?)", (created + 5000, json.dumps(dict(BTC=dict(eligible=4977, new_rows=0, late=2, gaps=0, pending=1, forecast="issued"), asof="x"))))
    db.commit(); db.close()


def make_val(root, status=None, final=None):
    (root / "validation_local").mkdir(parents=True)
    (root / "holdout_protocol.json").write_text(json.dumps(dict(slots=840, step_hours=4, first_close_utc="2027-01-02", design="d", target="t", primary="p", **{"pass": "criteria", "interim": "coverage only", "promotion": False, "locked_sha256": "l"})))
    (root / "locked_move.json").write_text(json.dumps(dict(snapshot="s", assets={"BTC": dict(cutoff="2026-12-24T04:30:00+00:00", n=1, threshold=123.0, rate=0.25, beta=[1, 2], scale=[1, 2])})))
    st = status or dict(asof="2026-12-24T21:13:12+00:00", status="waiting", due=0, pairs=0, block_counts=[0] * 10, first_issue="2027-01-02T00:30:00+00:00",
                        last_deadline="2027-05-22T08:30:00+00:00", missing={"BTC": {}}, health={"BTC": dict(stale=False, late=2, gaps=0)}, revisions_ignored=0, promotion=False, model_sha256="abc")
    (root / "validation_local" / "status.json").write_text(json.dumps(st))
    if final:
        (root / "validation_local" / "final").mkdir()
        (root / "validation_local" / "final" / "report.json").write_text(json.dumps(final))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(); self.addCleanup(self._t.cleanup); self.tmp = Path(self._t.name)

    def run_export(self, ml=True, val=True, out="out", **kw):
        args = ex.argparse.Namespace(ml_root=str(self.tmp / "ml") if ml else None, validation_root=str(self.tmp / "val") if val else None, out=str(self.tmp / out),
                                     no_journal=True, dry_run=False, definitions=None, now=None, no_ops=True, ops_home=None)
        for k, v in kw.items():
            setattr(args, k, v)
        return ex.run(args, NOW), self.tmp / out

    def load(self, out, rel):
        return json.loads((out / rel).read_text())["items" if rel in ("models.json",) or rel.startswith("predictions/") else "data"]


class RegistryTests(Base):
    def test_counts_reconcile_with_source_records(self):
        make_ml(self.tmp / "ml", versions=3); make_val(self.tmp / "val")
        rc, out = self.run_export(); self.assertEqual(rc, 0)
        s = self.load(out, "summary.json"); rows = self.load(out, "models.json")
        defs = json.loads((HERE / "definitions" / "models.json").read_text())["models"]
        self.assertEqual(s["total_registered"], len(rows)); self.assertEqual(len(rows), len(defs))
        self.assertEqual(sum(l["count"] for l in s["lifecycle"]), len(rows))
        r = s["reconciliation"]
        self.assertEqual(r["training_runs"], 6)  # 3 versions x 2 assets
        self.assertEqual(r["model_versions"], sum(x["versions_count"] for x in rows))
        self.assertGreater(r["identical_reproductions_collapsed"], 0)
        btc = self.load(out, "models/ml-direction-btc.json")
        self.assertEqual([v["version"] for v in btc["versions"]], [1, 2, 3])  # no duplicate versions
        self.assertEqual(sum(1 for e in btc["evaluations"] if e["kind"] == "training_run"), 3)

    def test_planned_capabilities_are_never_models(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        _, out = self.run_export()
        s = self.load(out, "summary.json")
        planned = {f["id"]: f for f in s["families"]}
        self.assertEqual(planned["derivatives_order_flow"]["models"], 0); self.assertEqual(planned["derivatives_order_flow"]["status"], "planned")
        ids = {r["id"] for r in self.load(out, "models.json")}
        self.assertFalse(any("funding" in i or "open-interest" in i for i in ids))

    def test_missing_sources_are_unavailable_not_zero(self):
        _, out = self.run_export(ml=False, val=False)
        eng = self.load(out, "ml_engine.json"); self.assertEqual(eng["state"], "unavailable")
        val = self.load(out, "validation.json"); self.assertEqual(val["state"], "unavailable")
        btc = self.load(out, "models/ml-direction-btc.json")
        self.assertFalse(btc["data_available"]); self.assertEqual(btc["status"]["lifecycle"]["id"], "awaiting_data")
        self.assertIsNone(btc["primary_metric"]["current"])

    def test_no_matured_predictions_is_not_zero_performance(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        _, out = self.run_export()
        m = self.load(out, "models/ml-direction-btc.json")["mistakes"]
        self.assertEqual(m["state"], "no_matured_predictions"); self.assertIsNone(m["observed"])
        imp = self.load(out, "improvement.json")
        self.assertEqual(imp["calibration"]["state"], "no_matured_predictions"); self.assertEqual(imp["error_distribution"]["state"], "no_matured_predictions")
        self.assertEqual(imp["by_regime"]["state"], "not_available")

    def test_matured_predictions_produce_real_mistakes(self):
        make_ml(self.tmp / "ml", outcomes=True); make_val(self.tmp / "val")
        _, out = self.run_export()
        d = self.load(out, "models/ml-direction-btc.json")
        self.assertEqual(d["mistakes"]["state"], "available"); self.assertEqual(d["mistakes"]["observed"]["n"], 1)
        self.assertEqual(d["mistakes"]["observed"]["false_up"], 1)  # p=0.52 > .5 but y=0
        preds = self.load(out, "predictions/ml-direction-btc.json")
        self.assertEqual(sorted(p["status"] for p in preds), ["matured", "pending"])
        self.assertEqual(self.load(out, "improvement.json")["calibration"]["state"], "available")

    def test_corrections_are_not_claimed_as_independent_learning(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        _, out = self.run_export()
        for c in self.load(out, "models/ml-direction-btc.json")["mistakes"]["corrections"]:
            self.assertEqual(c["stage"], 5); self.assertFalse(c["independent_improvement"])
        for p in self.load(out, "models/ml-direction-btc.json")["mistakes"]["patterns"]:
            self.assertEqual(p["explanation"], "Explanation not recorded")

    def test_sources_are_never_modified_and_db_is_read_only(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        before = {str(p): sha(p) for r in ("ml", "val") for p in (self.tmp / r).rglob("*") if p.is_file()}
        mtimes = {p: os.stat(p).st_mtime_ns for p in before}
        self.run_export()
        self.assertEqual(before, {str(p): sha(p) for r in ("ml", "val") for p in (self.tmp / r).rglob("*") if p.is_file()})
        self.assertEqual(mtimes, {p: os.stat(p).st_mtime_ns for p in before})
        self.assertEqual([p.name for p in (self.tmp / "ml" / "state").iterdir()].count("research.sqlite-journal"), 0)
        # the connection used by the adapter refuses writes
        import sqlite3 as s3
        from contextlib import closing
        with closing(s3.connect(f"{(self.tmp / 'ml' / 'state' / 'research.sqlite').resolve().as_uri()}?mode=ro", uri=True)) as c:
            with self.assertRaises(s3.OperationalError):
                c.execute("insert into runs values(1,'x')")

    def test_failure_preserves_previous_snapshot(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        rc, out = self.run_export(); self.assertEqual(rc, 0)
        before = {p.name: sha(p) for p in out.glob("*.json") if p.name != "exporter_status.json"}
        (self.tmp / "ml" / "state" / "status.json").write_text(json.dumps({"BTC": {"broken": True}, "ETH": {}, "asof": "2026-12-24T21:23:03+00:00"}))
        rc2, _ = self.run_export(); self.assertEqual(rc2, 1)
        self.assertEqual(before, {p.name: sha(p) for p in out.glob("*.json") if p.name != "exporter_status.json"})
        st = self.load(out, "exporter_status.json"); self.assertEqual(st["state"], "error"); self.assertIsNotNone(st["last_success_at"])

    def test_stale_engine_is_not_reported_healthy(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        stt = json.loads((self.tmp / "ml" / "state" / "status.json").read_text()); stt["asof"] = "2026-12-24T12:00:00+00:00"
        (self.tmp / "ml" / "state" / "status.json").write_text(json.dumps(stt))
        _, out = self.run_export()
        self.assertEqual(self.load(out, "ml_engine.json")["health"]["state"], "stale")
        self.assertIn("ml_engine_status", self.load(out, "summary.json")["stale_sources"])
        self.assertEqual(self.load(out, "models/ml-direction-btc.json")["status"]["operational"]["state"], "stale")

    def test_dry_run_writes_nothing(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        rc, out = self.run_export(dry_run=True); self.assertEqual(rc, 0); self.assertFalse(out.exists())

    def test_new_family_needs_only_definition_data(self):
        base = self.tmp / "defs"; shutil.copytree(HERE / "definitions", base / "definitions"); (base / "historical").mkdir()
        shutil.copy(HERE / "historical" / "historical_evidence.json", base / "historical")
        tax = json.loads((base / "definitions" / "taxonomy.json").read_text())
        tax["families"].append(dict(id="sentiment_x", name="Experimental Sentiment", subfamilies=[dict(id="sx", name="Sentiment X")]))
        (base / "definitions" / "taxonomy.json").write_text(json.dumps(tax))
        models = json.loads((base / "definitions" / "models.json").read_text())
        m = dict(models["models"][0]); m.update(id="sentiment-x1", name="Sentiment X1", family="sentiment_x", subfamily="sx", extra_subfamilies=[])
        models["models"].append(m); (base / "definitions" / "models.json").write_text(json.dumps(models))
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        rc, out = self.run_export(definitions=str(base)); self.assertEqual(rc, 0)
        s = self.load(out, "summary.json")
        fam = next(f for f in s["families"] if f["id"] == "sentiment_x"); self.assertEqual(fam["models"], 1)
        row = next(r for r in self.load(out, "models.json") if r["id"] == "sentiment-x1")
        self.assertEqual(row["lifecycle"], "awaiting_data")  # no evidence yet: never invented


def make_struct(root, scored=False):
    (root / "state").mkdir(parents=True)
    item = lambda fam, asset: dict(id=f"{fam}_{asset}", asset=asset, family=fam, candidate="simple", selected="direction", eligible=4950, version=1, target="positive_return",
                                   event_support=46, reasons=["weak_vs_coin"], forecast="already_issued", horizon="8h", timeframe="4h", scope="research_only",
                                   historical={"direction": {"brier": 0.2505}, "simple": {"brier": 0.2496}, "frequency": {"brier": 0.2505}, "coin": {"brier": 0.25}},
                                   live=dict(issued=1, scored=1 if scored else 0, unresolved=0 if scored else 1, selected_brier=None))
    reg = dict(schema_version=1, generated_at="2026-12-24T21:34:32+00:00", items=[item(f, a) for f in ("structure", "levels", "volume_reference", "transition") for a in ("BTC", "ETH")])
    (root / "state" / "registry.json").write_text(json.dumps(reg)); (root / "state" / "health.json").write_text(json.dumps(dict(status="ok", at="x")))
    db = sqlite3.connect(root / "state" / "structure.sqlite")
    db.executescript("""CREATE TABLE versions(id TEXT,v INTEGER,created INTEGER,fit TEXT,PRIMARY KEY(id,v));
    CREATE TABLE forecasts(id TEXT,i INTEGER,v INTEGER,issued INTEGER,choice TEXT,probabilities TEXT,context TEXT,PRIMARY KEY(id,i));
    CREATE TABLE scores(id TEXT,i INTEGER,y INTEGER,errors TEXT,PRIMARY KEY(id,i));
    CREATE TABLE history(at INTEGER PRIMARY KEY,report TEXT);""")
    for e in reg["items"]:
        db.execute("insert into versions values(?,?,?,?)", (e["id"], 1, 1798147874470, json.dumps(dict(n=4950, last=124866, selected="direction", challenger="simple", reasons=["weak_vs_coin"], ranking={"direction": 0.2505, "simple": 0.2496}, digest="d"))))
        db.execute("insert into forecasts values(?,?,?,?,?,?,?)", (e["id"], 124870, 1, 1798147874472, "direction", json.dumps({"direction": 0.53}), "{}"))
        if scored:
            db.execute("insert into scores values(?,?,?,?)", (e["id"], 124870, 1, "{}"))
    db.commit(); db.close()


class StructureEngineTests(Base):
    def test_structure_models_are_registered_from_the_engines_own_registry(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val"); make_struct(self.tmp / "struct")
        before = {str(p): sha(p) for p in (self.tmp / "struct").rglob("*") if p.is_file()}
        rc, out = self.run_export(structure_root=str(self.tmp / "struct")); self.assertEqual(rc, 0)
        self.assertEqual(before, {str(p): sha(p) for p in (self.tmp / "struct").rglob("*") if p.is_file()})
        rows = {r["id"]: r for r in self.load(out, "models.json")}
        structs = [r for r in rows.values() if r["id"].startswith("struct-")]
        self.assertEqual(len(structs), 8)
        self.assertTrue(all(r["lifecycle"] == "experimental" and r["operational"] == "stale" or r["operational"] in ("healthy", "delayed", "stale") for r in structs))
        d = self.load(out, "models/struct-levels-btc.json")
        self.assertEqual(d["mistakes"]["state"], "no_matured_predictions"); self.assertEqual(d["primary_metric"]["current"]["comparator"], "direction")
        fam = {f["id"]: f for f in self.load(out, "summary.json")["families"]}
        self.assertGreaterEqual(fam["technical"]["models"], 7)
        self.assertIn("support_resistance", [s["id"] for s in fam["technical"]["subfamilies"] if s["status"] == "implemented"])

    def test_missing_structure_engine_is_awaiting_data(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        _, out = self.run_export()
        row = next(r for r in self.load(out, "models.json") if r["id"] == "struct-levels-btc")
        self.assertEqual(row["lifecycle"], "awaiting_data"); self.assertFalse(row["data_available"])

    def test_scored_forecast_produces_real_error(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val"); make_struct(self.tmp / "struct", scored=True)
        _, out = self.run_export(structure_root=str(self.tmp / "struct"))
        m = self.load(out, "models/struct-levels-btc.json")["mistakes"]
        self.assertEqual(m["state"], "available"); self.assertEqual(m["observed"]["n"], 1)
        pred = self.load(out, "predictions/struct-levels-btc.json")[0]
        self.assertEqual((pred["status"], pred["outcome"]), ("matured", 1)); self.assertAlmostEqual(pred["error"], 0.53 - 1)


class OpsDefaultTests(Base):
    def test_ops_document_is_published_by_default_next_to_the_engines(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        rc, out = self.run_export(no_ops=False); self.assertEqual(rc, 0)
        doc = self.load(out, "ops.json")
        for key in ("workers", "market_archive", "candles", "history", "track_a", "resources"):
            self.assertIn(key, doc)
        self.assertEqual(doc["market_archive"]["state"], "unavailable")  # no archive here: unavailable, not zero
        rc2, out2 = self.run_export(no_ops=True, out="out2"); self.assertEqual(rc2, 0)
        self.assertFalse((out2 / "ops.json").exists())


class SealedValidationTests(Base):
    def test_interim_status_cannot_leak_performance(self):
        leaky = dict(asof="2026-12-24T21:13:12+00:00", status="passed", due=5, pairs=4, block_counts=[1] * 10, first_issue="2027-01-02T00:30:00+00:00", last_deadline="2027-05-22T08:30:00+00:00",
                     missing={}, health={}, revisions_ignored=0, promotion=False, model_sha256="abc", delta=-0.01, interval95=[-0.02, -0.001], assets={"BTC": {"bias": 0.01}}, brier=0.2, offsets=[0, 0], negative_blocks=7)
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val", status=leaky)
        _, out = self.run_export()
        v = self.load(out, "validation.json"); blob = json.dumps(v)
        self.assertTrue(v["sealed"]); self.assertEqual(v["pipeline"]["status"], "sealed")
        for forbidden in ('"delta":-0.01', "interval95", "negative_blocks", '"brier"', '"offsets"', '"bias"'):
            self.assertNotIn(forbidden, blob)
        row = next(r for r in self.load(out, "models.json") if r["id"] == "ml-frozen-vol7-move")
        self.assertEqual(row["primary_metric"]["status"], "sealed"); self.assertIsNone(row["primary_metric"]["value"]); self.assertIsNone(row["primary_metric"]["delta"])
        self.assertNotEqual(row["lifecycle"], "independently_validated")

    def test_validation_never_reads_withheld_files(self):
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val")
        for name in ("history.jsonl", "first_observations.csv", "first.csv"):
            (self.tmp / "val" / "validation_local" / name).write_text("SECRET-INTERIM-SCORE")
        _, out = self.run_export()
        for p in out.rglob("*.json"):
            self.assertNotIn("SECRET-INTERIM-SCORE", p.read_text())
        src = (HERE / "sources.py").read_text()
        for name in ("history.jsonl", "first_observations.csv", "matched.jsonl"):
            self.assertNotIn(f'"{name}"', src.replace(f"never reads history.jsonl, first_observations.csv,", ""))

    def test_final_report_is_exposed_only_when_official(self):
        final = dict(status="criteria unmet", delta=0.001, interval95=[-0.001, 0.003], pairs=800, first_issue="x", last_deadline="y")
        make_ml(self.tmp / "ml"); make_val(self.tmp / "val", final=final)
        _, out = self.run_export()
        v = self.load(out, "validation.json"); self.assertFalse(v["sealed"]); self.assertEqual(v["final"]["status"], "criteria unmet")

    def test_coverage_numbers_match_status_snapshot(self):
        make_ml(self.tmp / "ml"); st = dict(asof="2026-12-24T21:13:12+00:00", status="waiting", due=12, pairs=10, block_counts=[10] + [0] * 9, first_issue="2027-01-02T00:30:00+00:00",
                                            last_deadline="2027-05-22T08:30:00+00:00", missing={"BTC": {"x": 1}}, health={}, revisions_ignored=2, promotion=False, model_sha256="abc")
        make_val(self.tmp / "val", status=st)
        _, out = self.run_export()
        c = self.load(out, "validation.json")["coverage"]
        self.assertEqual((c["matched_pairs"], c["due_pairs"], c["expected_pairs"], c["revisions_ignored"]), (10, 12, 840, 2))
        self.assertEqual(c["min_required_overall"], 756); self.assertEqual(c["min_required_per_block"], 68)
        self.assertAlmostEqual(c["matched_fraction_of_due"], 10 / 12)


class CronTests(unittest.TestCase):
    def test_next_fire_matches_schedule(self):
        slots = sources.parse_cron_slots("# c\n34 0,4,8,12,16,20 * * * /bin/sh /x/ml/launch.sh\n23 * * * * /bin/sh /x/ml/launch.sh\nbad line\n")
        self.assertEqual(sources.next_cron_fire(slots, datetime(2026, 12, 24, 21, 30, tzinfo=timezone.utc)).strftime("%H:%M"), "22:23")
        self.assertEqual(sources.next_cron_fire(slots, datetime(2026, 12, 24, 23, 40, tzinfo=timezone.utc)).strftime("%d %H:%M"), "25 00:23")
        self.assertIsNone(sources.next_cron_fire([], datetime.now(timezone.utc)))


class ImportTests(unittest.TestCase):
    def test_packaged_history_is_hash_chained_and_deduplicated(self):
        h = json.loads((HERE / "historical" / "historical_evidence.json").read_text())
        self.assertEqual(h["rejected_runs"], [])
        keys = [(e["model_id"], e["version"], e["source"]["scores_sha256"]) for e in h["evaluations"]]
        self.assertEqual(len(keys), len(set(keys)))
        for e in h["evaluations"]:
            self.assertFalse(e["is_future_performance"]); self.assertFalse(e["promotion"])
            self.assertTrue(e["source"]["reproductions_identical"]); self.assertEqual(len(e["source"]["scores_sha256"]), 64)

    def test_importer_rejects_tampered_scores(self):
        import import_history as ih
        with tempfile.TemporaryDirectory() as t:
            run = Path(t) / "runs" / "20261224T175440434856Z"; run.mkdir(parents=True)
            (run / "scores.json").write_text('{"x": 1}')
            (run / "result.json").write_text(json.dumps({"sha256": {"scores.json": "0" * 64}}))
            ok, rejected = ih.load_runs(Path(t), "runs")
            self.assertEqual(ok, []); self.assertEqual(len(rejected), 1)

    def test_verdict_logic(self):
        import import_history as ih
        self.assertEqual(ih.verdict(0.2, [0.05, 0.3]), "worse"); self.assertEqual(ih.verdict(-0.2, [-0.3, -0.05]), "better")
        self.assertEqual(ih.verdict(0.1, [-0.01, 0.2]), "no_clear_difference"); self.assertEqual(ih.verdict(0.1, None), "worse_point_estimate")


if __name__ == "__main__":
    unittest.main()
