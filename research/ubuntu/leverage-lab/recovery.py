"""Recover actual post-exit funding receipts or explicitly isolated historical depth outcomes."""
import hashlib, json, math, sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
PINS=('d206d3126025188424caaa6a387c536386316323b0088411dd9dbd3fb558985b','928f761bcec0d77368068d7dcddb728a043489742347ddb51459fc2420f53e2d')

class PaymentFeed:
    """Only the settlement accounting lookup can see a late receipt. Price path and execution clocks never advance."""
    def __init__(self,feed,asof):
        self.feed,self.asof,self.receipts=feed,asof,[]
    def execute(self,sql,args=()):
        if sql=='select source,rate,seen from rates where c=? and h=? and seen<=?':
            coin,h,n=args
            row=self.feed.execute('select source,rate,seen from rates where c=? and h=? and seen>? and seen<=? and source between ? and ? and source<=seen',(coin,h,n,min(self.asof,n+300000),h,n)).fetchone()
            if row and math.isfinite(row[1]):
                self.receipts.append(dict(asset=coin,hour=h,exit_clock=n,source=row[0],rate=row[1],received=row[2]))
                return self.feed.execute('select source,rate,seen from rates where c=? and h=? and source=? and seen=?',(coin,h,row[0],row[2]))
        return self.feed.execute(sql,args)

def depth(home,row,spec,now):
    path=Path(home)/'depth-paper-v1/state/shadow.sqlite'
    if not path.is_file():return None
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.2)) as d:
        d.execute('pragma query_only=on')
        d.row_factory=sqlite3.Row
        r=d.execute("""select r.*,u.version from results r join runs u on r.recorded between u.start and u.finished
         where r.scenario_id=? and u.finished<=? and u.version in (?,?)""",(row['scenario_id'],now,*PINS)).fetchone()
    if not r:return None
    data=json.loads(r['details'])
    x=data['result']
    t=spec.entry_ms
    if not (r['prospective']==0 and r['baseline']=='UNRESOLVED' and data['baseline_flags']==['ENTRY_QUOTE_UNAVAILABLE']
            and r['asset']==row['asset']==spec.asset and r['target']==t==x['entry_ms']
            and spec.decision_ms<=data['source']<=data['seen']<=t and t-data['source']<=90000 and data['seen']-data['source']<=15000
            and r['side']==spec.side and 1<=r['leverage']==spec.leverage==x['leverage']<=20
            and r['reserved']==spec.margin_usd and 0<r['used']<=r['reserved']+1e-8
            and data['spec_hash']==hashlib.sha256(row['spec'].encode()).hexdigest()
            and r['quality'] in ('CONFIRMED_SIMULATION','PARTIAL_EVIDENCE','POSITION_SPECIFIC_ESTIMATE')
            and r['status']==x['status'] and x['status'] in ('SETTLED','LIQUIDATED')
            and t<=x['exit_ms']<=r['recorded']<=now and math.isfinite(r['net'])
            and abs(max(-r['reserved'],x['net_pnl_usd'])-r['net'])<1e-7
            and any(z.get('event')=='ENTRY_FILL' and z.get('basis')=='BOOK_DEPTH' for z in x['timeline'])):
        raise ValueError('depth provenance refused')
    return SimpleNamespace(**x),dict(method='HISTORICAL_DEPTH_ALTERNATIVE',baseline=r['baseline'],original_flags=data['baseline_flags'],
          depth_quality=r['quality'],worker=r['version'],book_hash=data['book_hash'],recorded=r['recorded'],prospective=False)

def recover(sim,home,row,spec,market,plan,result,now):
    flags=set(result.flags or [])
    if flags=={'ENTRY_QUOTE_UNAVAILABLE'}:
        return depth(home,row,spec,now)
    if 'SETTLEMENT_AWAITING_SETTLEMENT_RATE_OR_PRICE' not in flags:return None
    late=PaymentFeed(market.feed,now)
    import copy
    view=copy.copy(market)
    view.feed=late
    out=sim.settlement.simulate(spec,view,plan['tranches'],sim.rule(json.loads(row['exit_policy'])),row['horizon_ms'],now,provenance='HISTORICAL_RECONSTRUCTION')
    if not late.receipts or out.status not in ('SETTLED','LIQUIDATED') or out.net_pnl_usd is None:return None
    if not all(v['source']<=out.exit_ms for v in late.receipts):return None
    return out,dict(method='LATE_FUNDING_ACCOUNTING',receipts=late.receipts,original_flags=sorted(flags),prospective=False)

