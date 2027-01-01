"""Migration 3 on an existing rehabilitation database: in place, idempotent, and the previous tables and rows are untouched."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402,F401
import database as D  # noqa: E402
from migration_auth import authorized  # noqa: E402


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.dbs = []
        self.addCleanup(lambda: [d.close() for d in self.dbs])            # runs before the directory is removed, so Windows can delete the files
        self.path = Path(self.t.name) / "r.db"

    def old(self):
        """A database as the previous release left it: migrations 1 and 2 only."""
        db = sqlite3.connect(str(self.path), isolation_level=None)
        db.row_factory = sqlite3.Row
        with mock.patch.object(D, "MIGRATIONS", D.MIGRATIONS[:2]):
            D.migrate(db)
        self.dbs.append(db)
        return db

    def test_upgrade_in_place_keeps_existing_rows(self):
        db = self.old()
        self.assertEqual(D.schema_version(db), 2)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='feedback_intake'").fetchone())
        before = db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        with authorized(D, self.path, 'rehabilitation', 2, len(D.MIGRATIONS)):    # an existing older database is upgraded only with coordination
            D.migrate(db)
        self.assertEqual(D.schema_version(db), len(D.MIGRATIONS))
        # m003 adds two tables and m004 adds one; every one of them is additive
        self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0], before + 3)

    def test_migrating_twice_is_a_no_op(self):
        db = D.open_engine_db(self.path)
        self.dbs.append(db)
        n = db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
        D.migrate(db)
        D.migrate(db)
        self.assertEqual((D.schema_version(db), db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]), (len(D.MIGRATIONS), n))

    def test_an_interrupted_upgrade_leaves_version_2(self):
        db = self.old()
        broken = list(D.MIGRATIONS[:2]) + [lambda: "CREATE TABLE feedback_intake(x INTEGER); NOT SQL;"]
        with mock.patch.object(D, "MIGRATIONS", broken), authorized(D, self.path, 'rehabilitation', 2, len(broken)):
            with self.assertRaises(sqlite3.Error):
                D.migrate(db)
        self.assertEqual(D.schema_version(db), 2)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='feedback_intake'").fetchone())
        with authorized(D, self.path, 'rehabilitation', 2, len(D.MIGRATIONS)):
            D.migrate(db)
        self.assertEqual(D.schema_version(db), len(D.MIGRATIONS))

    def test_an_existing_older_database_is_refused_without_coordination(self):
        db = self.old()
        with self.assertRaises(RuntimeError) as err:
            D.migrate(db)
        self.assertIn("MAINTENANCE_REQUIRED", str(err.exception))
        self.assertEqual(D.schema_version(db), 2)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='feedback_intake'").fetchone())


if __name__ == "__main__":
    unittest.main()
