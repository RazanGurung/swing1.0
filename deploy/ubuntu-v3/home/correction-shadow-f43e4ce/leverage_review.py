import sys,sqlite3,json,time
from types import SimpleNamespace
from pathlib import Path
base=Path.cwd()
lab=base/'src'/'leverage-lab'
sys.path.insert(0,str(lab))
import database as D,portfolios as PF
p=(base/'sandbox/leverage-lab/state/leverage.db').resolve()
def sig():
 st=p.stat()
 assert st.st_size<128*1024*1024
 for ext in ('-journal','-wal'):
  j=Path(str(p)+ext)
  assert not j.exists() or j.stat().st_size==0
 return st.st_ino,st.st_size,st.st_ctime_ns
s=sig()
db=sqlite3.connect(':memory:',isolation_level=None)
db.row_factory=sqlite3.Row
source=sqlite3.connect(p.as_uri()+'?immutable=1&mode=ro',uri=True)
source.backup(db);source.close()
assert s==sig()
now=int(time.time()*1000)
D.migrate(db,now);D.migrate(db,now)
eng=SimpleNamespace(proto=json.loads((lab/'protocols/protocol_v1.json').read_text()),db=db)
n=PF.reconsider(eng,now)
assert PF.reconsider(eng,now)==0
assert not db.execute('select 1 from leverage_learning_supplements s join leverage_scenario_results r using(scenario_id) where s.known_ms<r.settled_ms').fetchone()
print('in-memory supplements',n,'usable events',len(list(PF.learning_events(db))))
events=list(PF.learning_events(db))
count=db.execute('select count(*) from leverage_learning_examples').fetchone()[0]
print(json.dumps(dict(recorded=count,usable=len(set(e['oid'] for e in events)),supplements=n,source=s)))
