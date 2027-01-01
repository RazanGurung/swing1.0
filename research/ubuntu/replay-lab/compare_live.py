"""Compare stored outputs. Missing version and original state bundles never count as passed parity."""
import sys,json,time,collections
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from replaylab import config as C,db as D,sources as S,parity as P
p=C.Paths(*sys.argv[1:3])
exp=sys.argv[3]
assert exp.isascii() and exp.replace('-','').isalnum()
db=D.open_db(p.db)
proto,sha=C.load_protocol()
live=S.ro(p.fusion_db)
hist=S.ro(p.experiments/exp/'state/fusion.db')
def rows(d):
 return {(r[0],r[1]):r for r in d.execute("select asset,slot,decision_id,action,no_trade_reason,side,leverage,p_fused,target_ms from fusion_decisions where portfolio_id='fusion-primary'")}
def members(d,key):
 return dict(d.execute('select member,p_original from fusion_decision_inputs where decision_id=?',(key,)))
x,y=rows(live),rows(hist)
counts=collections.Counter()
cases=[]
detail=[]
for key in sorted(x.keys() & y.keys()):
 a,b=x[key],y[key]
 assert a[8]==b[8]
 u,v=members(live,a[2]),members(hist,b[2])
 delta={k:abs(u[k]-v[k]) for k in u.keys()&v.keys() if None not in (u[k],v[k])}
 counts['matched']+=1
 counts['same_action_reason_side_leverage']+=a[3:7]==b[3:7]
 counts['member_pairs']+=len(delta)
 counts['member_within_1e-9']+=sum(d<=1e-9 for d in delta.values())
 counts['same_fused_p_1e-9']+=None not in (a[7],b[7]) and abs(a[7]-b[7])<=1e-9
 detail.append(dict(key=key,live=a[3:8],replayed=b[3:8],member_abs_diff=delta))
 cases.append(P.RecordedCase(exp,a[0],a[2],None,dict(decision=a[3:7]),{}))
assert cases
def fail(*a):raise RuntimeError('complete input/version capture required')
t=int(time.time()*1000)
for mode,tally in [('B',P.recorded_input_parity(cases,fail,{},[])),('C',P.source_replay_fidelity(cases,fail,fail,{},[])[0])]:
 P.record_run(db,mode,tally,sha,proto,t,max(r[8] for r in y.values()),'abe34a3',dict(experiment=exp,diagnostic=dict(counts),limitation='no complete per-decision input and version bundle; outputs only'))
out=p.reports/(exp+'-comparison.json')
out.with_suffix('.tmp').write_text(json.dumps(dict(counts=counts,detail=detail)))
out.with_suffix('.tmp').replace(out)
print(counts)
