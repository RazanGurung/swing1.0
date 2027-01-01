# Recorded-decision diagnostics only. This operator-defined screen never emits a proposal.
from promotionlab.evolution import store as ST
from promotionlab.config import digest,dump
def screen(ctl):
 db=ctl.db
 kit=F.kit_for(ctl.paths)
 decisions=F.FV.decisions(ctl.paths)
 if not decisions or any(d['policy_id']!='primary@1' for d in decisions):return 'unsupported policy'
 assert len({(d['asset'],d['slot']) for d in decisions})==len(decisions)
 ids=sorted(d['decision_id'] for d in decisions)
 parents=[r[0] for r in db.execute("select distinct group_id from ev_resolutions where group_id is not null order by group_id")]
 if not parents:return 'no failed group'
 if not any(json.loads(r[0]).get('binding_condition')=='EXPECTED_VALUE_POSITIVE' for r in db.execute('select diagnosis from ev_groups')):return 'no diagnosed expected value blocker'
 groupids=[r[0] for r in db.execute('select group_id,diagnosis from ev_groups order by group_id') if json.loads(r[1]).get('binding_condition')=='EXPECTED_VALUE_POSITIVE']
 source=digest(['diagnostic-v1',groupids,ids])
 if (base/'scratch'/('sensitivity-'+source+'.json')).exists():return 'same evidence skipped'
 out=[]
 step=kit.fusion_protocol()['learning']['max_step_fraction']/2
 for key,old in sorted(kit.economics_core.DEFAULTS.items()):
  if old==0:continue
  lo,hi=kit.tunable_bounds()[key]
  for sign in (-1,1):
   new=round(old*(1+sign*step),6)
   if not lo<=new<=hi:continue
   changes={key:[old,new]}
   eff=F.BH.effect(kit,changes,decisions)
   out.append(dict(changes=changes,classes=eff['by_classification'],blockers=eff['remaining_blockers']))
 doc=dict(origin='CODEX_OPERATIONAL',label='SENSITIVITY_ONLY',groups=groupids,decisions=ids,results=out,promotion_eligible=False,training_eligible=False)
 path=base/'scratch'/('sensitivity-'+source+'.json')
 encoded=dump(doc)
 if path.exists():assert path.read_text()==encoded
 else:
  tmp=path.with_suffix('.tmp')
  tmp.write_text(encoded);tmp.replace(path)
 return [len(out),len(ids)]
print('diagnostic',screen(ctl))
