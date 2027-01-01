"""The receiver accepts only validated, expiring, digest-bound requests, never lowers a promotion gate, and applies them through the existing lifecycle."""
import json
import unittest

import analysis as AN
import database as D
import evaluator as EV
import receiver as RC
import common as C
from common import WorldCase, engine, rows

NOW = 1_000_000_000_000
HOUR = 3_600_000


class Receiver(WorldCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eng = engine(cls.tmp, NOW)
        cls.primary = cls.eng.meta("primary_portfolio_id")
        cls.dir = cls.eng.paths.promotion_requests_dir
        cls.dir.mkdir(parents=True, exist_ok=True)
        base = cls.eng.params("primary@1")
        cls.cands = {}
        for n, edge in ((1, 0.021), (2, 0.022), (3, 0.023)):
            params = dict(base, min_edge=edge)
            pid, cid = f"challenger-{n:03d}@1", f"cand-{n:03d}"
            cls.eng.register_policy(pid, params, parent="primary@1", note="test")
            with D.tx(cls.eng.db):
                cls.eng.db.execute("INSERT INTO fusion_candidates VALUES(?,?,?,?,?,?,?,?,?)", (cid, pid, "primary@1", json.dumps({"min_edge": [0.02, edge]}), "PROPOSAL:C-test", NOW, "PROSPECTIVE_SHADOW", "ACTIVE", None))
                cls.eng.db.execute("INSERT INTO fusion_candidate_origin VALUES(?,?,?,?)", (cid, "PROPOSAL", "C-test-%d" % n, NOW))
            cls.eng.add_portfolio(f"fusion-challenger-{n:03d}", "CHALLENGER", pid, "test shadow")
            cls.cands[cid] = (pid, params)
        cls._orig = EV.latest_reports

    @classmethod
    def tearDownClass(cls):
        EV.latest_reports = cls._orig
        super().tearDownClass()

    def report(self, cid, conclusion="VALIDATED_IMPROVEMENT", matched=300, weeks=20.0):
        n = cid.split("-")[1]
        EV.latest_reports = lambda p: {("MATCHED_SINCE_START", f"fusion-challenger-{n}", self.eng.meta("primary_portfolio_id")): dict(
            at_ms=NOW, conclusion=conclusion, body=dict(matched=matched, prospective_weeks=weeks, mean_difference=5.0, interval=[1.0, 9.0]))}

    def request(self, cid, rid, **over):
        pid, params = self.cands[cid]
        champ = rows(self.eng, "select policy_id from fusion_portfolios where portfolio_id=?", self.eng.meta("primary_portfolio_id"))[0]["policy_id"]
        doc = dict(request_version=1, request_id=rid, kind="AUTHORISE_PROMOTION", candidate_id=cid, policy_id=pid, params_digest=RC.params_digest(params), champion_policy_id=champ,
                   mode="AUTOMATIC_PAPER_PROMOTION", max_leverage=20, real_trading=False, issued_ms=NOW, expires_ms=NOW + HOUR, evidence_digest="a" * 64, controller="test")
        doc.update(over)
        (self.dir / f"{rid}.json").write_text(json.dumps(doc))
        return doc

    def run_lifecycle(self, now):
        with D.tx(self.eng.db):
            RC.consume(self.eng, now)
            return AN.lifecycle(self.eng, now)

    def st(self, rid):
        return RC.state(self.eng.db, rid)

    def test_a_malformed_or_unsafe_request_is_refused_and_recorded(self):
        bad = {"A-lev-25": dict(max_leverage=25), "A-real": dict(real_trading=True), "A-digest": dict(params_digest="b" * 64), "A-expired": dict(expires_ms=NOW - 1, issued_ms=NOW - 2),
               "A-long": dict(expires_ms=NOW + 48 * HOUR), "A-champ": dict(champion_policy_id="challenger-099@1"), "A-mode": dict(mode="AUTOMATIC_PAPER_CANARY_X"),
               "A-extra": dict(surprise="x"), "A-ghost": dict(candidate_id="cand-099")}
        for rid, over in bad.items():
            self.request("cand-001", rid, **over)
        self.run_lifecycle(NOW)
        for rid in bad:
            self.assertEqual(self.st(rid), "REJECTED", rid)
        self.assertFalse(RC.authorised(self.eng, "cand-001", NOW))
        self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-primary")

    def test_authorisation_never_lowers_the_independent_gates(self):
        self.request("cand-002", "A-valid-2")
        for concl, matched, weeks in (("VALIDATED_IMPROVEMENT", 60, 4.0), ("FUSION_OUTPERFORMING", 300, 20.0), ("COMPARABLE", 300, 20.0)):
            self.report("cand-002", concl, matched, weeks)
            self.assertNotIn(("cand-002", "PROMOTED"), self.run_lifecycle(NOW + 1))
        self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-primary")

    def test_without_an_authorisation_a_validated_correction_challenger_waits(self):
        self.report("cand-003")
        acts = self.run_lifecycle(NOW + 2)
        self.assertIn(("cand-003", "PROMOTION_ELIGIBLE"), acts)
        self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-primary")

    def test_zz_authorised_promotion_is_single_use_idempotent_and_reversible_by_a_safety_request(self):
        self.request("cand-001", "A-good-1")
        self.report("cand-001")
        self.assertEqual(self.run_lifecycle(NOW + 10), [("cand-001", "PROMOTED")])
        self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-challenger-001")
        self.assertEqual(self.st("A-good-1"), "CONSUMED")
        n = rows(self.eng, "select count(*) n from fusion_promotion_requests")[0]["n"]
        self.run_lifecycle(NOW + 11)                       # repeated delivery of the same file records nothing and promotes nothing twice
        self.assertEqual(rows(self.eng, "select count(*) n from fusion_promotion_requests")[0]["n"], n)
        self.assertEqual(rows(self.eng, "select count(*) n from fusion_policy_events where event='PROMOTED'")[0]["n"], 1)
        # a hard safety failure: restore the previous primary
        rid = "R-safety-1"
        (self.dir / f"{rid}.json").write_text(json.dumps(dict(request_version=1, request_id=rid, kind="SAFETY_ROLLBACK", reason="INVALID_POLICY_DIGEST", from_portfolio="fusion-challenger-001",
                                                                to_portfolio="fusion-primary", max_leverage=20, real_trading=False, issued_ms=NOW + 20, expires_ms=NOW + HOUR, evidence_digest="c" * 64, controller="test")))
        with D.tx(self.eng.db):
            RC.consume(self.eng, NOW + 20)
            self.assertEqual(RC.apply_rollbacks(self.eng, NOW + 20), [(rid, "RESTORED")])
        self.assertEqual(self.eng.meta("primary_portfolio_id"), "fusion-primary")
        self.assertEqual(rows(self.eng, "select status from fusion_candidates where candidate_id='cand-001'")[0]["status"], "ROLLED_BACK")
        with D.tx(self.eng.db):
            self.assertEqual(RC.apply_rollbacks(self.eng, NOW + 21), [], "a rollback request is applied once")
        frozen = rows(self.eng, "select params from fusion_policies where policy_id='frozen_baseline@1'")[0]["params"]
        self.assertEqual(json.loads(frozen), self.eng.proto["policies"]["frozen_baseline@1"])

    def test_zzz_with_nothing_safe_to_restore_new_entries_pause_fail_closed(self):
        rid = "R-pause-1"
        (self.dir / f"{rid}.json").write_text(json.dumps(dict(request_version=1, request_id=rid, kind="SAFETY_ROLLBACK", reason="LEVERAGE_LIMIT_VIOLATION", from_portfolio=self.eng.meta("primary_portfolio_id"),
                                                                to_portfolio="fusion-frozen-baseline", max_leverage=20, real_trading=False, issued_ms=NOW + 30, expires_ms=NOW + HOUR, evidence_digest="d" * 64, controller="test")))
        with D.tx(self.eng.db):
            RC.consume(self.eng, NOW + 30)
            self.assertEqual(RC.apply_rollbacks(self.eng, NOW + 30), [(rid, "PAUSED")])
        self.assertTrue(RC.entries_paused(self.eng, self.eng.meta("primary_portfolio_id")))
        self.assertFalse(RC.entries_paused(self.eng, "fusion-frozen-baseline"), "the frozen baseline is never paused by a request")
        self.eng.set_meta("entries_paused", "{corrupt")
        self.assertTrue(RC.entries_paused(self.eng, "fusion-primary"), "a corrupted pause record fails closed")

    def test_the_request_ledger_is_append_only(self):
        import sqlite3
        with self.assertRaises(sqlite3.DatabaseError):
            self.eng.db.execute("DELETE FROM fusion_promotion_requests")


if __name__ == "__main__":
    unittest.main()
