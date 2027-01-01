import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "publisher"))
import jev_publish as pub  # noqa: E402


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_items_snapshot_has_contract_envelope(self):
        path = pub.write_snapshot(self.dir, "hypotheses.json", [{"id": "H-1", "status": "proposed"}], generated_at="2026-12-24T12:00:00Z")
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(doc, {"schema_version": 1, "generated_at": "2026-12-24T12:00:00Z", "items": [{"id": "H-1", "status": "proposed"}]})

    def test_data_snapshot_and_no_temp_files_left(self):
        pub.write_snapshot(self.dir, "status.json", {"stage": "idle"})
        self.assertEqual([p.name for p in self.dir.iterdir()], ["status.json"])

    def test_rejects_bad_shapes_without_touching_existing_file(self):
        pub.write_snapshot(self.dir, "hypotheses.json", [{"id": "H-1"}])
        before = (self.dir / "hypotheses.json").read_bytes()
        for bad in ([{"title": "no id"}], {"id": "x"}, [{"id": ""}], "text"):
            with self.assertRaises(ValueError):
                pub.write_snapshot(self.dir, "hypotheses.json", bad)
        with self.assertRaises(ValueError):
            pub.write_snapshot(self.dir, "status.json", [1])
        with self.assertRaises(ValueError):
            pub.write_snapshot(self.dir, "../escape.json", {})
        self.assertEqual((self.dir / "hypotheses.json").read_bytes(), before)

    def test_nan_is_refused(self):
        with self.assertRaises(ValueError):
            pub.write_snapshot(self.dir, "status.json", {"x": float("nan")})
        self.assertFalse((self.dir / "status.json").exists())
        self.assertEqual(list(self.dir.iterdir()), [])


class EventTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_seq_is_monotonic_and_survives_restart(self):
        a = pub.append_event(self.dir, "cycle.started", "scheduler", run_id="r1", status="started")
        b = pub.append_event(self.dir, "inference.started", "agent", run_id="r1", message="hi", detail={"model": "m"})
        self.assertEqual((a["seq"], b["seq"]), (1, 2))
        c = pub.append_event(self.dir, "cycle.finished", "scheduler")
        self.assertEqual(c["seq"], 3)
        lines = (self.dir / pub.EVENTS_FILE).read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(x)["seq"] for x in lines], [1, 2, 3])
        self.assertNotIn("run_id", json.loads(lines[2]))

    def test_torn_tail_does_not_break_sequence(self):
        pub.append_event(self.dir, "a", "c")
        with (self.dir / pub.EVENTS_FILE).open("ab") as fh:
            fh.write(b'{"seq":2,"ts":"2026')
        self.assertEqual(pub._last_seq(self.dir / pub.EVENTS_FILE), 1)

    def test_requires_type_and_component(self):
        with self.assertRaises(ValueError):
            pub.append_event(self.dir, "", "c")


if __name__ == "__main__":
    unittest.main()
