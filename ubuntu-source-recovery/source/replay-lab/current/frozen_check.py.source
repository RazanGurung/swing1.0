"""Inference-only parity against versions already issued, never train on a later label."""
import sys,json,collections
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from replaylab import config as C,sources as S,members as M
from replaylab.access import PointInTime
p=C.Paths(*sys.argv[1:])
proto,sha=C.load_protocol()
src=S.Sources(p)
gen=src.candles.pin()
r=M.Reused(p.trackb_ml_dir,p.trackb_structure_dir)
ml,st,live=map(S.ro,[p.ml_db,p.structure_db,p.fusion_db])
report=[]
for did,a,i,t in live.execute("select decision_id,asset,slot,decided_ms from fusion_decisions where portfolio_id='fusion-primary' order by slot desc limit 120"):
 try:
    pit=PointInTime(src,t,proto)
    bars=pit.candles(a,'4h',(i-47)*M.BAR,i*M.BAR)
    assert len(bars)==48 and bars[-1]['open_ms']==i*M.BAR
    orig=dict(live.execute("select member,p_original from fusion_decision_inputs where decision_id=?",(did,)))
    m=ml.execute("select v.body,v.v from forecasts f join versions v on v.a=f.a and v.v=f.v where f.a=? and f.i=? and v.created<=f.issued and f.issued<=?",(a,i,t)).fetchone()
    assert m
    d=M.MemberProvider._data(bars,r.ml_audit.Bar)
    pred=r.ml.predict(json.loads(m[0])['models'],r.ml.features(d,i))
    sd=M.MemberProvider._data(bars,r.st_audit.Bar)
    x=r.st.describe(M._window(sd,i,48,i+1))
    vers={'ml':m[1]}
    for k in M.STRUCTURE_MEMBERS:
        fit,v=st.execute("select v.fit,v.v from forecasts f join versions v on v.id=f.id and v.v=f.v where f.id=? and f.i=? and v.created<=f.issued and f.issued<=?",(k+'_'+a,i,t)).fetchone()
        vers[k]=v
        pred[k]=r.st.predict(json.loads(fit)['model'],x['direction'],*x['groups'][k],False)['detailed']
    report.append(dict(id=did,versions=vers,diff={k:abs(pred[k]-orig[k]) for k in M.MEMBERS}))
 except (AssertionError,ValueError,KeyError,TypeError) as e:
    report.append(dict(id=did,unverifiable=type(e).__name__+':'+str(e)[:90]))
src.candles.check_generation()
out=p.reports/'frozen-model-parity.json'
out.with_suffix('.tmp').write_text(json.dumps(dict(generation=gen,rows=report)))
out.with_suffix('.tmp').replace(out)
print(len(report),report[:1])
for k in M.MEMBERS:
 ds=[v['diff'][k] for v in report if 'diff' in v]
 print(k,len(ds),sum(d==0 for d in ds),max(ds,default=None))
