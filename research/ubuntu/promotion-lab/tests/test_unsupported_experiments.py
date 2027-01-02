"""An experiment the replay cannot run (REQUIRES_NEW_CAPABILITY) closes its question durably and is never re-planned while nothing changed. Unit-level: the planner and the closure record only."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import Lab  # noqa: E402

from promotionlab.evolution import autonomy as AU, store as ST  # noqa: E402

LIMITS = dict(AU.LIMITS)


class Ctl:
    db = None
    now = 1_800_000_000_000


def hist_with(status):
    return [dict(experiment_id="x1", request={}, kind="REPLICATION", generation=0,
                 response=dict(experiment_status=status, limitations=["the replay cannot recompute: the recorded cell"], next_eligible_action="COLLECT_MORE_EVIDENCE"))]


class Unsupported(unittest.TestCase):
    def test_an_unsupported_replication_is_closed_not_retried(self):
        step = AU.next_step(Ctl(), None, None, {"question_id": "q"}, hist_with("REQUIRES_NEW_CAPABILITY"), LIMITS, [(1, 2)])
        self.assertEqual(step[:2], ("CLOSE", "MISSING_CAPABILITY"))

    def test_a_supported_replication_is_not_closed_as_missing_capability(self):
        step = AU.next_step(Ctl(), None, None, {"question_id": "q"}, hist_with("COMPLETED"), LIMITS, [(1, 2)])
        self.assertNotEqual(step[1:2], ("MISSING_CAPABILITY",))

    def test_the_closure_is_durable_and_makes_the_question_ineligible(self):
        lab = Lab()
        self.addCleanup(lab.close)
        db = lab.ctl.db
        self.assertIsNone(AU.closed(db, "q-unsupported"))
        ST.remember(db, 1, "QUESTION", "q-unsupported|MISSING_CAPABILITY", "MISSING_CAPABILITY", "the replay cannot recompute", None, None, "q-unsupported")
        self.assertEqual(AU.closed(db, "q-unsupported"), "MISSING_CAPABILITY")
        ST.remember(db, 2, "QUESTION", "q-unsupported|MISSING_CAPABILITY", "MISSING_CAPABILITY", "the replay cannot recompute", None, None, "q-unsupported")   # a repeated tick records nothing new
        self.assertEqual(db.execute("SELECT count(*) FROM ev_memory WHERE key='q-unsupported|MISSING_CAPABILITY'").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
