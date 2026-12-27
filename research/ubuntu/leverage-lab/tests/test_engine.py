"""Registration, settlement and recovery on the real shared simulator with real Fusion output."""
import hashlib
import json
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace

import common as C
import settlement as ST
from common import B, H, SLOT, after_horizon, decision_time, engine


def dump(path, tables):
    db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    out = {t: db.execute(f"select * from {t} order by 1,2").fetchall() for t in tables}
    db.close()
    return hashlib.sha256(json.dumps(out, default=str).encode()).hexdigest()


class Registration(C.Base):
    @classmethod
    def setUpClass(cls):
        cls.tmp = C.copy_home(3)
        home = cls.tmp / "home"
        cls.before = dict(fusion=dump(home / "fusion-lab/state/fusion.db", ["fusion_decisions", "fusion_positions"]), ledger=dump(home / "central-lab/state/ledger.db", ["orders", "decisions"]))
        cls.eng = engine(cls.tmp, decision_time())
        cls.eng.set_meta("epoch_ms", 0)
        cls.out = cls.eng.observe()

    def q(self, sql, *a):
        return [dict(r) for r in self.eng.db.execute(sql, a)]

    def test_every_primary_fusion_decision_becomes_one_opportunity(self):
        self.assertEqual(self.out["status"], "OK")
        self.assertEqual(self.out["new"], 6)
        self.assertEqual(self.q("select count(*) n from leverage_opportunities")[0]["n"], 6)

    def test_scenario_universe_covers_all_leverages_1_to_20_for_each_opportunity(self):
        for o in self.q("select opportunity_id from leverage_opportunities"):
            levs = {r["leverage"] for r in self.q("select leverage from leverage_scenario_specs where opportunity_id=? and relation='ORIGINAL'", o["opportunity_id"])}
            self.assertEqual(levs, set(range(1, 21)))

    def test_registered_before_any_outcome_exists(self):
        self.assertEqual(self.q("select count(*) n from leverage_scenario_results where final=1 and evidence!='INFEASIBLE'")[0]["n"], 0)

    def test_prospective_and_reconstructed_are_labelled_separately(self):
        prov = {r["provenance"]: r["n"] for r in self.q("select provenance,count(*) n from leverage_opportunities group by 1")}
        self.assertEqual(prov.get("PROSPECTIVE_SHADOW"), 2)             # only the slot decided just now
        self.assertEqual(prov.get("HISTORICAL_RECONSTRUCTION"), 4)

    def test_opportunity_identity_is_stable_and_rerun_creates_nothing(self):
        before = self.q("select count(*) n from leverage_opportunities")[0]["n"], self.q("select count(*) n from leverage_scenario_specs")[0]["n"]
        again = engine(self.tmp, decision_time() + 120_000)
        again.observe()
        self.assertEqual((again.db.execute("select count(*) from leverage_opportunities").fetchone()[0], again.db.execute("select count(*) from leverage_scenario_specs").fetchone()[0]), before)

    def test_decision_time_context_is_frozen_and_causal(self):
        c = self.q("select o.decided_ms, c.features from leverage_opportunities o join leverage_context c using(opportunity_id)")
        for r in c:
            f = json.loads(r["features"])["features"]
            self.assertLessEqual(f["mark_ms"], r["decided_ms"])
            self.assertIsNotNone(f["sigma_1h"])

    def test_records_are_immutable(self):
        for sql in ("update leverage_opportunities set asset='ETH'", "delete from leverage_scenario_specs", "update leverage_context set vol_bucket='LOW'", "delete from leverage_protocols"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.eng.db.execute(sql)

    def test_sources_are_untouched(self):
        home = self.tmp / "home"
        self.assertEqual(dump(home / "fusion-lab/state/fusion.db", ["fusion_decisions", "fusion_positions"]), self.before["fusion"])
        self.assertEqual(dump(home / "central-lab/state/ledger.db", ["orders", "decisions"]), self.before["ledger"])

    def test_original_fusion_decision_is_kept_with_every_source_reference(self):
        r = self.q("select original_action,original_leverage,source_refs from leverage_opportunities where asset='BTC' and slot=398")[0]
        self.assertEqual(r["original_action"], "TRADE")
        self.assertIn("fusion_decision", json.loads(r["source_refs"]))


class Settlement(C.Base):
    @classmethod
    def setUpClass(cls):
        cls.tmp = C.copy_home(2)
        cls.eng = engine(cls.tmp, decision_time())
        cls.eng.set_meta("epoch_ms", 0)
        cls.eng.observe()
        cls.later = after_horizon()

    def test_nothing_settles_before_the_horizon(self):
        e = engine(self.tmp, decision_time() + H)
        out = e.settle(decision_time() + H)
        self.assertEqual(out["settled"], 0)

    def test_settles_through_the_shared_simulator_and_is_idempotent(self):
        e = engine(self.tmp, self.later)
        out = e.settle(self.later, max_n=120, max_seconds=100)
        self.assertEqual(out["settled"], 120)
        n1 = e.db.execute("select count(*) from leverage_scenario_results").fetchone()[0]
        again = e.settle(self.later, max_n=0 or 120, max_seconds=100)
        self.assertEqual(e.db.execute("select count(*) from leverage_scenario_results").fetchone()[0], n1 + again["settled"])
        dup = e.db.execute("select count(*) from (select scenario_id from leverage_scenario_results group by 1 having count(*)>1)").fetchone()[0]
        self.assertEqual(dup, 0)

    def test_interruption_between_batches_loses_nothing_and_duplicates_nothing(self):
        e1 = engine(self.tmp, self.later)
        a = e1.settle(self.later, max_n=30, max_seconds=100)
        e2 = engine(self.tmp, self.later)                            # a "restart": fresh process state
        b = e2.settle(self.later, max_n=30, max_seconds=100)
        ids = [r[0] for r in e2.db.execute("select scenario_id from leverage_scenario_results")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(a["settled"] + b["settled"], 60)

    def test_results_are_position_specific_and_account_for_costs(self):
        e = engine(self.tmp, self.later)
        e.settle(self.later, max_n=200, max_seconds=100)
        rows = [dict(r) for r in e.db.execute("select s.leverage,s.margin_usd,s.notional_usd,r.* from leverage_scenario_specs s join leverage_scenario_results r on r.scenario_id=s.scenario_id "
                                              "where r.evidence='CONFIRMED_SIMULATION' and s.relation='ORIGINAL' and s.margin_usd=500")]
        self.assertTrue(rows)
        for r in rows:
            self.assertGreater(r["fees_usd"], 0)                                         # real fees, not scaled
            self.assertGreaterEqual(r["net_pnl_usd"], -500 - 1e-6)                       # an isolated position never loses more than its margin
            self.assertAlmostEqual(r["fees_usd"] / r["notional_usd"], rows[0]["fees_usd"] / rows[0]["notional_usd"], delta=3e-4)

    def test_classification_of_simulator_outcomes(self):
        R = lambda **k: SimpleNamespace(**dict(dict(status="SETTLED", evidence="POSITION_SPECIFIC_SIMULATION", approximate=False, net_pnl_usd=10.0, flags=[]), **k))
        self.assertEqual(ST.classify(R(), 500)[:2], ("SETTLED", "CONFIRMED_SIMULATION"))
        self.assertEqual(ST.classify(R(approximate=True), 500)[1], "POSITION_SPECIFIC_ESTIMATE")
        self.assertEqual(ST.classify(R(flags=["PATH_COVERAGE_GAP"]), 500)[1], "POSITION_SPECIFIC_ESTIMATE")
        self.assertEqual(ST.classify(R(evidence="CONSERVATIVE_BOUNDED_ESTIMATE"), 500)[1], "PARTIAL_EVIDENCE")
        s, ev, net, fl = ST.classify(R(status="LIQUIDATED", net_pnl_usd=-900.0), 500)
        self.assertEqual((s, net), ("LIQUIDATED", -500))
        self.assertIn("CLIPPED_TO_RESERVED_MARGIN", fl)
        self.assertEqual(ST.classify(R(status="NOT_FILLED", net_pnl_usd=None, flags=["ENTRY_QUOTE_UNAVAILABLE"]), 500)[1], "MISSING_MARKET_DATA")
        self.assertEqual(ST.classify(R(status="NOT_FILLED", net_pnl_usd=None), 500)[1:3], ("CONFIRMED_SIMULATION", 0.0))
        s, ev, net, fl = ST.classify(R(status="UNRESOLVED", net_pnl_usd=None), 500)
        self.assertEqual((ev, net), ("UNRESOLVED", None))                                # unknown is never zero


class MissingMarketData(C.Base):
    def test_unresolved_scenarios_retry_then_become_missing_never_zero(self):
        self.tmp = C.copy_home(1)
        e = engine(self.tmp, decision_time())
        e.set_meta("epoch_ms", 0)
        e.observe()
        import sqlite3 as S
        f = S.connect(self.tmp / "home/paper-feed/state/feed.db")
        f.execute("delete from marks")                                                   # the whole price path disappears
        f.commit(), f.close()
        e2 = engine(self.tmp, after_horizon())
        out = e2.settle(after_horizon(), max_n=40, max_seconds=60)
        self.assertEqual(out["settled"], 0)
        self.assertGreater(out["retried"], 0)
        late = after_horizon() + e2.proto["simulation"]["unresolved_after_ms"] + B
        e3 = engine(self.tmp, late)
        out = e3.settle(late, max_n=40, max_seconds=60)
        ev = {r[0] for r in e3.db.execute("select evidence from leverage_scenario_results where evidence not in ('INFEASIBLE')")}
        self.assertTrue(ev <= {"UNRESOLVED", "MISSING_MARKET_DATA"}, ev)
        self.assertEqual(e3.db.execute("select count(*) from leverage_scenario_results where net_pnl_usd is not null and evidence not in ('INFEASIBLE')").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
