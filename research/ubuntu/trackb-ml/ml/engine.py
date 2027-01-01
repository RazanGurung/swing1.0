"""Rolling directional research. Slot numbers are UTC four-hour candle opens."""
import math,json
from pathlib import Path
from statistics import fmean,median,pstdev
from moves import logistic,probability

CFG=json.loads(Path(__file__).with_name('design.json').read_text())
N,F=CFG['train'],CFG['fold']
BASE='frequency'


def features(d,i):
    w=[d.get(j) for j in range(i-20,i+1)]
    if not all(w) or any(v[1]>i+1 for v in w):
        return
    b=[v[0] for v in w]
    last=b[-1]
    v=median(x.v for x in b[:-1])
    if v<=0:
        return
    returns=[math.log(b[j].c/b[j-1].c) for j in range(-6,0)]
    return [returns[-1],sum(returns),(last.c-last.o)/(last.h-last.l or 1),
            math.log1p(last.v/v),math.sqrt(fmean(x*x for x in returns))]


def label(d,i):
    if all(j in d and d[j][1]<=i+4 for j in (i+2,i+3)):
        return int(d[i+3][0].c>d[i+2][0].o)


def samples(d,cut):
    for i in sorted(d):
        if i+4>cut:
            continue
        y=label(d,i)
        if y is not None and (x:=features(d,i)):
            yield i,x,y


def vector(x,m):
    return [1]+[(x[j]-mu)/sd for j,mu,sd in m['scale']]


def predict(models,x):
    p={BASE:models[BASE],'coin':.5}
    for k,m in models.items():
        if k!=BASE:
            q=probability(vector(x,m),m['b'])
            p[k]=q
            p[k+'_adjusted']=min(.999,max(.001,q+m['adjust']))
    return p


def fit(rows):
    train,cal=rows[:-F],rows[-F:]
    models={BASE:fmean(y for i,x,y in rows)}
    for k,cols in CFG['families'].items():
        m={'scale':[]}
        for j in cols:
            values=[x[j] for i,x,y in train]
            m['scale'].append((j,fmean(values),pstdev(values) or 1))
        m['b']=logistic([(vector(x,m),y) for i,x,y in train])
        residual=fmean(y-probability(vector(x,m),m['b']) for i,x,y in cal)
        m['adjust']=max(-.05,min(.05,residual*.5))
        models[k]=m
    return models


def metrics(rows,models):
    results=[(i,predict(models,x),y) for i,x,y in rows]
    out={}
    for k in results[0][1]:
        err=[(i,p[k]-y) for i,p,y in results]
        offsets=[[e*e for i,e in err if i%2==o] for o in (0,1)]
        out[k]=dict(brier=fmean(e*e for i,e in err),bias=fmean(e for i,e in err),
            offsets=[fmean(v) if v else None for v in offsets],
            logloss=-fmean(math.log(max(1e-12,p[k] if y else 1-p[k])) for i,p,y in results),
            false_up=sum(p[k]>.5 and not y for i,p,y in results),
            false_down=sum(p[k]<=.5 and y for i,p,y in results))
    return out


def fold(rows,start):
    test=rows[start:start+F]
    # A training label must mature before or at the first simulated issue.
    tr=[v for v in rows[:start] if v[0]+4<=test[0][0]+1][-N:]
    if len(tr)!=N or len(test)!=F:
        raise ValueError('Insufficient fold')
    m=fit(tr)
    return dict(last_maturity=tr[-1][0]+4,first_issue=test[0][0]+1,
        train=metrics(tr[:-F],m),test=metrics(test,m),models=m)


def cycle(rows,degraded=False):
    folds=[fold(rows,len(rows)-j*F) for j in (3,2,1)]
    rank={k:fmean(f['test'][k]['brier'] for f in folds[:2]) for k in folds[0]['test']}
    k=min((key for key in rank if key not in (BASE,'coin')),key=rank.get)
    test=folds[-1]['test']
    b=test[k]
    shifts=[]
    for j in range(5):
        v=[x[j] for _,x,_ in rows[-N:]]
        shifts.append(abs(fmean(v[-84:])-fmean(v[:-84]))/(pstdev(v[:-84]) or 1e-10))
    flags=[]
    for ref in (BASE,'coin'):
        if rank[k]>rank[ref]-.001 or b['brier']>test[ref]['brier']-.001:
            flags.append('weak_vs_'+ref)
    if any(x is None or y is None or x>=y for x,y in zip(b['offsets'],test[BASE]['offsets'])):
        flags.append('offset_instability')
    if abs(b['bias'])>.05:
        flags.append('bias')
    if b['brier']-folds[-1]['train'][k]['brier']>.02:
        flags.append('overfit_warning')
    if max(shifts)>1 or degraded:
        flags.append('drift')
    return dict(folds=folds,ranking=rank,challenger=k,selected=BASE if flags else k,
                flags=flags,shifts=shifts,models=fit(rows[-N:]),last=rows[-1][0],n=len(rows))
