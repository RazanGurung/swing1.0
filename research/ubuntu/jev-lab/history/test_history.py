import gzip,json,tempfile,os,sqlite3,unittest
from pathlib import Path
import history as h

K='BTC:1m'
S=60000
NOW=h.now()//S*S
T=NOW-210*S

def bar(i):
    t=T+i*S
    return (t,t+S-1,'1','2','0.5','1','42',9)

def incoming(i):
    return dict(zip(h.FIELDS,bar(i)),s='BTC',i='1m')

def snapshot(dest,indices,saved=NOW):
    rows=list(map(bar,indices))
    x=dict(zip(h.FIELDS,zip(*rows)),coin='BTC',interval='1m')
    tmp=dest.with_suffix('.new')
    with gzip.open(tmp,'wt') as f:
        print(json.dumps(dict(savedAtMs=saved,version=2)),file=f)
        print(json.dumps(x),file=f)
    os.replace(tmp,dest)

class History(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old=h.STATE
        self.addCleanup(setattr,h,'STATE',self.old)
        h.STATE=Path(tmp.name)
        self.db=sqlite3.connect(h.STATE/'test.db')
        self.addCleanup(self.db.close)
        h.schema(self.db)
        self.p=h.STATE/'current.gz'

    def save(self,indices):
        snapshot(self.p,indices)
        h.reconcile(self.db,self.p)

    def data(self):
        return list(h.stream(self.db,K,0,NOW))

    def cold(self):
        return self.db.execute('select count(*) from cold').fetchone()[0]

    def test_rotate_rejoin(self):
        self.save([1,2,3])
        self.assertTrue((h.STATE/h.active(self.db)[0]).samefile(self.p))
        self.assertEqual(self.cold(),0)
        self.save([3,4])
        self.assertEqual(self.cold(),2)
        self.assertFalse(h.reconcile(self.db,self.p))
        self.assertEqual(len(self.data()),4)
        self.save([1,2,3,4])
        self.assertEqual(self.cold(),0)
        self.assertEqual(len(list(h.STATE.glob('pin-*.gz'))),1)

    def test_seed_repeat(self):
        self.save([4,5])
        seed=h.STATE/'backup.gz'
        snapshot(seed,[1,2,3,4])
        for _ in range(2):
            h.reconcile(self.db,self.p,[seed])
            self.assertEqual(self.cold(),3)
            self.assertEqual(len(self.data()),5)

    def test_crash_between_pin_and_commit(self):
        self.save([1,2])
        snapshot(self.p,[2,3])
        h.pin(self.p)
        self.save([4,5])
        self.assertEqual(len(self.data()),5)
        self.assertEqual(self.cold(),3)

    def test_truncated_snapshot_preserves_last(self):
        self.save([1,2])
        tmp=self.p.with_suffix('.tmp')
        tmp.write_bytes(b'incomplete')
        os.replace(tmp,self.p)
        with self.assertRaises(OSError):
            h.reconcile(self.db,self.p)
        self.assertEqual(len(self.data()),2)
        self.save([3,4])
        self.assertEqual(len(self.data()),4)
        self.assertEqual(len(list(h.STATE.glob('rejected-*'))),1)

    def test_power_outage_tail(self):
        self.save([0,1])
        fetched=[]
        def fetch(k,a,b):
            fetched.append((k,a,b))
            return [incoming(i) for i in (2,3,4)]
        h.recover(self.db,self.p,T+5*S+h.GRACE,fetch)
        self.assertEqual(fetched,[(K,T+2*S,T+4*S)])
        cov=h.coverage(self.db,K,T+5*S+h.GRACE)[0]
        self.assertEqual((cov['due'],cov['within_grace']),(0,60))
        self.assertEqual(len(self.data()),5)

    def test_source_disconnect_retains_rows(self):
        self.save([1,3])
        def offline(*args):
            raise TimeoutError('connection lost')
        h.recover(self.db,self.p,T+4*S+h.GRACE,offline)
        self.assertEqual(len(self.data()),2)
        self.assertEqual(self.db.execute('select count(*) from attempts').fetchone()[0],1)

    def test_outage_only_missing(self):
        self.save([0,1,4,5,6])
        req=[]
        def fetch(k,a,b):
            req.append((k,a,b))
            return [incoming(i) for i in [1,2,2,3,4]]
        for _ in range(2):
            h.recover(self.db,self.p,T+7*S+h.GRACE,fetch)
        self.assertEqual(req,[(K,T+2*S,T+3*S)])
        self.assertEqual([r['t'] for r in self.data()],[T+i*S for i in range(7)])
        self.assertTrue(all(not r['prospective'] for r in self.data()))
        self.assertEqual(self.cold(),2)
        self.save(range(7))
        self.assertEqual(self.cold(),0)

    def test_unavailable(self):
        self.save([0,3])
        req=[]
        for _ in range(2):
            h.recover(self.db,self.p,T+4*S+h.GRACE,lambda *a:req.append(a) or [])
        self.assertEqual(len(req),1)
        self.assertEqual(self.cold(),0)
        self.assertEqual(len(self.data()),2)

    def test_late_or_corrupt(self):
        self.save([1,4])
        for bad in [dict(incoming(3),s='ETH'),dict(incoming(3),v='nan'),dict(incoming(3),T=3)]:
            with self.assertRaises(ValueError):
                h.repair(self.db,K,T+2*S,T+3*S,lambda *a:[incoming(2),bad])
        self.assertEqual(self.cold(),0)
        with self.assertRaises(ValueError):
            h.repair(self.db,K,T+S,T+2*S,lambda *a:[])
        self.save([209,210])
        self.assertEqual(self.data()[-1]['t'],NOW-S)

    def test_beyond_retention(self):
        self.save([-9000,-8999,209])
        cov,planned=h.coverage(self.db,K,NOW)
        self.assertGreater(cov['beyond_window'],0)
        self.assertEqual(planned[0][0],NOW-4999*S)
        self.assertEqual(planned[0][1],NOW-h.GRACE-S)

    def test_process_loss_during_transaction(self):
        import subprocess,sys
        self.save([1,2,3])
        snapshot(self.p,[3,4])
        code="""import history as h,os,sys,sqlite3
h.STATE=h.Path(sys.argv[1])
db=sqlite3.connect(h.STATE/'test.db')
def interrupt(*args):
    os._exit(71)
h.ranges=interrupt
h.reconcile(db,h.STATE/'current.gz')
"""
        run=subprocess.run([sys.executable,'-B','-c',code,str(h.STATE)],cwd=h.BASE)
        self.assertEqual(run.returncode,71)
        self.assertEqual(self.cold(),0)
        self.assertEqual(len(self.data()),3)
        h.reconcile(self.db,self.p)
        self.assertEqual(len(self.data()),4)
        self.assertEqual(self.cold(),2)
        self.assertEqual(self.db.execute('pragma integrity_check').fetchone()[0],'ok')

    def test_gap_with_no_longer_resident_series(self):
        self.save([1,2,3])
        other=h.STATE/'eth.gz'
        snapshot(other,[4])
        raw=gzip.decompress(other.read_bytes()).replace(b'BTC',b'ETH')
        other.write_bytes(gzip.compress(raw))
        os.replace(other,self.p)
        h.reconcile(self.db,self.p)
        self.assertEqual(self.cold(),3)
        self.assertEqual(len(self.data()),3)
        self.assertEqual(h.coverage(self.db,'ETH:1m',NOW)[0]['hot'],1)

    def test_range_and_version_conflict(self):
        self.save([2,5])
        row=incoming(3)
        with self.assertRaises(ValueError):
            h.repair(self.db,K,T+3*S,T+4*S,lambda *a:[row,dict(row,v='500')])
        self.assertEqual(self.cold(),0)
        self.assertEqual([r['t'] for r in h.stream(self.db,K,T+3*S,T+5*S)],[T+5*S])
