"""Read-only historical research bridge. Rebuild isolated model statistics on each tick."""
import sys,json,sqlite3,time,math,hashlib,fcntl,os,collections,copy
from pathlib import Path
from types import SimpleNamespace
from contextlib import closing
root=Path(__file__).resolve().parent
state=root/'state'
home=root.parent
dep=home/'depth-paper-v1'
L=home/'leverage-lab/releases/0.1.0-85f48836d4fc-feed1-marks1-books1'
D=home/'decision-evaluation/releases/0.1.0-e6d0820d1057-diag2'
PREVIOUS='d206d3126025188424caaa6a387c536386316323b0088411dd9dbd3fb558985b'
P='928f761bcec0d77368068d7dcddb728a043489742347ddb51459fc2420f53e2d'
lv=home/'leverage-lab/state/leverage.db'
de=home/'decision-evaluation/state/evaluation.db'
src=dep/'state/shadow.sqlite'
now=time.time_ns()//1000000
def sha(b):return hashlib.sha256(b).hexdigest()
def dump(v):return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False)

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
def read(p,q,args=()):return safe_read(p,q,args,True)
def require(value,msg):
 if not value:raise ValueError(msg)
def gate(r,s,o):
 require(r['quality']=='CONFIRMED_SIMULATION' and r['status']=='SETTLED' and r['baseline']=='UNRESOLVED' and not r['prospective'],'quality')
 d=json.loads(r['details']);x=d['result'];t=r['target']
 require(d['baseline_flags']==['ENTRY_QUOTE_UNAVAILABLE'] and not json.loads(r['flags']) and x['flags']==[] and x['approximate'] is False and x['liquidated'] is False and x['status']=='SETTLED' and x['evidence']=='POSITION_SPECIFIC_SIMULATION','incomplete')
 require(sha(s['spec'].encode())==d['spec_hash'] and s['feasible']==1 and s['side']==r['side'] and r['side'] in [-1,1] and s['leverage']==r['leverage']==x['leverage'] and 1<=r['leverage']<=20,'spec')
 require(o['asset']==r['asset'] and t==o['target_ms']==x['entry_ms'] and o['decided_ms']<=d['source']<=d['seen']<=t and t-d['source']<=90000 and d['seen']-d['source']<=15000 and o['horizon_ms']<=x['exit_ms']<=r['recorded']<=now,'time')
 require(0<r['used']<=r['reserved']+1e-8 and s['margin_usd']==r['reserved']==x['margin_usd'] and abs(r['used']-x['qty']*x['entry_px']/r['leverage'])<1e-6,'margin')
 require(all(math.isfinite(x[k]) for k in ('mae_usd','mfe_usd','fees_usd','funding_usd','net_pnl_usd','gross_pnl_usd','slippage_usd','entry_px','exit_px','qty')) and x['fees_usd']>0 and x['slippage_usd']>=0 and x['qty']>0,'missing costs')
 require(x['net_pnl_usd']==r['net'] and abs(r['net']-(x['gross_pnl_usd']+x['funding_usd']-x['fees_usd']))<1e-6 and abs(x['gross_pnl_usd']-r['side']*x['qty']*(x['exit_px']-x['entry_px']))<1e-5,'net')
 fills=[v for v in x['timeline'] if v.get('event') in ['ENTRY_FILL','EXIT_FILL']]
 require([z['event'] for z in fills]==['ENTRY_FILL','EXIT_FILL'] and all(z['basis']=='BOOK_DEPTH' and abs(z['qty']-x['qty'])<1e-8 for z in fills),'depth')
 require(s['relation']==('ORIGINAL' if r['side']==o['original_side'] else 'OPPOSITE'),'direction')
 return x
def tests(r,s,o):
 gate(r,s,o)
 failures=0
 for field,value in [('quality','PARTIAL_EVIDENCE'),('net',None),('flags','["PATH_COVERAGE_GAP"]'),('used',r['reserved']+1),('recorded',now+1),('leverage',21),('prospective',1)]:
  try:gate(dict(r,**{field:value}),s,o)
  except ValueError:failures+=1
 for k,v in [('approximate',True),('flags',['DOWNSTREAM_CONSTRAINT_UNKNOWN']),('funding_usd',float('nan')),('fees_usd',0)]:
  z=json.loads(r['details']);z['result'][k]=v
  try:gate(dict(r,details=json.dumps(z)),s,o)
  except ValueError:failures+=1
 require(failures==11,'negative tests')
 return failures
