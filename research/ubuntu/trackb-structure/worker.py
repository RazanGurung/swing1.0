"""Independent read-only input and local append-only research ledger."""
import sys,sqlite3,json,os,time,hashlib
from contextlib import closing
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from audit import BAR,DELAY,Bar,check,load,iso,sha
from structure import describe,state,normalized,train,predict,FAMILIES,fmean

OUT=ROOT/'state'
SOURCE=Path('/home/rajan/jev-lab/research/storage/jev_market.db')
def now():
    return time.time_ns()//1000000

def encode(x):
    return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS candles(asset TEXT,i INTEGER,seen INTEGER,data TEXT,PRIMARY KEY(asset,i));
    CREATE TABLE IF NOT EXISTS versions(id TEXT,v INTEGER,created INTEGER,fit TEXT,PRIMARY KEY(id,v));
    CREATE TABLE IF NOT EXISTS forecasts(id TEXT,i INTEGER,v INTEGER,issued INTEGER,choice TEXT,
      probabilities TEXT,context TEXT,PRIMARY KEY(id,i));
    CREATE TABLE IF NOT EXISTS scores(id TEXT,i INTEGER,y INTEGER,errors TEXT,PRIMARY KEY(id,i));
    CREATE TABLE IF NOT EXISTS history(at INTEGER PRIMARY KEY,report TEXT);
    CREATE TABLE IF NOT EXISTS archive_cache(digest TEXT PRIMARY KEY,body TEXT,checksum TEXT);
    """)


def fetch(first,asof):
    with closing(sqlite3.connect(SOURCE.as_uri()+'?mode=ro',uri=True,timeout=.05)) as s:
        s.execute('PRAGMA query_only=ON')
        s.execute('PRAGMA temp_store=MEMORY')
        return s.execute("""SELECT symbol,open_time_ms,open,high,low,close,volume,trade_count,
          close_time_ms,snapshot_saved_at_ms,observed_at_ms FROM candle_observations
          WHERE timeframe='4h' AND symbol IN ('BTC','ETH') AND open_time_ms>=? AND observed_at_ms<=?
          ORDER BY open_time_ms,symbol,observed_at_ms LIMIT 20001""",(first,asof)).fetchall()


def ingest(db,raw):
    if len(raw)>20000:
        raise ValueError('Source capacity reached')
    for a,t,o,h,l,c,v,n,end,saved,seen in raw:
        bar=Bar(t,*map(float,(o,h,l,c,v)),n)
        check(bar,end,None,seen)
        if not end<saved<=seen:
            raise ValueError('Bad provenance')
        key=a,t//BAR
        old=db.execute('select seen,data from candles where asset=? and i=?',key).fetchone()
        if not old:
            db.execute('insert into candles values(?,?,?,?)',(*key,seen,encode(bar)))
        elif seen<old[0] or (seen==old[0] and encode(bar)!=old[1]):
            raise ValueError('Conflicting first version')


def window(data,i,n,deadline):
    entries=[data.get(j) for j in range(i-n+1,i+1)]
    if all(entries) and all(t<=deadline for b,t in entries):
        return [b for b,t in entries]


def truth(data,i,context,cut):
    if cut<i+4:
        return None
    bars=window(data,i+3,43,i+4)
    if bars:
        return int(bars[-1].c>bars[-2].o),int(state(normalized(bars))!=context['state'])


def diagnostics(records):
    groups={}
    for group,y,prob in records:
        groups.setdefault(group,[]).append((y,prob))
    result={}
    for group,examples in groups.items():
        result[group]=dict(n=len(examples),rate=fmean(y for y,p in examples),
            low_support=len(examples)<30,models={k:dict(
            bias=fmean(p[k]-y for y,p in examples),
            brier=fmean((p[k]-y)**2 for y,p in examples),
            false_positive=sum(p[k]>.5 and not y for y,p in examples),
            false_negative=sum(p[k]<=.5 and y for y,p in examples))
            for k in ('direction','simple','detailed')})
    return result


def settle(db,key,data,cut,trans):
    pending=list(db.execute("""select i,probabilities,context from forecasts where id=? and i+4<=?
       and i not in (select i from scores where id=?)""",(key,cut,key)))
    for i,p,context in pending:
        result=truth(data,i,json.loads(context),cut)
        if result is not None:
            y=result[int(trans)]
            errors={k:q-y for k,q in json.loads(p).items()}
            db.execute('insert into scores values(?,?,?,?)',(key,i,y,encode(errors)))
    scored=[(k,json.loads(e)) for k,e in db.execute("""select choice,errors from forecasts
        join scores using(id,i) where id=? order by i desc limit 168""",(key,))]
    total=db.execute('select count(*) from forecasts where id=?',(key,)).fetchone()[0]
    n=db.execute('select count(*) from scores where id=?',(key,)).fetchone()[0]
    recent=[p[k] for k,p in scored]
    family=key.rsplit('_',1)[0]
    by_event=diagnostics((json.loads(c)['groups'][family][0],y,json.loads(p))
        for c,y,p in db.execute("""select context,y,probabilities from forecasts
        join scores using(id,i) where id=? order by i desc limit 168""",(key,)))
    return dict(issued=total,scored=n,unresolved=total-n,recent=len(recent),
        by_event=by_event,
        selected_brier=fmean(e*e for e in recent) if recent else None,
        false_positive=sum(e>.5 for e in recent),false_negative=sum(e<=-.5 for e in recent),
        brier={j:fmean(p[j]**2 for k,p in scored) for j in scored[0][1]} if scored else {})


def asset(db,a,hist,cut,cache_id=None):
    data={b.t//BAR:(b,b.t//BAR+1) for b in hist}
    start=max(data)+1
    late=0
    for i,t,raw in db.execute('select i,seen,data from candles where asset=?',(a,)):
        data[i]=(Bar(*json.loads(raw)),(t-DELAY+BAR-1)//BAR)
        late+=t>(i+1)*BAR+DELAY
    rows={k:[] for k in FAMILIES}
    # Cache only development examples whose full target predates the live bridge.
    cache_key=a+':'+cache_id if cache_id and cut>=start else None
    cached=db.execute('select body,checksum from archive_cache where digest=?',(cache_key,)).fetchone()
    if cached:
        if hashlib.sha256(cached[0].encode()).hexdigest()!=cached[1]:
            raise ValueError('Damaged feature cache')
        rows=json.loads(cached[0])
    current=None
    for i in sorted(data):
        if cached and i+4<=start:
            continue
        if i>=cut or (i>cut-4 and i!=cut-1):
            continue
        w=window(data,i,48,i+1)
        if not w:
            continue
        x=describe(w)
        if i==cut-1:
            current=x
            continue
        outcome=truth(data,i,x,cut)
        if outcome is not None:
            for k in FAMILIES:
                rows[k].append((i,x['direction'],*x['groups'][k],outcome[int(k=='transition')]))
    if cache_key and not cached:
        body=encode({k:[r for r in v if r[0]+4<=start] for k,v in rows.items()})
        db.execute('insert into archive_cache values(?,?,?)',
                   (cache_key,body,hashlib.sha256(body.encode()).hexdigest()))
    result=[]
    for k in FAMILIES:
        key=k+'_'+a
        old=db.execute('select v,fit from versions where id=? order by v desc limit 1',(key,)).fetchone()
        v,m=(old[0],json.loads(old[1])) if old else (0,None)
        if not m or sum(r[0]>m['last'] for r in rows[k])>=42:
            m=train(rows[k],k)
            m['digest']=hashlib.sha256(encode(rows[k]).encode()).hexdigest()
            v+=1
            db.execute('insert into versions values(?,?,?,?)',(key,v,now(),encode(m)))
        status='missing_or_late'
        if current and cut-1>=start:
            p=predict(m['model'],current['direction'],*current['groups'][k],k=='transition')
            issued=now()
            if cut*BAR+DELAY<=issued<(cut+1)*BAR:
                added=db.execute('insert or ignore into forecasts values(?,?,?,?,?,?,?)',
                    (key,cut-1,v,issued,m['selected'],encode(p),encode(current))).rowcount
                status='issued' if added else 'already_issued'
            else:
                status='expired'
        live=settle(db,key,data,cut,k=='transition')
        # Reconstruct the original test block, never score an old fit on revised inputs.
        original=rows[k][:m['n']]
        if hashlib.sha256(encode(original).encode()).hexdigest()!=m['digest']:
            raise ValueError('Historical training rows changed for '+key)
        final=m['folds'][-1]
        analysis=diagnostics((g,y,predict(final['model'],d,g,h,k=='transition'))
                             for i,d,g,h,y in original[-168:])
        result.append(dict(id=key,family=k,asset=a,version=v,scope='research_only',
            target='trend_state_change' if k=='transition' else 'positive_return',
            timeframe='4h',horizon='8h',eligible=len(rows[k]),candidate=m['challenger'],
            selected=m['selected'],reasons=m['reasons'],historical=m['folds'][-1]['scores'],
            event_support=m['events'],historical_by_event=analysis,live=live,forecast=status,
            new_training_rows=sum(r[0]>m['last'] for r in rows[k])))
    return result,dict(last_close=iso((max(data)+1)*BAR),late=late,
            gaps=sum(i not in data for i in range(start,cut)),stale=max(data)<cut-1,context=current)


def publish(name,x):
    tmp=OUT/(name+'.tmp')
    with tmp.open('wb') as f:
        f.write(encode(x).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,OUT/name)


def run():
    manifest=ROOT/'manifest.json'
    for name,digest in json.loads(manifest.read_text()).items():
        if sha(ROOT/name)!=digest:
            raise ValueError('Changed input '+name)
    ts=now()
    cut=(ts-DELAY)//BAR
    histories=load()
    raw=fetch(min(v[-1].t+BAR for v in histories.values()),ts)
    report=dict(schema_version=1,source='trackb-structure',slot_close=iso(cut*BAR),
                inputs_asof=iso(ts),manifest=sha(manifest),items=[],feeds={})
    with closing(sqlite3.connect(OUT/'structure.sqlite')) as db:
        schema(db)
        with db:
            ingest(db,raw)
            for a,bars in histories.items():
                items,health=asset(db,a,bars,cut,report['manifest'])
                report['items'].extend(items)
                report['feeds'][a]=health
            report['generated_at']=iso(now())
            db.execute('insert into history values(?,?)',(ts,encode(report)))
    publish('registry.json',report)
    stale=any(v['stale'] for v in report['feeds'].values())
    publish('health.json',dict(at=iso(now()),status='stale' if stale else 'ok'))
    print(report['generated_at'],[(x['id'],x['forecast']) for x in report['items']])
    return int(stale)


if __name__=='__main__':
    import fcntl
    with (OUT/'lock').open('a+b') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            sys.exit(run())
        except Exception as exc:
            publish('health.json',dict(at=iso(now()),status='failed',reason=str(exc)))
            raise
