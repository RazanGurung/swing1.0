from paper import *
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
db,ml,b=[sqlite3.connect(':memory:') for _ in range(3)]
ml.execute('create table forecasts(a,i,v,issued,p)')
b.execute('create table books(coin,bucket,t,seen,bid,ask,depth)')
t=100*BAR
for c in COINS:
    ml.execute('insert into forecasts values(?,?,?,?,?)',(c,98,1,t-2000,json.dumps(dict(price=.6,activity=.4,combined=.5,frequency=.55))))
def tick(n,feed=True):
    if feed:
        for c in COINS:
            depth=zlib.compress(json.dumps([[dict(px=p,sz=10)] for p in (100,100.1)]).encode(),wbits=-15)
            b.execute('insert into books values(?,?,?,?,?,?,?)',(c,n//5000,n,n,100,100.1,depth))
    with db:return cycle(db,ml,b,n)['data']
assert len(tick(t-12000)['assumptions']['pending'])==0
assert len(tick(t-1000)['assumptions']['pending'])==8
assert not tick(t,False)['open_positions']
assert len(tick(t+60000)['open_positions'])==6
assert len(tick(t+120000)['open_positions'])==6
assert 'equity' not in tick(t+2*BAR,False)
out=tick(t+2*BAR+60000)
assert len(out['closed_trades'])==6 and 39993<out['equity']<39994
assert tick(t+2*BAR+120000)['equity']==out['equity']
ml.execute('update forecasts set i=101,issued=?',(t+3*BAR-2000,))
tick(t+3*BAR-1000)
assert len(tick(t+3*BAR+310000)['abstentions'])==10
print('PASS',out['equity'])
