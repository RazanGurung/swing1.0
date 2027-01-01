"""Migration 8 on an existing installation: upgrades a version-7 database in place, keeps its records, is idempotent, and rolls back cleanly when interrupted."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promotionlab import db as DB

NOW = 1_800_000_000_000


def at_version(path, version):
    """A database exactly as an earlier release left it: migrations 1..version applied, with a record in a table that later releases extend."""
    db = DB.open_db(path)
    saved = dict(DB.MIGRATIONS)
    try:
        with mock.patch.object(DB, "MIGRATIONS", {v: f for v, f in saved.items() if v <= version}):
            DB.migrate(db, NOW)
    finally:
        pass
    return db


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.dbs = []
        self.addCleanup(lambda: [d.close() for d in self.dbs])            # runs before the directory is removed, so Windows can delete the files
        self.path = Path(self.t.name) / "promotion.db"

    def old(self, path=None):
        self.dbs.append(at_version(path or self.path, 7))
        return self.dbs[-1]

    def new(self, path=None):
        self.dbs.append(DB.migrate(DB.open_db(path or self.path), NOW))
        return self.dbs[-1]

    def versions(self, db):
        return sorted(r[0] for r in db.execute("SELECT version FROM schema_migrations"))

    def test_a_version_7_database_is_upgraded_in_place_and_keeps_its_records(self):
        db = self.old()
        self.assertEqual(self.versions(db)[-1], 7)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='ev_reconsiderations'").fetchone())
        db.execute("INSERT INTO ev_knowledge(kind,key,scope,statement,confidence,limitations,evidence,expires_ms,reconsider,at_ms) VALUES('RESEARCH_KNOWLEDGE','k','{}','s','LOW','[]','{}',NULL,'r',1)")
        db.commit()
        DB.migrate(db, NOW + 1)
        self.assertEqual(self.versions(db)[-1], 8)
        self.assertEqual(db.execute("SELECT count(*) FROM ev_knowledge").fetchone()[0], 1)
        self.assertIsNotNone(db.execute("SELECT name FROM sqlite_master WHERE name='ev_reconsiderations'").fetchone())

    def test_migrating_again_changes_nothing(self):
        db = self.new()
        before = (self.versions(db), db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0])
        DB.migrate(db, NOW + 5)
        DB.migrate(db, NOW + 9)
        self.assertEqual((self.versions(db), db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]), before)

    def test_a_fresh_install_reaches_the_same_schema_as_an_upgrade(self):
        fresh = self.new(Path(self.t.name) / "fresh.db")
        up = self.old()
        DB.migrate(up, NOW)
        names = lambda d: sorted(r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
        self.assertEqual(names(fresh), names(up))

    def test_an_interrupted_migration_leaves_the_previous_version_intact(self):
        db = self.old()
        db.commit()
        broken = dict(DB.MIGRATIONS)
        broken[8] = lambda: "CREATE TABLE ev_reconsiderations(x INTEGER); THIS IS NOT SQL;"
        with mock.patch.object(DB, "MIGRATIONS", broken):
            with self.assertRaises(sqlite3.Error):
                DB.migrate(db, NOW + 1)
        if db.in_transaction:
            db.execute("ROLLBACK")
        self.assertEqual(self.versions(db)[-1], 7)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='ev_reconsiderations'").fetchone())
        DB.migrate(db, NOW + 2)                                           # the real migration then applies cleanly
        self.assertEqual(self.versions(db)[-1], 8)

    def test_the_new_table_refuses_edits(self):
        db = self.new()
        db.execute("INSERT INTO ev_reconsiderations(question_id,outcome,new_digest,new_independent,reason,budget_remaining,criteria,at_ms) VALUES('q','ANCHOR','d',1,'r',3,'{}',1)")
        for sql in ("UPDATE ev_reconsiderations SET outcome='X'", "DELETE FROM ev_reconsiderations"):
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute(sql)


if __name__ == "__main__":
    unittest.main()
