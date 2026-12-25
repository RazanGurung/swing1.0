"""No production writes. Synthetic evidence, events, fees and ledger entries in memory."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from engine import *
import bridge,execution as ex,zlib
def mem():
    x=sqlite3.connect(':memory:')
    x.row_factory=sqlite3.Row
    return x
class Policy:
    def read_text(self):return dump(policy)
bridge.FILE=Policy()
d,h,c=mem(),mem(),mem()
schema(d)
research.schema(h)
c.executescript('create table decisions(c,i,at,body,y,scored,primary key(c,i));create table orders(model,coin,start,issued,version,p,registered,status,entry,exit,pnl,primary key(model,coin,start));')
s=dict(protocol=1,coin='BTC',direction='up',metric='continuation_rate',hours=8)
key=research.digest(s)
base=1000*B
h.execute('insert into tests values(1,?,?,0,null,null)',(key,dump(s)))
def update(now,events=[]):
    h.execute('insert or ignore into runs values(?,1,1,100)',(now,))
    return cycle(d,h,c,events,now)
assert not update(base-100)['rules']
data=[]
for j in range(100):
    t=j*3*B
    flag=int(j%5==0)
    o=dict(prospective_eligible=1,symbol='BTC',direction='up',open_time_ms=t,observed_at_ms=t+B+1000,detected_at_ms=t+B+2000,future_observed_at_ms=t+3*B+1000,measured_at_ms=t+3*B+2000,horizon_hours=8,triggered=flag,directional_return_pct=1 if flag else -1)
    data.append((t,flag,flag*100))
    h.execute('insert into observations values(?,?,?,?,?)',(key,*data[-1],dump(o)))
proof=research.verdict(research.select(data,8),1,key)
h.execute('update tests set decision=?',(dump(dict(proof,sha256='bad')),))
assert not update(base-50)['rules']
h.execute('update tests set decision=?',(dump(proof),))
assert update(base)['rules'][0]['state']=='shadow'
def event(i):
    return dict(open_time_ms=i*B,observed_at_ms=(i+1)*B+1000,detected_at_ms=(i+1)*B+2000,symbol='BTC',evidence_json=dump(dict(direction='up',triggered=True)))
for j in range(24):
    i=1001+j*3
    n=(i+1)*B+3000
    t=(i+2)*B
    policy=update(n,[event(i)])
    x=dict(decision='short',p=.45)
    bridge.register(x,'BTC',i,n)
    assert x['knowledge'][0]['phase']=='shadow'
    assert not bridge.match(policy['signals'],'BTC',i,n,'long')
    c.execute('insert into decisions values(?,?,?,?,null,null)',('BTC',i,n,dump(x)))
    policy=update(t,[event(i)])
    assert not bridge.block(c,'BTC',t,.45,t)
    out=dict(at=t+2*B,reason='target',settlement=dict(coverage_gap=False,payments=[]))
    c.execute("insert into orders values('Central','BTC',?,?,1,.45,?,'closed',?,?,-3)",(t,n,n,dump(dict(at=t,leverage=1)),dump(out)))
    policy=update(t+2*B+1)
    assert policy['rules'][0]['state']==('active' if j==23 else 'shadow')
assert not gate([-2]*24,1) and not gate([2]*23,1)
assert transition('active',[],[-1]*8,1,n,n)[0]=='retired'
assert transition('active',[],[1],1,100*DAY,0)[0]=='retired'
i+=6
n=(i+1)*B+3000
t=(i+2)*B
policy=update(n,[event(i)])
x=dict(decision='short',p=.45)
bridge.register(x,'BTC',i,n)
c.execute('insert into decisions values(?,?,?,?,null,null)',('BTC',i,n,dump(x)))
assert not bridge.block(c,'BTC',t,.45,t)
policy=update(t,[event(i)])
assert bridge.block(c,'BTC',t,.45,t)==['B-0001']
c.execute("insert into orders values('Central','BTC',?,?,1,.45,?,'pending',null,null,null)",(t,n,n))
f,b,ml=mem(),mem(),mem()
ml.execute('create table forecasts(a,i,v,issued,p)')
b.execute('create table books(coin,bucket,t,seen,bid,ask,depth)')
f.executescript('create table marks(c,t,mark,oracle,maximum);create table rates(c,h,source,seen,rate);')
for j in range(-60,1):
    ts=t+j*60000
    depth=zlib.compress(json.dumps([[dict(px=p,sz=100)] for p in (100,100.1)]).encode(),wbits=-15)
    b.execute('insert into books values(?,?,?,?,?,?,?)',('BTC',ts//5000,ts,ts,100,100.1,depth))
f.execute('insert into marks values("BTC",?,100,100,40)',(t,))
f.execute('insert into rates values("BTC",?,?,?,0)',(t-3600000,t-3600000,t-3600000))
out=ex.cycle_feed(c,ml,b,t,f)['data']
assert out['equity']==10000-24*3 and not out['open_positions']
assert c.execute('select status from orders where start=?',(t,)).fetchone()[0]=='knowledge veto'
entry=json.loads(c.execute('select entry from trials where start=?',(t,)).fetchone()[0])
assert entry['veto']==['B-0001']
c.execute('update trials set results=?,done=? where start=?',(dump({str(entry['selected']):105}),t+2*B,t))
policy=update(t+2*B+1)
assert policy['rules'][0]['state']=='retired' and policy['rules'][0]['feedback_usd']==-105
assert update(t+2*B+2)['rules']==policy['rules']
assert d.execute('select count(*) from pairs').fetchone()[0]==25
print('PASS unvalidated, tampered proof, 23/24 lock, promotion, direction, stale policy, actual veto, unchanged equity, counterfactual, expiry, retirement, replay')
