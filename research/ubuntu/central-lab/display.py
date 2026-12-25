"""Optional presentation only. Existing account totals and source ledgers stay separate."""
import json,time,datetime,sys,sqlite3
from pathlib import Path

def merge(base,central,now):
    d=base['data']
    a=d['assumptions']={'P&L in USD':{},**d['assumptions']}
    a['headline']='Headline equity is Central only. Individual models are independent benchmarks.'
    d.pop('equity',None)
    for model,equity in a['equity_usd'].items():
        net=[x['net'] for x in d['open_positions'] if x['model']==model]
        floating=None if None in net else round(sum(net),6)
        total=None if equity is None else round(equity-10000,6)
        realized=None if total is None or floating is None else round(total-floating,6)
        a['P&L in USD'][model]=dict(realized=realized,unrealized=floating,total=total)
    for x in d['open_positions']+d['closed_trades']:x['leverage_x']=1
    stamp=central['generated_at']
    age=now-datetime.datetime.fromisoformat(stamp).timestamp()
    if not 0<=age<=150:
        a['Central']='Unavailable. Last report '+stamp
        return base
    c=central['data']
    if c.get('equity') is not None:d['equity']=c['equity']
    total=None if c.get('equity') is None else round(c['equity']-10000,6)
    summary=dict(realized=c['realized'],unrealized=c['unrealized'],total=total,return_percent=None if total is None else round(total/100,5))
    a['P&L in USD']={'Central':summary,**a['P&L in USD']}
    a['Central settlement']={k:c['assumptions'][k] for k in ('margin_monitor','funding_total_usd','funding_history','liquidations','settlement_feed')}
    a['Margin accounting']='Isolated USD 500 per position. Funding credits positive, debits negative. Sampled marks and estimated settlement prices. Historical coverage gaps flagged.'
    a['Knowledge integration']=c.get('knowledge',{'status':'awaiting refresh'})
    a['Central sizing']=c['assumptions']['rules']
    a['Completed leverage comparisons']=c['completed_comparisons']
    a['Central']=dict(updated=stamp,initial_usd=10000,equity_usd=c.get('equity'),scored=c['scored'],
        brier=c['brier'],waiting_for=c['waiting_for'],policy='Both families agree and probability up is at least 51% or at most 49%.')
    a['Central decisions']=c['decisions'][:4]
    a['pending']+=c['assumptions']['pending']
    for k in ('open_positions','closed_trades','abstentions'):
        d[k]=c[k]+d[k]
    for x in d['open_positions']:x['unrealized_pnl']=x.pop('net')
    for row in c['decisions']:
        if row['decision'] not in ('long','short'):
            d['abstentions'].append(dict(model='Central',coin=row['coin'],target_utc=row['target'],probability_up=row['up'],status=row['decision'],pnl=None))
    return base

if __name__=='__main__':
    base=json.loads(Path('state/report.json').read_text())
    central=json.loads(Path('/home/rajan/central-lab/state/report.json').read_text())
    result=merge(base,central,time.time())
    with sqlite3.connect('file:state/ledger.db?mode=ro',uri=True,timeout=.1) as db:
        for model,row in result['data']['assumptions']['P&L in USD'].items():
            if model!='Central' and row['realized'] is None:
                row['realized']=round(db.execute("select coalesce(sum(pnl),0) from orders where model=? and status='closed'",(model,)).fetchone()[0],6)
    # Independent dashboard supplement only. No input to paper execution.
    try:
        with open('/home/rajan/hypothesis-lab/state/report.json','rb') as src:
            extra=src.read(1048577)
        if len(extra)<=1048576:
            report=json.loads(extra)
            if isinstance(report.get('items'),dict):
                result['data']['hypothesis_progress']=report
    except (OSError,ValueError,AttributeError):
        pass
    # Optional independent evaluation, display only.
    try:
        with open('/home/rajan/evaluation-lab/state/report.json','rb') as src:
            content=src.read(524289)
        if len(content)<=524288:
            summary=json.loads(content)
            if isinstance(summary.get('board'),list):
                result['data']['intelligence_evaluation']=summary
    except (OSError,ValueError,AttributeError):
        pass
    # Independent model evaluation is presentation-only.
    try:
        with open('/home/rajan/ml-evaluation/state/report.json','rb') as src:
            raw=src.read(524289)
        if len(raw)<=524288:
            data=json.loads(raw)
            if isinstance(data.get('items'),list):
                result['data']['ml_learning']=data
    except (OSError,ValueError,AttributeError):
        pass
    # Independent analytical evaluation is presentation-only.
    try:
        with open('/home/rajan/analytical-evaluation/state/report.json','rb') as src:
            raw=src.read(524289)
        if len(raw)<=524288:
            data=json.loads(raw)
            if isinstance(data.get('items'),list):
                result['data']['analytical_learning']=data
    except (OSError,ValueError,AttributeError):
        pass
    print(json.dumps(result,allow_nan=False))
