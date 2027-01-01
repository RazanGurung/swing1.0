"""The replay runner against a synthetic home: the REAL Fusion decision pipeline and ledger, point-in-time candles, LEVEL_1 bounded settlement. Synthetic data: mechanics only, never skill."""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

import synth
from replaylab import config as C
from replaylab import db as DB
from replaylab import fusionkit as FK
from replaylab import members as M
from replaylab import runner as RN
from replaylab import sources as S

PROTO, SHA = C.load_protocol()
B = synth.B
UBUNTU = Path(__file__).resolve().parents[2]
FIRST = synth.EPOCH_4H // B
KIT = FK.load(UBUNTU / "fusion-lab")


class Strong:
    """A TEST DOUBLE for the member provider: every member agrees strongly, so the decision pipeline has something to trade. Real members are exercised in test_members."""

    def __init__(self, up=True):
        self.p = 0.78 if up else 0.22

    def forecast(self, pit, asset, slot):
        bars = pit.candles(asset, "4h")
        if not bars or bars[-1]["open_ms"] // B != slot:
            return dict(status="STALE_OR_MISSING_CANDLE", p=None, versions={})
        return dict(status="OK", p={m: self.p for m in M.MEMBERS}, issued_ms=(slot + 1) * B + 1_800_000, versions={"double": "strong"})


def build(n=400, vol=0.02, **kw):
    rows = {("BTC", "4h"): synth.candles("BTC", "4h", synth.EPOCH_4H, n, vol=vol, **kw), ("ETH", "4h"): synth.candles("ETH", "4h", synth.EPOCH_4H, n, seed=11, vol=vol, **kw)}
    home = synth.add_central(synth.build_home(hot=rows))
    return Path(home)


def experiment(home, name="EXP-T", provider=None, portfolios=None, root=None):
    paths = synth.paths_for(home)
    sources = S.Sources(paths)
    sources.candles.pin()
    rdb = DB.open_db(Path(root or tempfile.mkdtemp(prefix="replay-state-")) / "replay.db")
    DB.migrate(rdb, 1)
    exp_root = Path(root or tempfile.mkdtemp(prefix="replay-exp-")) / name
    return RN.Experiment(paths, sources, PROTO, SHA, KIT, rdb, name, exp_root, provider or Strong(), portfolios=portfolios), rdb


class Runner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = build()
        cls.exp, cls.rdb = experiment(cls.home)
        cls.first = FIRST + 100
        cls.out = cls.exp.run(cls.first, cls.first + 11)

    def q(self, sql, *a):
        return [dict(r) for r in self.exp.eng.db.execute(sql, a)]

    def test_every_active_portfolio_decides_every_asset_and_slot_exactly_once(self):
        n_p = len(self.exp.eng.active_portfolios())
        self.assertEqual(len(self.q("select 1 from fusion_decisions")), n_p * 2 * 12)
        self.assertEqual(len(self.q("select distinct portfolio_id,asset,slot from fusion_decisions")), n_p * 2 * 12)
        self.assertEqual({r["portfolio_id"] for r in self.q("select portfolio_id from fusion_decisions")} >= {"fusion-primary", "fusion-frozen-baseline"}, True)

    def test_historical_decisions_are_never_labelled_prospective(self):
        self.assertEqual({r["provenance"] for r in self.q("select provenance from fusion_decisions")}, {"HISTORICAL_RECONSTRUCTION"})

    def test_candle_only_decisions_are_level_1_and_say_what_is_missing(self):
        lv = {r[0] for r in self.rdb.execute("select distinct evidence_level from rp_decisions")}
        self.assertEqual(lv, {"LEVEL_1_CANDLE"})
        st = {r["no_trade_reason"] for r in self.q("select no_trade_reason from fusion_decisions where action='NO_TRADE'")}
        self.assertNotIn("NO_FORECASTS", st)
        usage = self.q("select engine,status,used from fusion_engine_usage where engine in ('regime','weighting','rehabilitation')")
        self.assertTrue(usage and all(u["status"] in ("MISSING", "ABLATED") and u["used"] == 0 for u in usage), "engine inputs with no point-in-time record are reported missing, never back-filled")

    def test_the_20x_ceiling_holds_everywhere_and_is_enforced_by_the_schema(self):
        self.assertLessEqual(max(r[0] for r in self.rdb.execute("select leverage from rp_decisions")), 20)
        self.assertLessEqual(max(r["leverage"] for r in self.q("select leverage from fusion_decisions")), 20)
        with self.assertRaises(sqlite3.IntegrityError):
            self.rdb.execute("INSERT INTO rp_decisions VALUES('x','p','d','BTC',1,1,1,1,1,1,1,'v',NULL,'TRADE',1,21,1.0,'LEVEL_1_CANDLE',NULL,'{}')")

    def test_candle_outcomes_are_bounded_intervals_and_never_confirmed(self):
        rows = self.rdb.execute("select pnl_confirmed,pnl_conservative,pnl_optimistic,financial_outcome from rp_outcomes").fetchall()
        self.assertTrue(rows, "the strong double must have produced settled trades")
        self.assertTrue(all(r[0] is None for r in rows))
        self.assertTrue(all(r[1] <= r[2] + 1e-9 for r in rows))
        self.assertEqual({r[3] for r in rows}, {"CONSERVATIVE_BOUNDED_ESTIMATE"})
        ev = self.q("select evidence from fusion_position_results")
        self.assertEqual({e["evidence"] for e in ev}, {"CANDLE_BOUNDED_ESTIMATE"})

    def test_the_ledger_reconciles_for_every_portfolio(self):
        for p in self.exp.eng.active_portfolios():
            rec = self.kit_reconcile(p)
            self.assertTrue(rec["ok"], rec)

    def kit_reconcile(self, p):
        return KIT.PF.reconcile(self.exp.sim, self.exp.eng.db, p["portfolio_id"], p["initial_equity_usd"])

    def test_rerunning_the_same_range_changes_nothing(self):
        before = (len(self.q("select 1 from fusion_decisions")), self.rdb.execute("select count(*) from rp_outcomes").fetchone()[0], self.exp.summary())
        self.exp.run(self.first, self.first + 11)
        after = (len(self.q("select 1 from fusion_decisions")), self.rdb.execute("select count(*) from rp_outcomes").fetchone()[0], self.exp.summary())
        self.assertEqual(before, after)

    def test_a_decision_uses_only_candles_that_were_available(self):
        r = self.rdb.execute("select decision_time_ms,source_available_time_ms from rp_decisions limit 1").fetchone()
        self.assertGreaterEqual(r[0], r[1])

    def test_the_experiment_is_immutable_a_changed_configuration_needs_a_new_id(self):
        paths = synth.paths_for(self.home)
        with self.assertRaises(RN.ReplayError):
            RN.Experiment(paths, S.Sources(paths), PROTO, SHA, KIT, self.rdb, "EXP-T", Path(tempfile.mkdtemp()), Strong(), assets=("BTC",))

    def test_no_production_path_is_written(self):
        for f in ("history.sqlite",):
            self.assertTrue((self.home / "jev-lab" / "history" / "state" / f).is_file())
        self.assertFalse((self.home / "fusion-lab" / "state").exists(), "the experiment's Fusion database lives under the experiment's own root, not the home's fusion-lab")


