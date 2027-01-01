import unittest, tempfile, sqlite3
from pathlib import Path
import sources
class TestDecimal(unittest.TestCase):
    def test_real_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"bars.db"
            db=sqlite3.connect(p)
            db.execute("create table candle_observations(symbol,timeframe,open_time_ms,open TEXT,high TEXT,low TEXT,close TEXT,volume TEXT,close_time_ms,snapshot_saved_at_ms,observed_at_ms)")
            for i,v in enumerate(["4.3","bad","inf","NaN","-1"]):
                t=i*sources.B
                db.execute("insert into candle_observations values(?,?,?,?,?,?,?,?,?,?,?)",("BTC","4h",t,"2","3","1","2.5",v,t+sources.B-1,t+sources.B,t+sources.B+1))
            db.commit()
            db.close()
            b,errors=sources.read_bars(p,0,6*sources.B)
            self.assertEqual([r["volume"] for r in b["BTC"]],[4.3])
            self.assertEqual(len(errors),4)
