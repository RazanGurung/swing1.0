"""Isolated forward comparisons for the BTC and ETH directional ML streams."""
import csv,datetime,hashlib,json,math,os,sqlite3,time
from statistics import fmean,median
from pathlib import Path
from contextlib import closing
HOME=Path('/home/rajan')
ML=HOME/'trackb-ml'
B=14400000
DAY=6*B
LAG=1800000
COINS=('BTC','ETH')
FAMILIES=('price','activity','combined')
KEYS=tuple(k+t for k in FAMILIES for t in ('','_adjusted'))
EPS=.001
ALPHA=.05/12
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(x):return hashlib.sha256(x).hexdigest()
def ro(p):
    d=sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True,timeout=.1)
    d.execute('pragma query_only=on')
    d.row_factory=sqlite3.Row
    return d
def initialize(d,n):
    d.executescript("""
    create table if not exists protocol(id integer primary key,started,first,hashes);
    create table if not exists versions(a,v,created,hash,model,reason,flags,selected,last,primary key(a,v));
    create table if not exists pairs(a,i,v,issued,recorded,choice,live,frozen,previous,features,y,scored,pay,primary key(a,i));
    create table if not exists incidents(msg primary key,at);
    create table if not exists verdicts(start,a,k,report,primary key(start,a,k));
    create table if not exists runs(at primary key,registered,scored);
    """)
    hashes={p.name:sha(p.read_bytes()) for p in (ML/'ml/engine.py',ML/'ml/worker.py',ML/'ml/design.json',ML/'moves.py',Path(__file__))}
    d.execute('insert or ignore into protocol values(1,?,?,?)',(n,(n//B+1)*B,dump(hashes)))
    config=d.execute('select * from protocol').fetchone()
    if config['hashes']!=dump(hashes):incident(d,'ML or evaluation code changed',n)
    return config['first']
def incident(d,msg,n):d.execute('insert or ignore into incidents values(?,?)',(msg,n))
def freeze_versions(db,m,n):
    for a,v,t,raw in m.execute('select a,v,created,body from versions order by a,v'):
        if a not in COINS or t>n:continue
        h=sha(raw.encode())
        saved=db.execute('select hash,created from versions where a=? and v=?',(a,v)).fetchone()
        if saved:
            if tuple(saved)!=(h,t):incident(db,'Changed version '+a+' v'+str(v),n)
            continue
        x=json.loads(raw)
        if x['last']+4>t//B or not set(FAMILIES).issubset(x['models']):
            incident(db,'Invalid training cutoff '+a+' v'+str(v),n)
            continue
        db.execute('insert into versions values(?,?,?,?,?,?,?,?,?)',(a,v,t,h,dump(x['models']),x['reason'],dump(x['flags']),x['selected'],x['last']))
def features(window):
    if len(window)!=21:raise ValueError('incomplete feature window')
    o,h,l,c,v=window[-1][1:6]
    base=median(row[5] for row in window[:-1])
    r=[math.log(y[4]/x[4]) for x,y in zip(window[-7:-1],window[-6:])]
    return [r[-1],sum(r),(c-o)/(h-l or 1),math.log1p(v/base),math.sqrt(fmean(x*x for x in r))]
def infer(model,x):
    out={'frequency':model['frequency']}
    for k in FAMILIES:
        par=model[k]
        vector=[1]+[(x[j]-mu)/sd for j,mu,sd in par['scale']]
        z=sum(w*f for w,f in zip(par['b'],vector,strict=True))
        exp=math.exp(-abs(z))
        p=1/(1+exp) if z>=0 else exp/(1+exp)
        out[k]=p
        out[k+'_adjusted']=min(.999,max(.001,p+par['adjust']))
    return out
def inputs(m,a,i,issued):
    bars={}
    for j,seen,b in m.execute('select i,seen,bar from bars where a=? and i between ? and ?',(a,i-20,i)):
        if not (j+1)*B<=seen<=min((i+1)*B+LAG,issued):return
        bars[j]=json.loads(b)
    if len(bars)<21:
        path=ML/'data/candles_4h.csv'
        if sha(path.read_bytes())!='82cffc455e356c0f91b66433fe59be860b3fc638d66d7e1987dc6df5b9fa1c84':
            raise ValueError('seed history changed')
        with path.open() as src:
            for r in csv.DictReader(src):
                j=int(r['open_time_ms'])//B
                if r['symbol']==a and i-20<=j<=i:
                    bars.setdefault(j,[j*B]+[float(r[k]) for k in ('open','high','low','close','volume')])
    if len(bars)==21 and all(r[0]==j*B for j,r in bars.items()):
        return features([bars[j] for j in sorted(bars)])
def register(db,m,n):
    i=n//B-1
    for a in COINS:
        r=m.execute('select * from forecasts where a=? and i=?',(a,i)).fetchone()
        if not r:continue
        issued,v=r['issued'],r['v']
        if not (i+1)*B+LAG<=issued<=n<(i+2)*B:continue
        old=db.execute('select issued,v,choice,live from pairs where a=? and i=?',(a,i)).fetchone()
        if old:
            if tuple(old)!=(issued,v,r['choice'],r['p']):incident(db,'Revised prediction '+a+' '+str(i),n)
            continue
        versions={vv:json.loads(raw) for vv,raw in db.execute('select v,model from versions where a=? and v in (1,?,?) and created<=?',(a,v,v-1,issued))}
        x=inputs(m,a,i,issued)
        if x is None or not {v,1,max(1,v-1)}<=versions.keys():
            incident(db,'Missing inputs '+a+' '+str(i),n)
            continue
        p=json.loads(r['p'])
        preds=infer(versions[v],x)
        if not all(0<=p[k]<=1 and abs(p[k]-val)<1e-10 for k,val in preds.items()):
            incident(db,'Replay mismatch '+a+' '+str(i),n)
            continue
        db.execute('insert into pairs values(?,?,?,?,?,?,?,?,?,?,null,null,null)',(a,i,v,issued,n,r['choice'],r['p'],dump(infer(versions[1],x)),dump(infer(versions[v-1],x)) if v>1 else None,dump(x)))
def settle(db,m,matched,n):
    for a,i,y,pay in db.execute('select a,i,y,pay from pairs where i+4<=? and (y is null or pay is null) order by i desc limit 500',(n//B,)).fetchall():
        if y is None:
            bars=m.execute('select i,seen,bar from bars where a=? and i between ? and ? order by i',(a,i+2,i+3)).fetchall()
            if len(bars)!=2 or not all((j+1)*B<=seen<=min(n,(j+1)*B+LAG) and json.loads(b)[0]==j*B for j,seen,b in bars):continue
            y=int(json.loads(bars[1][2])[4]>json.loads(bars[0][2])[1])
            source=m.execute('select y from outcomes where a=? and i=?',(a,i)).fetchone()
            if not source:continue
            if y!=source[0]:
                incident(db,'Outcome disagreement '+a+' '+str(i),n)
                continue
            db.execute('update pairs set y=?,scored=? where a=? and i=?',(y,n,a,i))
        if pay is None:
            t=(i+2)*B
            match=matched.execute("select pay,registered from cases where coin=? and t=? and status='closed'",(a,t)).fetchone()
            if match and match[1]<t:db.execute('update pairs set pay=? where a=? and i=?',(match[0],a,i))
def sign_test(xs):
    # Enumerate paired sign flips over 12 UTC week blocks.
    obs=sum(xs)
    totals=[0.]
    for v in xs:totals=[s+sign*v for s in totals for sign in (-1,1)]
    return min(1.,2*sum(s>=obs-1e-12 for s in totals)/len(totals))
def review(rows,start):
    weeks=[[] for _ in range(12)]
    changed=0
    for r in rows:
        j=(r['t']-start)//(7*DAY)
        if 0<=j<12:
            weeks[j].append(r['gain'])
            changed+=r['changed']
    out=dict(start=start,end=start+84*DAY,weeks=sum(len(w)>=40 for w in weeks),changed=changed,n=sum(map(len,weeks)),verdict='Insufficient evidence')
    if out['weeks']!=12 or changed<84:return out
    blocks=list(map(fmean,weeks))
    lower=sign_test([x-EPS for x in blocks])
    upper=sign_test([-x-EPS for x in blocks])
    out.update(gain=fmean(blocks),p_improve=lower,p_decline=upper)
    if lower<=ALPHA:out['verdict']='Improving'
    elif upper<=ALPHA:out['verdict']='Deteriorating'
    elif max(sign_test([EPS-x for x in blocks]),sign_test([EPS+x for x in blocks]))<=ALPHA:
        out['verdict']='Practically unchanged'
    return out
def action(p):return 1 if p>=.51 else -1 if p<=.49 else 0
def scored(row,k):
    p,f,y=row['live'][k],row['frozen'][k],row['y']
    q=row['previous'][k] if row['previous'] else None
    pay=row['pay']
    loss=(p-y)**2
    return dict(t=(row['i']+2)*B,v=row['v'],p=p,f=f,y=y,loss=loss,gain=(f-y)**2-loss,changed=abs(p-f)>1e-10,
        prev=(q-y)**2-loss if q is not None else None,frequency=(row['live']['frequency']-y)**2-loss,
        correct=int((p>.5)==bool(y)),logloss=-math.log(max(1e-12,p if y else 1-p)),
        pnl=pay[str(action(p))] if pay else None,lift=pay[str(action(p))]-pay[str(action(f))] if pay else None)
def avg(xs):return fmean(xs) if xs else None
def metric(rows):
    market=[x for x in rows if x['pnl'] is not None]
    misses=[(a,b) for a,b in zip(rows,rows[1:]) if not a['correct'] and b['t']==a['t']+B]
    return dict(n=len(rows),brier=avg([x['loss'] for x in rows]),frozen=avg([x['gain']+x['loss'] for x in rows]),
        gain=avg([x['gain'] for x in rows]),changed=sum(x['changed'] for x in rows),
        prev=avg([x['prev'] for x in rows if x['prev'] is not None]),frequency=avg([x['frequency'] for x in rows]),
        accuracy=avg([100*x['correct'] for x in rows]),logloss=avg([x['logloss'] for x in rows]),
        bias=avg([x['p']-x['y'] for x in rows]),trades=len(market),net=sum(x['pnl'] for x in market) if market else None,
        lift=sum(x['lift'] for x in market) if market else None,repeat=sum(not b['correct'] for a,b in misses),followups=len(misses))
def report(d,first,n):
    issues=[x[0] for x in d.execute('select msg from incidents limit 6')]
    result=dict(at=n,first=first,items=[],versions=[],issues=issues)
    for a in COINS:
        versions=[dict(x) for x in d.execute('select v,created,reason,flags,selected from versions where a=? order by v desc',(a,))]
        if not versions:continue
        v=versions[0]['v']
        for row in versions[:6]:result['versions'].append(dict(row,asset=a,flags=json.loads(row['flags'])))
        cases=[dict(x) for x in d.execute('select i,v,choice,live,frozen,previous,y,pay from pairs where a=? order by i',(a,))]
        for x in cases:
            for field in ('live','frozen','previous','pay'):
                if x[field]:x[field]=json.loads(x[field])
        for k in KEYS:
            rows=[scored(x,k) for x in cases if x['y'] is not None]
            start=(first+DAY-1)//DAY*DAY
            while n>=start+84*DAY+2*B+2*3600000:
                if not d.execute('select 1 from verdicts where start=? and a=? and k=?',(start,a,k)).fetchone():
                    terminal=review(rows,start)
                    if issues:terminal['verdict']='Review required'
                    d.execute('insert into verdicts values(?,?,?,?)',(start,a,k,dump(terminal)))
                start+=84*DAY
            last=d.execute('select report from verdicts where a=? and k=? order by start desc limit 1',(a,k)).fetchone()
            progress=review(rows,start)
            progress['verdict']='Collecting'
            current=cases[-1] if cases else None
            result['items'].append(dict(asset=a,model=k,v=v,version_n=len(versions),registered=len(cases),
                selected=bool(current and current['choice']==k),last_p=current['live'][k] if current else None,
                last_f=current['frozen'][k] if current else None,target=(current['i']+2)*B if current else None,
                waiting=sum(x['y'] is None and (x['i']+4)*B+2*3600000>n for x in cases),
                missing=max(0,(n-first-2*B-2*3600000)//B+1-sum(x['y'] is not None and (x['i']+4)*B+2*3600000<=n for x in cases)),
                progress=progress,last=json.loads(last[0]) if last else None,overall=metric(rows),
                latest=metric([r for r in rows if r['v']==v]),
                windows=[dict(days=j,**metric([r for r in rows if r['t']>=n-2*B-j*DAY])) for j in (1,7,30)],
                by_version=[dict(version=z['v'],**metric([r for r in rows if r['v']==z['v']])) for z in versions[:5]]))
    reg=json.loads((HOME/'jev-lab/research/runtime/registry/models.json').read_text())
    result['fixed']=next(({k:x.get(k) for k in ('name','version','lifecycle','evidence_level')} for x in reg['items'] if x['id']=='ml-frozen-vol7-move'),None)
    return result
def run():
    with closing(sqlite3.connect('state/models.db')) as d, closing(ro(ML/'state/research.sqlite')) as m, closing(ro(HOME/'evaluation-lab/state/evaluation.db')) as e:
        d.row_factory=sqlite3.Row
        n=time.time_ns()//1000000
        with d:
            first=initialize(d,n)
            freeze_versions(d,m,n)
            register(d,m,n)
            settle(d,m,e,n)
            r=report(d,first,n)
            d.execute('insert into runs values(?,?,?)',(n,sum(x['registered'] for x in r['items']),sum(x['overall']['n'] for x in r['items'])))
        Path('state/tmp').write_text(dump(r))
        os.replace('state/tmp','state/report.json')
        print(n,len(r['items']),len(r['issues']))
if __name__=='__main__':run()
