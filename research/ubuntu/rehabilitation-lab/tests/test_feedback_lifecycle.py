"""Feedback lifecycle is folded only from recorded rows. WRITTEN, NOT RUN: the testing freeze is in force."""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evolution import feedback as FB  # noqa: E402


class Lifecycle(unittest.TestCase):
    def test_terminal_states_never_move(self):
        self.assertEqual(FB.advance("EXCLUDED", "ROUTED"), "EXCLUDED")

    def test_unknown_event_is_ignored_not_guessed(self):
        self.assertEqual(FB.advance("CREATED", "NOT_A_STATE"), "CREATED")

    def test_no_intake_row_means_no_state(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE feedback_intake(feedback_key TEXT, disposition TEXT)")
        self.assertIsNone(FB.lifecycle_of(db, "k"))


if __name__ == "__main__":
    unittest.main()
