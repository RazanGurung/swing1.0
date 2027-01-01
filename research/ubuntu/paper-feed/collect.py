import time,sqlite3,json,urllib.request,math,sys
H=3600000
def now():return time.time_ns()//1000000
def info(**params):
    req=urllib.request.Request('https://api.hyperliquid.xyz/info',json.dumps(params).encode(),{'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=5) as r:return json.load(r)
db=sqlite3.connect('state/feed.db',timeout=1)
db.executescript("""
create table if not exists marks(c,t,mark,oracle,maximum,primary key(c,t));
create table if not exists rates(c,h,source,seen,rate,primary key(c,h));
""")
def sample():
    start=now()
    m,ctx=info(type='metaAndAssetCtxs')
    n=now()
    if n-start>5000:raise ValueError('slow')
    with db:
        for c in ['BTC','ETH']:
            j=next(i for i,u in enumerate(m['universe']) if u['name']==c)
            u=m['universe'][j]
            tiers=dict(m['marginTables'])[u['marginTableId']]['marginTiers']
            maximum=tiers[0]['maxLeverage']
            mark,oracle=map(float,(ctx[j]['markPx'],ctx[j]['oraclePx']))
            if not (maximum==u['maxLeverage'] and 1<=maximum<=100 and 0<mark<1e8 and 0<oracle<1e8 and (len(tiers)==1 or float(tiers[1]['lowerBound'])>=100000)):raise ValueError(c)
            db.execute('insert or ignore into marks values(?,?,?,?,?)',(c,n,mark,oracle,maximum))
    for c in ['BTC','ETH']:
        h=n//H*H
        last=db.execute('select max(h) from rates where c=?',(c,)).fetchone()[0]
        if last==h:continue
        rows=info(type='fundingHistory',coin=c,startTime=last+H if last else h-24*H,endTime=n)
        with db:
            for x in rows:
                t=int(x['time'])
                rate=float(x['fundingRate'])
                if x['coin']!=c or not abs(rate)<=.005 or t>now() or t%H>60000:raise ValueError(x)
                db.execute('insert or ignore into rates values(?,?,?,?,?)',(c,t//H*H,t,now(),rate))
    print('sample',n,flush=True)
start=time.monotonic()
for i in range(6):
    time.sleep(max(0,start+i*10-time.monotonic()))
    try:sample()
    except Exception as e:
        print(repr(e),file=sys.stderr)
        if i==5:raise