class Level3(unittest.TestCase):
    """The same runner on a home with marks, order books and Central's mechanics (Fusion's own synthetic world, imported from its tests): the real position-specific simulator settles."""

    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, str(UBUNTU / "fusion-lab" / "tests"))
        import fixtures as F
        cls.tmp = Path(tempfile.mkdtemp(prefix="replay-l3-"))
        cls.home = cls.tmp / "home"
        F.World(cls.home, hist_ms=30 * F.H, future_ms=12 * F.H, vol=0.0030, ramp=(F.T0, F.T0 + 6 * F.H, 0.03))
        slot = 398
        rows = {("BTC", "4h"): synth.candles("BTC", "4h", (slot - 80) * B, 82, vol=0.02), ("ETH", "4h"): synth.candles("ETH", "4h", (slot - 80) * B, 82, seed=11, vol=0.02)}
        synth.build_home(root=cls.home, hot=rows)
        cls.exp, cls.rdb = experiment(cls.home, "EXP-L3")
        cls.exp.run(slot, slot)

    def test_decisions_are_execution_grade_and_settle_with_the_shared_simulator(self):
        self.assertEqual({r[0] for r in self.rdb.execute("select evidence_level from rp_decisions")}, {"LEVEL_3_EXECUTION"})
        rows = self.rdb.execute("select outcome_class,pnl_confirmed,pnl_conservative,pnl_optimistic,financial_outcome from rp_outcomes").fetchall()
        self.assertTrue(rows)
        self.assertTrue(all(r[0] in ("SETTLED", "LIQUIDATED") and r[1] is not None and r[1] == r[2] == r[3] for r in rows))

    def test_a_replayed_position_is_never_labelled_a_prospective_shadow_execution(self):
        ev = {r["evidence"] for r in self.exp.eng.db.execute("select evidence from fusion_position_results")}
        self.assertEqual(ev, {"POSITION_SPECIFIC_SIMULATION"})
        self.assertNotIn("PROSPECTIVE_SHADOW_EXECUTION", {r[0] for r in self.rdb.execute("select financial_outcome from rp_outcomes")})
        self.assertEqual({r["provenance"] for r in self.exp.eng.db.execute("select provenance from fusion_decisions")}, {"HISTORICAL_RECONSTRUCTION"})

    def test_ledgers_reconcile_and_equity_moved_only_by_booked_pnl(self):
        for p in self.exp.eng.active_portfolios():
            rec = KIT.PF.reconcile(self.exp.sim, self.exp.eng.db, p["portfolio_id"], p["initial_equity_usd"])
            self.assertTrue(rec["ok"], rec)
        s = self.exp.summary()["fusion-primary"]
        booked = self.rdb.execute("select sum(pnl_confirmed) from rp_outcomes where portfolio_id='fusion-primary'").fetchone()[0]
        self.assertAlmostEqual(s["equity_conservative_usd"], 10_000 + booked, places=4)

    def test_the_20x_ceiling_holds_with_real_market_limits(self):
        self.assertLessEqual(max(r[0] for r in self.rdb.execute("select leverage from rp_decisions")), 20)


