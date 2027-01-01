import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from evaluate import *
import zlib
def mem():
    x=sqlite3.connect(':memory:')
    x.row_factory=sqlite3.Row
    return x
d,c,m,b,f=[mem() for _ in range(5)]
t=100*B
i=t//B-2
c.execute('create table decisions(c,i,at,body,y,scored)')
m.execute('create table forecasts(a,i,issued,p)')
m.execute('create table bars(a,i,seen,bar)')
schema(d,t-5000)
x=dict(inputs={k:dict(v=1,p=.6,issued=t-6000) for k in KEYS},weights={k:1/6 for k in KEYS},samples={k:0 for k in KEYS},p=.6,decision='long')
assert audit_weights(c,'BTC',i,x,t-1000)
assert not audit_weights(c,'BTC',i,dict(x,p=.3),t-1000)
c.execute('insert into decisions values(?,?,?,?,null,null)',('BTC',i,t-2000,encode(x)))
m.execute('insert into forecasts values(?,?,?,?)',('BTC',i,t-5000,'{"frequency":0.49}'))
for n in [t-4000,t-1000,t-500]:freeze(d,c,m,n,t)
assert d.execute('select count(*),min(registered) from cases').fetchone()[:]==(1,t-1000)
b.execute('create table books(coin,bucket,t,seen,bid,ask,depth)')
f.executescript('create table marks(c,t,mark,oracle,maximum);create table rates(c,h,source,seen,rate);')
for j in range(-1,9):
    h=t+j*3600000
    f.execute('insert into rates values(?,?,?,?,?)',('BTC',h,h,h,.00001))
    f.executemany('insert into marks values(?,?,?,?,?)',(('BTC',h+a,100,100,40) for a in range(0,3600000,30000)))
for n,px in [(t,100),(t+2*B,101)]:
    depth=zlib.compress(json.dumps([[dict(px=p,sz=10)] for p in (px,px+.1)]).encode(),wbits=-15)
    b.execute('insert into books values(?,?,?,?,?,?,?)',('BTC',n//5000,n,n,px,px+.1,depth))
    advance(d,b,f,n)
    advance(d,b,f,n+1)
r=d.execute('select * from cases').fetchone()
pay=json.loads(r['pay'])
assert 3.8<pay['1']<3.9 and pay['-1']<-6 and pay['0']==0
assert len(json.loads(r['exit'])['audit']['1']['payments'])==8
for j in (100,101):m.execute('insert into bars values(?,?,?,?)',('BTC',j,(j+1)*B,encode([j*B,100,101,99,101])))
score(d,m,t+2*B)
assert d.execute('select y from cases').fetchone()[0]==1
rows=[dict(t=j*B,coin=a,models={'Adaptive':[.6,1],'Frozen':[.5,0]},pay=pay) for j in range(540) for a in ['BTC','ETH']]
end=91*DAY
assert assess(rows,0,end)['verdict']=='Improving'
assert assess(rows,0,80*DAY)['verdict']=='Insufficient evidence'
assert assess(rows[72:],0,end)['verdict']=='Insufficient evidence'
assert assess(rows,0,end,True)['verdict']=='Review required'
pay['1']=-1
assert assess(rows,0,end)['verdict']=='Deteriorating'
pay['1']=.001
assert assess(rows,0,end)['verdict']=='Practically unchanged'
assert assess([],0,end)['verdict']=='Insufficient evidence'
print('PASS frozen forecasts, weight audit, deduplication, matched entries, eight funding payments, scores, coverage, drift and all verdicts')
