"""Forward-only model comparisons with a separate, versioned historical audit."""
import sys,sqlite3,json,hashlib,math,csv,time,os,datetime
from pathlib import Path
from collections import namedtuple,defaultdict
from contextlib import closing
from statistics import fmean
sys.path.insert(0,str(Path(__file__).resolve().parent))
import context as ctx
from metrics import ro,sha,dump,review,metric,scored,B,DAY,LAG
BASE=Path('/home/rajan')
SRC=BASE/'trackb-structure'
REG=BASE/'jev-lab/research/runtime/registry'
STATIC=('stat-response','stat-volatility-horizon','regime-large-move-state','regime-market-v1','tech-direction-features')
Bar=namedtuple('Bar','t o h l c v trades')
def setup(d,n):
    d.executescript("""
    create table if not exists config(id integer primary key,first,hashes);
    create table if not exists versions(id,v,created,hash,model,selected,flags,primary key(id,v));
    create table if not exists forecasts(id,i,v,issued,registered,choice,source,context,live,frozen,prev,y,scored,pay,primary key(id,i));
    create table if not exists incidents(id,msg,at,primary key(id,msg));
    create table if not exists snapshots(name,digest,at,body,primary key(name,digest));
    create table if not exists reviews(id,start,body,primary key(id,start));
    create table if not exists runs(at primary key,models,registered,scored);
    """)
    hashes=dump({str(p):sha(p.read_bytes()) for p in [SRC/'structure.py',SRC/'worker.py',Path('context.py'),Path('metrics.py'),Path('monitor.py')]})
    d.execute('insert or ignore into config values(1,?,?)',((n//B+1)*B,hashes))
    first,old=d.execute('select first,hashes from config').fetchone()
    if old!=hashes:flag(d,'all','Implementation changed',n)
    return first
def flag(d,k,msg,n):d.execute('insert or ignore into incidents values(?,?,?)',(k,msg,n))
def candles(m,a,i,n):
    data={}
    for j,seen,b in m.execute('select i,seen,data from candles where asset=? and i between ? and ?',(a,i-47,i)):
        if not (j+1)*B<=seen<=min((i+1)*B+LAG,n):continue
        data[j]=Bar(*json.loads(b))
    if len(data)<48:
        path=SRC/'data/candles_4h.csv'
        if sha(path.read_bytes())!='82cffc455e356c0f91b66433fe59be860b3fc638d66d7e1987dc6df5b9fa1c84':raise ValueError('Historical seed changed')
        with path.open() as src:
            for r in csv.DictReader(src):
                j=int(r['open_time_ms'])//B
                if r['symbol']==a and i-47<=j<=i:
                    data.setdefault(j,Bar(j*B,*[float(r[k]) for k in ('open','high','low','close','volume')],int(r['trade_count'])))
    if all(j in data and data[j].t==j*B for j in range(i-47,i+1)):
        return [data[j] for j in range(i-47,i+1)]
def predict(model,x,family):
    direction=x['direction']
    a,b=x['groups'][family]
    win,n=model['*']
    p=win/n
    values={'frequency':p}
    for name,label in [('direction',direction),('simple',direction+':'+a),('detailed',direction+'::'+b)]:
        y,count=model.get(label,[0,0])
        if count>=30:p=(y+40*p)/(count+40)
        values[name]=p
    return values
def pin(d,m,n):
    for k,v,t,raw in m.execute('select id,v,created,fit from versions where created<=?',(n,)):
        old=d.execute('select hash,created from versions where id=? and v=?',(k,v)).fetchone()
        h=sha(raw.encode())
        if old:
            if tuple(old)!=(h,t):flag(d,k,'Changed fitted version '+str(v),n)
            continue
        fit=json.loads(raw)
        if fit['last']+4>t//B:
            flag(d,k,'Future training labels',n)
            continue
        d.execute('insert into versions values(?,?,?,?,?,?,?)',(k,v,t,h,dump(fit['model']),fit['selected'],dump(fit['reasons'])))
def register(d,m,n):
    i=n//B-1
    cache={}
    for k,v,issued,choice,raw,context in m.execute('select id,v,issued,choice,probabilities,context from forecasts where i=?',(i,)):
        family,a=k.rsplit('_',1)
        if family not in ctx.FAMILIES or a not in ('BTC','ETH') or not (i+1)*B+LAG<=issued<=n<(i+2)*B:continue
        existing=d.execute('select v,issued,source,context,choice from forecasts where id=? and i=?',(k,i)).fetchone()
        if existing:
            if tuple(existing)!=(v,issued,raw,context,choice):flag(d,k,'Revised forecast '+str(i),n)
            continue
        if a not in cache:cache[a]=candles(m,a,i,issued)
        if not cache[a]:
            flag(d,k,'Missing inputs '+str(i),n)
            continue
        x=ctx.describe(cache[a])
        original=json.loads(context)
        if any(x[j]!=original[j] for j in ('groups','direction','state')):
            flag(d,k,'Feature mismatch '+str(i),n)
            continue
        pred={j:predict(json.loads(b),x,family) for j,b in d.execute('select v,model from versions where id=? and created<=? and v in (1,?,?)',(k,issued,v,v-1))}
        p=json.loads(raw)
        if not {1,v,max(1,v-1)}<=pred.keys() or not all(0<=p[key]<=1 and abs(p[key]-val)<1e-10 for key,val in pred[v].items()):
            flag(d,k,'Forecast mismatch '+str(i),n)
            continue
        d.execute('insert into forecasts values(?,?,?,?,?,?,?,?,?,?,?,null,null,null)',(k,i,v,issued,n,choice,raw,context,dump(pred[v]),dump(pred[1]),dump(pred[v-1]) if v>1 else None))
def settle(d,m,e,n):
    windows={}
    for k,i,raw,y in d.execute("""select id,i,context,y from forecasts where i+4<=? and
        (y is null or (pay is null and id not like 'transition%')) order by i desc limit 500""",(n//B,)).fetchall():
        family,a=k.rsplit('_',1)
        if y is None:
            row=m.execute('select y from scores where id=? and i=?',(k,i)).fetchone()
            if not row:continue
            if (a,i) not in windows:
                window=candles(m,a,i+3,n)
                future=m.execute('select i,seen from candles where asset=? and i between ? and ?',(a,i+2,i+3)).fetchall()
                if len(future)!=2 or not all((j+1)*B<=seen<=min(n,(j+1)*B+LAG) for j,seen in future):window=None
                windows[a,i]=window
            w=windows[a,i]
            if not w:continue
            y=int(ctx.state(ctx.normalized(w[-43:]))!=json.loads(raw)['state']) if family=='transition' else int(w[-1].c>w[-2].o)
            if y!=row[0]:
                flag(d,k,'Outcome mismatch '+str(i),n)
                continue
            d.execute('update forecasts set y=?,scored=? where id=? and i=?',(y,n,k,i))
        if family=='transition':continue
        t=(i+2)*B
        pay=e.execute("select pay from cases where coin=? and t=? and registered<t and status='closed'",(a,t)).fetchone()
        if pay:d.execute('update forecasts set pay=? where id=? and i=?',(pay[0],k,i))
def archive(rows):
    groups=defaultdict(dict)
    for r in rows:
        if not r['historical'] or r['status']!='matured':continue
        if not r['issued_at']<r['target_window_start']<r['target_window_end']:raise ValueError('Window ordering')
        a,v,y,p,kind=r['asset'],r['version'],r['outcome'],r['forecast'],r['metric']
        if kind=='brier':loss=(p-y)**2
        elif kind in ('second_moment_loss','qlike'):loss=math.log(p)+y/p
        elif kind=='crps_bp':loss=r['loss']
        else:raise ValueError('Unknown loss')
        if not math.isfinite(loss) or abs(loss-r['loss'])>1e-8:raise ValueError('Score mismatch')
        key=(a,r['target_window_start'],r['target_window_end'],r['target'],y,kind)
        if key in groups[v]:raise ValueError('Duplicate forecast')
        groups[v][key]=loss
    versions=sorted(groups,key=lambda v:tuple(int(j) for j in v.lstrip('v').split('.')))
    if not versions:raise ValueError('No usable rows')
    latest=groups[versions[-1]]
    prior=groups[versions[-2]] if len(versions)>1 else {}
    common=latest.keys() & prior.keys()
    return dict(version=versions[-1],prior=versions[-2] if prior else None,loss=fmean(latest.values()),count=len(latest),
        paired=len(common),gain=fmean(prior[j]-latest[j] for j in common) if common else None,
        metric=next(iter(latest))[-1],total=sum(map(len,groups.values())))
def history(d,n):
    manifest=json.loads((REG/'manifest.json').read_text())['data']['files']
    index={x['id']:x for x in json.loads((REG/'models.json').read_text())['items']}
    output=[]
    for name in STATIC:
        file='predictions/'+name+'.json'
        h=manifest[file]['sha256']
        old=d.execute('select body from snapshots where name=? and digest=?',(name,h)).fetchone()
        if old:record=json.loads(old[0])
        else:
            raw=(REG/file).read_bytes()
            if sha(raw)!=h:raise ValueError('Registry update in progress')
            record=archive(json.loads(raw)['items'])
            d.execute('insert into snapshots values(?,?,?,?)',(name,h,n,dump(record)))
        output.append(dict(record,id=name,name=index[name]['name'],status=index[name]['lifecycle'],date=index[name]['last_evaluation_at']))
    return output
def report(d,first,n):
    out=dict(at=n,first=first,items=[],issues=[dict(x) for x in d.execute('select * from incidents limit 10')])
    for k in sorted(f+'_'+a for f in ctx.FAMILIES for a in ('BTC','ETH')):
        versions=[dict(x) for x in d.execute('select v,created,selected,flags from versions where id=? order by v desc',(k,))]
        if not versions:continue
        v=versions[0]
        cases=[dict(x) for x in d.execute('select i,v,live,frozen,prev as previous,pay,y,choice from forecasts where id=? order by i',(k,))]
        for case in cases:
            for field in ('live','frozen','previous','pay'):
                if case[field]:case[field]=json.loads(case[field])
        rows=[scored(x,'detailed') for x in cases if x['y'] is not None]
        epoch=(first+DAY-1)//DAY*DAY
        while n>=epoch+84*DAY+2*B+7200000:
            if not d.execute('select 1 from reviews where id=? and start=?',(k,epoch)).fetchone():
                r=review(rows,epoch)
                if out['issues']:r['verdict']='Review required'
                d.execute('insert into reviews values(?,?,?)',(k,epoch,dump(r)))
            epoch+=84*DAY
        last=d.execute('select body from reviews where id=? order by start desc limit 1',(k,)).fetchone()
        latest=cases[-1] if cases else None
        progress=review(rows,epoch)
        progress['verdict']='Collecting'
        out['items'].append(dict(id=k,version=v['v'],flags=json.loads(v['flags']),created=v['created'],
            selected=latest['choice'] if latest else v['selected'],registered=len(cases),
            target=(latest['i']+2)*B if latest else None,p=latest['live']['detailed'] if latest else None,
            frozen=latest['frozen']['detailed'] if latest else None,progress=progress,last=json.loads(last[0]) if last else None,
            missing=max(0,(n-first-2*B-7200000)//B+1-sum(x['t']+2*B+7200000<=n for x in rows)),
            overall=metric(rows),versions=[dict(version=z['v'],**metric([x for x in rows if x['v']==z['v']])) for z in versions[:5]],
            windows=[metric([x for x in rows if x['t']>=n-2*B-days*DAY])['gain'] for days in (1,7,30)]))
    return out
def run():
    with closing(sqlite3.connect('state/audit.db')) as d,closing(ro(SRC/'state/structure.sqlite')) as m,closing(ro(BASE/'evaluation-lab/state/evaluation.db')) as e:
        d.row_factory=sqlite3.Row
        n=time.time_ns()//1000000
        with d:
            first=setup(d,n)
            pin(d,m,n)
            register(d,m,n)
            settle(d,m,e,n)
            out=report(d,first,n)
            try:
                out['archive']=history(d,n)
            except (OSError,KeyError,ValueError,TypeError) as err:
                out['archive']=[]
                out['archive_error']=str(err)
            d.execute('insert into runs values(?,?,?,?)',(n,len(out['items']),sum(x['registered'] for x in out['items']),sum(x['overall']['n'] for x in out['items'])))
        Path('state/tmp').write_text(dump(out))
        os.replace('state/tmp','state/report.json')
        print(n,len(out['items']),len(out['archive']),out['issues'])
if __name__=='__main__':run()
