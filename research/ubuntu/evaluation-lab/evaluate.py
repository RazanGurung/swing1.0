"""Independent, forward-only matched paper evaluation. No strategy imports."""
import contextlib,sqlite3,sys,json,time,os,hashlib,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import pricing,margin
from statistics_lab import *
HOME=Path('/home/rajan')
KEYS=NAMES[3:9]
def encode(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
def read(path):
    x=sqlite3.connect('file:'+str(HOME/path)+'?mode=ro',uri=True,timeout=.1)
    x.row_factory=sqlite3.Row
    x.execute('pragma query_only=on')
    return x
def schema(d,n):
    d.executescript("""
    create table if not exists config(id integer primary key,started,first,hashes);
    create table if not exists cases(coin,t,registered,issued,source,models,entry,exit,pay,status,y,primary key(coin,t));
    create table if not exists incidents(reason primary key,first);
    create table if not exists runs(t primary key,n,drift);
    create table if not exists reports(day primary key,body);
    create table if not exists reviews(start primary key,body);
    """)
    hashes={k:hashlib.sha256((HOME/k).read_bytes()).hexdigest() for k in ['central-lab/'+x+'.py' for x in ('central','execution','bridge','margin')]+['evaluation-lab/'+x+'.py' for x in ('statistics_lab','pricing','margin','evaluate')]}
    d.execute('insert or ignore into config values(1,?,?,?)',(n,(n//B+1)*B,encode(hashes)))
    cfg=d.execute('select * from config').fetchone()
    if cfg['hashes']!=encode(hashes):d.execute('insert or ignore into incidents values(?,?)',('Implementation changed since baseline',n))
    return cfg
def side(p):return 1 if p>=.51 else -1 if p<=.49 else 0
def controls(x,freq):
    signals=[x['inputs'][k]['p'] for k in KEYS]
    if any(not 0<=v<=1 for v in signals+[freq,x['p']]):raise ValueError('invalid forecast')
    a,b=mean(signals[:3]),mean(signals[3:])
    p=(a+b)/2
    models={k:[v,side(v)] for k,v in zip(KEYS,signals)}
    models.update(Adaptive=[x['p'],{'long':1,'short':-1,'weak consensus':0,'family disagreement':0}[x['decision']]],
                  Frozen=[p,side(p) if (a-.5)*(b-.5)>0 else 0],Equal=[p,side(p)],frequency=[freq,side(freq)])
    return models
def audit_weights(central,c,i,x,n):
    rows=central.execute('select body,y from decisions where c=? and scored<=? and i+4<=? order by i desc limit 120',(c,n,n//B)).fetchall()
    hist=[(json.loads(b)['inputs'],y) for b,y in rows]
    w={}
    for k in KEYS:
        loss=[(o[k]['p']-y)**2 for o,y in hist if o[k]['v']==x['inputs'][k]['v']]
        if len(loss)!=x['samples'][k]:return False
        w[k]=math.exp(max(-.7,min(.7,6*(.25*len(loss)-sum(loss))/(32+len(loss)))))
    groups=[]
    for group in (KEYS[:3],KEYS[3:]):
        scale=2*sum(w[k] for k in group)
        for k in group:
            w[k]/=scale
            if abs(w[k]-x['weights'][k])>1e-10:return False
        groups.append(2*sum(w[k]*x['inputs'][k]['p'] for k in group))
    p=mean(groups)
    action=side(x['p']) if (groups[0]-.5)*(groups[1]-.5)>0 else 0
    return abs(p-x['p'])<1e-10 and action=={'long':1,'short':-1}.get(x['decision'],0)
def freeze(d,central,ml,n,first):
    t=(n//B+1)*B
    if t<first:return
    i=t//B-2
    for c in ('BTC','ETH'):
        row=central.execute('select at,body from decisions where c=? and i=?',(c,i)).fetchone()
        f=ml.execute('select issued,p from forecasts where a=? and i=?',(c,i)).fetchone()
        if not row or not f:continue
        x=json.loads(row['body'])
        if not (t-B<=f['issued']<=row['at']<=n<t and all(t-B<=x['inputs'][k]['issued']<=row['at'] for k in KEYS)):continue
        models=controls(x,json.loads(f['p'])['frequency'])
        if not d.execute('select 1 from cases where coin=? and t=?',(c,t)).fetchone() and not audit_weights(central,c,i,x,row['at']):
            d.execute('insert or ignore into incidents values(?,?)',('Unexplained weighting change '+c+str(t),n))
        d.execute("insert or ignore into cases values(?,?,?,?,?,?,null,null,null,'pending',null)",(c,t,n,row['at'],row['body'],encode(models)))
        old=d.execute("select issued,source,models from cases where coin=? and t=?",(c,t)).fetchone()
        if tuple(old)!=(row['at'],row['body'],encode(models)):
            d.execute('insert or ignore into incidents values(?,?)',('Revised decision '+c+str(t),n))
def finish(b,feed,c,e,q,n):
    pay={'0':0.}
    audit={}
    for s in (-1,1):
        px=pricing.fill(e,s)
        qty=500/px
        if min(q['capacity'],e['capacity'])<qty:return
        risk=margin.evaluate(feed,b,c,dict(e,px=px),s,qty,n)
        if risk['blocked'] or risk['coverage_gap'] or any(p['method']!='sampled oracle' for p in risk['payments']):return
        close=pricing.fill(q,-s)
        pay[str(s)]=risk.get('pnl',round(max(-500,qty*(s*(close-px)-.0005*(close+px))+risk['funding_usd']),8))
        audit[str(s)]=risk
    return pay,audit
def advance(d,b,feed,n):
    for r in d.execute("select * from cases where status in ('pending','open') and t<=?",(n,)).fetchall():
        c,t=r['coin'],r['t']
        due=t if not r['entry'] else t+2*B
        if n<due:continue
        if n>=due+300000:
            d.execute("update cases set status=? where coin=? and t=?",('missing entry' if due==t else 'incomplete exit or funding',c,t))
            continue
        q=pricing.quote(b,c,n)
        if not q or q['source']<due or not margin.ready(feed,c,n):continue
        if due==t:
            d.execute("update cases set entry=?,status='open' where coin=? and t=?",(encode(dict(q,at=n)),c,t))
        else:
            out=finish(b,feed,c,json.loads(r['entry']),q,n)
            if out:
                pay,audit=out
                d.execute("update cases set exit=?,pay=?,status='closed' where coin=? and t=?",(encode(dict(q,at=n,audit=audit)),encode(pay),c,t))
def score(d,ml,n):
    for c,t in d.execute("select coin,t from cases where y is null and status='closed' and t+?<=? order by t desc limit 120",(2*B,n)).fetchall():
        bars=ml.execute('select i,seen,bar from bars where a=? and i between ? and ? order by i',(c,t//B,t//B+1)).fetchall()
        if len(bars)!=2 or not all(0<=x['seen']-(x['i']+1)*B<=1800000 and x['seen']<=n and json.loads(x['bar'])[0]==x['i']*B for x in bars):continue
        y=int(json.loads(bars[1]['bar'])[4]>json.loads(bars[0]['bar'])[1])
        d.execute('update cases set y=? where coin=? and t=?',(y,c,t))
def live(db,n):
    last=db.execute('select t,equity from ticks order by t desc limit 1').fetchone()
    if not last:return []
    result=[]
    for k,e in json.loads(last['equity']).items():
        closed,realized=db.execute("select count(*),coalesce(sum(pnl),0) from orders where model=? and status='closed'",(k,)).fetchone()
        result.append(dict(model=k,closed=closed,realized=realized,net=e-10000 if e is not None else None,asof=last['t']))
    return result
def learning(d,central):
    weights=[];previous={}
    for r in d.execute('select coin,t,source from cases order by t,coin'):
        x=json.loads(r['source'])
        c=r['coin']
        w=x['weights']
        last=previous.get(c,{k:1/6 for k in KEYS})
        shifts={k:round(100*(w[k]-last[k]),5) for k in KEYS}
        if c not in previous or any(shifts.values()):
            k=max(shifts,key=lambda k:abs(shifts[k]))
            weights.append(dict(t=r['t'],coin=c,model=k if any(shifts.values()) else 'Initial weights',delta=shifts[k],
                samples=x['samples'][k],weights={k:round(100*w[k],4) for k in KEYS}))
        previous[c]=w
    lev=[];veto=[]
    for c,t,raw,out in central.execute('select coin,start,entry,results from trials where done is not null order by start'):
        e=json.loads(raw);x=json.loads(out);l=e['selected']
        if e.get('veto'):
            if e.get('clean'):veto.append(-x[str(l)])
        elif l>0 and '1' in x:lev.append(x[str(l)]-x['1'])
    return dict(weights=weights[-12:][::-1],changes=max(0,len(weights)-len(previous)),leverage=sum(lev) if lev else None,
        comparisons=len(lev),knowledge=sum(veto) if veto else None,vetoes=len(veto))
def report(d,central,bench,n,cfg):
    rows=[];waiting=[];counts={}
    first=cfg['first']
    for r in d.execute('select coin,t,models,pay,status,y from cases order by t'):
        status=r['status']
        models=json.loads(r['models'])
        counts[status]=counts.get(status,0)+1
        if status=='closed':rows.append(dict(coin=r['coin'],t=r['t'],models=models,pay=json.loads(r['pay']),y=r['y']))
        elif status in ('pending','open'):
            waiting.append(dict(coin=r['coin'],t=r['t'],status=status,actions={k:v[1] for k,v in models.items()}))
    expected=max(0,((n-300000-first)//B+1)*2)
    missing=max(0,expected-d.execute('select count(*) from cases where t<=?',(n-300000,)).fetchone()[0])
    issues=[r[0] for r in d.execute('select reason from incidents limit 5')]
    epoch=(first+DAY-1)//DAY*DAY
    while n>=epoch+90*DAY+2*B+300000:
        if not d.execute('select 1 from reviews where start=?',(epoch,)).fetchone():
            review=assess(rows,epoch,n,bool(issues))
            d.execute('insert into reviews values(?,?)',(epoch,encode(review)))
        epoch+=90*DAY
    stats=performance(rows,epoch,n,bool(issues))
    stats['reviews']=[json.loads(x[0]) for x in d.execute('select body from reviews order by start desc limit 8')]
    accounts=live(central,n)+live(bench,n)
    stats.update(at=n,started=cfg['started'],first=first,issues=issues,counts=counts,missing=missing,
                 pending=waiting,live=accounts,learning=learning(d,central))
    d.execute('insert or ignore into runs values(?,?,?)',(n,len(rows),len(issues)))
    d.execute('insert or replace into reports values(?,?)',(n//DAY,encode(stats['periods'])))
    return stats
def main():
    with contextlib.ExitStack() as stack:
        db=lambda d:stack.enter_context(contextlib.closing(d))
        d=db(sqlite3.connect('state/evaluation.db'))
        d.row_factory=sqlite3.Row
        central=db(read('central-lab/state/ledger.db'));bench=db(read('paper-lab/state/ledger.db'))
        ml=db(read('trackb-ml/state/research.sqlite'));b=db(read('market-archive/state/events.db'))
        n=time.time_ns()//1000000
        cfg=schema(d,n)
        with d:
            freeze(d,central,ml,n,cfg['first'])
            if d.execute("select 1 from cases where status in ('pending','open') and t<=? limit 1",(n,)).fetchone():
                with contextlib.closing(margin.connect()) as f:advance(d,b,f,n)
            score(d,ml,n)
        with d:stats=report(d,central,bench,n,cfg)
        Path('state/next').write_text(encode(stats))
        os.replace('state/next','state/report.json')
        print(n,stats['counts'],stats['assessment']['verdict'])
if __name__=='__main__':main()
