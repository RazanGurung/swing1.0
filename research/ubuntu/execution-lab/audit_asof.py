import sys,sqlite3,time,json,collections
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parent))
import engine as E
h=Path.home()
def copy(p):
    db=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True,timeout=.2)
    snap=sqlite3.connect(':memory:')
    snap.row_factory=sqlite3.Row
    db.backup(snap)
    db.close()
    snap.execute("pragma query_only=on")
    return snap
eng=E.Engine.__new__(E.Engine)
eng.paths=E.C.Paths(h/'execution-lab',h)
eng.proto,_=E.C.load_protocol()
eng.db=copy(eng.paths.db)
eng.regime=SimpleNamespace(available=False)
fc=E.central_adapter.CentralSource(eng.paths).read(0)['forecasts']
mech=E.mechanics.load(eng.paths.central_code,eng.proto['mechanics_sha256'])
feed=copy(eng.paths.paper_feed_db)
books=sqlite3.connect(eng.paths.books_db.resolve().as_uri()+'?mode=ro',uri=True,timeout=.3)
market=E.MarketData(feed,books,mech)
rows=[]
def record(pid,o,dec,res,now):
    rows.append(dict(policy=pid,asset=o['asset'],start=o['start_ms'],original_simulated_ms=now,original_provenance=dec['provenance'],status=res['status'],flags=res['flags'],pnl=res.get('net_pnl_usd'),entry=res.get('entry_px'),exit=res.get('exit_px'),approximate=res.get('approximate'),evidence='RETROSPECTIVE_REPLAY_ONLY'))
eng._store_sim=record
for row in eng.db.execute("select o.*,s.policy_id,s.simulated_ms from simulations s join opportunities o using(asset,start_ms) where s.status='UNRESOLVED' and s.flags like '%ENTRY_QUOTE_UNAVAILABLE%' order by s.asset,s.start_ms,s.policy_id limit 100"):
    n=len(rows)
    eng._simulate_one(market,dict(policy_id=row['policy_id']),dict(row),fc,row['simulated_ms'])
    assert len(rows)==n+1
print(len(rows),collections.Counter((r['status'],r['approximate']) for r in rows))
out=h/'execution-lab/reports'/('book-audit-'+str(time.time_ns())+'.json')
with out.open('x') as f:json.dump(dict(eligible_for_promotion=False,records=rows),f)
print(out)
