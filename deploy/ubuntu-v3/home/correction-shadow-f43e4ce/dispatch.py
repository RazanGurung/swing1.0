import os,sys,subprocess as sp,pathlib,sqlite3,shutil,time,json
P=pathlib.Path
base=P.cwd()
src=base/'src'
home=base/'sandbox'
live=base.parent
def owner():
 # paired replay ownership: LEGACY_PRIVATE (default, the deployed owner) | INTEGRATED | DISABLED; an unknown value runs nothing. Same file the integrated implementation reads.
 f=home/'promotion-lab'/'state'/'paired_replay.owner'
 if not f.is_file():return 'LEGACY_PRIVATE'
 try:v=f.read_text().strip()
 except OSError:return 'DISABLED'
 return v if v in ('LEGACY_PRIVATE','INTEGRATED','DISABLED') else 'DISABLED'
task=sys.argv[1]
if task=='extra':exec((base/'extras.py').read_text());sys.exit(0)
if task=='tests':
 os.chdir(src/'promotion-lab')
 sys.path[:0]=[str(P.cwd()),str(P.cwd()/'tests')]
 import unittest
 unittest.main(module=None,argv=['test','-v','test_evidence_integrity','test_integrity'])
if task=='init':
 for name,db in [('decision-evaluation','evaluation.db'),('promotion-lab','promotion.db')]:
  f=live/name/'state'/db
  dest=home/name/'state'/db
  backup=home/(db+'.original')
  if not backup.exists():
   tmp=backup.with_suffix('.tmp')
   def signature():
    assert all(not P(str(f)+suffix).exists() for suffix in ('-wal','-journal'))
    st=f.stat()
    return st.st_ino,st.st_size,st.st_mtime_ns
   sig=signature()
   shutil.copyfile(f,tmp)
   assert signature()==sig
   b=sqlite3.connect(tmp.as_uri()+'?mode=ro&immutable=1',uri=True)
   assert b.execute('pragma quick_check').fetchone()==('ok',)
   b.close();tmp.replace(backup)
  if not dest.exists():shutil.copyfile(backup,dest)
sys.path.insert(0,str(src/'promotion-lab'))
from promotionlab.controller import Controller
from promotionlab.evolution import autonomy as A,followup as F,executor as EX
ctl=Controller(home/'promotion-lab',home)
db=ctl.db
assert ctl.mode()=='OBSERVE_ONLY' and not ctl.allows('candidates')
def de(action):
 result=sp.run([sys.executable,'-IBS',str(src/'decision-evaluation/engine.py'),'--root',str(home/'decision-evaluation'),'--home',str(home),'--mode',action,'--trigger','timer'],check=True,timeout=110,capture_output=True,text=True)
 payload={'status':'COMPLETED' if result.stdout.startswith('{"status": "COMPLETED"') else 'DEFERRED'}
 print(action,payload['status'])
 if payload['status']!='COMPLETED':raise SystemExit('deferred or failed; no follow-up until complete')
if task=='init':
 de('status')
 for name,f in [('promotion-lab','promotion.db'),('decision-evaluation','evaluation.db')]:
  old=sqlite3.connect((home/(f+'.original')).as_uri()+'?mode=ro&immutable=1',uri=True)
  new=sqlite3.connect((home/name/'state'/f).as_uri()+'?mode=ro',uri=True)
  for t, in old.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'"):
   assert new.execute('select count(*) from '+t).fetchone()[0]>=old.execute('select count(*) from '+t).fetchone()[0]
  print(f,old.execute('select count(*) from schema_migrations').fetchone(),new.execute('select count(*) from schema_migrations').fetchone())
 print('mode',ctl.mode())
elif task=='paired':
 if owner()!='LEGACY_PRIVATE':print('paired replay is owned by',owner(),'- the private implementation does nothing');sys.exit(0)
 exec((base/'paired_entry.py').read_text())
elif task=='diagnostic':exec((base/'sensitivity.py').read_text())
elif task=='lev':sp.run([sys.executable,'-IBS',str(base/'leverage_review.py')],check=True)
elif task=='audit':exec((base/'audit.py').read_text())
elif task=='paths':exec((base/'paths.py').read_text())
elif task=='smoke':
 kit=F.kit_for(ctl.paths)
 env=A.default_environment(ctl,kit)
 env.work=base/'scratch'/'rehearsal2'
 q=dict(question_id='preflight-only',assets=['BTC','ETH'])
 req=A._request(q,'FORECAST_CONFIGURATION',122142,122149,1,None,'CODEX_OPERATIONAL',configuration='SELECTED_FORECASTS')
 print(str(EX.ReplayExecutor(env)(req))[:1250])
elif task in ('review','tick'):
 de('evaluate');de('learn')
 ctl.autonomy_options={'limits':{'max_requests_per_tick':1}}
 if task=='tick':assert A.enabled(db)
 if task=='tick':
  exec((base/'integrity_adapter.py').read_text())
  exec((base/'pair_route.py').read_text())
  out=routed_tick()
 else:out=ctl.tick()
 print(json.dumps(out.get('evolution',{}))[:1400])
 assert not out['error'],out['error']
 assert 'error' not in out['evolution'] and 'error' not in out['evolution']['autonomy']
 assert not db.execute('select 1 from pm_requests').fetchone()
 if task=='tick':assert out['evolution']['autonomy']['enabled']
 if task=='tick':exec((base/'paired_entry.py').read_text())
 if task=='tick':exec((base/'sensitivity.py').read_text())
 print('integrity',out['integrity']);assert out['integrity'].get('enabled') and not out['integrity']['unavailable']
elif task=='enable':
 if not A.enabled(db):A.set_enabled(ctl,True,'operator','authorized isolated research only; no promotion')
 db.commit();print(ctl.mode(),A.enabled(db))
else:raise ValueError(task)
