"""Read-only consumers of JEV. All fills are isolated counterfactuals, never live evidence."""
import sys,sqlite3,json,math,os,time,fcntl,zlib,hashlib,dataclasses
from pathlib import Path
from contextlib import closing
root=Path(__file__).resolve().parent
state=root/'state'
home=root.parent
lev=home/'leverage-lab/releases/0.1.0-85f48836d4fc-feed1-marks1-books1'
exe=home/'execution-lab/releases/0.1.0-708a963d74a5-books1'
os.environ['LEVERAGE_EXECUTION_LAB']=str(exe)
sys.path.insert(0,str(lev))
import simlib,settlement
sim=simlib.Sim(home,home/'central-lab')
from simulation import liquidity
from supplemental_marks import supplement
def now():return time.time_ns()//1000000
def encode(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(x):return hashlib.sha256(x).hexdigest()

def safe_read(path,sql,args,as_dict=False):
 def fetch(uri):
  with closing(sqlite3.connect(uri,uri=True,timeout=.15)) as db:
   db.execute('pragma query_only=on')
   if as_dict:db.row_factory=sqlite3.Row
   return [dict(r) for r in db.execute(sql,args)] if as_dict else db.execute(sql,args).fetchall()
 uri=path.as_uri()+'?mode=ro'
 try:return fetch(uri)
 except sqlite3.OperationalError as err:
  if 'readonly' not in str(err) and 'unable to open' not in str(err):raise
 def clean():
  st=path.stat()
  sides=[]
  for suffix in ('-wal','-journal'):
   try:w=Path(str(path)+suffix).stat()
   except FileNotFoundError:
    sides.append(None);continue
   if w.st_size:raise sqlite3.OperationalError('busy journal; defer')
   sides.append((w.st_ino,w.st_ctime_ns))
  return st.st_ino,st.st_size,st.st_ctime_ns,sides
 before=clean()
 result=fetch(uri+'&immutable=1')
 if before!=clean():raise sqlite3.OperationalError('source changed; defer')
 return result
def query(name,sql,args=()):return safe_read(home/name,sql,args)
class Depth(sim.market_mod.AsOfMarket):
 def __init__(self,feed,books,entry):
  super().__init__(feed,books,sim.mech)
  self.entry=entry
 def quote(self,a,t):
  if t!=self.entry:return super().quote(a,t)
  row=self._observed(a,t)
  if not row:return None
  ts,seen,b,ask,blob=row
  b,ask=float(b),float(ask)
  if not (t-90000<=ts<=seen<=t and seen-ts<=15000 and 0<b<ask<=b*1.002):return None
  levels=json.loads(zlib.decompress(blob,-15))
  if len(levels)!=2:return None
  for side,p,sign in zip(levels,[b,ask],[-1,1]):
   if not side or float(side[0]['px'])!=p:return None
   prev=None
   for z in side:
    px,sz=float(z['px']),float(z['sz'])
    if not (0<px<math.inf and 0<sz<math.inf and (prev is None or sign*(px-prev)>0)):return None
    prev=px
  return dict(source=ts,seen=seen,bid=b,ask=ask,capacity=0)
 def execute(self,a,n,taking_side,qty,min_source,min_fraction=.5):
  if n!=self.entry:return super().execute(a,n,taking_side,qty,min_source,min_fraction)
  q=self.quote(a,n)
  if not q or q['source']<min_source:return None
  book=self._depth(a,n)
  side=taking_side
  top=q['ask'] if side==1 else q['bid']
  limit=qty*top
  def fill(x):return liquidity.take(book,side,x,self.mech['slippage'],.999999999)
  f=fill(qty)
  if not f or f['partial']:return None
  if f['qty']*f['px']>limit:
   lo,hi=0.,qty
   for _ in range(45):
    x=(lo+hi)/2
    g=fill(x)
    if g and g['qty']*g['px']<=limit:lo=x
    else:hi=x
   f=fill(lo)
  if not f or f['partial'] or f['qty']*f['px']>limit+1e-8:return None
  f.update(mid=(q['bid']+q['ask'])/2,source=q['source'],spread=q['ask']-q['bid'])
  return f
def snapshot(c,t,end):
 d=sqlite3.connect(':memory:')
 d.executescript('create table books(coin,bucket,t,seen,bid,ask,depth,primary key(coin,bucket));create table marks(c,t,mark,oracle,maximum,primary key(c,t));create table rates(c,h,source,seen,rate,primary key(c,h));')
 for lo in range(t-120000,end,1800000):
  r=query('market-archive/state/events.db','select coin,bucket,t,seen,bid,ask,depth from books where coin=? and bucket between ? and ?', (c,lo//5000,(min(lo+1800000,end+1)-1)//5000))
  d.executemany('insert into books values(?,?,?,?,?,?,?)',r)
 for tb,cols,col in [('marks','c,t,mark,oracle,maximum','t'),('rates','c,h,source,seen,rate','h')]:
  r=query('paper-feed/state/feed.db',f'select {cols} from {tb} where c=? and {col} between ? and ?',(c,t-120000,end))
  d.executemany('insert into '+tb+' values(?,?,?,?,?)',r)
 d.commit()
 supplement(d,home,end)
 d.execute('pragma query_only=on')
 return d
def setup():
 d=sqlite3.connect(state/'shadow.sqlite')
 d.executescript("""
 create table if not exists results(
 scenario_id text primary key,asset text,target integer,cohort text,
 side integer,leverage integer check(leverage between 1 and 20),reserved real,used real check(used<=reserved+0.00000001),
 baseline text,status text,quality text,net real,flags text,details text,recorded integer,
 prospective integer default 0 check(prospective=0));
 create trigger if not exists frozen before update on results begin select raise(abort,'immutable');end;
 create trigger if not exists keep before delete on results begin select raise(abort,'immutable');end;
 create table if not exists checks(asset text,target integer,reason text,at integer,primary key(asset,target));
 create table if not exists runs(start integer primary key,finished integer,added integer,blocked integer,version text);
 """)
 return d
fixed={('ETH',1798358400000):366,('BTC',1798372800000):368}
def main():
 start=now();stop=time.monotonic()+235
 lock=open(state/'run.lock','a')
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 db=setup();added=blocked=0
 ledger='leverage-lab/state/leverage.db'
 groups=query(ledger,"select asset,target_ms,horizon_ms,opportunity_id,entry_plan,exit_policy from leverage_opportunities where target_ms>=1798358400000 and horizon_ms+300000<=? order by target_ms,asset",(start,))
 groups.sort(key=lambda r:(r[:2] not in fixed,r[1]))
 for c,t,h,oid,plan,policy in groups:
  if time.monotonic()>stop or added>=800:break
  if db.execute('select 1 from checks where asset=? and target=?',(c,t)).fetchone():continue
  assert c in ('BTC','ETH') and t<h<=t+28800000
  tr=json.loads(plan)['tranches']
  if len(tr)!=1 or tr[0]['fraction']!=1 or tr[0]['t_ms']!=t:continue
  rows=query(ledger,'select scenario_id,spec from leverage_scenario_specs where opportunity_id=? and feasible=1 order by scenario_id',(oid,))
  if not rows:continue
  if (c,t) in fixed:assert len(rows)==fixed[c,t]
  with closing(snapshot(c,t,h+300000)) as d:
   current=sim.market(d,d)
   raw=Depth(d,d,t)
   m=simlib.CachedMarket(raw)
   q=m.quote(c,t)
   if not q:
    blocked+=1;continue
   if current.quote(c,t):
    assert (c,t) not in fixed
    with db:db.execute("insert into checks values(?,?,?,?)",(c,t,'BASELINE_ACCEPTS',now()))
    continue
   book=m._depth(c,t)
   top=[p[0][0]*p[0][1] for p in book]
   assert min(top)<600
   fingerprint=digest(raw._observed(c,t)[4])
   complete=True
   for sid,body in rows:
    if time.monotonic()>stop or added>=800:
     complete=False;break
    if db.execute('select 1 from results where scenario_id=?',(sid,)).fetchone():continue
    spec=sim.spec(**json.loads(body))
    assert spec.asset==c and spec.entry_ms==t and spec.opportunity_id==sid and spec.parent_decision_id==oid
    if q['source']<spec.decision_ms:
     blocked+=1;complete=False;continue
    def settle(market):return sim.settlement.simulate(spec,market,tr,sim.rule(json.loads(policy)),h,h+300000,provenance='HISTORICAL_RECONSTRUCTION')
    base=settle(current)
    assert 'ENTRY_QUOTE_UNAVAILABLE' in base.flags
    r=settle(m)
    status,quality,net,flags=settlement.classify(r,spec.margin_usd)
    if status not in ('SETTLED','LIQUIDATED','NOT_FILLED') or net is None:
     blocked+=1;complete=False;continue
    used=0
    if r.entry_px:
     entry=next(x for x in r.timeline if x['event']=='ENTRY_FILL')
     assert entry['basis']=='BOOK_DEPTH'
     used=entry['qty']*entry['px']/spec.leverage
     assert 0<used<=spec.margin_usd+1e-8
    if 'PATH_COVERAGE_GAP' in flags:assert quality!='CONFIRMED_SIMULATION'
    details=encode(dict(result=r.to_dict(),book_hash=fingerprint,source=q['source'],seen=q['seen'],top_usd=top,spec_hash=digest(body.encode()),baseline_flags=base.flags))
    db.execute('insert into results values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)',(sid,c,t,'RECOVERY' if (c,t) in fixed else 'SHADOW',spec.side,spec.leverage,spec.margin_usd,used,base.status,status,quality,net,encode(flags),details,now()))
    added+=1
    
   if complete:db.execute('insert into checks values(?,?,?,?)',(c,t,'DEPTH_TESTED',now()))
   print(c,t,added,blocked,flush=True)
 with db:db.execute('insert into runs values(?,?,?,?,?)',(start,now(),added,blocked,digest(Path(__file__).read_bytes())))
 print('DONE',added,blocked,flush=True)
if __name__=='__main__':main()

