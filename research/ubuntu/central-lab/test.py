from central import *
import zlib
import margin
def fixture():
    feed=sqlite3.connect(':memory:')
    feed.executescript('create table marks(c,t,mark,oracle,maximum);create table rates(c,h,source,seen,rate);')
    for coin in ['BTC','ETH']:
        for h in range(t-margin.H,t+13*margin.H,margin.H):
            feed.execute('insert into rates values(?,?,?,?,?)',(coin,h,h,h,0))
            feed.executemany('insert into marks values(?,?,?,?,?)',((coin,h+i,100,100,40) for i in range(0,margin.H,30000)))
    return feed
margin.connect=fixture
db,m,s,b=[sqlite3.connect(':memory:') for _ in range(4)]
m.execute('create table forecasts(a,i,v,issued,p)')
m.execute('create table outcomes(a,i,y)')
s.execute('create table forecasts(id,i,v,issued,probabilities)')
s.execute('create table scores(id,i,y)')
b.execute('create table books(coin,bucket,t,seen,bid,ask,depth)')
t=100*B
for j in range(60):
    ts=t-3600000+j*60000
    depth=zlib.compress(json.dumps([[dict(px=p,sz=10)] for p in (100,100.1)]).encode(),wbits=-15)
    b.execute('insert into books values(?,?,?,?,?,?,?)',('BTC',ts//5000,ts,ts,100,100.1,depth))
def step(n,price=None):
    if price:
        for c in ex.COINS:
            a=price+.1
            depth=zlib.compress(json.dumps([[dict(px=p,sz=10)] for p in (price,a)]).encode(),wbits=-15)
            b.execute('insert into books values(?,?,?,?,?,?,?)',(c,n//5000,n,n,price,a,depth))
    with db:return run(db,m,s,b,n)['data']
for c,p in zip(ex.COINS,[.6,.4]):
    m.execute('insert into forecasts values(?,?,?,?,?)',(c,98,1,t-100000,json.dumps(dict.fromkeys(ML,p))))
    m.execute('insert into outcomes values(?,?,?)',(c,98,1))
    for k in ST:
        s.execute('insert into forecasts values(?,?,?,?,?)',(k+'_'+c,98,1,t-100000,'{"detailed":0.55}'))
        s.execute('insert into scores values(?,?,?)',(k+'_'+c,98,1))
assert step(t-110000)['waiting_for']==list(ex.COINS)
d=step(t-90000)
assert [r['decision'] for r in d['decisions']]==['long','family disagreement']
m.execute("update forecasts set p='{}'")
assert step(t-60000)['decisions']==d['decisions']
assert not step(t+40000)['open_positions']
assert len(step(t+60000,100)['open_positions'])==1
assert step(t+B)['scored']==0
assert 'equity' not in step(t+B+60000)
s.execute("update scores set y=0 where id='structure_ETH'")
r=step(t+2*B,101)
assert r['scored']==1 and abs(r['equity']-10007.784836)<.00001
assert r['completed_comparisons']==1 and r['closed_trades'][0]['leverage_x']==2
assert step(t+2*B+60000)['equity']==r['equity']
x={k:dict(p=.3,v=1) for k in KEYS}
x['price']['p']=.45
d=decide(x,[(x,0)]*60)
assert d['decision']=='short' and d['weights']['activity']>d['weights']['price']
assert abs(sum(d['weights'].values())-1)<1e-9
assert decide({k:dict(p=.503,v=2) for k in KEYS},[])['decision']=='weak consensus'
print('PASS',r['equity'])
for sign,expected in [(1,20),(-1,0)]:
    h=[{str(l):sign*l for l in range(1,21)}]*12
    assert ex.choose(20,h,.1,.01)[0]==expected
assert ex.choose(20,[],.2,.01)[0]==3
assert ex.choose(1,[],.2,.01)[0]==1
q=dict(bid=100,ask=100.01,capacity=10000)
db.execute('delete from trials')
size=ex.sizing(db,b,'BTC',t,t,.98,q,101)
assert size['cap']==20 and size['leverage']==3
ex.settle(db,dict(BTC=dict(q,source=t+1000,bid=90)),t+1000,fixture(),b)
assert len(json.loads(db.execute('select results from trials').fetchone()[0]))>=18
print('PASS cap, abstention, risk stops and learning')
