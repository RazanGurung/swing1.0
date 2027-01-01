import datetime as dt,hashlib,json,math,os,fcntl,statistics,sys
from pathlib import Path
home=Path.home()
root=home/'historical-campaign-v1'
pub=home/'jev-lab/research/runtime/campaign'
B=14400000
def read(p):return json.loads(p.read_bytes())
def encode(x):return json.dumps(x,sort_keys=True,allow_nan=False).encode()
def iso(i):return dt.datetime.fromtimestamp(i*14400,dt.timezone.utc).date().isoformat()
def require(ok):
 if not ok:raise ValueError('campaign consistency check failed')
def generate(root):
 p=read(root/'plan.json')
 starts=list(range(p['first'],p['stop_exclusive'],p['width']))
 pin=(root/'input.sha').read_text().strip()
 require(len(pin)==64 and p['stop_exclusive']+p['embargo']<=p['sealed_from'])
 batches=[];acc=[];done=0;history=[];adjustments=[]
 for num,lo in enumerate(starts,1):
  hi=min(p['stop_exclusive'],lo+p['width'])-1
  f=root/f'{lo}.json'
  entry=dict(batch=f'B{num:02}',status='PENDING',**{'from':lo*B,'to':(hi+1)*B-1})
  batches.append(entry)
  if not f.exists(): continue
  d=read(f);s=d['scores']
  require(num==done+1 and d['first']==lo and d['last']==hi and d['source']==pin)
  keys={(i,a) for i in range(lo,hi+1) for a in ['BTC','ETH']}
  require(len(s)==len(keys) and {(r['slot'],r['asset']) for r in s}==keys)
  done+=1;entry['status']='COMPLETE'
  if num>1:
   learn=root/'learning'
   if not (learn/f'score-{lo}.json').exists():
    entry['accuracy']='AWAITING_SCORE'
   else:
    pred=read(learn/f'prediction-{lo}.json');score=read(learn/f'score-{lo}.json')
    train=[r for r in history if r[0]<lo-16]
    adj=pred['adjustment']
    require(pred['first_slot']==lo and pred['training_digest']==hashlib.sha256(encode(train)).hexdigest() and len(train)==pred['fit_n'])
    require(score['slot']==lo and score['adjustment']==adj and abs(adj)<=.02)
    pairs=[]
    for a in ('BTC','ETH'):
     group=[((r['up']-r['p'])**2,(r['up']-max(0,min(1,r['p']+adj)))**2) for r in s if r['asset']==a and r['p'] is not None]
     if group:acc.append(dict(week_start_ms=lo*B,asset=a,n=len(group),brier_original=statistics.mean(x for x,y in group),brier_corrected=statistics.mean(y for x,y in group)))
     pairs.extend(group)
    require(len(pairs)==score['n'] and all(math.isclose(statistics.mean(v[j] for v in pairs),score[k],abs_tol=1e-12) for j,k in enumerate(('baseline','challenger'))))
  history.extend((r['slot'],r['asset'],r['up'],r['p']) for r in s if r['p'] is not None)
 label='HISTORICAL_RECONSTRUCTION'
 return dict(summary=dict(batches_total=len(starts),batches_complete=done,holdout_from=iso(p['sealed_from']),evidence=label,latest_batch_ms=(starts[done-1] if done else None) and min(p['stop_exclusive'],starts[done-1]+p['width'])*B,progress_source='Completed batches only. Failure and deferral counts unavailable.'),
 batches=dict(batches=batches,evidence=label),accuracy=dict(rows=acc,evidence=label,pilot_excluded=True,metric='Brier, lower is better'),
 holdout=dict(holdout_from=iso(p['sealed_from']),embargo_bars=p['embargo'],training_from=iso(p['source_start']),evaluation_from=iso(p['first']),evaluation_stop_exclusive_ms=p['stop_exclusive']*B,evidence=label,scope='Excluded from this campaign only'))
def publish(out,docs):
 out.mkdir(exist_ok=True)
 stamp=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
 hashes={}
 for name,data in list(docs.items())+[('manifest',dict(files=hashes))]:
  b=encode(dict(schema_version=1,generated_at=stamp,data=data))
  file=name+'.json'
  tmp=out/('.'+file+'.tmp')
  tmp.write_bytes(b);tmp.replace(out/file)
  hashes[file]=hashlib.sha256(b).hexdigest()
if __name__=='__main__':
 lock=open(Path(__file__).with_name('export.lock'),'a')
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 docs=generate(root)
 import counts
 docs["summary"].update(counts.counts(read(root/"plan.json")["first"]+42,docs["summary"]["batches_complete"]))
 if '--check' not in sys.argv:publish(pub,docs)
 print(docs['summary'],len(docs['accuracy']['rows']))
