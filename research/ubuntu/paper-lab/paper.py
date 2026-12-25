import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import margin
import datetime as dt, json, sqlite3, time, zlib, os, fcntl, math
from pathlib import Path
from contextlib import closing

BAR=14400000
MODELS=('frequency','price','activity','combined')
COINS=('BTC','ETH')
FEE=.0005
SLIP=.0001
def utc(t):
    return dt.datetime.fromtimestamp(t/1000,dt.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')

def read(path):
    db=sqlite3.connect('file:/home/rajan/'+path+'?mode=ro',uri=True,timeout=.1)
    db.execute('pragma query_only=on')
    return db

def quote(db,c,n):
    row=db.execute('select t,seen,bid,ask,depth from books where coin=? and bucket>=? and bucket<=? order by bucket desc limit 1',(c,(n-90000)//5000,n//5000)).fetchone()
    if not row:return
    t,s,b,a,d=row
    b,a=float(b),float(a)
    if not (n-90000<=t<=s<=n and s-t<=15000 and 0<b<a<=b*1.002):return
    sides=json.loads(zlib.decompress(d,-15))
    if any(float(x[0]['px'])!=p or float(x[0]['sz'])*p<600 for x,p in zip(sides,(b,a),strict=True)):return
    return dict(source=t,seen=s,bid=b,ask=a)

def fill(q,side):
    return q['ask']*(1+SLIP) if side==1 else q['bid']*(1-SLIP)

def cycle(db,ml,books,n):
    with closing(margin.connect()) as feed:
        return cycle_feed(db,ml,books,n,feed)

def cycle_feed(db,ml,books,n,feed):
    audit=[]
    db.execute('create table if not exists funding_events(model,coin,start,hour,body,primary key(model,coin,start,hour))')
    db.row_factory=sqlite3.Row
    db.execute('create table if not exists orders(model,coin,start,issued,version,p,registered,status,entry,exit,pnl,primary key(model,coin,start))')
    db.execute('create table if not exists ticks(t primary key,equity)')
    if db.execute('select coalesce(max(t),0) from ticks').fetchone()[0]>=n:raise ValueError('clock')
    quotes={c:quote(books,c,n) for c in COINS}
    for c in COINS:
        for i,v,issued,raw in ml.execute('select i,v,issued,p from forecasts where a=? and i=?',(c,n//BAR-1)):
            start=(i+2)*BAR
            if not (start-BAR<=issued<=n<start):continue
            for m,p in json.loads(raw).items():
                if m in MODELS and 0<=p<=1:
                    db.execute("insert or ignore into orders values(?,?,?,?,?,?,?,'pending',null,null,null)",(m,c,start,issued,v,p,n))
    positions=[]
    marks={m:0 for m in MODELS}
    for r in db.execute("select rowid,* from orders where status in ('pending','open') order by start").fetchall():
        m,c,t,p=r['model'],r['coin'],r['start'],r['p']
        if n<t:continue
        q=quotes[c]
        side=1 if p>.5 else -1
        if r['status']=='pending':
            reason=None
            if n>=t+300000:reason='missed entry window'
            elif .49<p<.51:reason='within neutral band'
            elif db.execute("select 1 from orders where model=? and coin=? and status='open'",(m,c)).fetchone():reason='already exposed'
            elif db.execute('select coalesce(sum(pnl),0) from orders where model=?',(m,)).fetchone()[0]<=-500:reason='loss limit'
            if reason:
                db.execute('update orders set status=? where rowid=?',(reason,r['rowid']))
                continue
            if not q or q['source']<t or not margin.ready(feed,c,n):continue
            e=dict(q,at=n,px=fill(q,side))
            db.execute("update orders set status='open',entry=? where rowid=?",(json.dumps(e),r['rowid']))
        else:e=json.loads(r['entry'])
        qty=500/e['px']
        risk=margin.evaluate(feed,books,c,e,side,qty,n,FEE)
        for payment in risk['payments']:
            db.execute('insert or ignore into funding_events values(?,?,?,?,?)',(m,c,t,payment['hour'],json.dumps(payment)))
        audit.append(dict(model=m,coin=c,funding=risk['funding_usd'],liquidation_px=risk['liquidation_px'],mark=risk.get('mark'),gap=risk['coverage_gap'],status=risk.get('reason') or risk['blocked'] or 'monitoring'))
        if 'pnl' in risk:
            db.execute("update orders set status='closed',exit=?,pnl=? where rowid=?",(json.dumps(risk),risk['pnl'],r['rowid']))
            continue
        net=None
        if not risk['blocked'] and q:
            px=fill(q,-side)
            net=round(max(-500,qty*(side*(px-e['px'])-FEE*(px+e['px']))+risk['funding_usd']),8)
            if q['source']>=t+2*BAR:
                db.execute("update orders set status='closed',exit=?,pnl=? where rowid=?",(json.dumps(dict(q,settlement=risk,at=n,px=px,reason='target')),net,r['rowid']))
                continue
            if marks[m] is not None:marks[m]+=net
        else:marks[m]=None
        positions.append(dict(model=m,coin=c,direction='long' if side==1 else 'short',entry=e['px'],due=utc(t+2*BAR),net=net))
    accounts={}
    for m in MODELS:
        cash=10000+db.execute('select coalesce(sum(pnl),0) from orders where model=?',(m,)).fetchone()[0]
        accounts[m]=None if any(x['model']==m and x['net']==None for x in positions) else round(cash+marks[m],6)
    db.execute('insert into ticks values(?,?)',(n,json.dumps(accounts)))
    def recent(condition):
        return [dict(x) for x in db.execute('select model,coin,datetime(start/1000,"unixepoch") as target_utc,p as probability_up,status,pnl from orders where '+condition+' order by start desc limit 24')]
    data=dict(assumptions=dict(simulation='Independent research accounts, USD 10000 each. Frequency is the benchmark.',equity_usd=accounts,
        quotes={c:utc(q['source']) if q else 'unavailable' for c,q in quotes.items()},
        rules='USD 500 per asset, 8h, first fresh observation within 5 min. Skip overlapping exposure. Pause entries at USD 500 realized loss.',
        costs='Bid/ask plus 1 bp slippage and 5 bp fee each side. Hourly funding included from settlement rollout for open and new trades. Earlier closed trades exclude funding. Indicative P&L only.',
        pending=recent("status='pending'")),open_positions=positions,closed_trades=recent("status='closed'"),
        abstentions=recent("status not in ('closed','open','pending')"))
    if None not in accounts.values():data['equity']=round(sum(accounts.values()),6)
    data['assumptions']['margin_monitor']=audit
    data['assumptions']['settlement_feed']={c:margin.ready(feed,c,n) for c in COINS}
    data['assumptions']['funding_history']=[dict(x) for x in db.execute("""select model,coin,datetime(hour/1000,'unixepoch') as utc,json_extract(body,'$.rate') as rate,json_extract(body,'$.usd') as usd,json_extract(body,'$.method') as method from funding_events order by hour desc limit 16""")]
    data['assumptions']['funding_total_usd']={x[0]:round(x[1],8) for x in db.execute("select model,sum(json_extract(body,'$.usd')) from funding_events group by model")}
    data['assumptions']['liquidations']=[dict(x) for x in db.execute("""select model,coin,datetime(json_extract(exit,'$.at')/1000,'unixepoch') as utc,json_extract(exit,'$.reason') as reason,pnl from orders where status='closed' and json_extract(exit,'$.reason') like '%liquidation' order by start desc limit 16""")]
    return dict(schema_version=1,generated_at=utc(n),data=data)

if __name__=='__main__':
    lock=open('state/lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    with closing(sqlite3.connect('state/ledger.db')) as db,closing(read('trackb-ml/state/research.sqlite')) as ml,closing(read('market-archive/state/events.db')) as books:
        with db:
            report=cycle(db,ml,books,int(time.time()*1000))
            raw=json.dumps(report,allow_nan=False)
        Path('state/new').write_text(raw)
        os.replace('state/new','state/report.json')
