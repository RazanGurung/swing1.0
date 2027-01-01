"""Local directional feature comparisons on the frozen Track B snapshot."""
from collections import defaultdict, Counter
from datetime import datetime, timezone
from statistics import mean
import gzip, json, random, hashlib
from audit import ROOT, P, BAR, load, sha, utc
from model import Empirical, BLOCK, features, outcome, replay
from run import canonical, percentile

CFG=json.loads((ROOT/'technical_protocol.json').read_text())
NAMES=tuple(CFG['features'])
CONTROLS=('direction','unconditional')


def signals(bars,i):
    if i<42:
        return None
    x=[b.c for b in bars[i-42:i+1]]
    path=sum(abs(b-a) for a,b in zip(x,x[1:]))
    return dict(momentum=x[-1]>x[-7],
                strength=bool(path and abs(x[-1]-x[0])>=.2*path),
                reversal=(x[-2]-x[-8])*(x[-1]-bars[i].o)<0)


def train(bars,cut):
    groups=defaultdict(list)
    for i in range(42,len(bars)):
        o=features(bars,i)
        if not o or o.available>cut:
            continue
        y=outcome(bars,o,cut)
        for k,v in signals(bars,i).items():
            groups[k,o.direction,v].append((o.available,y))
    return {k:Empirical(v) for k,v in groups.items()}


def generate(asset,bars,fits):
    for r in replay(asset,bars):
        if 'scores' not in r:
            continue
        cut=utc(r['fold'])
        key=asset,r['fold']
        if key not in fits:
            fits[key]=train(bars,cut)
        s=signals(bars,(r['close_ms']-bars[0].t)//BAR-1)
        p={k:r['forecasts'][k]['p_positive'] for k in CONTROLS}
        fallback=[]
        for k in NAMES:
            d=fits[key].get((k,r['direction'],s[k])) if s else None
            if cut>r['issue_ms'] or (d and d.last_available>cut):
                raise ValueError('Future training data')
            if d and d.usable():
                p[k]=d.p
            else:
                fallback.append(k)
                p[k]=p['direction']
        scores={k:(v-(r['y_bp']>0))**2 for k,v in p.items()}
        assert all(scores[k]==r['scores'][k]['brier'] for k in CONTROLS)
        meta={k:r[k] for k in ('asset','fold','issue_ms','target_start_ms','target_end_ms',
                                'label_available_ms','direction','y_bp')}
        yield dict(**meta,signals=s,p=p,brier=scores,fallback=fallback)


def contrast(rows,k,c):
    groups=defaultdict(dict)
    for r in rows:
        g=groups[r['issue_ms']]
        if r['asset'] in g:
            raise ValueError('Duplicate forecast')
        g[r['asset']]=r['brier'][k]-r['brier'][c]
    if not groups or any(set(g)!=set(P['assets']) for g in groups.values()):
        raise ValueError('Incomplete paired coverage')
    blocks=defaultdict(list)
    offsets=[[],[]]
    for t,g in sorted(groups.items()):
        v=mean(g.values())
        blocks[t//BLOCK].append(v)
        offsets[t//BAR%2].append(v)
    if len(blocks)<P['min_occupied_blocks'] or not all(offsets):
        raise ValueError('Insufficient time coverage')
    pool=[(sum(b),len(b)) for b in blocks.values()]
    rng=random.Random(P['seed'])
    draws=[]
    for _ in range(12000):
        total=n=0
        for _ in pool:
            value,size=rng.choice(pool)
            total+=value
            n+=size
        draws.append(total/n)
    upper=percentile(draws,1-.05/(len(NAMES)*len(CONTROLS)))
    assets={a:mean(g[a] for g in groups.values()) for a in P['assets']}
    delta=mean(assets.values())
    halves=list(map(mean,offsets))
    return dict(difference=delta,upper=upper,assets=assets,offsets=halves,
                pairs=len(groups),blocks=len(pool),
                passed=delta<=-.001 and upper<0 and max(*assets.values(),*halves)<0)


def main():
    fits={}
    rows=[r for a,b in load().items() for r in generate(a,b,fits)]
    tests={k:{c:contrast(rows,k,c) for c in CONTROLS} for k in NAMES}
    report=dict(n=len(rows),comparisons=tests,promotion=False,
                brier={k:mean(r['brier'][k] for r in rows) for k in (*NAMES,*CONTROLS)},
                fallback=Counter(k for r in rows for k in r['fallback']),
                shortlist=[k for k,v in tests.items() if all(t['passed'] for t in v.values())])
    path=ROOT/'technical_runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    path.mkdir(parents=True)
    def save(name,obj):
        (path/name).write_bytes((json.dumps(obj,sort_keys=True,indent=2,allow_nan=False)+'\n').encode())
    save('scores.json',report)
    save('fits.json',{str(k):{str(g):d.summary() for g,d in v.items()} for k,v in fits.items()})
    with (path/'origins.jsonl.gz').open('xb') as f:
        with gzip.GzipFile(filename='',fileobj=f,mode='wb',mtime=0) as z:
            for r in rows:
                z.write((canonical(r)+'\n').encode())
    save('ledger.json',dict(artifacts={p.name:sha(p) for p in path.iterdir()},
        inputs_lf={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_text().encode()).hexdigest() for p in
                [ROOT/x for x in ('technical.py','model.py','audit.py','run.py',
                  'reference/block_bootstrap_v1.py','protocol.json','technical_protocol.json')]}))
    print(canonical(report))


if __name__=='__main__':
    main()
