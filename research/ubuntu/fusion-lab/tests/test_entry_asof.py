import unittest
import sqlite3
from types import SimpleNamespace
import analysis as A

class EntryAsOf(unittest.TestCase):
    def setUp(self):
        self.b=sqlite3.connect(':memory:')
        self.addCleanup(self.b.close)
        self.b.execute('create table books(coin,bucket,t,seen,bid,ask,depth)')
        self.m=SimpleNamespace(books=self.b,feed=None,quote=lambda *a:'original',execute=lambda *a:'exit')
        self.sim=SimpleNamespace(market=lambda f,b:SimpleNamespace(quote=lambda *a:b.execute('select t from books').fetchone()[0],execute=lambda *a:b.execute('select depth from books').fetchone()[0]))
    def add(self,t,seen):
        self.b.execute('insert into books values(?,?,?,?,?,?,?)',('BTC',t//5000,t,seen,1,2,str(t)))
    def view(self):
        p=sqlite3.connect(':memory:')
        self.addCleanup(p.close)
        return A._entry_view(self.sim,self.m,'BTC',100000,p)
    def test_same_bucket(self):
        self.add(81000,81500)
        self.add(99700,100103)
        self.add(100020,100130)
        v,note=self.view()
        self.assertEqual(v.quote('BTC',100000),81000)
        self.assertEqual(v.execute('BTC',100000),'81000')
        self.assertEqual(v.execute('BTC',100001),'exit')
        self.assertEqual(self.b.execute('select count(*) from books').fetchone()[0],3)
    def test_visible_latest_never_bypassed(self):
        self.add(82000,83000)
        self.add(99900,100000)
        self.assertIs(self.view()[0],self.m)
    def test_missing(self):
        self.add(2000,2100)
        self.add(99900,100010)
        self.assertEqual(self.view()[1],'ENTRY_NO_OBSERVED_BOOK')