def collect():
 require(sha((dep/'worker.py').read_bytes())==P,'depth worker changed')
 periods=read(src,'select start,finished,version from runs')
 groups=read(src,'select asset,target,count(*) n from results group by asset,target order by target,asset')
 accepted=[];audit=[];tested=0
 for group in groups:
  c,t=group['asset'],group['target'];key=(c,t)
  note=dict(group);audit.append(note)
  rows=read(src,'select * from results where asset=? and target=? order by scenario_id',key)
  try:
   require(len(rows)==group['n'] and all(r['quality']=='CONFIRMED_SIMULATION' for r in rows),'partial_or_unconfirmed')
   require(all(any(p['start']<=r['recorded']<=p['finished'] and p['version'] in (P,PREVIOUS) for p in periods) for r in rows),'unfinished_or_changed_worker')
   opps=read(lv,'select * from leverage_opportunities where asset=? and target_ms=?',key)
   require(len(opps)==1,'ambiguous opportunity')
   o=opps[0];oid=o['opportunity_id']
   require(o['original_action']=='NO_TRADE' and o['original_side'] in (-1,1),'outside abstention scope')
   specs=read(lv,'select * from leverage_scenario_specs where opportunity_id=? and feasible=1 order by scenario_id',(oid,))
   require([s['scenario_id'] for s in specs]==[r['scenario_id'] for r in rows],'incomplete cohort')
   inputs=[];known=max(r['recorded'] for r in rows)
   for r,s in zip(rows,specs):
    x=gate(r,s,o)
    if not tested:tested=tests(r,s,o)
    inputs.append(dict(s,status='SETTLED',evidence='CONFIRMED_SIMULATION',net_pnl_usd=r['net'],liquidated=0,mae_usd=x['mae_usd'],mfe_usd=x['mfe_usd'],flags='[]',qstate='DONE',qreason=None))
   refs=json.loads(o['source_refs'])
   rev=read(de,"select * from decision_reviews where portfolio_id='fusion-primary' and source_decision_id=? and asset=? and target_ms=?",(refs['fusion_decision'],c,t))
   require(len(rev)==1 and rev[0]['side']==o['original_side'] and rev[0]['action']=='NO_TRADE' and rev[0]['slot']==o['slot'] and rev[0]['decided_ms']==o['decided_ms'],'review mismatch')
   cond=read(de,"select * from abstention_conditions where review_id=?",(rev[0]['review_id'],))
   require(any(z['role']=='FIRST_STOP' for z in cond),'missing original stop')
   o.update(provenance='HISTORICAL_RECONSTRUCTION',scenarios=inputs)
   note.update(eligible=True,known_ms=known,oid=oid,original=sum(s['relation']=='ORIGINAL' for s in inputs),digest=sha(dump(rows).encode()))
   accepted.append((known,o,rev[0],cond))
  except (ValueError,KeyError,TypeError,IndexError) as e:note.update(eligible=False,reason=str(e))
 return sorted(accepted,key=lambda x:x[0]),audit,tested
def train(items):
 before=set(sys.modules)
 sys.path.insert(0,str(L))
 import configuration as C,learn,scenarios
 p=C.load_protocol()[0];ref=p['account']['reference_equity_usd'];pol=p['policies']['joint@1']
 learner=learn.Learner(pol['halflife_days'],items[0][0] if items else now)
 info=[]
 for known,o,rev,cond in items:
  keys=learn.ctx_keys(o['asset'],o['original_side'],'unknown','unknown')
  cells={}
  for s in o['scenarios']:
   if s['relation']!='ORIGINAL':continue
   for cell in scenarios.cell_key(dict(s,families=json.loads(s['families']))):
    require(cell not in cells,'duplicate cell')
    cells[cell]=(round(s['net_pnl_usd']/ref,8),0)
  require('G:1:500' in cells,'missing reference cell')
  learner.add(keys,known,cells)
  est=learner.estimate(keys,'G:1:500',learn.prior_for(500,ref,1),pol['kappa'],pol['min_n_eff'])
  info.append(dict(oid=o['opportunity_id'],known_ms=known,cells=len(cells),reference_estimate=est))
 stats=[[k,cell,v] for (k,cell),v in sorted(learner.agg.items())]
 sys.path.pop(0)
 for name in list(set(sys.modules)-before):
  if str(getattr(sys.modules[name],'__file__','')).startswith(str(L)):del sys.modules[name]
 return dict(examples=learner.n_examples,minimum_effective=pol['min_n_eff'],observations=info,half_life=learner.hl,reference=learner.t_ref,statistics=stats)
