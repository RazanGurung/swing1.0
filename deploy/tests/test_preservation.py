import os, sqlite3, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import migration_orchestrator as mo


def make(path, extra=None):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied TEXT)")
    db.execute("CREATE TABLE trades(id INTEGER PRIMARY KEY, pnl REAL, note TEXT)")
    db.executemany("INSERT INTO schema_migrations VALUES(?,?)", [(1, "a"), (2, "b")])
    db.executemany("INSERT INTO trades VALUES(?,?,?)", [(1, 1.5, "x"), (2, -2.0, "y")])
    if extra:
        extra(db)
    db.commit(); db.close()


class Preservation(unittest.TestCase):
    def check(self, mutate):
        with tempfile.TemporaryDirectory() as d:
            b, a = os.path.join(d, "b.db"), os.path.join(d, "a.db")
            make(b); make(a, mutate)
            return mo.preservation_problems("t", b, a)

    def test_metadata_growth_and_added_column_are_accepted(self):
        def m(db):
            db.execute("INSERT INTO schema_migrations VALUES(3,'c')")
            db.execute("ALTER TABLE trades ADD COLUMN extra TEXT")
        self.assertEqual(self.check(m), [])

    def test_lost_row_is_rejected(self):
        self.assertEqual([p[1] for p in self.check(lambda db: db.execute("DELETE FROM trades WHERE id=2"))], ["ROWS_LOST_OR_CHANGED"])

    def test_changed_value_is_rejected(self):
        self.assertEqual([p[1] for p in self.check(lambda db: db.execute("UPDATE trades SET pnl=9 WHERE id=1"))], ["ROWS_LOST_OR_CHANGED"])

    def test_changed_metadata_row_is_rejected(self):
        self.assertEqual([p[1] for p in self.check(lambda db: db.execute("UPDATE schema_migrations SET applied='z' WHERE version=1"))], ["ROWS_LOST_OR_CHANGED"])

    def test_undeclared_added_rows_are_rejected_but_declared_are_accepted(self):
        m = lambda db: db.execute("INSERT INTO trades VALUES(3,0,'n')")
        self.assertEqual([p[1] for p in self.check(m)], ["UNDECLARED_ROWS_ADDED"])
        with tempfile.TemporaryDirectory() as d:
            b, a = os.path.join(d, "b.db"), os.path.join(d, "a.db")
            make(b); make(a, m)
            self.assertEqual(mo.preservation_problems("t", b, a, {"trades": 1}), [])

    def test_dropped_table_is_rejected(self):
        self.assertEqual([p[1] for p in self.check(lambda db: db.execute("DROP TABLE trades"))], ["TABLE_LOST"])


if __name__ == "__main__":
    unittest.main()
