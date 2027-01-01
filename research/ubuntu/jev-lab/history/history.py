"""BTC/ETH perpetual history over JEV's v2 compressed snapshots. Python standard library."""
import contextlib, gzip, json, math, os, sqlite3, sys, time, urllib.request
from pathlib import Path
from datetime import datetime, timezone

BASE=Path(__file__).resolve().parent
STATE=BASE/'state'
RUNTIME=BASE.parent/'runtime'/'candle-snapshot.json.gz'
FIELDS=('t','T','o','h','l','c','v','n')
STEPS={k:v*60000 for k,v in zip(
    ('1m','5m','15m','30m','1h','2h','4h','8h','1d','1w','1M'),
    (1,5,15,30,60,120,240,480,1440,10080,43200))}
KEYS=[a+':'+k for a in ('BTC','ETH') for k in STEPS]
GRACE=3600000
def now():
    return time.time_ns()//1000000
def utc(t):
    return datetime.fromtimestamp(t/1000,timezone.utc).isoformat()
def encode(x):
    return json.dumps(x,separators=(',',':'),allow_nan=False)
def step(key):
    return STEPS[key.split(':')[1]]


def validate(r,s):
    t,end,o,h,l,c,v,n=r
    if any(type(z)!=int for z in (t,end,n)) or t<0 or t%s or end!=t+s-1 or n<0:
        raise ValueError('Invalid candle boundary or count')
    o,h,l,c,v=map(float,(o,h,l,c,v))
    if not all(map(math.isfinite,(o,h,l,c,v))) or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:
        raise ValueError('Invalid candle values')


def read(path,only=None):
    with gzip.open(path,'rb') as f:
        header=json.loads(next(f))
        saved=header['savedAtMs']
        if header['version']!=2 or type(saved)!=int or saved>now()+30000:
            raise ValueError('Invalid snapshot header')
        seen=set()
        for line in f:
            if b'"BTC"' not in line and b'"ETH"' not in line:
                continue
            x=json.loads(line)
            k=x['coin']+':'+x['interval']
            if k not in KEYS or only and k!=only:
                continue
            if k in seen:
                raise ValueError('Duplicate series '+k)
            seen.add(k)
            rows={}
            for r in zip(*(x[f] for f in FIELDS),strict=True):
                validate(r,step(k))
                if r[1]>=saved:
                    continue
                if r[0] in rows:
                    raise ValueError('Duplicate timestamp '+k)
                rows[r[0]]=r
            yield saved,k,rows
        if not seen and not only:
            raise ValueError('No target series')


def schema(db):
    db.executescript("""
    PRAGMA synchronous=FULL;
    PRAGMA temp_store=MEMORY;
    CREATE TABLE IF NOT EXISTS cold(k TEXT,t INTEGER,row TEXT NOT NULL,source TEXT,seen INTEGER,
        PRIMARY KEY(k,t)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS hot(k TEXT,first INTEGER,last INTEGER,PRIMARY KEY(k,first)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS active(id INTEGER PRIMARY KEY CHECK(id=1),name TEXT,saved INTEGER);
    CREATE TABLE IF NOT EXISTS imports(file TEXT PRIMARY KEY,added INTEGER);
    CREATE TABLE IF NOT EXISTS repairs(at INTEGER,k TEXT,first INTEGER,last INTEGER,n INTEGER,result TEXT);
    CREATE TABLE IF NOT EXISTS attempts(k TEXT,first INTEGER,retry INTEGER,PRIMARY KEY(k,first));
    CREATE TABLE IF NOT EXISTS cycles(at INTEGER,name TEXT,archived INTEGER,rejoined INTEGER);
    """)


def ranges(timestamps,s,ordered=False):
    start=last=None
    for t in timestamps if ordered else sorted(timestamps):
        if last is not None and t!=last+s:
            yield start,last
            start=None
        if start is None:
            start=t
        last=t
    if start is not None:
        yield start,last


