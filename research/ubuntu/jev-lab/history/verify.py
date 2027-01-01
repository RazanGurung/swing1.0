"""Offline, read-only audit. Emits counts and content fingerprints, never candle copies."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import history as h
import sqlite3,hashlib,json,contextlib


def audit():
    path=h.STATE/'history.sqlite'
    with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=8)) as db:
        db.execute('pragma query_only=on')
        db.execute('begin')
        if db.execute('pragma quick_check').fetchone()!=('ok',):
            raise ValueError('SQLite integrity check failed')
        name,saved=h.active(db)
        pin=h.STATE/name
        hot={}
        for stamp,k,rows in h.read(pin):
            if stamp!=saved:
                raise ValueError('Checkpoint changed')
            hot[k]=rows
        clock=h.now()
        series={}
        for k in h.KEYS:
            rows=hot.pop(k,{})
            s=h.step(k)
            live=list(db.execute('select first,last from hot where k=? order by first',(k,)))
            if list(h.ranges(rows,s))!=live:
                raise ValueError('Checkpoint index mismatch '+k)
            digest=hashlib.sha256()
            zero=0
            count=0
            recovered=0
            from heapq import merge
            cur=db.execute('select t,row,source from cold where k=? order by t',(k,))
            archive=((t,json.loads(raw),src) for t,raw,src in cur)
            present=((t,rows[t],'snapshot') for t in sorted(rows))
            prev=-1
            for t,r,source in merge(archive,present,key=lambda v:v[0]):
                h.validate(r,s)
                if t<=prev or t!=r[0] or r[1]>=clock:
                    raise ValueError('Order, duplicate or boundary error '+k)
                prev=t
                digest.update((h.encode(r)+'\n').encode())
                zero+=float(r[6])==0
                recovered+=source=='recovered'
                count+=1
            cov,_=h.coverage(db,k,clock)
            if count!=cov['total']:
                raise ValueError('Row accounting mismatch '+k)
            series[k]=dict(**cov,zero_volume=zero,recovered=recovered,sha256=digest.hexdigest())
        def total(field):
            return sum(c.get(field,0) for c in series.values())
        if total('cold')!=db.execute('select count(*) from cold').fetchone()[0]:
            raise ValueError('Unmapped rows')
        return dict(checked=h.utc(clock),snapshot=h.utc(saved),live_link_matches=pin.samefile(h.RUNTIME),
                    total=total('total'),snapshot_rows=total('hot'),archive_rows=total('cold'),
                    duplicates=0,series=series)


if __name__=='__main__':
    print(json.dumps(audit(),indent=2))
