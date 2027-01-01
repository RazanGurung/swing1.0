"""Use only contemporaneous supplemental marks in private settlement snapshots."""
from contextlib import closing
import sqlite3

def supplement(feed,home,now):
    path=home/'mark-recovery/state/marks.db'
    if not path.is_file():
        return 0
    if feed.execute('pragma database_list').fetchall()!=[(0,'main','')] or feed.in_transaction:
        raise RuntimeError('private snapshot required')
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
            rows=db.execute("""select c,t,mark,oracle,maximum from rescued where c in ('BTC','ETH')
              and t<=? and t>=? and t-requested between 0 and 5000 and mark>0 and mark<1e8
              and oracle>0 and oracle<1e8 and maximum between 1 and 100 order by t""",(now,now-30*86400000)).fetchall()
    except sqlite3.Error as e:
        print('Supplement unavailable:',e,flush=True)
        return 0
    adds=[]
    for row in rows:
        c,t=row[:2]
        left=feed.execute('select max(t) from marks where c=? and t<=?',(c,t)).fetchone()[0]
        right=feed.execute('select min(t) from marks where c=? and t>=?',(c,t)).fetchone()[0]
        if left and left<t and (right or now)-left>35000 and right!=t:
            adds.append(row)
    if adds:
        feed.execute('pragma query_only=off')
        try:
            with feed:
                feed.executemany('insert into marks(c,t,mark,oracle,maximum) values(?,?,?,?,?)',adds)
        finally:
            feed.execute('pragma query_only=on')
    return len(adds)