class NoLookahead(unittest.TestCase):
    def test_poisoning_every_candle_after_the_last_decision_changes_no_decision(self):
        from replaylab import leakage as L
        home = build()
        first, last = FIRST + 150, FIRST + 159
        cutoff = (last + 1) * B + RN.DECIDE_OFFSET_MS
        digests = []
        for poisoned in (False, True):
            paths = synth.paths_for(home)
            sources = S.Sources(paths)
            sources.candles.pin()
            if poisoned:
                sources = L.PoisonedSources(sources, cutoff, PROTO)
            root = Path(tempfile.mkdtemp(prefix="replay-poison-"))
            rdb = DB.open_db(root / "replay.db")
            DB.migrate(rdb, 1)
            exp = RN.Experiment(paths, sources, PROTO, SHA, KIT, rdb, "EXP-P", root / "exp", Strong())
            exp.run(first, last, budget_events=10 ** 9)
            digests.append(C.digest([[r["decision_id"], r["stages"], r["body"]] for r in exp.eng.db.execute("select decision_id,stages,body from fusion_decisions where decided_ms<=? order by decision_id", (cutoff,))]))
        self.assertEqual(digests[0], digests[1], "a decision made before the cutoff changed when only later candles were poisoned: look-ahead")


class Publication(unittest.TestCase):
    def test_an_empty_database_publishes_no_data_and_a_run_publishes_only_recorded_numbers(self):
        import json
        from replaylab import publish as PUB
        root = Path(tempfile.mkdtemp())
        rdb = DB.open_db(root / "r.db")
        DB.migrate(rdb, 1)
        empty = PUB.build(rdb, PROTO, SHA, 5, {"candles": True})
        self.assertEqual(empty["state"], "NO_DATA")
        self.assertEqual(empty["experiments"], [])
        self.assertEqual(empty["mode"], "HISTORICAL_RESEARCH_ONLY")
        self.assertIs(empty["hard_limits"]["production_activation"], False)
        home = build()
        exp, rdb2 = experiment(home, "EXP-PUB")
        exp.run(FIRST + 100, FIRST + 105)
        doc = PUB.build(rdb2, PROTO, SHA, 9, {"candles": True})
        self.assertEqual(doc["state"], "OK")
        e = doc["experiments"][0]
        self.assertEqual(e["decisions"], rdb2.execute("select count(*) from rp_decisions").fetchone()[0])
        self.assertTrue(all(o["pnl_confirmed"] is None for o in e["outcomes"] if o["evidence_level"] == "LEVEL_1_CANDLE"))
        self.assertTrue(all("SIMULATED" in doc["labels"]["experiments"] or "HISTORICAL" in doc["labels"]["experiments"] for _ in [0]))
        out = Path(tempfile.mkdtemp())
        man = PUB.write(doc, out)
        for name in PUB.SECTIONS:
            body = (out / f"{name}.json").read_bytes()
            self.assertEqual(C.sha(body), man["files"][f"{name}.json"])
            env = json.loads(body)
            self.assertEqual((env["schema_version"], env["generated_at"]), (1, man["generated_at"]))
        self.assertEqual(json.loads((out / "summary.json").read_bytes())["data"]["schema"], "replay-summary-v1")
        self.assertEqual(json.loads((out / "manifest.json").read_bytes())["generated_at"], man["generated_at"])
        self.assertEqual([p.name for p in out.iterdir() if p.name.endswith(".tmp")], [])


class Cli(unittest.TestCase):
    def test_inventory_and_publish_run_against_a_synthetic_home_without_writing_to_it(self):
        import json
        from replaylab import cli
        home = build(60)
        root = Path(tempfile.mkdtemp(prefix="replay-cli-"))
        before = sorted(str(p.relative_to(home)) for p in home.rglob("*") if p.is_file())
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(["inventory", "--root", str(root), "--home", str(home)]), 0)
            self.assertEqual(cli.main(["publish", "--root", str(root), "--home", str(home)]), 0)
        after = sorted(str(p.relative_to(home)) for p in home.rglob("*") if p.is_file())
        added = sorted(set(after) - set(before))
        self.assertEqual(set(before) - set(after), set(), "an existing file disappeared")
        pub = "jev-lab\\research\\runtime\\replay\\" if "\\" in added[0] else "jev-lab/research/runtime/replay/"
        self.assertEqual(added, sorted(pub + n for n in [s + ".json" for s in ("summary", "coverage", "experiments", "parity", "verification", "incidents")] + ["manifest.json"]),
                         "the only additions are the engine's own atomic publication files")
        cov = json.loads((home / "jev-lab" / "research" / "runtime" / "replay" / "coverage.json").read_text())
        self.assertEqual(cov["data"]["totals"]["duplicates"], 0)

if __name__ == "__main__":
    unittest.main()
