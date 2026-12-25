"""Track B market state estimates. Run locally with python -B regime.py."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import mean
from math import log, sqrt
import gzip, json, sys, hashlib

from audit import P, ROOT, BAR, utc, load, sha
from model import replay, features, outcome, BLOCK
from challenger import trailing, loss, passes
from run import bootstrap, canonical
from reference.block_bootstrap_v1 import percentile

CFG = json.loads((ROOT/"regime_protocol.json").read_text())
REFS = ("slow","persistence","constant")


def trend(z):
    if z>1:
        return "bull"
    if z< -1:
        return "bear"
    return "range_proxy" if abs(z)<=.5 else "uncertain"


def signals(bars,i):
    if i<180:
        return None
    fast,slow = trailing(bars,i,42),trailing(bars,i,180)
    if not fast or not slow:
        return None
    changes=[log(bars[j].c/bars[j-1].c) for j in range(i-41,i+1)]
    scale=sqrt(sum(v*v for v in changes))
    if not scale:
        return None
    z=sum(changes)/scale
    ratio=sqrt(fast/slow)
    return dict(fast=fast,slow=slow,z=z,trend=trend(z),ratio=ratio,
                phase="expansion" if ratio>=1.25 else "contraction" if ratio<=.8 else "stable")


def level(x,cuts):
    return "low" if x<cuts[0] else "high" if x>cuts[1] else "middle"


def estimate(values,threshold):
    y=[v for _,v in values]
    blocks=len({t//BLOCK for t,_ in values})
    return dict(n=len(y),blocks=blocks,second=mean(v*v for v in y),
                positive=mean(v>0 for v in y),large=mean(abs(v)>threshold for v in y),
                supported=len(y)>=P["min_observations"] and blocks>=P["min_occupied_blocks"])


def train(bars,states,cut):
    rows=[]
    for i,s in enumerate(states):
        if not s:
            continue
        o=features(bars,i)
        if o and o.available<=cut:
            rows.append((s,o.available,outcome(bars,o,cut)))
    if not rows:
        raise ValueError("Missing training history")
    fast=[s["fast"] for s,t,y in rows]
    cuts=[percentile(fast,p) for p in (1/3,2/3)]
    q=percentile([abs(y) for s,t,y in rows],.75)
    groups=defaultdict(list)
    for s,t,y in rows:
        for k in ("all",level(s["fast"],cuts),s["trend"]):
            groups[k].append((t,y))
    estimates={k:estimate(v,q) for k,v in groups.items()}
    if not estimates["all"]["supported"] or cuts[0]>=cuts[1]:
        raise ValueError("Inadequate support or degenerate state boundaries")
    return dict(cuts=cuts,large_threshold_bp=q,groups=estimates,
                last_label_ms=max(t for s,t,y in rows),cutoff_ms=cut)


def predict(model,s,prev,issue):
    if model["last_label_ms"]>model["cutoff_ms"] or model["cutoff_ms"]>issue:
        raise ValueError("Future training data")
    if not s:
        return None
    key=level(s["fast"],model["cuts"])
    groups=model["groups"]
    base=groups["all"]
    def supported(k):
        return groups.get(k,{}).get("supported",False)
    v=groups[key] if supported(key) else base
    d=groups[s["trend"]] if supported(s["trend"]) else base
    return dict(**s,level=key,transition=level(prev["fast"],model["cuts"])!=key if prev else None,
                volatility_fallback=v is base,trend_fallback=d is base,
                variance_bp2=dict(regime=v["second"],constant=base["second"],
                                  persistence=s["fast"],slow=s["slow"]),
                p_large=v["large"],base_large=base["large"],p_up=d["positive"],base_up=base["positive"])


def generate(asset,bars,models):
    states=[signals(bars,i) for i in range(len(bars))]
    for r in replay(asset,bars):
        if "scores" not in r:
            continue
        key=asset+"_"+r["fold"]
        if key not in models:
            models[key]=train(bars,states,utc(r["fold"]))
        model=models[key]
        i=(r["close_ms"]-bars[0].t)//BAR-1
        pred=predict(model,states[i],states[i-1],r["issue_ms"])
        meta={k:r[k] for k in ("asset","fold","issue_ms","target_start_ms","target_end_ms","label_available_ms")}
        if pred is None:
            yield dict(**meta,reason="missing_or_zero_volatility")
            continue
        y=r["y_bp"]
        large=abs(y)>model["large_threshold_bp"]
        losses={k:loss(v,y) for k,v in pred["variance_bp2"].items()}
        delta={k:losses["regime"]-losses[k] for k in REFS}
        delta["large"]=(pred["p_large"]-large)**2-(pred["base_large"]-large)**2
        delta["up"]=(pred["p_up"]-(y>0))**2-(pred["base_up"]-(y>0))**2
        yield dict(**meta,**pred,y_bp=y,large=large,losses=losses,delta=delta)


def paired(rows,key):
    groups=defaultdict(dict)
    for r in rows:
        group=groups[r["issue_ms"]]
        if r["asset"] in group:
            raise ValueError("Duplicate origin")
        group[r["asset"]]=r["delta"][key]
    pairs=[(t,mean(g.values())) for t,g in sorted(groups.items()) if set(g)==set(P["assets"])]
    if not pairs:
        return None
    b=bootstrap(pairs)
    offsets=[[d for t,d in pairs if t//BAR%2==j] for j in (0,1)]
    return dict(n=len(pairs),blocks=b["blocks"],difference=b["delta_bp"],interval95=b["interval95_bp"],
                nonoverlap=[mean(x) if x else None for x in offsets],
                assets={a:mean(groups[t][a] for t,_ in pairs) for a in P["assets"]})


def describe(rows):
    changes=[r["transition"] for r in rows if r["transition"] is not None]
    return dict(n=len(rows),abs_return_bp=mean(abs(r["y_bp"]) for r in rows),
                large_rate=mean(r["large"] for r in rows),positive_rate=mean(r["y_bp"]>0 for r in rows),
                change_rate=mean(changes) if changes else None,
                mean_delta={k:mean(r["delta"][k] for r in rows) for k in (*REFS,"up","large")})


def evaluate(all_rows):
    rows=[r for r in all_rows if "delta" in r]
    stats={k:paired(rows,k) for k in (*REFS,"up","large")}
    n=max(Counter(r["asset"] for r in all_rows).values())
    checks={k:passes(stats[k],.01,n) for k in REFS}
    by={}
    for field in ("asset","fold","level","trend","phase","transition"):
        by[field]={str(val):describe([r for r in rows if r[field]==val])
                   for val in sorted({r[field] for r in rows},key=str)}
    return dict(protocol=CFG,parent=P,scored=len(rows),excluded=len(all_rows)-len(rows),
                fallback={k:sum(r[k] for r in rows) for k in ("volatility_fallback","trend_fallback")},
                contrasts=stats,groups=by,checks=checks,shortlist=all(checks.values()),promotion=False)


def main():
    path=ROOT/"regime_runs"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path.mkdir(parents=True,exist_ok=False)
    def save(name,obj):
        (path/name).write_bytes((json.dumps(obj,sort_keys=True,indent=2,allow_nan=False)+"\n").encode())
    try:
        models={}
        rows=[r for a,b in load().items() for r in generate(a,b,models)]
        report=evaluate(rows)
        save("fits.json",models)
        save("scores.json",report)
        with (path/"origins.jsonl.gz").open("xb") as f:
            with gzip.GzipFile(filename="",mode="wb",fileobj=f,mtime=0) as z:
                for r in rows:
                    z.write((canonical(r)+"\n").encode())
        save("ledger.json",dict(artifacts={p.name:sha(p) for p in path.iterdir()},python=sys.version,
             source={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_text().encode()).hexdigest()
                     for p in [*ROOT.glob("*.py"),ROOT/"reference/block_bootstrap_v1.py",*ROOT.glob("*protocol*.json")]}))
        print(path.name,canonical(report["contrasts"]),report["checks"],report["fallback"])
        for field in ("level","trend","phase","fold"):
            for k,v in report["groups"][field].items():
                print(k,v["n"],round(v["abs_return_bp"],2),round(v["large_rate"],4),round(v["positive_rate"],4),round(v["mean_delta"]["slow"],5))
    except Exception as exc:
        save("failed.json",dict(error=str(exc)))
        raise


if __name__=="__main__":
    main()