def correct(items):
 sys.path.insert(0,str(D))
 import database as db,configuration as C,evaluate,patterns,questions
 d=sqlite3.connect(':memory:',isolation_level=None);d.row_factory=sqlite3.Row
 db.migrate(d,now)
 meta={}
 eng=SimpleNamespace(db=d,proto=C.load_protocol(),paths=SimpleNamespace(fusion_db=home/'fusion-lab/state/fusion.db'),meta=meta.get,set_meta=meta.__setitem__)
 for known,o,rev,cond in items:
  rid=rev['review_id'];rev=dict(rev,provenance='HISTORICAL_RECONSTRUCTION')
  for tb,r in [('decision_reviews',rev)]+[('abstention_conditions',a) for a in cond]:
   cols=[v[1] for v in d.execute('pragma table_info('+tb+')')]
   d.execute('insert into '+tb+' values('+','.join('?' for _ in cols)+')',[r[k] for k in cols])
  d.execute("insert into review_status values(?,'AWAITING_EXECUTION_EVIDENCE',null,0,null,?,?,0)",(rid,now,known))
  st=d.execute('select * from review_status where review_id=?',(rid,)).fetchone()
  cache={(o['asset'],o['slot']):o}
  alt=evaluate.leverage_alts(eng,rev,cache)[0][eng.proto['alternatives']['primary']]
  require(alt['status']=='OK' and alt['evidence']=='CONFIRMED_SIMULATION','no valid comparator')
  evaluate.evaluate_one(eng,rev,st,now,cache)
 patterns.run(eng,now)
 questions.run(eng,now)
 def allrows(q):return [dict(r) for r in d.execute(q)]
 ev=allrows('select review_id,financial_outcome,alt_name,alt_net_usd,alt_margin_usd,quality,learning_disposition,evidence_provenance,root_causes,supporting from decision_evaluations')
 require(all(x['evidence_provenance']=='HISTORICAL_RECONSTRUCTION' for x in ev),'provenance')
 return dict(evaluations=ev,patterns=allrows('select * from patterns'),questions=allrows('select * from research_questions'),proposals=allrows('select * from correction_proposals'),minimum=eng.proto['patterns']['min_independent'])
def main():
 lock=open(state/'bridge.lock','a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 items,audit,tested=collect()
 learned=train(items)
 corrections=correct(items)
 summary=dict(mode='HISTORICAL_SHADOW_ONLY',prospective=0,promotion=False,tests=tested,audit=audit,correction=corrections,learner={k:v for k,v in learned.items() if k!='statistics'},engine_paths=[str(L),str(D)],worker=sha(Path(__file__).read_bytes()))
 identity=sha(dump([audit,summary['worker'],summary['engine_paths']]).encode())
 db=sqlite3.connect(state/'bridge.sqlite')
 db.executescript("create table if not exists snapshots(id text primary key,at integer,summary text,stats text);create table if not exists ticks(at integer primary key,snapshot_id text,examples integer,excluded integer);")
 with db:
  db.execute("insert or ignore into snapshots values(?,?,?,?)",(identity,now,dump(summary),dump(learned['statistics'])))
  db.execute('insert into ticks values(?,?,?,?)',(now,identity,len(items),len(audit)-len(items)))
 print(dump(dict(snapshot=identity,tests=tested,examples=learned['examples'],audit=audit,correction_counts=[len(corrections[k]) for k in ('evaluations','patterns','questions','proposals')])))
if __name__=='__main__':main()

