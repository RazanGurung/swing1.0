"""Offline, first-observation replay. No retraining or network access."""
import csv, json, random, sys, time
from collections import Counter
from math import log
from pathlib import Path
from statistics import mean
from audit import BAR, DELAY, ROOT, Bar, check, iso, sha, utc
from challenger import trailing
from moves import probability
from run import percentile, canonical

CFG=json.loads((ROOT/'holdout_protocol.json').read_text())
LOCK=ROOT/'locked_move.json'
if sha(LOCK)!=CFG['locked_sha256']:
    raise ValueError('Frozen fit checksum mismatch')
MODELS=json.loads(LOCK.read_text())['assets']
START=utc(CFG['first_close_utc'])
N=CFG['slots']
END=START+(N+2)*BAR+DELAY


def read(path,now):
    data={a:{} for a in MODELS}
    with path.open(newline='',encoding='utf-8-sig') as f:
        for x in csv.DictReader(f):
            a=x['symbol']
            if x['timeframe']!='4h' or a not in data:
                raise ValueError('Unknown instrument')
            b=Bar(int(x['open_time_ms']),*[float(x[k]) for k in
                  ('open','high','low','close','volume')],int(x['trade_count']))
            seen=int(x['first_observed_ms'])
            check(b,int(x['close_time_ms']),None,seen)
            if seen>now or b.t in data[a]:
                raise ValueError('Future observation, duplicate or revision')
            data[a][b.t]=(b,seen)
    return data


def forecast(data,close,m):
    window=[data.get(close-i*BAR) for i in range(43,0,-1)]
    if not all(window):
        return 'missing_history'
    if any(seen>close+DELAY for _,seen in window):
        return 'late_history'
    v=trailing([b for b,_ in window],42,42)
    if not v:
        return 'zero_variance'
    mu,sd=m['scale']
    return probability([1,(log(v)-mu)/sd],m['beta'])


def assess(data,slot,a):
    close=START+slot*BAR
    m=MODELS[a]
    p=forecast(data,close,m)
    if isinstance(p,str):
        return p
    deadline=close+3*BAR+DELAY
    target=[data.get(close+i*BAR) for i in (1,2)]
    if not all(target):
        return 'missing_target'
    if any(seen>deadline for _,seen in target):
        return 'late_target'
    y=(target[1][0].c/target[0][0].o-1)*10000
    event=abs(y)>m['threshold']
    loss=(p-event)**2
    base=(m['rate']-event)**2
    return dict(asset=a,slot=slot,issue_ms=close+DELAY,start_ms=close+BAR,
                end_ms=close+3*BAR,available_ms=deadline,p=p,y_bp=y,event=event,
                brier=loss,baseline=base,delta=loss-base)


def calibration(rows):
    bins=[]
    for j in range(10):
        g=[r for r in rows if min(9,int(r['p']*10))==j]
        if g:
            bins.append(dict(decile=j,n=len(g),predicted=mean(r['p'] for r in g),
                             observed=mean(r['event'] for r in g)))
    return dict(bins=bins,bias=mean(r['p']-r['event'] for r in rows),
                ece=sum(b['n']*abs(b['predicted']-b['observed']) for b in bins)/len(rows),
                **{k:mean(r[k] for r in rows) for k in ('brier','baseline','delta')})


def evaluate(data,now):
    due=max(0,min(N,(now-START-DELAY)//BAR-2))
    misses={a:Counter() for a in MODELS}
    pairs={}
    rows=[]
    for i in range(due):
        group=[]
        for a in MODELS:
            r=assess(data[a],i,a)
            if isinstance(r,str):
                misses[a][r]+=1
            else:
                group.append(r)
        if len(group)==len(MODELS):
            pairs[i]=mean(x['delta'] for x in group)
            rows.extend(group)
    blocks=[[d for i,d in pairs.items() if i//84==j] for j in range(10)]
    report=dict(first_issue=iso(START+DELAY),last_deadline=iso(END),due=due,
                pairs=len(pairs),block_counts=list(map(len,blocks)),missing=misses,promotion=False)
    if now<END:
        return report | dict(status='waiting'),[]
    if len(pairs)<.9*N or min(map(len,blocks))<.8*84:
        return report | dict(status='insufficient coverage'),rows
    pool=[(sum(b),len(b)) for b in blocks]
    rng=random.Random(42)
    draws=[]
    for _ in range(10000):
        sample=[rng.choice(pool) for b in pool]
        draws.append(sum(s for s,n in sample)/sum(n for s,n in sample))
    ci=[percentile(draws,p) for p in (.025,.975)]
    stats={a:calibration([x for x in rows if x['asset']==a]) for a in MODELS}
    offsets=[mean(d for i,d in pairs.items() if i%2==j) for j in (0,1)]
    delta=mean(pairs.values())
    stable=sum(mean(b)<0 for b in blocks)
    ok=(delta<=-.001 and ci[1]<0 and max(offsets)<0 and stable>=6 and
        all(v['delta']<0 and abs(v['bias'])<=.03 and v['ece']<=.05 for v in stats.values()))
    return report | dict(status='passed' if ok else 'criteria unmet',interval95=ci,
        delta=delta,offsets=offsets,negative_blocks=stable,assets=stats),rows


def main():
    now=time.time_ns()//1000000
    if len(sys.argv)==1:
        print(canonical(evaluate({a:{} for a in MODELS},now)[0] | dict(input='none')))
        return
    src=Path(sys.argv[1])
    dest=ROOT/'holdout_runs'/str(time.time_ns())
    dest.mkdir(parents=True)
    try:
        digest=sha(src)
        report,rows=evaluate(read(src,now),now)
        if sha(src)!=digest:
            raise ValueError('Input changed')
        report.update(asof=iso(now),input_sha256=digest,model_sha256=sha(LOCK),
                      protocol_sha256=sha(ROOT/'holdout_protocol.json'),code_sha256=sha(Path(__file__)))
        if rows:
            (dest/'rows.jsonl').write_bytes(''.join(canonical(r)+'\n' for r in rows).encode())
            report['rows_sha256']=sha(dest/'rows.jsonl')
        (dest/'report.json').write_bytes(canonical(report).encode())
        print(canonical(report))
    except Exception as error:
        (dest/'failed.json').write_text(str(error))
        raise


if __name__=='__main__':
    main()
