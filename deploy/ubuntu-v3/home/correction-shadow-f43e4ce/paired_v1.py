"""Shadow-only recorded decision replay. No invented Central history or trade pricing."""
import json,sys,sqlite3,hashlib,subprocess
from collections import Counter
from contextlib import closing
from pathlib import Path
B=14400000

def handles(q):
 return q['scan']=='PARTICIPATION' and q['cell'] in ([['engine','CENTRAL']],[['engine','FUSION']],[['policy','central']],[['policy','primary@1']])

def unique(rows):
 out={}
 for d in rows:
  k=(d['asset'],d['slot'])
  if k in out: raise ValueError('ambiguous identity')
  out[k]=d
 return out

def frozen(c,f):
 target=(f['slot']+2)*B
 return (c['target_ms']==target==f['target_ms'] and
         all(target-B<=x<target for x in (c['decided_ms'],f['decided_ms'],f['registered_ms'])) and
         f['policy_id']=='primary@1' and f['provenance']=='PROSPECTIVE_SHADOW' and
         f['action'] in ('TRADE','NO_TRADE'))

def load_central(src,path):
 # Process boundary keeps Central's imports separate from Fusion's.
 code="""import sys,json,sqlite3
sys.path.insert(0,sys.argv[1])
import central as C
from pathlib import Path
p=Path(sys.argv[2]).resolve()
def sig():
 st=p.stat()
 if st.st_size>33554432 or any(f.exists() and f.stat().st_size for f in [Path(str(p)+x) for x in ('-wal','-journal')]):raise RuntimeError('busy or oversize ledger')
 return st.st_ino,st.st_size,st.st_ctime_ns
s=sig()
db=sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True)
out=[]
for a,i,at,body in db.execute("select c,i,at,body from decisions order by i desc,c limit 512"):
 d=json.loads(body)
 hist=[(json.loads(b)['inputs'],y) for b,y in db.execute('select body,y from decisions where c=? and scored<=? and i+4<=? order by i desc limit 120',(a,at,at//C.B))]
 inputs=d['inputs']
 r=C.decide(inputs,hist)
 ok=all(r[k]==d.get(k) for k in ['samples','decision','p','ml','structure']) and all(C.B*(i+1)<=v['issued']<=at for v in inputs.values())
 t=(i+2)*C.B
 orders=db.execute("select status from orders where model='Central' and coin=? and start=?",(a,t)).fetchall()
 if len(orders)>1:raise ValueError('duplicate order')
 out.append(dict(asset=a,slot=i,target_ms=t,decided_ms=at,decision=d['decision'],p=d['p'],verified=ok,status=orders[0][0] if orders else 'unrecorded'))
db.close()
if sig()!=s:raise RuntimeError('ledger changed')
print(json.dumps(out,allow_nan=False))"""
 return json.loads(subprocess.check_output([sys.executable,'-IBS','-c',code,str(src/'central-lab'),str(path)],timeout=15))

def summarize(cs,fs,kit):
 c,f=unique(cs),unique(fs)
 counts=Counter(central_only=len(c.keys()-f.keys()),fusion_only=len(f.keys()-c.keys()))
 matrix,orders,blocks,failed=Counter(),Counter(),Counter(),Counter()
 gap=[]; traces=[]; accepted=[]
 proto=kit.fusion_protocol()
 for k in sorted(c.keys() & f.keys()):
  a,b=c[k],f[k]
  if not a['verified'] or not frozen(a,b):
   counts['excluded']+=1;continue
  sig=a['decision'] in ('long','short')
  trade=b['action']=='TRADE'
  matrix[str(int(sig))+str(int(trade))]+=1
  counts['matched']+=1
  if trade:accepted.append(b)
  if not sig or trade:continue
  gap.append(b)
  orders[a['status']]+=1
  blocks[b['no_trade_reason']]+=1
  r=kit.correction.decision_path(b,{},proto)
  reasons=[x['name'] for x in r['original'] if x['passes'] is False]
  failed.update(reasons)
  traces.append(dict(id=b['decision_id'],central=a['decision'],central_probability=a['p'],fusion_probability=b['p_fused'],order=a['status'],first=b['no_trade_reason'],gates=r['original'],central_available_at_fusion=a['decided_ms']<=b['decided_ms']))
 return dict(counts=dict(counts),matrix_central_signal_fusion_action=dict(matrix),orders=dict(orders),first=dict(blocks),failed=dict(failed),traces=traces),gap,accepted

