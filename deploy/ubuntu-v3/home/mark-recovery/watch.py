import time,sqlite3,json,urllib.request,fcntl,os,sys
from pathlib import Path
from contextlib import closing
root=Path(__file__).resolve().parent
state=root/'state'
primary=Path.home()/'paper-feed/state/feed.db'
coins=('BTC','ETH')
def ms(): return time.time_ns()//1000000
def fetch():
    req=urllib.request.Request('https://api.hyperliquid.xyz/info',b'{"type":"metaAndAssetCtxs"}',{'Content-Type':'application/json'})
    start=ms()
    with urllib.request.urlopen(req,timeout=4) as r:
        if r.geturl()!=req.full_url: raise ValueError('redirect')
        m,ctx=json.loads(r.read(2000000))
    t=ms()
    if not 0<=t-start<=5000: raise ValueError('slow')
    rows=[]
    for c in coins:
        j=next(i for i,u in enumerate(m['universe']) if u['name']==c)
        u=m['universe'][j]
        tiers=dict(m['marginTables'])[u['marginTableId']]['marginTiers']
        cap=tiers[0]['maxLeverage']
        a,b=float(ctx[j]['markPx']),float(ctx[j]['oraclePx'])
        if not (cap==u['maxLeverage'] and 1<=cap<=100 and 0<a<1e8 and 0<b<1e8 and (len(tiers)==1 or float(tiers[1]['lowerBound'])>=100000)): raise ValueError(c)
        rows.append((c,t,a,b,cap,start))
    return rows
def feed():
    return sqlite3.connect(primary.as_uri()+'?mode=ro',uri=True,timeout=.08)
def init():
    db=sqlite3.connect(state/'marks.db',timeout=.5)
    db.execute('create table if not exists rescued(c text,t integer,mark real,oracle real,maximum integer,requested integer,primary key(c,t))')
    return db
def latest(db):
    with closing(feed()) as f:
        return {c:[f.execute('select max(t) from marks where c=?',(c,)).fetchone()[0] or 0,db.execute('select max(t) from rescued where c=?',(c,)).fetchone()[0] or 0] for c in coins}
def poll(db):
    last=latest(db)
    if any(ms()-max(v)>=16000 for v in last.values()):
        rows=fetch()
        with db:
            db.executemany('insert or ignore into rescued values(?,?,?,?,?,?)',[r for r in rows if r[1]-max(last[r[0]])>=16000])
        last=latest(db)
    return last
def publish(name,data):
    tmp=state/(name+'.tmp')
    tmp.write_text(json.dumps(data))
    tmp.replace(state/(name+'.json'))
def audit(db):
    end=ms()
    report={'through_ms':end}
    for c in coins:
        with closing(feed()) as f:
            start=f.execute('select min(t) from marks where c=?',(c,)).fetchone()[0]
        extra=[r[0] for r in db.execute('select t from rescued where c=? and t<=? order by t',(c,end))]
        gaps=[]; prev=None
        for lo in range(start or end,end+1,21600000):
            with closing(feed()) as f:
                times=f.execute('select t from marks where c=? and t between ? and ? order by t',(c,lo,min(end,lo+21599999))).fetchall()
            for t, in times:
                if prev and t-prev>35000:
                    points=[prev]+[x for x in extra if prev<x<t]+[t]
                    holes=[[a,b] for a,b in zip(points,points[1:]) if b-a>35000]
                    gaps.append(dict(left=prev,right=t,added=len(points)-2,remaining=holes))
                prev=t
        report[c]=dict(first=start,last=prev,backup=len(extra),gaps=gaps,bridged=sum(not g['remaining'] for g in gaps))
    publish('coverage',report)
if __name__=='__main__':
    lock=open(state/'worker.lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if '--probe' in sys.argv:
        print(fetch());sys.exit()
    db=init()
    due=0; failures=0; last={}; error=None; audit_error=None
    stop=time.monotonic()+1740
    while time.monotonic()<stop:
        try:
            last=poll(db); failures=0
        except Exception as e:
            failures+=1; error=[ms(),str(e)[:150]]
            print(error,flush=True)
        if time.monotonic()>=due:
            try:
                audit(db);audit_error=None
            except Exception as e: audit_error=str(e)[:150]
            due=time.monotonic()+300
        publish('health',dict(utc_ms=ms(),latest_primary_backup=last,failures=failures,last_error=error,audit_error=audit_error,open_gaps=[c for c,v in last.items() if ms()-max(v)>35000]))
        time.sleep(min(30,4*2**min(3,max(0,failures-1))))
