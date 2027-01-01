import sqlite3,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from contextlib import closing,contextmanager
import simlib

class LockTest(unittest.TestCase):
 def test_snapshot_releases_writer(self):
    @contextmanager
    def feeds(f,b):
        with closing(sqlite3.connect(f.as_uri()+"?mode=ro",uri=True)) as c:
            c.execute("BEGIN")
            yield c,None
    with tempfile.TemporaryDirectory() as root:
        p=Path(root)/"feed.db"
        with closing(sqlite3.connect(p,timeout=0.1)) as writer:
            writer.execute("CREATE TABLE marks(t)")
            writer.execute("INSERT INTO marks VALUES(1)")
            writer.commit()
            fake=SimpleNamespace(mechanics=SimpleNamespace(feeds=feeds))
            with simlib.Sim.feeds(fake,p,None) as (snap,_):
                writer.execute("INSERT INTO marks VALUES(2)")
                writer.commit()
                self.assertEqual(snap.execute("SELECT count(*) FROM marks").fetchone()[0],1)
                with self.assertRaises(sqlite3.OperationalError):
                    snap.execute("DELETE FROM marks")
            self.assertEqual(writer.execute("SELECT count(*) FROM marks").fetchone()[0],2)
