import unittest,sqlite3,history as h
from unittest.mock import patch
class Grid(unittest.TestCase):
 def test_gap(self):
  for k in h.MONTH_PRICES:
   s=h.step(k); t=h.MONTH_GRID_SKIP
   db=sqlite3.connect(':memory:'); h.schema(db)
   db.executemany('insert into hot values(?,?,?)',[(k,t-2*s,t-s),(k,t+s,t+s)])
   rows={a:(a,a+s-1,*p,0,0) for a,p in zip(h.MONTH_ANCHORS,h.MONTH_PRICES[k])}
   self.assertTrue(h.verified_calendar(k,rows))
   rows[t-s]=(t-s,t-1,1,2,1,2,0,0)
   self.assertFalse(h.verified_calendar(k,rows))
   self.assertEqual(h.coverage(db,k,t+2*s+h.GRACE)[1],[(t,t)])
   with patch.object(h,'calendar_evidence',return_value=True):
    c,due=h.coverage(db,k,t+2*s+h.GRACE)
    self.assertEqual((c['total'],c['missing'],c['raw_grid_missing'],due),(3,0,1,[]))
    self.assertEqual(h.coverage(db,k,t+3*s+h.GRACE)[1],[(t+2*s,t+2*s)])
    db.execute('delete from hot where first=?',(t+s,))
    self.assertEqual(h.coverage(db,k,t+3*s+h.GRACE)[1],[(t,t+2*s)])
   db.close()