def alternatives(kit,gap,accepted):
 if not gap:return []
 proto=kit.fusion_protocol()
 defaults={**kit.economics_core.DEFAULTS,**proto['policies']['primary@1']}
 bounds=kit.tunable_bounds()
 step=proto['learning']['max_step_fraction']
 out=[]
 # Independent one-factor challenges. Never credit a gate crossing as a fill.
 for key,sign in [('cost_scale',-1),('shrink_k',-1),('calib_slope',1),('min_edge',-1),('win_scale',1),('loss_scale',-1)]:
  old=defaults.get(key)
  if not old or key not in bounds:continue
  lo,hi=bounds[key]
  new=round(max(lo,min(hi,old*(1+sign*step))),6)
  if old==new:continue
  change={key:[old,new]}
  def classify(ds):
   return dict(Counter(kit.correction.decision_path(d,change,proto)['classification'] for d in ds))
  out.append(dict(change=change,gap=classify(gap),existing_trades=classify(accepted)))
 return out

def run(ctl,A,F,src,base):
 assert ctl.mode()=='OBSERVE_ONLY' and A.enabled(ctl.db)
 qs,status=A.published_questions(ctl.paths)
 if status['status']!='OK':raise RuntimeError(status)
 ids=sorted(q['question_id'] for q in qs if handles(q))
 if not ids:return 'no paired questions'
 cs=load_central(src,ctl.paths.central_ledger)
 with closing(F.FV._open(ctl.paths.fusion_db)) as db:
  fs=[dict(r) for r in db.execute("select * from fusion_decisions where portfolio_id='fusion-primary' order by slot desc,asset limit 512")]
 for b in fs:
  if isinstance(b['stages'],str):b['stages']=json.loads(b['stages'])
 kit=F.kit_for(ctl.paths)
 def digest(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,allow_nan=False).encode()).hexdigest()
 root=base/'sandbox'/'promotion-lab'/'state'/'paired'
 root.mkdir(exist_ok=True)
 key=digest([Path(__file__).read_text(),cs,fs])
 path=root/(key+'.json')
 parents=[x for x, in ctl.db.execute('select experiment_id from ev_experiment_requests where source_question_id in ('+','.join('?' for _ in ids)+') order by experiment_id',ids)]
 def save(p,data):
  raw=json.dumps(data,sort_keys=True,allow_nan=False)
  if p.exists():
   if p.read_text()!=raw:raise RuntimeError('changed evidence')
  else:
   tmp=p.with_suffix('.tmp');tmp.write_text(raw);tmp.replace(p)
 if path.exists():
  doc=json.loads(path.read_text())
  if doc['source']!=key:raise RuntimeError('wrong source')
  state='unchanged'
 else:
  doc,gap,accepted=summarize(cs,fs,kit)
  if not doc['counts'].get('matched'):raise RuntimeError('no verified pairs')
  doc.update(source=key,evidence='RECORDED_DECISION_REPLAY_ONLY',promotion_eligible=False,training_eligible=False,profit=None,alternatives=alternatives(kit,gap,accepted))
  save(path,doc);state='tested'
 save(root/('link-'+digest([key,ids,parents])+'.json'),dict(questions=ids,previous_attempts=parents,source=key,result_digest=digest(doc)))
 return [state,key[:10],len(ids),doc['counts'],doc['orders'],doc['failed'],len(doc['alternatives'])]

