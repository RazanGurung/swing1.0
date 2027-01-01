import unittest,sqlite3
from recovery import PaymentFeed

class Payment(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('create table rates(c,h,source,seen,rate)')
        self.db.execute("insert into rates values('BTC',1000000,1000035,1013000,.0000125)")
        self.sql='select source,rate,seen from rates where c=? and h=? and seen<=?'
        self.args=('BTC',1000000,1005000)
    def test_known_after_exit(self):
        f=PaymentFeed(self.db,1013000)
        self.assertEqual(f.execute(self.sql,self.args).fetchone(),(1000035,.0000125,1013000))
        self.assertEqual(len(f.receipts),1)
        self.assertIsNone(self.db.execute(self.sql,self.args).fetchone())
    def test_not_yet_known(self):
        self.assertIsNone(PaymentFeed(self.db,1012999).execute(self.sql,self.args).fetchone())
    def test_post_exit_source(self):
        self.db.execute('update rates set source=1005001')
        self.assertIsNone(PaymentFeed(self.db,1013000).execute(self.sql,self.args).fetchone())
    def test_unrelated_queries_unchanged(self):
        self.assertIsNone(PaymentFeed(self.db,1013000).execute('select rate from rates where c=? and h=? and seen<=?',self.args).fetchone())
    def test_late_limit(self):
        self.db.execute('update rates set seen=1400000')
        self.assertIsNone(PaymentFeed(self.db,1500000).execute(self.sql,self.args).fetchone())
