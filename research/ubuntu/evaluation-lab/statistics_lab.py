import math,random
from statistics import mean,pstdev
DAY=86400000
B=14400000
NAMES=('Adaptive','Frozen','Equal','price','activity','combined','structure','levels','volume_reference','frequency')
def avg(x):return mean(x) if x else None
def pnl(row,name):
    return row['pay'][str(row['models'][name][1])]
def summarize(rows,name):
    gains=[pnl(r,name) for r in rows]
    trades=[pnl(r,name) for r in rows if r['models'][name][1]]
    daily={}; slots={}; sizes={}
    for x,v in zip(rows,gains):
        t=x['t']
        daily[t//DAY]=daily.get(t//DAY,0)+v
        sizes[t//DAY]=sizes.get(t//DAY,0)+1
        slots[t]=slots.get(t,0)+v
    equity=peak=10000.
    dd=0
    for t in sorted(slots):
        equity+=slots[t]
        peak=max(peak,equity)
        dd=max(dd,100*(1-equity/peak))
    complete=[daily[k] for k in daily if sizes[k]==12]
    ret=[x/10000 for x in complete]
    sd=pstdev(ret) if len(ret)>=30 else 0
    down=math.sqrt(mean([min(x,0)**2 for x in ret])) if len(ret)>=30 else 0
    wins=sum(v>0 for v in trades)
    loss=-sum(min(v,0) for v in trades)
    skips=[r for r in rows if not r['models'][name][1]]
    avoided=[-r['pay']['1' if r['models'][name][0]>.5 else '-1'] for r in skips if r['models'][name][0]!=.5]
    return dict(name=name,trades=len(trades),skips=len(skips),net=sum(gains) if rows else None,
                win=100*wins/len(trades) if trades else None,drawdown=dd if rows else None,
                factor=sum(max(v,0) for v in trades)/loss if loss else None,
                sharpe=mean(ret)*math.sqrt(365)/sd if sd else None,sortino=mean(ret)*math.sqrt(365)/down if down else None,
                avoided=sum(avoided) if avoided else None,
                brier=avg([(r['models'][name][0]-r['y'])**2 for r in rows if r.get('y') is not None]))
def interval(xs,seed=712):
    # Circular week blocks keep the two coins and overlapping windows together.
    rng=random.Random(seed)
    means=[]
    for _ in range(4000):
        sample=[]
        while len(sample)<len(xs):
            i=rng.randrange(len(xs))
            sample.extend(xs[(i+j)%len(xs)] for j in range(7))
        means.append(sum(sample[:len(xs)])/len(xs))
    means.sort()
    return [means[100],means[3899]]
def assess(rows,first,n,drift=False):
    start=(first+DAY-1)//DAY*DAY
    end=start+90*DAY
    subset=[x for x in rows if start<=x['t']<end]
    changes=sum(r['models']['Adaptive'][1]!=r['models']['Frozen'][1] for r in subset)
    days=[[] for _ in range(90)]
    for x in subset:days[(x['t']-start)//DAY].append(pnl(x,'Adaptive')-pnl(x,'Frozen'))
    clean=[sum(v) for v in days if len(v)==12]
    result=dict(verdict='Insufficient evidence',complete=len(clean),changed=changes,start=start,end=end)
    if drift:return dict(result,verdict='Review required')
    if n<end+2*B+300000 or len(clean)<86 or changes<30:return result
    lo,hi=interval(clean)
    result['interval']=[lo,hi]
    if lo>.50:result['verdict']='Improving'
    elif hi<-.50:result['verdict']='Deteriorating'
    elif lo>=-.50 and hi<=.50:result['verdict']='Practically unchanged'
    return result
def performance(rows,first,n,drift):
    rows=sorted(rows,key=lambda r:(r['t'],r['coin']))
    board=[summarize(rows,k) for k in NAMES]
    board.sort(key=lambda x:x['net'] or 0,reverse=True)
    cumulative={k:10000 for k in NAMES}
    curve={}
    for r in rows:
        for k in NAMES:cumulative[k]+=pnl(r,k)
        curve[r['t']]=list(cumulative.values())
    points=list(curve.items())
    if len(points)>200:points=[points[round(i*(len(points)-1)/199)] for i in range(200)]
    periods=[]
    for span in (1,7,30,None):
        s=[r for r in rows if not span or r['t']>=n-2*B-span*DAY]
        gains={k:sum(pnl(r,k) for r in s) for k in NAMES}
        best=max(NAMES[3:],key=gains.get)
        periods.append(dict(window=str(span)+'d' if span else 'All',n=len(s),net=gains['Adaptive'] if s else None,
            lift=gains['Adaptive']-gains['Frozen'] if s else None,equal=gains['Adaptive']-gains['Equal'] if s else None,
            leader=best if s else None,edge=gains['Adaptive']-gains[best] if s else None))
    changed=[r for r in rows if r['models']['Adaptive'][1]!=r['models']['Frozen'][1]]
    mistakes=[]
    for coin in ('BTC','ETH'):
        xs=[r for r in rows if r['coin']==coin and r.get('y') is not None]
        for k in NAMES[3:9]:
            wrong=lambda r:(r['models'][k][0]>.5)!=bool(r['y'])
            misses=[(a,b) for a,b in zip(xs,xs[1:]) if wrong(a) and b['t']==a['t']+B and a['models'][k][0]!=.5 and b['models'][k][0]!=.5]
            mistakes.append(dict(coin=coin,model=k,errors=len(misses),repeat=sum(wrong(b) for _,b in misses)))
    return dict(board=board,periods=periods,curve=points,series=NAMES,count=len(rows),scored=sum(x.get('y') is not None for x in rows),
        assessment=assess(rows,first,n,drift),mistakes=mistakes,
        attribution=[dict(coin=r['coin'],t=r['t'],before=r['models']['Frozen'][1],after=r['models']['Adaptive'][1],gain=pnl(r,'Adaptive')-pnl(r,'Frozen')) for r in changed[-10:][::-1]])
