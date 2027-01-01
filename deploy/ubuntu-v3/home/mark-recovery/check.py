import sqlite3,tempfile,sys,os,json
from pathlib import Path
sys.path.insert(0,str(Path.home()/'mark-recovery'))
sys.path.insert(0,str(Path.cwd()))
import watch as w
from supplemental_marks import supplement
with tempfile.TemporaryDirectory() as tmp:
    h=Path(tmp)
    w.state=h/'mark-recovery/state'
    w.state.mkdir(parents=True)
    w.primary=h/'feed.db'
    live=sqlite3.connect(w.primary)
    live.execute('create table marks(c,t,mark,oracle,maximum,primary key(c,t))')
    def record(t):
        with live: live.executemany('insert into marks values(?,?,1,1,25)',[(c,t) for c in w.coins])
    record(1000)
    db=w.init()
    w.ms=lambda:21000
    w.fetch=lambda:[(c,w.ms(),2,2,25,w.ms()-500) for c in w.coins]
    w.poll(db);w.poll(db)
    assert db.execute('select count(*) from rescued').fetchone()[0]==2
    db.close()
    db=w.init()
    w.ms=lambda:41000
    w.poll(db)
    def check(n):
        snap=sqlite3.connect(':memory:')
        live.backup(snap)
        snap.execute('pragma query_only=on')
        assert supplement(snap,h,w.ms())==n
        assert snap.execute('pragma query_only').fetchone()[0]==1
        return snap
    check(4)
    record(61000)
    record(161000)
    w.ms=lambda:162000
    w.audit(db)
    report=json.loads((w.state/'coverage.json').read_text())
    assert report['ETH']['bridged']==1 and report['BTC']['gaps'][1]['remaining']==[[61000,161000]]
    s=check(4)
    assert supplement(s,h,w.ms())==0
    assert live.execute('select count(*) from marks').fetchone()[0]==6
    try: supplement(live,h,w.ms())
    except RuntimeError: pass
    else: raise AssertionError()
    record(31000)
    check(0)
    print('PASS stale detection, dedup, restart, open tail, true bridge, offline gap retained, snapshot isolation, primary precedence')
