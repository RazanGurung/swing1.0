from pathlib import Path
import gzip,hashlib,json,math,sys
from datetime import datetime,timezone
from collections import defaultdict

def utc(t):
    return datetime.fromtimestamp(t/1000,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def project(e,x):
    a=x['asset']
    t=x['issue_ms']
    y=x['y_bp']
    choice=e['candidate']
    ver=e['version'][1:]
    if choice=='regime_v1':
        p=x['variance_bp2']['regime']; actual=y*y; target='Squared return (bp²)'
        loss=x['losses']['regime']
    elif choice=='fast_7d':
        p=x['second_moment_bp2']['fast']; actual=y*y; target='Squared return (bp²)'
        loss=x['loss']['fast']
    else:
        target='Large move' if choice=='augmented' else 'Positive return'
        actual=int(x['large'] if choice=='augmented' else y>0)
        if choice in ('mixture','direction_volume'):
            p=(x['mixture'] if choice=='mixture' else x['forecasts'][choice])['p_positive']
            loss=x['scores'][choice]['crps_bp']
        else:
            p=x['p'][choice]
            loss=x['brier'][choice]
            assert math.isclose(loss,(p-actual)**2,abs_tol=1e-12)
        assert 0<=p<=1
    assert x['target_start_ms']-t==12600000 and x['target_end_ms']-t==41400000
    return dict(id=f'{a}:{t}:{ver}',asset=a,version=ver,choice=choice,status='matured',
        historical=True,issued_at=utc(t),target_window_start=utc(x['target_start_ms']),
        target_window_end=utc(x['target_end_ms']),target=target,forecast=p,outcome=actual,
        error=p-actual,metric=e['metric_id'],loss=loss,return_bp=y)

def main(root,folder):
    hist=folder/'historical_evidence.json'
    evidence=json.loads(hist.read_text())
    assert digest(root/'data/candles_4h.csv')==evidence['dataset']['candles_sha256']
    results=defaultdict(list)
    index={'files':{},'ledgers':{},'evidence':digest(hist)}
    ref=None
    for e in evidence['evaluations']:
        src=e['source']
        hashes=set()
        for r in src['run_ids']:
            d=root/r
            ledger=json.loads((d/('result.json' if (d/'result.json').exists() else 'ledger.json')).read_text())
            hashes_expected=ledger.get('artifacts',ledger.get('sha256'))
            assert hashes_expected['scores.json']==digest(d/'scores.json')==src['scores_sha256']
            p=d/'origins.jsonl.gz'
            assert digest(p)==hashes_expected[p.name]
            hashes.add(digest(p));index['ledgers'][r]=digest(p)
        assert len(hashes)==1
        values={}
        with gzip.open(p) as f:
            for line in f:
                x=json.loads(line)
                if 'y_bp' not in x:continue
                key=x['asset'],x['issue_ms']
                assert key not in values
                values[key]=x['y_bp']
                results[e['model_id']].append(project(e,x))
        assert len(values)==4264 and (ref is None or ref==values)
        ref=values
    out=folder/'origins'
    out.mkdir(exist_ok=True)
    for mid,items in results.items():
        items.sort(key=lambda x:(x['issued_at'],x['asset'],x['version']),reverse=True)
        assert len(set(i['id'] for i in items))==len(items)
        raw=json.dumps(items,allow_nan=False,ensure_ascii=False,separators=(',',':')).encode()
        assert len(raw)<8000000
        path=out/(mid+'.json.gz')
        path.write_bytes(gzip.compress(raw,mtime=0))
        index['files'][mid]=dict(n=len(items),sha256=digest(path))
        print(mid,len(items),len(raw))
    (out/'index.json').write_text(json.dumps(index,indent=2))

if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
