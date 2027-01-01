import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from monitor import *
def mem():
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    return db
m,e,d=mem(),mem(),mem()
m.executescript("""create table candles(asset,i,seen,data);create table forecasts(id,i,v,issued,choice,probabilities,context);
create table versions(id,v,created,fit);create table scores(id,i,y);""")
e.execute("create table cases(coin,t,registered,status,pay)")
i=100
n=(i+1)*B+LAG+60000
setup(d,n)
for j in range(i-47,i+4):
    price=100+j if j<=i else 50
    m.execute('insert into candles values(?,?,?,?)',('BTC',j,(j+1)*B+1000,dump([j*B,price,price+2,price-1,price+1,100,1])))
x=ctx.describe(candles(m,'BTC',i,n))
for family in ctx.FAMILIES:
    k=family+'_BTC'
    for v in range(1,4):
        model={'*':[40+v*10,100]}
        fit=dict(model=model,selected='direction',last=96,reasons=[])
        m.execute('insert into versions values(?,?,?,?)',(k,v,n-5000+v,dump(fit)))
    p=predict(model,x,family)
    m.execute('insert into forecasts values(?,?,?,?,?,?,?)',(k,i,3,n-1,'direction',dump(p),dump(x)))
    m.execute('insert into scores values(?,?,?)',(k,i,1))
pin(d,m,n)
register(d,m,n-2)
assert not d.execute('select * from forecasts').fetchone()
register(d,m,n)
register(d,m,n+1)
assert d.execute('select count(*) from forecasts').fetchone()[0]==4
e.execute("insert into cases values(?,?,?,?,?)",('BTC',(i+2)*B,n,'closed',dump({'1':1,'0':0,'-1':-2})))
settle(d,m,e,(i+4)*B)
assert d.execute('select count(scored) from forecasts').fetchone()[0]==0
settle(d,m,e,(i+4)*B+1200)
res=report(d,(i+2)*B,(i+4)*B+1200)
assert not res['issues'],res['issues']
for r in res['items']:
    z=r['overall']
    assert z['gain']>z['prev']>0
    assert z['net']==(None if r['id'].startswith('transition') else 1)
m.execute("update versions set fit='{}' where v=2")
pin(d,m,n)
assert d.execute('select count(*) from incidents').fetchone()[0]==4
a=dict(asset='BTC',version='1',issued_at='01',target_window_start='02',target_window_end='03',target='up',outcome=1,forecast=.5,historical=True,status='matured',metric='brier',loss=.25)
assert archive([a,dict(a,version='2',forecast=1,loss=0)])['gain']==.25
assert archive([a,dict(a,version='2',asset='ETH')])['paired']==0
for rows in [[a,a],[dict(a,loss=.3)]]:
    try:archive(rows)
    except ValueError:pass
    else:raise AssertionError('invalid archive accepted')
assert review([dict(t=j*B,changed=True,gain=.01) for j in range(504)],0)['verdict']=='Improving'
print('PASS replay, registration, timing, directional and transition labels, P&L separation, version changes, archive pairing and review')
