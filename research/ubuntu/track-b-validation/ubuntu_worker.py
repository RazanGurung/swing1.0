"""Server adapter. Keep the frozen Windows worker and score code byte-identical."""
import csv, fcntl, io, sqlite3, sys
from contextlib import contextmanager, closing
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import pipeline as p

DB=Path('/home/rajan/jev-lab/research/storage/jev_market.db')


def local_fetch():
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=.1)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA temp_store=MEMORY')
        cur=db.execute(p.SQL)
        buf=io.StringIO()
        w=csv.writer(buf)
        w.writerow([x[0] for x in cur.description])
        w.writerows(cur)
        return buf.getvalue()


@contextmanager
def exclusive():
    with (p.OUT/'worker.lock').open('a+b') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


if __name__=='__main__':
    # Fail closed if started outside the filesystem sandbox.
    try:
        with (ROOT/'ubuntu_worker.py').open('r+b'):
            raise RuntimeError('Code directory must be read-only')
    except PermissionError:
        pass
    try:
        with (DB.parents[2]/'verification/window.json').open('rb'):
            raise RuntimeError('Track A visibility is prohibited')
    except PermissionError:
        pass
    p.fetch=local_fetch
    p.lock=exclusive
    p.main()
    print((p.OUT/'status.json').read_text()[:220])
