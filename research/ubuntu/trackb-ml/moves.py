"""Retrospective large-move probability comparisons."""
from math import exp, log
from statistics import mean, pstdev
from datetime import datetime, timezone
import gzip, json, hashlib
import regime as r
import technical as t
from audit import ROOT, load, sha, utc
from run import canonical

CFG=json.loads((ROOT/'move_protocol.json').read_text())
CONTROLS=CFG['controls']
CANDIDATES=CFG['candidates']
COLS={'fast':[0],'slow':[1],'joint':[0,1],'augmented':[0,1,2,3]}


def probability(x,b):
    z=sum(a*v for a,v in zip(x,b,strict=True))
    e=exp(-abs(z))
    return 1/(1+e) if z>=0 else e/(1+e)


def logistic(rows):
    n=len(rows[0][0])
    b=[0.]*n
    for _ in range(40):
        h=[[float(i==j and i>0) for j in range(n)]+[-b[i] if i else 0.] for i in range(n)]
        for x,y in rows:
            p=probability(x,b)
            for i,a in enumerate(x):
                line=h[i]
                line[n]+=a*(y-p)
                w=a*p*(1-p)
                for j,v in enumerate(x):
                    line[j]+=w*v
        for i in range(n):
            pivot=h[i][i]
            if pivot<1e-12:
                raise ValueError('Singular fit')
            h[i]=[v/pivot for v in h[i]]
            for j in range(n):
                if i!=j:
                    h[j]=[a-h[j][i]*v for a,v in zip(h[j],h[i])]
        b=[v+line[n] for v,line in zip(b,h)]
        if max(abs(line[n]) for line in h)<1e-8:
            return b
    raise ValueError('Nonconvergent fit')


def vector(s,m,k):
    z=[(log(s[name])-mu)/sd for name,(mu,sd) in m['scale'].items()]
    level=r.level(s['fast'],m['cuts'])
    z.extend([level=='low',level=='high'])
    return [1]+[z[i] for i in COLS[k]]


def fit(bars,states,base):
    cut=base['cutoff_ms']
    rows=[]
    for i,s in enumerate(states):
        if s and (o:=r.features(bars,i)) and o.available<=cut:
            rows.append((s,abs(r.outcome(bars,o,cut))>base['large_threshold_bp']))
    if len(rows)!=base['groups']['all']['n']:
        raise ValueError('Training mismatch')
    m=dict(n=len(rows),cuts=base['cuts'],scale={},cutoff_ms=cut)
    for name in ('fast','slow'):
        x=[log(s[name]) for s,y in rows]
        m['scale'][name]=[mean(x),pstdev(x)]
    m['coefficients']={k:logistic([(vector(s,m,k),y) for s,y in rows]) for k in COLS}
    return m


def generate(asset,bars,fits):
    states=[r.signals(bars,i) for i in range(len(bars))]
    bases={}
    for row in r.generate(asset,bars,bases):
        key=asset+'_'+row['fold']
        if key not in fits:
            fits[key]=dict(base=bases[key],model=fit(bars,states,bases[key]))
        m=fits[key]['model']
        if m['cutoff_ms']!=utc(row['fold']) or m['cutoff_ms']>row['issue_ms']:
            raise ValueError('Invalid cutoff')
        p={k:probability(vector(row,m,k),b) for k,b in m['coefficients'].items()}
        p.update(state=row['p_large'],historical=row['base_large'])
        yield {k:row[k] for k in ('asset','fold','issue_ms','target_start_ms','target_end_ms',
                'label_available_ms','y_bp','large','level','fast','slow')} | dict(
                p=p,brier={k:(v-row['large'])**2 for k,v in p.items()})


def main():
    fits={}
    rows=[row for a,b in load().items() for row in generate(a,b,fits)]
    if len(rows)!=4264 or len(CONTROLS)*len(CANDIDATES)!=len(t.NAMES)*len(t.CONTROLS):
        raise ValueError('Coverage or test family changed')
    tests={k:{c:t.contrast(rows,k,c) for c in CONTROLS} for k in CANDIDATES}
    report=dict(n=len(rows),events=sum(x['large'] for x in rows),comparisons=tests,
        brier={k:mean(x['brier'][k] for x in rows) for k in rows[0]['p']},
        shortlist=[k for k,g in tests.items() if all(v['passed'] for v in g.values())],promotion=False)
    path=ROOT/'move_runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    path.mkdir(parents=True)
    for name,data in [('scores',report),('fits',fits)]:
        (path/(name+'.json')).write_bytes(json.dumps(data,indent=2,allow_nan=False).encode())
    with (path/'origins.jsonl.gz').open('xb') as f:
        with gzip.GzipFile(filename='',fileobj=f,mode='wb',mtime=0) as z:
            for row in rows:
                z.write((canonical(row)+'\n').encode())
    ledger=dict(artifacts={p.name:sha(p) for p in path.iterdir()},
        inputs_lf={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_text().encode()).hexdigest()
            for p in [*ROOT.glob('*.py'),*ROOT.glob('*protocol*.json'),ROOT/'reference/block_bootstrap_v1.py']})
    (path/'ledger.json').write_bytes(canonical(ledger).encode())
    print(report['events'],report['brier'],report['shortlist'])
    for k,g in tests.items():
        for c,v in g.items():
            print(k,c,v['difference'],v['upper'])


if __name__=='__main__':
    main()