def syncdir(folder):
    fd=os.open(folder,os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def pin(path):
    st=path.stat()
    dest=STATE/f'pin-{st.st_dev}-{st.st_ino}.gz'
    if not dest.exists():
        os.link(path,dest)
    if not os.path.samestat(st,dest.stat()):
        raise RuntimeError('Snapshot rotated during pin, retry')
    with dest.open('rb') as f:
        os.fsync(f.fileno())
    syncdir(STATE)
    return dest


def archive(db,path,hot,tag):
    changes=db.total_changes
    for saved,k,rows in read(path):
        current=hot.get(k,{})
        db.executemany('insert or ignore into cold values(?,?,?,?,?)',
             ((k,t,encode(r),tag,saved) for t,r in rows.items() if t not in current))
    return db.total_changes-changes


def active(db):
    return db.execute('select name,saved from active where id=1').fetchone()


def reconcile(db,path,seeds=()):
    old=active(db)
    current=pin(path)
    other=[f for f in STATE.glob('pin-*-*.gz') if f!=current and (not old or f.name!=old[0])]
    if old and old[0]==current.name and not seeds and not other:
        return False
    hot={}
    try:
        for saved,k,rows in read(current):
            hot[k]=rows
    except (ValueError,KeyError,TypeError,EOFError,gzip.BadGzipFile):
        # A broken replacement must not become an input to the next rotation.
        if not old or current.name!=old[0]:
            current.rename(STATE/('rejected-'+current.name))
            syncdir(STATE)
        raise
    if old and saved<old[1]:
        raise ValueError('Snapshot moved backwards')
    with db:
        added=0
        if old and old[0]!=current.name:
            added+=archive(db,STATE/old[0],hot,'evicted')
        for pending in other:
            added+=archive(db,pending,hot,'interrupted_checkpoint')
        for seed in seeds:
            if db.execute('select 1 from imports where file=?',(str(seed),)).fetchone():
                continue
            n=archive(db,seed,hot,'existing_backup')
            added+=n
            db.execute('insert into imports values(?,?)',(str(seed),n))
        db.execute('delete from hot')
        removed=0
        for k,rows in hot.items():
            for lo,hi in ranges(rows,step(k)):
                removed+=db.execute('delete from cold where k=? and t between ? and ?',(k,lo,hi)).rowcount
                db.execute('insert into hot values(?,?,?)',(k,lo,hi))
        db.execute('insert or replace into active values(1,?,?)',(current.name,saved))
        db.execute('insert into cycles values(?,?,?,?)',(now(),current.name,added,removed))
    if old and old[0]!=current.name:
        discard(old[0])
    for f in other:
        discard(f.name)
    return True


def discard(name):
    import re
    if not re.fullmatch(r'pin-[0-9]+-[0-9]+\.gz',name):
        raise ValueError('Unexpected pin name')
    (STATE/name).unlink(missing_ok=True)
    syncdir(STATE)



# Hyperliquid's historic calendar OHLC bars straddle a skipped 30-day grid
# point. June-Aug 2021 verified against 92 UTC daily candles per market.
# Preserve raw times. Fail closed on revisions, holes or different assets.
MONTH_GRID_SKIP=1625184000000
MONTH_ANCHORS=(1620000000000,1622592000000,1627776000000)

# The verified OHLC reference is production market data and is NOT in source control. It is supplied at deployment as a private JSON file
#   {"prices": {"<COIN>:1M": [[o,h,l,c], [o,h,l,c], [o,h,l,c]], ...}}      one row per anchor in MONTH_ANCHORS, for each market it covers
# found at $JEV_CALENDAR_REFERENCE, else `calendar_reference.json` beside this module. Anything missing or malformed makes the WHOLE reference unavailable (no partial use), the exception
# then cannot activate, and `coverage` says so explicitly. An unavailable reference never changes how candles are counted.
CALENDAR_REFERENCE_ENV='JEV_CALENDAR_REFERENCE'
CALENDAR_REFERENCE_FILE=Path(__file__).with_name('calendar_reference.json')

def load_calendar_reference(path=None):
    p=Path(path or os.environ.get(CALENDAR_REFERENCE_ENV) or CALENDAR_REFERENCE_FILE)
    if not p.is_file():
        return dict(status='UNAVAILABLE',reason='no calendar reference file is present',prices={})
    try:
        raw=json.loads(p.read_text(encoding='utf-8'))['prices']
        if not isinstance(raw,dict) or not raw:
            raise ValueError('no markets')
        out={}
        for k,rows in raw.items():
            if not isinstance(k,str) or k.count(':')!=1 or k.split(':')[1] not in STEPS:
                raise ValueError('bad market key')
            if not isinstance(rows,list) or len(rows)!=len(MONTH_ANCHORS):
                raise ValueError('one row per anchor is required')
            fixed=[]
            for r in rows:
                if not isinstance(r,list) or len(r)!=4:
                    raise ValueError('four prices per anchor are required')
                r=tuple(float(x) for x in r)
                if not all(math.isfinite(x) and x>0 for x in r):
                    raise ValueError('prices must be finite and positive')
                fixed.append(r)
            out[k]=tuple(fixed)
        return dict(status='AVAILABLE',reason=None,prices=out,markets=sorted(out))
    except (OSError,ValueError,KeyError,TypeError) as e:
        return dict(status='UNAVAILABLE',reason='the calendar reference is unreadable or invalid: '+type(e).__name__,prices={})

CALENDAR_REFERENCE=load_calendar_reference()
MONTH_PRICES=dict(CALENDAR_REFERENCE['prices'])

def calendar_reference_status():
    """What a caller can say about the reference without seeing it: available or not, why not, and which markets it covers."""
    return dict(status=CALENDAR_REFERENCE['status'],reason=CALENDAR_REFERENCE['reason'],markets=CALENDAR_REFERENCE.get('markets',[]))

def verified_calendar(k,rows):
    return k in MONTH_PRICES and all(
        t in rows and tuple(map(float,rows[t][2:6]))==prices
        for t,prices in zip(MONTH_ANCHORS,MONTH_PRICES[k]))

def calendar_evidence(db,k):
    if not active(db):
        return False
    name,saved=active(db)
    rows={t:json.loads(r) for t,r in db.execute(
        'select t,row from cold where k=? and t between ? and ?',
        (k,MONTH_ANCHORS[0],MONTH_ANCHORS[-1]))}
    rows.update(monthly_snapshot(STATE/name,saved).get(k,{}))
    return verified_calendar(k,rows)

from functools import lru_cache
@lru_cache(maxsize=1)
def monthly_snapshot(path,saved):
    return {key:rows for at,key,rows in read(path) if key in MONTH_PRICES and at==saved}

def coverage(db,k,clock):
    s=step(k)
    live=list(db.execute('select first,last from hot where k=?',(k,)))
    history=ranges((x[0] for x in db.execute('select t from cold where k=? order by t',(k,))),s,True)
    parts=sorted([*live,*history])
    if not parts:
        return dict(status='no_history',total=0),[]
    n=sum((b-a)//s+1 for a,b in parts)
    hot=sum((b-a)//s+1 for a,b in live)
    end=parts[0][0]-s
    gaps=[]
    for a,b in parts:
        if a<=end:
            raise ValueError('Overlapping hot and cold data')
        if a>end+s:
            gaps.append((end+s,a-s))
        end=b
    closed=clock//s*s-s
    if closed>end:
        gaps.append((end+s,closed))
    notes={}
    skip=(MONTH_GRID_SKIP,MONTH_GRID_SKIP)
    if k in MONTH_PRICES and skip in gaps and calendar_evidence(db,k):
        gaps.remove(skip)
        notes=dict(grid_skip_ms=MONTH_GRID_SKIP,
            verified_calendar_months=['2021-06','2021-07','2021-08'],
            source_open_ms=list(MONTH_ANCHORS),raw_grid_missing=1,
            note='Calendar OHLC verified from daily bars. Raw timestamps are not calendar boundaries.')
    extra={}
    if skip in gaps and not notes:
        extra=dict(calendar_reference='UNAVAILABLE' if not MONTH_PRICES else 'NOT_VERIFIED_FOR_THIS_MARKET')   # said explicitly; the gap is still counted as a gap
    limit=(clock-GRACE)//s*s-s
    recent=(clock//s-4999)*s
    missing=sum((b-a)//s+1 for a,b in gaps)
    old=sum(max(0,(min(b,recent-s)-a)//s+1) for a,b in gaps)
    due=[(max(a,recent),min(b,limit)) for a,b in gaps if max(a,recent)<=min(b,limit)]
    return dict(total=n,hot=hot,cold=n-hot,start=utc(parts[0][0]),through=utc(end+s),
        due=sum((b-a)//s+1 for a,b in due),within_grace=sum(max(0,(b-max(a,limit+s))//s+1) for a,b in gaps),
        missing=missing,beyond_window=old,open_ranges=len(gaps),
        status='gap' if missing else ('source_grid_discontinuity' if notes else 'complete'),first_gaps=gaps[:8],**notes,**extra),due


def download(k,lo,hi):
    coin,interval=k.split(':')
    req=dict(type='candleSnapshot',req=dict(coin=coin,interval=interval,startTime=lo,endTime=hi+step(k)-1))
    request=urllib.request.Request('https://api.hyperliquid.xyz/info',encode(req).encode(),
                                   {'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=10) as f:
        body=f.read(1500000)
    if len(body)>=1500000:
        raise ValueError('Response too large')
    return json.loads(body)


def repair(db,k,lo,hi,fetch=download):
    s=step(k)
    if lo>hi or lo%s or hi%s or hi-lo>=500*s or hi+s>now()-GRACE:
        raise ValueError('Unsafe repair range')
    if db.execute('select 1 from hot where k=? and first<=? and last>=?',(k,hi,lo)).fetchone() or db.execute(
        'select 1 from cold where k=? and t between ? and ?',(k,lo,hi)).fetchone():
        raise ValueError('Refusing overlapping request')
    data=fetch(k,lo,hi)
    if not isinstance(data,list):
        raise ValueError('Expected an array')
    seen=now()
    batch={}
    for x in data:
        if x['s']+':'+x['i']!=k:
            raise ValueError('Wrong market')
        if not lo<=x['t']<=hi:
            continue
        row=tuple(x[f] for f in FIELDS)
        validate(row,s)
        if row[0] in batch and batch[row[0]]!=row:
            raise ValueError('Conflicting response')
        batch[row[0]]=row
    with db:
        db.executemany('insert into cold values(?,?,?,?,?)',
                       ((k,t,encode(r),'recovered',seen) for t,r in batch.items()))
    return len(batch)


def recover(db,path,clock,fetch=download):
    choices=[]
    for k in KEYS:
        s=step(k)
        for a,b in coverage(db,k,clock)[1]:
            row=db.execute('select retry from attempts where k=? and first=?',(k,a)).fetchone()
            if not row or row[0]<=clock:
                choices.append((a+5000*s,k,a,min(b,a+499*s)))
    for _,k,a,b in sorted(choices)[:4]:
        if not path.samefile(STATE/active(db)[0]):
            break
        n=0
        try:
            n=repair(db,k,a,b,fetch)
            result='complete' if n==(b-a)//step(k)+1 else 'partial' if n else 'empty'
        except (ValueError,KeyError,TypeError,OSError) as exc:
            result='error '+str(exc)[:150]
        with db:
            db.execute('insert into repairs values(?,?,?,?,?,?)',(now(),k,a,b,n,result))
            db.execute('delete from attempts where k=? and first=?',(k,a))
            if result!='complete':
                wait=86400000 if k=='BTC:1M' or k=='ETH:1M' else 3600000 if result=='empty' else 600000
                db.execute('insert into attempts values(?,?,?)',(k,a,now()+wait))
        if result.startswith('error'):
            break
        if fetch is download:
            time.sleep(1)


def report(db):
    clock=now()
    name,saved=active(db)
    return dict(at=utc(clock),snapshot=utc(saved),pin=name,stale=clock-saved>4200000,
        rejected_snapshots=len(list(STATE.glob('rejected-pin-*'))),
        series={k:coverage(db,k,clock)[0] for k in KEYS},
        repairs=list(db.execute('select * from repairs order by rowid desc limit 10')))


def stream(db,k,lo,hi):
    if k not in KEYS:
        raise ValueError('Unknown market')
    db.execute('begin')
    try:
        name,saved=active(db)
        live={}
        for _,_,rows in read(STATE/name,k):
            live=rows
        import heapq
        archive=((t,json.loads(r),tag,seen) for t,r,tag,seen in db.execute(
            'select t,row,source,seen from cold where k=? and t between ? and ? order by t',(k,lo,hi)))
        snap=((t,live[t],'snapshot',saved) for t in sorted(live) if lo<=t<=hi)
        for t,r,source,seen in heapq.merge(archive,snap,key=lambda x:x[0]):
            yield dict(zip(FIELDS,r),market=k,source=source,source_snapshot_or_recovery_ms=seen,prospective=False)
    finally:
        db.rollback()


def publish(obj):
    tmp=STATE/'status.tmp'
    with tmp.open('w') as f:
        json.dump(obj,f,indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,STATE/'status.json')
    syncdir(STATE)


def main():
    import fcntl
    path=STATE/'history.sqlite'
    if sys.argv[1:2]==['read']:
        with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            for row in stream(db,sys.argv[2],int(sys.argv[3]),int(sys.argv[4])):
                print(encode(row))
        return
    if sys.argv[1:] not in ([],['seed']):
        raise ValueError('Expected seed or read MARKET FROM_MS THROUGH_MS')
    with (STATE/'lock').open('a+b') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with contextlib.closing(sqlite3.connect(path,timeout=8)) as db:
            schema(db)
            seeds=[]
            if sys.argv[1:]==['seed']:
                seeds=list((BASE.parent/'backups').glob('pre-e6e397a-*/*candle-snapshot*.gz'))
                seeds.append(BASE.parent/'jev/data/candle-snapshot.json.gz')
                seeds.sort(key=lambda p:p.stat().st_mtime_ns,reverse=True)
            reconcile(db,RUNTIME,seeds)
            if not seeds:
                recover(db,RUNTIME,now())
            publish(report(db))


if __name__=='__main__':
    try:
        main()
    except Exception as e:
        if sys.argv[1:2]!=['read'] and not isinstance(e,BlockingIOError):
            publish(dict(at=utc(now()),error=str(e)[:300]))
        raise
