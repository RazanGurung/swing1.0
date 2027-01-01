import sqlite3,unittest
from tests.synthmarket import CENTRAL_SRC,deflate,levels
from simulation.market import AsOfMarket, MarketData
from simulation.mechanics import load

class PointInTime(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('create table books(coin,bucket,t,seen,bid,ask,depth)')
        self.m=AsOfMarket(None,self.db,load(CENTRAL_SRC))
        self.add(80100,80200,50000)
    def add(self,t,s,p,size=1):
        self.db.execute('insert into books values(?,?,?,?,?,?,?)',('BTC',t//5000,t,s,p-0.5,p+0.5,deflate(levels(p,0.5,3,size,1))))
    def test_future_hidden(self):
        self.add(99700,100103,51000)
        self.add(100050,100110,52000)
        self.assertIsNone(MarketData(None,self.db,self.m.mech).quote('BTC',100000))
        self.assertEqual(self.m.quote('BTC',100000)['source'],80100)
        self.assertEqual(self.m.execute('BTC',100000,1,.01,80000)['mid'],50000)
        self.assertIsNone(self.m.execute('BTC',100000,1,.01,81000))
        self.assertEqual(self.m.quote('BTC',100110)['source'],100050)
    def test_thin_not_bypassed(self):
        self.add(99000,100000,51000,.001)
        self.assertIsNone(self.m.quote('BTC',100000))
        self.assertIsNone(self.m._depth('BTC',100000))
    def test_stale_and_missing(self):
        self.assertIsNone(self.m.quote('BTC',170101))
        self.assertIsNone(self.m.quote('ETH',100000))
    def test_lag(self):
        self.add(90000,106000,52000)
        self.assertIsNone(self.m.quote('BTC',106000))
