"""Calendar exception: it must activate only from a supplied reference, say so when none is supplied, and can never pass with zero cases. WRITTEN, NOT RUN: the testing freeze is in force."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sqlite3

import history as h

# SYNTHETIC values only. The production reference is private and is never placed in source control.
SYNTH = {"BTC:1M": tuple((100.0 + i, 110.0 + i, 90.0 + i, 105.0 + i) for i in range(3))}


class Grid(unittest.TestCase):
    def test_gap(self):
        with patch.dict(h.MONTH_PRICES, SYNTH, clear=True):
            cases = list(h.MONTH_PRICES)
            self.assertGreater(len(cases), 0, "a calendar test with zero cases proves nothing")
            for k in cases:
                s = h.step(k)
                t = h.MONTH_GRID_SKIP
                db = sqlite3.connect(":memory:")
                h.schema(db)
                db.executemany("insert into hot values(?,?,?)", [(k, t - 2 * s, t - s), (k, t + s, t + s)])
                rows = {a: (a, a + s - 1, *p, 0, 0) for a, p in zip(h.MONTH_ANCHORS, h.MONTH_PRICES[k])}
                self.assertTrue(h.verified_calendar(k, rows))
                rows[t - s] = (t - s, t - 1, 1, 2, 1, 2, 0, 0)
                self.assertFalse(h.verified_calendar(k, rows))
                self.assertEqual(h.coverage(db, k, t + 2 * s + h.GRACE)[1], [(t, t)])
                with patch.object(h, "calendar_evidence", return_value=True):
                    c, due = h.coverage(db, k, t + 2 * s + h.GRACE)
                    self.assertEqual((c["total"], c["missing"], c["raw_grid_missing"], due), (3, 0, 1, []))
                db.close()

    def test_unavailable_reference_is_explicit_and_changes_no_count(self):
        with patch.dict(h.MONTH_PRICES, {}, clear=True):
            k = "BTC:1M"
            s = h.step(k)
            t = h.MONTH_GRID_SKIP
            db = sqlite3.connect(":memory:")
            h.schema(db)
            db.executemany("insert into hot values(?,?,?)", [(k, t - 2 * s, t - s), (k, t + s, t + s)])
            c, _ = h.coverage(db, k, t + 2 * s + h.GRACE)
            db.close()
        self.assertEqual(c["calendar_reference"], "UNAVAILABLE")
        self.assertEqual(c["status"], "gap")
        self.assertGreater(c["missing"], 0)


class Loader(unittest.TestCase):
    def _load(self, doc):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ref.json"
            p.write_text(json.dumps(doc) if not isinstance(doc, str) else doc)
            return h.load_calendar_reference(p)

    def test_missing_file_is_unavailable(self):
        r = h.load_calendar_reference(Path(tempfile.gettempdir()) / "no-such-calendar-reference.json")
        self.assertEqual(r["status"], "UNAVAILABLE")
        self.assertEqual(r["prices"], {})

    def test_valid_reference_is_available(self):
        r = self._load({"prices": {"BTC:1M": [[1, 2, 1, 2]] * 3}})
        self.assertEqual((r["status"], r["markets"]), ("AVAILABLE", ["BTC:1M"]))

    def test_any_defect_rejects_the_whole_reference(self):
        for bad in ({"prices": {"BTC:1M": [[1, 2, 1, 2]] * 2}},            # wrong number of anchors
                    {"prices": {"BTC:1M": [[1, 2, 1]] * 3}},                # three prices
                    {"prices": {"BTC:1M": [[1, 2, 1, float("nan")]] * 3}},  # not finite
                    {"prices": {"BTC:1M": [[1, 2, 1, 2]] * 3, "ETH:9Z": [[1, 2, 1, 2]] * 3}},  # unknown interval
                    {"prices": {}}, {"other": 1}, "not json"):
            self.assertEqual(self._load(bad)["status"], "UNAVAILABLE", bad)

    def test_status_never_exposes_prices(self):
        self.assertNotIn("prices", h.calendar_reference_status())


if __name__ == "__main__":
    unittest.main()
