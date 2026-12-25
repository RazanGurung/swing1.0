"""Four research families. All predictors take only a closed, ordered window."""
from math import log,sqrt
from statistics import fmean
from collections import defaultdict,Counter
def sign(x):return int(x>0)-int(x<0)

FAMILIES=('structure','levels','volume_reference','transition')
N,F=1680,168


def pivots(w,side):
    prices=[b.h if side==1 else -b.l for b in w]
    return [(j,side*prices[j]) for j in range(2,len(w)-2)
            if all(prices[j]>prices[k] for k in (j-2,j-1,j+1,j+2))]


def normalized(w):
    r=[log(w[j].c/w[j-1].c) for j in range(-42,0)]
    scale=sqrt(sum(x*x for x in r))
    return sum(r)/scale if scale else 0.


def state(z):
    return 'up' if z>1 else 'down' if z< -1 else 'neutral'


def zone(points,price,side,width):
    candidates=[(j,x) for j,x in points if side*(x-price)>=0]
    if not candidates:
        return None
    distance,j,level=min((abs(x-price),-j,x) for j,x in candidates)
    last=-10
    touches=0
    for t,x in points:
        if abs(x-level)<=width and t-last>=3:
            touches+=1
            last=t
    return dict(level=level,near=distance<=width,touches=touches,index=-j)


def event(w,points,side):
    if not points:
        return None
    j,x=points[-1]
    b=w[-1]
    def outside(t):
        return side*(w[t].c-x)>0
    first=next((k for k in range(j+3,len(w)) if outside(k)),None)
    if first==len(w)-1:
        return 'break'
    if first is None:
        if (b.h>x if side==1 else b.l<x):
            return 'sweep'
    elif len(w)-1-first<=3 and all(outside(k) for k in range(first,len(w)-1)):
        if not outside(-1):
            return 'failed'
        if b.l<=x<=b.h:
            return 'retest'


def describe(w):
    if len(w)!=48:
        raise ValueError('Require 48 candles')
    b=w[-1]
    # Exclude the current bar from pivot confirmation and reference levels.
    hi,lo=pivots(w[:-1],1),pivots(w[:-1],-1)
    def step(points):
        return sign(points[-1][1]-points[-2][1]) if len(points)>1 else None
    h,l=step(hi),step(lo)
    trend='up' if h==l==1 else 'down' if h==l==-1 else 'mixed'
    events=[]
    for pts,side,name in ((hi,1,'up'),(lo,-1,'down')):
        kind=event(w,pts,side)
        if kind:
            if kind=='break':
                kind='BOS' if trend==name else 'CHoCH' if trend!='mixed' else 'break'
            events.append(kind+'_'+name)
    ev=events[0] if len(events)==1 else 'both' if events else 'none'
    unit=fmean(v.h-v.l for v in w[-15:-1]) or 1e-12
    support=zone(lo,b.c,-1,unit*.25)
    resistance=zone(hi,b.c,1,unit*.25)
    near=[(s,x) for s,x in [('support',support),('resistance',resistance)] if x and x['near']]
    proximity='both' if len(near)>1 else near[0][0] if near else 'away'
    multiple=any(x['touches']>=2 for s,x in near)
    def weighted(bars):
        denom=sum(v.v for v in bars)
        return sum((v.h+v.l+v.c)*v.v for v in bars)/(3*denom) if denom else None
    ref,prev=weighted(w[-24:]),weighted(w[-25:-1])
    if ref is None or prev is None:
        raise ValueError('Missing volume support')
    disp=(b.c-ref)/unit
    band='above' if disp>.5 else 'below' if disp<-.5 else 'near'
    z=normalized(w)
    gap=abs(abs(z)-1)
    boundary='near' if gap<=.25 else 'mid' if gap<=.75 else 'far'
    return dict(direction=str(sign(b.c-b.o)),trend=trend,high_step=h,low_step=l,
        highs=[(w[t].t,x) for t,x in hi[-2:]],lows=[(w[t].t,x) for t,x in lo[-2:]],
        events=events,support=support,resistance=resistance,reference=ref,z=z,state=state(z),
        groups=dict(structure=[ev,ev+'/'+trend],levels=[proximity,proximity+'/'+str(multiple)],
            volume_reference=[band,band+'/'+str(sign(ref-prev))],
            transition=[boundary,boundary+'/'+state(z)]))


