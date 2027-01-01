from promotionlab.evolution import integrity as EI
from types import SimpleNamespace
def shadow_leverage(ctx):
 import time as clock,traceback
 for attempt in range(3):
  try:
   before=ctl.paths.leverage_db.stat()
   result=read_checked(ctx)
   after=ctl.paths.leverage_db.stat()
   if (before.st_ino,before.st_size,before.st_ctime_ns)!=(after.st_ino,after.st_size,after.st_ctime_ns):
    raise RuntimeError('leverage changed while reading')
   if not result.get('available') or result.get('reported') is None:
    raise RuntimeError(result.get('reason') or 'leverage publication unavailable')
   print('verified leverage',result['detail'],flush=True)
   return result
  except Exception:
   traceback.print_exc(limit=4)
   if attempt==2:raise
   clock.sleep(2**attempt)
def read_checked(ctx):
 census=EI.census_leverage(ctx)
 if not census['available']:return census
 result=sp.check_output([sys.executable,'-IBS',str(base/'leverage_review.py')],text=True,timeout=40)
 summary=json.loads(result.splitlines()[-1])
 st=ctl.paths.leverage_db.stat()
 if [st.st_ino,st.st_size,st.st_ctime_ns]!=summary['source']:raise RuntimeError('review snapshot mismatch')
 d=census['detail']
 assert d['examples_recorded']==summary['recorded'] and d['usable']<=summary['usable']<=summary['recorded']
 d['recovered']+=summary['usable']-d['usable']
 d['empty']=summary['recorded']-summary['usable']
 census['independent']=d['usable']=summary['usable']
 d['shadow_supplements']=summary['supplements']
 return census
def live_census():
 c=EI.census_decision_evaluation(dict(paths=SimpleNamespace(decision_evaluation_db=live/'decision-evaluation/state/evaluation.db')))
 print('upstream DE census',c.get('raw'),c.get('unique_observations'),c.get('independent'))
EI.register_provider('leverage',shadow_leverage)
live_census()
sys.path.insert(0,str(base))
from census_guard import verified_census
raw_census=EI.take_census
def require_sources(ctx):
 return verified_census(raw_census(ctx))
EI.take_census=require_sources
