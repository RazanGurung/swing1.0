import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from monitor import *
def memory():
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    return db
m,d,e=memory(),memory(),memory()
m.executescript("""create table bars(a,i,seen,bar);
create table versions(a,v,created,body);
create table forecasts(a,i,v,issued,choice,p);
create table outcomes(a,i,y);""")
e.execute('create table cases(coin,t,registered,status,pay)')
i=100
n=(i+1)*B+LAG+20000
initialize(d,n)
for j in range(i-20,i+4):
    m.execute('insert into bars values(?,?,?,?)',('BTC',j,(j+1)*B+(LAG+1 if j==i-19 else 1000),dump([j*B,100,102,99,101,100,100])))
x=inputs(m,'BTC',i,n)
assert x and inputs(m,'BTC',i,(i+1)*B) is None
for v in (1,2,3):
    models={'frequency':.5}
    for k in FAMILIES:models[k]=dict(scale=[[0,0,1]],b=[.1*v,1],adjust=.02)
    body=dict(models=models,last=90,selected='price',flags=[],reason='scheduled')
    m.execute('insert into versions values(?,?,?,?)',('BTC',v,n-5000+v,dump(body)))
pred=infer(models,x)
m.execute('insert into forecasts values(?,?,?,?,?,?)',('BTC',i,3,n-1,'price',dump(pred)))
freeze_versions(d,m,n)
register(d,m,n-2)
assert d.execute('select count(*) from pairs').fetchone()[0]==0
register(d,m,n)
register(d,m,n+1)
assert d.execute('select count(*) from pairs').fetchone()[0]==1
m.execute('insert into outcomes values(?,?,?)',('BTC',i,1))
e.execute('insert into cases values(?,?,?,?,?)',('BTC',(i+2)*B,n,'closed',dump({'0':0,'1':5,'-1':-6})))
settle(d,m,e,(i+4)*B)
assert d.execute('select y from pairs').fetchone()[0] is None
settle(d,m,e,(i+4)*B+2000)
r=report(d,(i+2)*B,(i+4)*B+2001)
v=r['items'][0]
assert v['overall']['gain']>v['latest']['prev']>0 and v['overall']['net']==5
assert not r['issues']
m.execute("update versions set body='{}' where v=2")
freeze_versions(d,m,n+2)
assert d.execute('select count(*) from incidents').fetchone()[0]==1
for gain,expected in [(.01,'Improving'),(-.01,'Deteriorating'),(.0001,'Practically unchanged')]:
    xs=[dict(t=j*B,changed=True,gain=gain) for j in range(504)]
    assert review(xs,0)['verdict']==expected
    assert review(xs[3:],0)['verdict']=='Insufficient evidence'
    assert review([dict(x,changed=False) for x in xs],0)['verdict']=='Insufficient evidence'
print('PASS version replay, prior and frozen baselines, timing, readmission, duplicate prevention, P&L, drift, coverage and verdicts')
