"""Track B only. Import a bounded, read-only JEV range, then replay locally."""
import csv, io, json, os, subprocess, time, hashlib
from pathlib import Path
from contextlib import contextmanager
import holdout as h

OUT=h.ROOT/'validation_local'
FIRST=h.utc('2026-12-24')+h.BAR
LAST=h.END-h.DELAY-h.BAR
FIELDS='symbol,timeframe,open_time_ms,close_time_ms,open,high,low,close,volume,trade_count,observed_at_ms,snapshot_saved_at_ms,content_sha256,prospective'.split(',')
SQL=(f"SELECT {','.join(FIELDS)} FROM candle_observations WHERE open_time_ms BETWEEN "
     f"{FIRST} AND {LAST} AND timeframe='4h' AND symbol IN ('BTC','ETH') "
     "ORDER BY open_time_ms,symbol,observed_at_ms LIMIT 10001")


def fetch():
    exe=Path(os.environ['SystemRoot'])/'System32/OpenSSH/ssh.exe'
    cmd=[str(exe),'-T','-oBatchMode=yes','-oStrictHostKeyChecking=yes','-oConnectTimeout=10',
         '-oClearAllForwardings=yes','rajanai',
         'sqlite3 -batch -bail -readonly -csv -header /home/rajan/jev-lab/research/storage/jev_market.db']
    r=subprocess.run(cmd,input=('.timeout 3000\n'+SQL+';\n').encode(),capture_output=True,
                     timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors='replace')[:450])
    return r.stdout.decode('utf8')


def select(raw,now):
    reader=csv.DictReader(io.StringIO(raw))
    if reader.fieldnames!=FIELDS:
        raise ValueError('No data or changed schema')
    selected={}
    count=0
    for count,x in enumerate(reader,1):
        if count>10000 or None in x:
            raise ValueError('Unexpected export size or columns')
        t=int(x['open_time_ms'])
        key=(x['symbol'],t)
        seen=int(x['observed_at_ms'])
        if (not FIRST<=t<=LAST or seen>now or
                not t+h.BAR<=int(x['snapshot_saved_at_ms'])<=seen):
            raise ValueError('Invalid timestamp chain')
        old=selected.get(key)
        if old and seen==int(old['observed_at_ms']) and old!=x:
            raise ValueError('Ambiguous first version')
        if not old or int(old['observed_at_ms'])>seen:
            selected[key]=x
    if {a for a,t in selected}!=set(h.MODELS):
        raise ValueError('Incomplete asset feed')
    return selected,count-len(selected)


def reconcile(rows,prior):
    for key,x in prior.items():
        if rows.get(key)!=x:
            raise ValueError('First observation missing or changed '+str(key))


def atomic(path,data):
    temp=path.with_suffix('.tmp')
    with temp.open('wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp,path)


@contextmanager
def lock():
    import msvcrt
    with (OUT/'worker.lock').open('a+b') as f:
        f.seek(0)
        msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def run():
    for name,digest in json.loads((h.ROOT/'validation_lock.json').read_text()).items():
        if hashlib.sha256((h.ROOT/name).read_bytes().replace(b'\r\n',b'\n')).hexdigest()!=digest:
            raise ValueError('Validation dependency changed: '+name)
    raw=fetch()
    now=time.time_ns()//1000000
    rows,revisions=select(raw,now)
    archive=OUT/'first.csv'
    if archive.exists():
        reconcile(rows,select(archive.read_text(),now)[0])
    buf=io.StringIO()
    writer=csv.DictWriter(buf,fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows.values())
    source=buf.getvalue().encode()
    export=io.StringIO()
    w=csv.writer(export)
    w.writerow(FIELDS[:10]+['first_observed_ms'])
    w.writerows([x[k] for k in FIELDS[:11]] for x in rows.values())
    temp=OUT/'candidate.csv'
    atomic(temp,export.getvalue().encode())
    data=h.read(temp,now)
    expected=min(LAST,(now-h.DELAY)//h.BAR*h.BAR-h.BAR)
    health={}
    for a,d in data.items():
        health[a]=dict(count=len(d),last_close=h.iso(max(d)+h.BAR),
            latest_seen=h.iso(d[max(d)][1]),late=sum(seen>t+h.BAR+h.DELAY for t,(_,seen) in d.items()),
            gaps=sum(t not in d for t in range(FIRST,expected+1,h.BAR)),stale=max(d)<expected)
    report,matched=h.evaluate(data,now)
    atomic(archive,source)
    os.replace(temp,OUT/'first_observations.csv')
    report.update(health=health,revisions_ignored=revisions,asof=h.iso(now),
        model_sha256=h.sha(h.LOCK),source_sha256=h.sha(archive),
        input_sha256=h.sha(OUT/'first_observations.csv'),
        code={p:h.sha(h.ROOT/p) for p in ['holdout.py','holdout_protocol.json','pipeline.py']})
    if now>=h.END and not any(x['stale'] for x in health.values()):
        final=OUT/'final'
        final.mkdir(exist_ok=True)
        atomic(final/'matched.jsonl',''.join(h.canonical(x)+'\n' for x in matched).encode())
        atomic(final/'report.json',h.canonical(report).encode())
    return report


def main():
    OUT.mkdir(exist_ok=True)
    with lock():
        if (OUT/'final/report.json').exists():
            return
        try:
            report=run()
        except Exception as exc:
            report=dict(status='error',message=str(exc),asof=h.iso(time.time_ns()//1000000))
            raise
        finally:
            if 'report' in locals():
                value=h.canonical(report).encode()
                atomic(OUT/'status.json',value)
                with (OUT/'history.jsonl').open('ab') as f:
                    f.write(value+b'\n')
        if any(x['stale'] for x in report['health'].values()):
            raise RuntimeError('Stale feed')


if __name__=='__main__':
    main()
