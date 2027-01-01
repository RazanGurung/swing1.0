"""Isolated forward comparisons for the BTC and ETH directional ML streams."""
import csv,datetime,hashlib,json,math,os,sqlite3,time
from statistics import fmean,median
from pathlib import Path
from contextlib import closing
HOME=Path('/home/rajan')
ML=HOME/'trackb-ml'
B=14400000
DAY=6*B
LAG=1800000
COINS=('BTC','ETH')
FAMILIES=('price','activity','combined')
KEYS=tuple(k+t for k in FAMILIES for t in ('','_adjusted'))
EPS=.001
ALPHA=.05/8
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(x):return hashlib.sha256(x).hexdigest()
def ro(p):
    d=sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True,timeout=.1)
    d.execute('pragma query_only=on')
    d.row_factory=sqlite3.Row
    return d
def sign_test(xs):
    # Enumerate paired sign flips over 12 UTC week blocks.
    obs=sum(xs)
    totals=[0.]
    for v in xs:totals=[s+sign*v for s in totals for sign in (-1,1)]
    return min(1.,2*sum(s>=obs-1e-12 for s in totals)/len(totals))
def review(rows,start):
    weeks=[[] for _ in range(12)]
    changed=0
    for r in rows:
        j=(r['t']-start)//(7*DAY)
        if 0<=j<12:
            weeks[j].append(r['gain'])
            changed+=r['changed']
    out=dict(start=start,end=start+84*DAY,weeks=sum(len(w)>=40 for w in weeks),changed=changed,n=sum(map(len,weeks)),verdict='Insufficient evidence')
    if out['weeks']!=12 or changed<84:return out
    blocks=list(map(fmean,weeks))
    lower=sign_test([x-EPS for x in blocks])
    upper=sign_test([-x-EPS for x in blocks])
    out.update(gain=fmean(blocks),p_improve=lower,p_decline=upper)
    if lower<=ALPHA:out['verdict']='Improving'
    elif upper<=ALPHA:out['verdict']='Deteriorating'
    elif max(sign_test([EPS-x for x in blocks]),sign_test([EPS+x for x in blocks]))<=ALPHA:
        out['verdict']='Practically unchanged'
    return out
def action(p):return 1 if p>=.51 else -1 if p<=.49 else 0
def scored(row,k):
    p,f,y=row['live'][k],row['frozen'][k],row['y']
    q=row['previous'][k] if row['previous'] else None
    pay=row['pay']
    loss=(p-y)**2
    return dict(t=(row['i']+2)*B,v=row['v'],p=p,f=f,y=y,loss=loss,gain=(f-y)**2-loss,changed=abs(p-f)>1e-10,
        prev=(q-y)**2-loss if q is not None else None,frequency=(row['live']['frequency']-y)**2-loss,
        correct=int((p>.5)==bool(y)),logloss=-math.log(max(1e-12,p if y else 1-p)),
        pnl=pay[str(action(p))] if pay else None,lift=pay[str(action(p))]-pay[str(action(f))] if pay else None)
def avg(xs):return fmean(xs) if xs else None
def metric(rows):
    market=[x for x in rows if x['pnl'] is not None]
    misses=[(a,b) for a,b in zip(rows,rows[1:]) if not a['correct'] and b['t']==a['t']+B]
    return dict(n=len(rows),brier=avg([x['loss'] for x in rows]),frozen=avg([x['gain']+x['loss'] for x in rows]),
        gain=avg([x['gain'] for x in rows]),changed=sum(x['changed'] for x in rows),
        prev=avg([x['prev'] for x in rows if x['prev'] is not None]),frequency=avg([x['frequency'] for x in rows]),
        accuracy=avg([100*x['correct'] for x in rows]),logloss=avg([x['logloss'] for x in rows]),
        bias=avg([x['p']-x['y'] for x in rows]),trades=len(market),net=sum(x['pnl'] for x in market) if market else None,
        lift=sum(x['lift'] for x in market) if market else None,repeat=sum(not b['correct'] for a,b in misses),followups=len(misses))
