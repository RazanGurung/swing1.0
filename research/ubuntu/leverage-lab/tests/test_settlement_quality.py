"""Operational completion and evidence completeness are reported independently. Minimal synthetic tables; nothing else is touched."""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publish as P

NOW = 1_800_000_000_000


def db_with(results, queue):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE leverage_settlement_queue(scenario_id TEXT PRIMARY KEY, due_ms INTEGER, state TEXT)")
    db.execute("CREATE TABLE leverage_scenario_results(scenario_id TEXT PRIMARY KEY, evidence TEXT, flags TEXT, final INTEGER DEFAULT 1)")
    db.executemany("INSERT INTO leverage_settlement_queue VALUES(?,?,?)", queue)
    db.executemany("INSERT INTO leverage_scenario_results VALUES(?,?,?,1)", results)
    return db


class Quality(unittest.TestCase):
    def test_zero_overdue_does_not_mean_complete_evidence(self):
        results = [(f"c{i}", "CONFIRMED_SIMULATION", "[]") for i in range(3)] + [(f"p{i}", "PARTIAL_EVIDENCE", json.dumps(["PATH_COVERAGE_GAP"])) for i in range(7)]
        queue = [(r[0], NOW - 1000, "DONE") for r in results]
        q = P.settlement_quality(db_with(results, queue), NOW)
        self.assertEqual(q["operational"], dict(done=10, pending=0, overdue=0, gave_up=0))
        self.assertEqual((q["evidence"]["complete"], q["evidence"]["partial"], q["evidence"]["with_path_coverage_gap"]), (3, 7, 7))
        self.assertEqual(q["evidence"]["complete_share"], 0.3)
        self.assertEqual(q["evidence"]["partial_share"], 0.7)

    def test_pending_overdue_gave_up_and_missing_are_each_counted_once(self):
        results = [("a", "UNRESOLVED", "[]"), ("b", "MISSING_MARKET_DATA", "[]"), ("c", "POSITION_SPECIFIC_ESTIMATE", "[]")]
        queue = [("a", NOW - 5, "PENDING"), ("b", NOW + 5, "PENDING"), ("c", NOW - 5, "GAVE_UP"), ("d", NOW - 5, "DONE")]
        q = P.settlement_quality(db_with(results, queue), NOW)
        self.assertEqual(q["operational"], dict(done=1, pending=2, overdue=1, gave_up=1))
        self.assertEqual((q["evidence"]["missing_or_unresolved"], q["evidence"]["position_specific_estimate"]), (2, 1))

    def test_an_empty_database_reports_no_shares_instead_of_zero(self):
        q = P.settlement_quality(db_with([], []), NOW)
        self.assertIsNone(q["evidence"]["complete_share"])


if __name__ == "__main__":
    unittest.main()
