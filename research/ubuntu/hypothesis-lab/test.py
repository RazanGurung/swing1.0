import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from worker import *
p,o=inputs()
db=sqlite3.connect(':memory:')
with closing(ro(Path('state/lab.db').resolve())) as src:src.backup(db)
now=time.time_ns()//1000000
r=run(db,p,o,now)
assert r['corrected']==2 and r['items']['H-000004']['expected']=='different'
assert r['items']['H-000005']['shared']==['H-000006']
assert all(x['history']['end']<='2026-07-01T00:00:00Z' for x in r['items'].values() if 'history' in x)
assert run(db,p,o,now+1)['items']==r['items']
assert db.execute('select count(*) from tests').fetchone()[0]==r['tests']
start=(now//BAR+1)*BAR
def fake(i):
    t=start+i*3*BAR
    return dict(open_time_ms=t,symbol='BTC',direction='up',horizon_hours=8,detected_at_ms=t+BAR+2000,observed_at_ms=t+BAR+1000,future_observed_at_ms=t+3*BAR+1000,measured_at_ms=t+3*BAR+2000,triggered=int(i%5==0),directional_return_pct=1 if i%5==0 else -1)
rows=[fake(i) for i in range(100)]
assert not eligible(dict(rows[0],observed_at_ms=start+BAR+1800001),start,8)
assert not eligible(rows[0],start+1,8)
assert len(select([(i*BAR,1,1) for i in range(6)],8)[0])==2
later=rows[-1]['measured_at_ms']+100
a=run(db,p,rows[:-1],later)['items']
assert a['H-000005']['state']=='collecting'
b=run(db,p,rows,later+1)['items']
assert b['H-000005']['state']=='supported in replication'
assert b['H-000006']['state']=='contradicted in replication'
assert b['H-000005']['validation']==b['H-000006']['validation']
assert run(db,p,rows,later+2)['items']==b
assert verdict([[(i,int(i<10),0) for i in range(50)]]*2,1,'null')['result']=='inconclusive'
print('PASS archive cutoff, repair, deduplication, late data, non-overlap, fixed endpoint, opposite claims, null and replay')
