"""Paper-only settlement. Recompute from immutable entry and timestamped public observations."""
import sqlite3,json,zlib,math
H=3600000
PATH='file:/home/rajan/paper-feed/state/feed.db?mode=ro'
def connect():
    f=sqlite3.connect(PATH,uri=True,timeout=.3)
    f.execute('pragma query_only=on')
    f.execute('begin')
    return f

def ready(f,c,n):
    return bool(f.execute('select 1 from marks where c=? and t between ? and ? limit 1',(c,n-35000,n)).fetchone() and
                f.execute('select 1 from rates where c=? and h=? and seen<=?',(c,(n-60000)//H*H,n)).fetchone())

def payment(f,b,c,h,n,qty,side):
    rate=f.execute('select source,rate,seen from rates where c=? and h=? and seen<=?',(c,h,n)).fetchone()
    if not rate:return None
    ts,r,seen=rate
    point=f.execute('select t,oracle from marks where c=? and t between ? and ? order by t desc limit 1',(c,ts-30000,ts)).fetchone()
    method='sampled oracle'
    if not point:
        point=f.execute('select t,oracle from marks where c=? and t between ? and ? order by t limit 1',(c,ts,min(n,ts+30000))).fetchone()
    if not point:
        point=b.execute('select t,(bid+ask)/2.0 from books where coin=? and bucket between ? and ? and seen<=? and t<=? order by t desc limit 1',(c,(ts-90000)//5000,ts//5000,n,ts)).fetchone()
        method='historical book midpoint estimate'
    if not point:return None
    t,px=point
    return dict(hour=h,source=ts,received=seen,rate=r,price=px,price_time=t,method=method,usd=round(-side*qty*px*r,10))

def liquidation_book(b,c,t,n,qty,side):
    rows=b.execute('select t,seen,depth from books where coin=? and bucket between ? and ? and t>=? and seen<=? order by bucket limit 4',(c,t//5000,min(n,t+60000)//5000,t,n))
    for ts,seen,depth in rows:
        if not 0<=seen-ts<=15000:continue
        levels=json.loads(zlib.decompress(depth,-15))[0 if side==1 else 1]
        remaining=qty
        cost=0
        for l in levels:
            take=min(remaining,float(l['sz']))
            cost+=take*float(l['px'])
            remaining-=take
            if remaining<=1e-10:return ts,cost/qty*(1-side*.0001)

def evaluate(f,b,c,e,side,qty,n,fee=.0005):
    at=e['at']
    entry=e['px']
    margin=e.get('margin',500)
    payments=[]
    funding=0.
    last=at
    gap=False
    h=(at//H+1)*H
    result=dict(funding_usd=0.,payments=payments,coverage_gap=False,liquidation_px=None,blocked=None)
    def accrue(until):
        nonlocal funding,h
        while h<=until:
            p=payment(f,b,c,h,n,qty,side)
            if p is None:
                result['blocked']='awaiting settlement rate or price'
                return False
            if at<p['source']<=until:
                payments.append(p)
                funding=round(funding+p['usd'],10)
                result['funding_usd']=funding
            elif p['source']>until:break
            h+=H
        return True
    rows=f.execute('select t,mark,maximum from marks where c=? and t>? and t<=? order by t',(c,at,n))
    for t,mark,maximum in rows:
        if not accrue(t):return result
        gap=gap or t-last>35000
        last=t
        rate=.5/maximum
        maintenance=qty*mark*rate
        equity=margin+funding+side*qty*(mark-entry)-entry*qty*fee
        threshold=(side*qty*entry-margin-funding+entry*qty*fee)/(qty*(side-rate))
        result.update(coverage_gap=gap,mark=mark,mark_at=t,maintenance=maintenance,liquidation_px=max(0,threshold))
        if equity>=maintenance:
            if result['blocked']=='liquidation awaiting book':
                result.update(blocked=None,coverage_gap=True)
                gap=True
            continue
        book=liquidation_book(b,c,t,n,qty,side)
        if book and book[0]//H==t//H and (equity>=maintenance*2/3 or book[0]-t<=10000):
            when,px=book
            net=side*qty*(px-entry)-fee*qty*(entry+px)+funding
            result.update(reason='book liquidation',at=when,px=px,pnl=round(max(-margin,net),8))
            return result
        if equity<maintenance*2/3:
            result.update(reason='backstop liquidation',at=t,px=None,pnl=-margin)
            return result
        result['blocked']='liquidation awaiting book'
    if not accrue(n):return result
    if n-last>35000 or not ready(f,c,n):result['blocked']='stale settlement feed'
    if result['blocked']=='liquidation awaiting book' and last<n-60000:result['coverage_gap']=True
    return result
