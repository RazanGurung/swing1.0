"""Rehabilitation lifecycle reconciliation on a synthetic rehabilitation database (the real table shape). Read-only: the source file is byte-identical afterwards."""
import hashlib
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import UBUNTU  # noqa: E402,F401

from promotionlab.evolution import contract as K, rehab as RH  # noqa: E402

DAY = RH.DAY
NOW = 2_000 * DAY


def make(rows):
    tmp = tempfile.mkdtemp()
    p = Path(tmp) / "rehab.sqlite"
    db = sqlite3.connect(p)
    db.execute("""CREATE TABLE rehabilitation_cycles(cycle_id TEXT PRIMARY KEY, model_id TEXT NOT NULL, version INTEGER NOT NULL, stage TEXT NOT NULL, status TEXT NOT NULL, started_ms INTEGER NOT NULL,
      completed_ms INTEGER, failure_reason TEXT, retry_count INTEGER NOT NULL DEFAULT 0, next_retry_ms INTEGER, provenance TEXT NOT NULL DEFAULT 'x', evidence_digest TEXT NOT NULL, outcome TEXT)""")
    for i, (model, stage, started, completed, outcome) in enumerate(rows):
        db.execute("INSERT INTO rehabilitation_cycles(cycle_id,model_id,version,stage,status,started_ms,completed_ms,evidence_digest,outcome) VALUES(?,?,?,?,?,?,?,?,?)",
                   (f"c{i}", model, 1, stage, "COMPLETED", started, completed, f"d{i}", outcome))
    db.commit()
    db.close()
    return p


class Rehab(unittest.TestCase):
    def test_rules_come_from_the_engines_own_files(self):
        r = RH.rules()
        self.assertEqual(r["cooldown_ms"], 14 * DAY)
        self.assertEqual(r["max_cycles_per_parent"], 6)
        self.assertEqual(r["counts_toward_pause"], ["SCIENTIFIC_FAILURE"])

    def test_a_scientific_failure_blocks_until_the_cooldown_has_passed(self):
        p = make([("ml:BTC", "CLOSED", NOW - 20 * DAY, NOW - 5 * DAY, "REHABILITATION_REJECTED")])
        s = RH.standings(p, NOW)
        ok, why = RH.may_experiment(s, "ml:BTC")
        self.assertFalse(ok)
        self.assertIn("cooling down", why[0])
        self.assertEqual(s["models"]["ml:BTC"]["cooling_until_ms"], NOW - 5 * DAY + 14 * DAY)
        later = RH.standings(p, NOW + 10 * DAY)
        self.assertTrue(RH.may_experiment(later, "ml:BTC")[0])

    def test_a_cycle_that_tested_nothing_does_not_start_a_cooldown(self):
        p = make([("ml:ETH", "CLOSED", NOW - 3 * DAY, NOW - 2 * DAY, "NO_ALLOWED_INTERVENTION"), ("ml:ETH", "CLOSED", NOW - 2 * DAY, NOW - DAY, "INSUFFICIENT_EVIDENCE")])
        self.assertTrue(RH.may_experiment(RH.standings(p, NOW), "ml:ETH")[0])

    def test_an_open_cycle_and_the_cycle_limit_block(self):
        p = make([("a", "SHADOW_TEST", NOW - DAY, None, None)] + [("b", "CLOSED", NOW - (60 - i) * DAY, NOW - (59 - i) * DAY, "INSUFFICIENT_EVIDENCE") for i in range(6)])
        s = RH.standings(p, NOW)
        self.assertIn("still open", RH.may_experiment(s, "a")[1][0])
        self.assertTrue(s["models"]["b"]["at_cycle_limit"])
        self.assertFalse(RH.may_experiment(s, "b")[0])

    def test_unknown_model_is_not_blocked_but_unreadable_records_are(self):
        p = make([("a", "CLOSED", NOW - 40 * DAY, NOW - 39 * DAY, "REHABILITATION_SUCCESSFUL")])
        self.assertTrue(RH.may_experiment(RH.standings(p, NOW), "never-seen")[0])
        absent = RH.standings(Path(tempfile.mkdtemp()) / "nope.sqlite", NOW)
        self.assertTrue(absent["available"])
        self.assertEqual(absent["models"], {})                                     # no rehabilitation engine here: nothing to wait for
        bad = Path(tempfile.mkdtemp()) / "bad.sqlite"
        bad.write_bytes(b"this is not a database")
        broken = RH.standings(bad, NOW)
        self.assertFalse(broken["available"])                                     # a file that exists but cannot be read: wait rather than assume
        self.assertFalse(RH.may_experiment(broken, "a")[0])

    def test_reading_is_read_only(self):
        p = make([("a", "CLOSED", NOW - 40 * DAY, NOW - 39 * DAY, "REHABILITATION_REJECTED")])
        before = hashlib.sha256(p.read_bytes()).hexdigest()
        RH.standings(p, NOW)
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), before)

    def test_shared_vocabulary_mapping_and_unknown_words(self):
        self.assertEqual(RH.reading("SHADOW_TEST")["phase"], "PROSPECTIVE_SHADOW")
        self.assertEqual(RH.reading("CLOSED", "REHABILITATION_REJECTED")["outcome"], "REJECTED")
        self.assertEqual(RH.reading("CLOSED", "SOMETHING_NEW")["phase"], "UNMAPPED")
        self.assertEqual(RH.reading("TELEPORT")["phase"], "UNMAPPED")
        for st, (ph, oc) in RH.STAGES.items():
            self.assertIn(ph, K.PHASES)
        for oc in RH.CLOSED_OUTCOME.values():
            self.assertTrue(oc is None or oc in K.OUTCOMES)

    def test_the_mapping_still_matches_the_engines_source(self):
        src = (UBUNTU / "rehabilitation-lab" / "configuration.py").read_text(encoding="utf-8")
        stages = re.search(r"STAGES = \((.*?)\)", src, re.S).group(1)
        engine_stages = set(re.findall(r'"([A-Z_]+)"', stages)) - {"CLOSED"}
        self.assertEqual(engine_stages, set(RH.STAGES))
        fail = (UBUNTU / "rehabilitation-lab" / "evolution" / "failure.py").read_text(encoding="utf-8")
        scientific = set(re.findall(r'"([A-Z_]+)": SCIENTIFIC', fail))
        self.assertEqual(scientific, set(RH.SCIENTIFIC_OUTCOMES))


if __name__ == "__main__":
    unittest.main()
