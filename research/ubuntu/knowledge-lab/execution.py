import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import margin
import bridge
import datetime as dt, json, sqlite3, time, zlib, os, fcntl, math
from pathlib import Path
from contextlib import closing

BAR=14400000
MODELS=('Central',)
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
    return dict(source=t,seen=s,bid=b,ask=a,capacity=min(float(x[0]['sz']) for x in sides))

def choose(cap,history,edge,stress):
    if len(history)<12:
        return min(cap,3,max(1,int(edge/stress))),{}
    scores={0:0.0}
    for l in range(1,cap+1):
        returns=[h[str(l)] for h in history]
        scores[l]=(sum(returns)-1.5*sum(max(0,-v) for v in returns)-2*l)/(len(history)+12)
    return max(scores,key=scores.get),scores

def settle(db,quotes,n,feed,books):
    for c,t,raw,results in db.execute('select coin,start,entry,results from trials where done is null').fetchall():
        q=quotes[c]
        e=json.loads(raw)
        if n<e['at']:continue
        out=json.loads(results)
        px=fill(q,-e['side']) if q else None
        for l in range(1,e['cap']+1):
            qty=l*500/e['px']
            if str(l) in out:continue
            risk=margin.evaluate(feed,books,c,e,e['side'],qty,n,FEE)
            if e.get('veto') and l==e['selected'] and (risk['coverage_gap'] or any(z['method']!='sampled oracle' for z in risk['payments']) or n>t+2*BAR+300000):
                e['clean']=False
            if 'pnl' in risk:
                out[str(l)]=risk['pnl']
                continue
            if risk['blocked'] or not q or q['source']<e['at'] or q['capacity']<qty:continue
            pnl=round(qty*(e['side']*(px-e['px'])-FEE*(px+e['px']))+risk['funding_usd'],8)
            if pnl<=-e['budget'] or q['source']>=t+2*BAR:out[str(l)]=pnl
        if e.get('veto') and not e['clean']:
            db.execute('update trials set entry=? where coin=? and start=?',(json.dumps(e),c,t))
        done=n if len(out)==e['cap'] and n>=t+2*BAR else None
        db.execute('update trials set results=?,done=? where coin=? and start=?',(json.dumps(out),done,c,t))

