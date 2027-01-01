"""Production-compatibility behaviour found on Ubuntu (Landlock, WAL, TEXT OHLCV) that simplified synthetic stores hid."""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import consumers  # noqa: E402


def make_db(path, rows=3):
    con = sqlite3.connect(path)
    con.execute("create table t(a integer)")
    con.executemany("insert into t values(?)", [(i,) for i in range(rows)])
    con.commit()
    con.close()


class SettledReader(unittest.TestCase):
    def test_normal_read_only_path_is_used_when_it_works(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.db"
            make_db(p)
            with consumers.settled_reader(p) as con:
                self.assertEqual(con.execute("select count(*) from t").fetchone()[0], 3)

    def test_falls_back_to_a_private_checkpoint_copy_when_read_only_wal_setup_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.db"
            make_db(p)
            before = (p.stat().st_size, p.stat().st_mtime_ns)
            real = consumers.read_only
            calls = []

            def flaky(path):
                calls.append(path)
                raise sqlite3.OperationalError("attempt to write a readonly database")
            with mock.patch.object(consumers, "read_only", flaky):
                with consumers.settled_reader(p) as con:
                    self.assertEqual(con.execute("select count(*) from t").fetchone()[0], 3)
                    self.assertEqual(con.execute("pragma query_only").fetchone()[0], 1)
                    with self.assertRaises(sqlite3.OperationalError):
                        con.execute("insert into t values(9)")
            self.assertEqual((p.stat().st_size, p.stat().st_mtime_ns), before, "the source file must be untouched")
            self.assertFalse([f for f in os.listdir(d) if f != "x.db"], "no SHM/WAL/journal file may be created next to the source")
            self.assertTrue(calls)
            self.assertIs(consumers.read_only, real)

    def test_refuses_a_busy_source_instead_of_reading_a_half_written_one(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.db"
            make_db(p)
            (Path(d) / "x.db-wal").write_bytes(b"pending")
            with mock.patch.object(consumers, "read_only", side_effect=sqlite3.OperationalError("attempt to write a readonly database")):
                with self.assertRaises(sqlite3.OperationalError):
                    with consumers.settled_reader(p):
                        pass

    def test_other_errors_are_not_swallowed(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.db"
            make_db(p)
            with mock.patch.object(consumers, "read_only", side_effect=sqlite3.OperationalError("database is locked")):
                with self.assertRaises(sqlite3.OperationalError):
                    with consumers.settled_reader(p):
                        pass


if __name__ == "__main__":
    unittest.main()
