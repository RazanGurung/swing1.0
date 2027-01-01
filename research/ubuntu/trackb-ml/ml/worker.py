"""Track B shadow forecasts only. One writer and one transaction per cycle."""
import sys,time,json,sqlite3,os,hashlib
from contextlib import closing
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT.parent)]
from audit import BAR,DELAY,Bar,check,iso,load
from engine import CFG,BASE,cycle,samples,features,label,predict,fmean
from run import canonical

STATE=ROOT.parent/'state'
MARKET=Path('/home/rajan/jev-lab/research/storage/jev_market.db')
clock=lambda:time.time_ns()//1000000


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS bars(a TEXT,i INTEGER,seen INTEGER,bar TEXT,PRIMARY KEY(a,i));
    CREATE TABLE IF NOT EXISTS versions(a TEXT,v INTEGER,created INTEGER,body TEXT,PRIMARY KEY(a,v));
    CREATE TABLE IF NOT EXISTS forecasts(a TEXT,i INTEGER,v INTEGER,issued INTEGER,choice TEXT,p TEXT,PRIMARY KEY(a,i));
    CREATE TABLE IF NOT EXISTS outcomes(a TEXT,i INTEGER,y INTEGER,loss TEXT,PRIMARY KEY(a,i));
    CREATE TABLE IF NOT EXISTS runs(at INTEGER PRIMARY KEY,report TEXT);
    """)


def acquire(first,now):
    with closing(sqlite3.connect(MARKET.as_uri()+'?mode=ro',uri=True,timeout=.08)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA temp_store=MEMORY')
        return db.execute("""SELECT symbol,open_time_ms,open,high,low,close,volume,trade_count,
            close_time_ms,observed_at_ms,snapshot_saved_at_ms FROM candle_observations
            WHERE timeframe='4h' AND symbol IN ('BTC','ETH') AND open_time_ms>=?
            AND observed_at_ms<=? ORDER BY open_time_ms,symbol,observed_at_ms LIMIT 20001""",
            (first,now)).fetchall()


def merge(db,raw):
    if len(raw)>=20001:
        raise ValueError('Source bound exceeded')
    for a,t,o,h,l,c,v,n,end,seen,saved in raw:
        b=Bar(t,*map(float,(o,h,l,c,v)),n)
        check(b,end,None,seen)
        if not end<saved<=seen:
            raise ValueError('Invalid observation chain')
        key=(a,t//BAR)
        old=db.execute('select seen,bar from bars where a=? and i=?',key).fetchone()
        if not old:
            db.execute('insert into bars values(?,?,?,?)',(*key,seen,canonical(b)))
        elif seen<old[0] or (seen==old[0] and old[1]!=canonical(b)):
            raise ValueError('Conflicting first observation')


def settle(db,a,d,cut):
    for i,p in db.execute('''select i,p from forecasts where a=? and i+4<=? and i not in
                           (select i from outcomes where a=?)''',(a,cut,a)):
        y=label(d,i)
        if y is None:
            continue
        losses={k:(q-y)**2 for k,q in json.loads(p).items()}
        db.execute('insert into outcomes values(?,?,?,?)',(a,i,y,canonical(losses)))
    recent=list(db.execute('''select choice,p,y,loss from forecasts join outcomes using(a,i)
                            where a=? order by i desc limit 84''',(a,)))
    if not recent:
        return dict(scored=0,degraded=False)
    errors=[json.loads(l)[k]-json.loads(l)[BASE] for k,p,y,l in recent]
    return dict(scored=len(errors),excess=fmean(errors),degraded=len(errors)==84 and fmean(errors)>.02,
                false_up=sum(json.loads(p)[k]>.5 and not y for k,p,y,l in recent),
                false_down=sum(json.loads(p)[k]<=.5 and y for k,p,y,l in recent),
                brier={j:fmean(json.loads(l)[j] for k,p,y,l in recent) for j in json.loads(recent[0][3])})


def process(db,a,hist,cut):
    d={b.t//BAR:(b,b.t//BAR+1) for b in hist}
    start=max(d)+1
    late=0
    for i,seen,text in db.execute('select i,seen,bar from bars where a=?',(a,)):
        d[i]=(Bar(*json.loads(text)),(seen-DELAY+BAR-1)//BAR)
        late+=seen>(i+1)*BAR+DELAY
    live=settle(db,a,d,cut)
    rows=list(samples(d,cut))
    last=db.execute('select v,body from versions where a=? order by v desc limit 1',(a,)).fetchone()
    v,m=(last[0],json.loads(last[1])) if last else (0,None)
    due=12 if live['degraded'] else 42
    if not m or sum(i>m['last'] for i,x,y in rows)>=due:
        m=cycle(rows,live['degraded'])
        m.update(training_digest=hashlib.sha256(canonical(rows).encode()).hexdigest(),
                 reason='initial' if not v else 'deterioration' if due==12 else 'scheduled')
        v+=1
        db.execute('insert into versions values(?,?,?,?)',(a,v,clock(),canonical(m)))
    choice=BASE if live['degraded'] else m['selected']
    i=cut-1
    x=features(d,i)
    status='missing_or_late'
    if x and i>=start:
        probs=predict(m['models'],x)
        issued=clock()
        if cut*BAR+DELAY<=issued<(cut+1)*BAR:
            added=db.execute('insert or ignore into forecasts values(?,?,?,?,?,?)',
                             (a,i,v,issued,choice,canonical(probs))).rowcount
            status='issued' if added else 'already_issued'
        else:
            status='expired'
    return dict(version=v,eligible=len(rows),new_rows=sum(i>m['last'] for i,x,y in rows),
        live=live,choice=choice,challenger=m['challenger'],flags=m['flags'],forecast=status,
        latest_close=iso((max(d)+1)*BAR),late=late,gaps=sum(j not in d for j in range(start,cut)),
        pending=db.execute('select count(*) from forecasts where a=?',(a,)).fetchone()[0]-
                db.execute('select count(*) from outcomes where a=?',(a,)).fetchone()[0],
        test_brier={k:v['brier'] for k,v in m['folds'][-1]['test'].items()})


def main():
    import fcntl
    with (STATE/'lock').open('a+b') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for name,digest in json.loads((ROOT.parent/'manifest.json').read_text()).items():
            if hashlib.sha256((ROOT.parent/name).read_bytes()).hexdigest()!=digest:
                raise ValueError('Dependency changed '+name)
        now=clock()
        cut=(now-DELAY)//BAR
        histories=load()
        first=min(b[-1].t+BAR for b in histories.values())
        raw=acquire(first,now)
        with closing(sqlite3.connect(STATE/'research.sqlite')) as db:
            schema(db)
            with db:
                merge(db,raw)
                report={a:process(db,a,b,cut) for a,b in histories.items()}
                report.update(asof=iso(now),slot=iso(cut*BAR),production=False,
                   manifest_sha256=hashlib.sha256((ROOT.parent/'manifest.json').read_bytes()).hexdigest())
                db.execute('insert into runs values(?,?)',(now,canonical(report)))
        tmp=STATE/'status.tmp'
        tmp.write_text(json.dumps(report,indent=2))
        os.replace(tmp,STATE/'status.json')
        print(iso(now),[(a,report[a]['forecast']) for a in histories])
        if any(report[a]['latest_close']<iso(cut*BAR) for a in histories):
            raise RuntimeError('Stale candle feed')


if __name__=='__main__':
    main()