def sizing(db,books,c,t,n,p,q,price):
    # Only use observations known before the target. One last mid per minute.
    mids={}
    for ts,seen,b,a in books.execute('select t,seen,bid,ask from books where coin=? and bucket>=? and bucket<? order by bucket',(c,(t-3600000)//5000,t//5000)):
        b,a=float(b),float(a)
        if t-3600000<=ts<=seen<t<=n and seen-ts<=15000 and 0<b<a<=b*1.002:
            mids[ts//60000]=(a+b)/2
    if len(mids)<50 or t//60000-1 not in mids:return None
    values=list(mids.values())
    span=max(values)/min(values)-1
    stress=max(.008,span*2)+.0012+(q['ask']/q['bid']-1)
    budget=min(100,10+1000*abs(p-.5))
    margin=500
    cap=min(20,math.floor(budget/(margin*stress)),math.floor(q['capacity']*price/margin))
    if cap<1:return None
    key=str((c,p>.5,abs(p-.5)>=.025,span>=.005))
    hist=[json.loads(x[0]) for x in db.execute('select results from trials where context=? and done<? and cap>=? order by start desc limit 100',(key,n,cap))]
    lev,scores=choose(cap,hist,abs(p-.5),stress)
    trial=dict(cap=cap,at=n,side=1 if p>.5 else -1,px=price,budget=budget,selected=lev,scores=scores)
    db.execute("insert into trials values(?,?,?,?,?,'{}',null)",(c,t,key,cap,json.dumps(trial)))
    return dict(leverage=lev,margin=margin,notional=lev*margin,range_1h=span,
                minutes=len(mids),budget=budget,stress=stress,cap=cap,samples=len(hist),policy='adaptive-v1')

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
    db.execute('create table if not exists trials(coin,start,context,cap,entry,results,done,primary key(coin,start))')
    settle(db,quotes,n,feed,books)
    for c in COINS:
        for i,v,issued,raw in ml.execute('select i,v,issued,p from forecasts where a=? and i=?',(c,n//BAR-1)):
            start=(i+2)*BAR
            if not (start-BAR<=issued<=n<start):continue
            for m,p in json.loads(raw).items():
                if m in MODELS and 0<=p<=1:
                    db.execute("insert or ignore into orders values(?,?,?,?,?,?,?,'pending',null,null,null)",(m,c,start,issued,v,p,n))
    positions=[]
    marks={m:0 for m in MODELS}
    for r in db.execute("select rowid,* from orders where status in ('pending','open') order by status='pending',start").fetchall():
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
            if marks[m] is None:continue
            price=fill(q,side)
            size=sizing(db,books,c,t,n,p,q,price)
            if not size:
                db.execute("update orders set status='insufficient history or risk budget' where rowid=?",(r['rowid'],))
                continue
            if size['leverage']==0:
                db.execute("update orders set status='no positive risk-adjusted size' where rowid=?",(r['rowid'],))
                continue
            if not 1<=size['leverage']<=20:raise ValueError('leverage')
            veto=bridge.block(db,c,t,p,n)
            if veto:
                trial=json.loads(db.execute('select entry from trials where coin=? and start=?',(c,t)).fetchone()[0])
                trial.update(veto=veto,clean=True)
                db.execute('update trials set entry=? where coin=? and start=?',(json.dumps(trial),c,t))
                db.execute("update orders set status='knowledge veto',exit=? where rowid=?",(json.dumps(dict(veto=veto,at=n)),r['rowid']))
                continue
            e=dict(q,at=n,px=price,**size)
            db.execute("update orders set status='open',entry=? where rowid=?",(json.dumps(e),r['rowid']))
        else:e=json.loads(r['entry'])
        qty=e.get('notional',500)/e['px']
        risk=margin.evaluate(feed,books,c,e,side,qty,n,FEE)
        for payment in risk['payments']:
            db.execute('insert or ignore into funding_events values(?,?,?,?,?)',(m,c,t,payment['hour'],json.dumps(payment)))
        audit.append(dict(model=m,coin=c,funding=risk['funding_usd'],liquidation_px=risk['liquidation_px'],mark=risk.get('mark'),gap=risk['coverage_gap'],status=risk.get('reason') or risk['blocked'] or 'monitoring'))
        if 'pnl' in risk:
            db.execute("update orders set status='closed',exit=?,pnl=? where rowid=?",(json.dumps(risk),risk['pnl'],r['rowid']))
            continue
        net=None
        if not risk['blocked'] and q and q['capacity']>=qty:
            px=fill(q,-side)
            net=round(max(-500,qty*(side*(px-e['px'])-FEE*(px+e['px']))+risk['funding_usd']),8)
            stop='budget' in e and net<=-e['budget']
            if q['source']>=t+2*BAR or stop:
                db.execute("update orders set status='closed',exit=?,pnl=? where rowid=?",(json.dumps(dict(q,settlement=risk,at=n,px=px,reason='risk stop' if stop else 'target')),net,r['rowid']))
                continue
            if marks[m] is not None:marks[m]+=net
        else:marks[m]=None
        positions.append(dict(model=m,coin=c,direction='long' if side==1 else 'short',entry=e['px'],due=utc(t+2*BAR),net=net,leverage_x=e.get('leverage',1),notional_usd=e.get('notional',500)))
    accounts={}
    for m in MODELS:
        cash=10000+db.execute('select coalesce(sum(pnl),0) from orders where model=?',(m,)).fetchone()[0]
        accounts[m]=None if any(x['model']==m and x['net']==None for x in positions) else round(cash+marks[m],6)
    db.execute('insert into ticks values(?,?)',(n,json.dumps(accounts)))
    def recent(condition):
        return [dict(x) for x in db.execute("""select model,coin,datetime(start/1000,'unixepoch') as target_utc,p as probability_up,status,pnl,case when entry is not null then coalesce(json_extract(entry,'$.leverage'),1) end as leverage_x,json_extract(exit,'$.reason') as exit_reason from orders where """+condition+' order by start desc limit 24')]
    data=dict(assumptions=dict(simulation='Central Intelligence v1, USD 10000 simulated.',equity_usd=accounts,
        quotes={c:utc(q['source']) if q else 'unavailable' for c,q in quotes.items()},
        rules='USD 500 simulated margin per coin, 1–20x at entry. Risk stop evaluated on fresh quotes, gaps can exceed budget. 8h target. Pause at USD 500 realized loss.',
        costs='Bid/ask plus 1 bp slippage and 5 bp fee each side. Hourly funding included from settlement rollout for open and new trades. Earlier closed trades exclude funding. Indicative P&L only.',
        pending=recent("status='pending'")),open_positions=positions,closed_trades=recent("status='closed'"),
        abstentions=recent("status not in ('closed','open','pending')"))
    data['realized']=round(cash-10000,6)
    data['completed_comparisons']=db.execute('select count(*) from trials where done is not null').fetchone()[0]
    data['unrealized']=marks['Central']
    if None not in accounts.values():data['equity']=round(sum(accounts.values()),6)
    data['assumptions']['margin_monitor']=audit
    data['assumptions']['settlement_feed']={c:margin.ready(feed,c,n) for c in COINS}
    data['assumptions']['funding_history']=[dict(x) for x in db.execute("""select model,coin,datetime(hour/1000,'unixepoch') as utc,json_extract(body,'$.rate') as rate,json_extract(body,'$.usd') as usd,json_extract(body,'$.method') as method from funding_events order by hour desc limit 16""")]
    data['assumptions']['funding_total_usd']={x[0]:round(x[1],8) for x in db.execute("select model,sum(json_extract(body,'$.usd')) from funding_events group by model")}
    data['assumptions']['liquidations']=[dict(x) for x in db.execute("""select model,coin,datetime(json_extract(exit,'$.at')/1000,'unixepoch') as utc,json_extract(exit,'$.reason') as reason,pnl from orders where status='closed' and json_extract(exit,'$.reason') like '%liquidation' order by start desc limit 16""")]
    return dict(schema_version=1,generated_at=utc(n),data=data)
