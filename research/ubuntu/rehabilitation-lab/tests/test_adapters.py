"""Adapters against temporary SQLite fixtures that mirror the real schemas (read from the production source code)."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402
import configuration as C  # noqa: E402
from configuration import B  # noqa: E402
from source_adapters.analytical import AnalyticalSource  # noqa: E402
from source_adapters.base import SourceError  # noqa: E402
from source_adapters.ml import MlSource  # noqa: E402


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build_ml(paths, n=60, bad_design=False, drop_column=False):
    paths.ml_models_db.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(paths.ml_models_db)
    c.executescript("""
    create table versions(a,v,created,hash,model,reason,flags,selected,last,primary key(a,v));
    create table pairs(a,i,v,issued,recorded,choice,live,frozen,previous,features,y,scored,pay,primary key(a,i));
    create table incidents(msg primary key,at);
    create table runs(at primary key,registered,scored);""")
    for a in C.ASSETS:
        c.execute("insert into versions values(?,?,?,?,?,?,?,?,?)", (a, 1, 1, "h", "{}", "initial", "[]", "frequency", 100))
    rows, f = synth.make_opps(n, start=5000, seed=2, sharpen=1.0)
    for a in C.ASSETS:
        for r in rows:
            live = {"frequency": f, **{k: r["p"] for k in C.ML_KEYS}}
            c.execute("insert into pairs values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (a, r["slot"], 1, (r["slot"] + 1) * B + 2_000_000, 0, "frequency", json.dumps(live), json.dumps(live), None,
                       json.dumps(r["x"]), r["y"], 1, None))
    c.execute("insert into runs values(?,?,?)", (123456789, n, n))
    if drop_column:
        c.execute("alter table pairs drop column features")
    c.commit()
    c.close()
    paths.ml_research_db.parent.mkdir(parents=True, exist_ok=True)
    r = sqlite3.connect(paths.ml_research_db)
    r.executescript("create table versions(a,v,created,body,primary key(a,v)); create table bars(a,i,seen,bar,primary key(a,i));")
    for a in C.ASSETS:
        r.execute("insert into versions values(?,?,?,?)", (a, 1, 1, json.dumps(dict(selected="frequency", flags=["weak_vs_frequency"],
                                                                                    challenger="combined", last=100, models={}))))
    r.commit()
    r.close()
    paths.ml_design.parent.mkdir(parents=True, exist_ok=True)
    d = dict(train=C.ML_TRAIN, fold=C.ML_FOLD, families=C.ML_FAMILY_COLUMNS, features=list(C.ML_FEATURES))
    if bad_design:
        d["fold"] = 99
    paths.ml_design.write_text(json.dumps(d))


def build_analytical(paths):
    paths.analytical_db.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(paths.analytical_db)
    c.executescript("""
    create table versions(id,v,created,hash,model,selected,flags,primary key(id,v));
    create table forecasts(id,i,v,issued,registered,choice,source,context,live,frozen,prev,y,scored,pay,primary key(id,i));
    create table incidents(id,msg,at,primary key(id,msg));
    create table runs(at primary key,models,registered,scored);""")
    rows, f = synth.make_opps(40, start=7000, seed=3)
    for fam in ("structure", "levels", "volume_reference", "transition"):
        for a in C.ASSETS:
            sid = f"{fam}_{a}"
            c.execute("insert into versions values(?,?,?,?,?,?,?)", (sid, 1, 1, "h", "{}", "detailed", "[]"))
            for r in rows:
                live = {"frequency": f, "direction": r["p"], "simple": r["p"], "detailed": r["p"]}
                c.execute("insert into forecasts values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (sid, r["slot"], 1, (r["slot"] + 1) * B + 2_000_000, 0, "detailed", "{}", json.dumps({"state": "up", "trend": "mixed"}),
                           json.dumps(live), json.dumps(live), None, r["y"], 1, None))
    c.execute("insert into runs values(?,?,?,?)", (999, 8, 1, 1))
    c.commit()
    c.close()


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.paths = synth.test_paths(self.t.name)

    def test_ml_adapter_reads_twelve_streams_and_never_modifies_sources(self):
        build_ml(self.paths)
        before = {p: sha(p) for p in (self.paths.ml_models_db, self.paths.ml_research_db, self.paths.ml_design)}
        streams, meta = MlSource(self.paths).read()
        self.assertEqual(len(streams), 12)
        self.assertEqual({s.model_id for s in streams}, {f"ml-direction-{a.lower()}:{k}" for a in C.ASSETS for k in C.ML_KEYS})
        s = next(x for x in streams if x.key == "combined" and x.asset == "BTC")
        self.assertEqual(len(s.opps), 60)
        self.assertEqual(s.registry_id, "ml-direction-btc")
        self.assertTrue(s.decision["rejected"])                 # existing engine decision preserved verbatim
        self.assertEqual(before, {p: sha(p) for p in before})
        self.assertEqual(meta["problems"], [])
        self.assertFalse(any(self.paths.ml_models_db.parent.glob("*-wal")))   # no WAL/SHM created by the reader

    def test_ml_adapter_reports_changed_design_instead_of_trusting_it(self):
        build_ml(self.paths, bad_design=True)
        _, meta = MlSource(self.paths).read()
        self.assertTrue(any("design.json" in p for p in meta["problems"]))

    def test_ml_adapter_fails_loudly_on_schema_change_and_missing_database(self):
        build_ml(self.paths, drop_column=True)
        with self.assertRaises(SourceError):
            MlSource(self.paths).read()
        other = synth.test_paths(tempfile.mkdtemp())
        with self.assertRaises(SourceError):
            MlSource(other).read()

    def test_analytical_adapter_reads_eight_streams(self):
        build_analytical(self.paths)
        before = sha(self.paths.analytical_db)
        streams, meta = AnalyticalSource(self.paths).read()
        self.assertEqual(len(streams), 8)
        self.assertEqual(streams[0].registry_id.split("-")[0], "struct")
        self.assertTrue(all(len(s.opps) == 40 and not s.refit_supported for s in streams))
        self.assertEqual(before, sha(self.paths.analytical_db))

    def test_adapter_streams_drive_the_engine_without_fabrication(self):
        from engine import Engine
        build_ml(self.paths, n=60)
        build_analytical(self.paths)
        proto_path, _ = synth.test_protocol(self.t.name)
        before = {p: sha(p) for p in (self.paths.ml_models_db, self.paths.analytical_db, self.paths.ml_research_db)}
        eng = Engine(self.paths, {"ml": MlSource(self.paths), "analytical": AnalyticalSource(self.paths)},
                     now_fn=lambda: 5200 * B, readings_fn=lambda: dict(loadavg=.1, cpus=2, free_disk_mb=9e4, free_mem_mb=4000, db_mb=1),
                     protocol_path=proto_path, export=False)
        self.addCleanup(eng.close)
        r = eng.run("all", force=True)
        self.assertEqual(r["status"], "COMPLETED", r["error"])
        counts = {x["classification"]: x["n"] for x in map(dict, eng.db.execute(
            "select classification,count(*) n from eligibility_assessments group by 1"))}
        self.assertEqual(sum(counts.values()), 20)
        self.assertEqual(eng.db.execute("select count(*) from candidates").fetchone()[0], 0)
        self.assertEqual(before, {p: sha(p) for p in before})


if __name__ == "__main__":
    unittest.main()
