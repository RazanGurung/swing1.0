"""Fixed retrospective comparisons on the v1 issue schedule, offline only."""
import gzip
import hashlib
import json
import math
import random
import sys
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timezone
from itertools import accumulate
from statistics import mean
from audit import ROOT, P, BAR, load, utc, sha
from model import fit, features, forecast, replay, METHODS
from run import bootstrap, canonical

CFG = json.loads((ROOT/"protocol_v11.json").read_text())
DIST, VOL = CFG["distribution"], CFG["volatility"]
REFS = ("training","slow")


class Mixture:
    def __init__(self, group, direction, prior):
        self.weight = group.n/(group.n+prior) if group and group.usable() else 0.0
        self.direction = direction
        w = self.weight
        if w == 0:
            self.p, self.lo, self.mid, self.hi = direction.p, direction.lo, direction.mid, direction.hi
            return
        mass = defaultdict(float)
        for sample, fraction in ((group,w),(direction,1-w)):
            for value in sample.x:
                mass[value] += fraction/sample.n
        self.x = sorted(mass)
        self.cdf = list(accumulate((mass[x] for x in self.x),initial=0.0))
        self.wx = list(accumulate((mass[x]*x for x in self.x),initial=0.0))
        self.half_pair = math.fsum(mass[x]*(x*self.cdf[i]-self.wx[i])
                                   for i,x in enumerate(self.x))
        self.p = w*group.p+(1-w)*direction.p
        self.lo,self.mid,self.hi = (self.x[bisect_left(self.cdf,q)-1] for q in (.1,.5,.9))

    def score(self,y):
        if not self.weight:
            return self.direction.score(y)
        k = bisect_right(self.x,y)
        crps = (2*self.cdf[k]-1)*y+self.wx[-1]-2*self.wx[k]-self.half_pair
        return dict(crps_bp=crps,brier=(self.p-int(y>0))**2,
                    covered80=int(self.lo<=y<=self.hi),width80_bp=self.hi-self.lo,
                    median_mae_bp=abs(self.mid-y))


def trailing(bars,i,n):
    if i<n:
        return None
    value = 2*mean(((bars[j].c/bars[j-1].c-1)*10000)**2 for j in range(i-n+1,i+1))
    return value if math.isfinite(value) and value>0 else None


def loss(v,y):
    if not math.isfinite(v) or v<=0:
        raise ValueError("Invalid second moment")
    return math.log(v)+y*y/v


def predictions(bars,o,models,cache):
    baseline = forecast(models,o)
    key = o.keys()[-1]
    if key not in cache:
        cache[key] = Mixture(models.get(key),baseline["direction"][1],DIST["prior_count"])
    if "training" not in cache:
        cache["training"] = mean(y*y for y in models[()].x)
    return cache[key],dict(training=cache["training"],slow=trailing(bars,o.index,VOL["slow_bars"]),
                           fast=trailing(bars,o.index,VOL["bars"]))


def generate(asset,bars):
    origins = [features(bars,i) for i in range(len(bars))]
    current = None
    for i,r in enumerate(replay(asset,bars)):
        if "scores" not in r:
            continue
        if current!=r["fold"]:
            current = r["fold"]
            models = fit(bars,origins,utc(current))
            cache = {}
        index = (r["close_ms"]-bars[0].t)//BAR-1
        o = origins[index]
        if o.issue!=r["issue_ms"]:
            raise ValueError("Origin mismatch")
        mix,v = predictions(bars,o,models,cache)
        y = r["y_bp"]
        r["mixture"] = dict(group_weight=mix.weight,p_positive=mix.p,q10_bp=mix.lo,
                            q50_bp=mix.mid,q90_bp=mix.hi)
        r["scores"]["mixture"] = mix.score(y)
        r["second_moment_bp2"] = v
        r["loss"] = {k:loss(val,y) if val else None for k,val in v.items()}
        yield r


def summarize(rows):
    result = {"n":len(rows)}
    for name in (*METHODS,"mixture"):
        result[name] = {k:mean(r["scores"][name][k] for r in rows) for k in rows[0]["scores"][name]}
    for name in (*REFS,"fast"):
        vals = [r["loss"][name] for r in rows if r["loss"][name] is not None]
        result[name] = dict(n=len(vals),mean_loss=mean(vals) if vals else None)
    return result


def delta(row,ref):
    if ref in REFS:
        a,b = row["loss"]["fast"],row["loss"][ref]
        return None if a is None or b is None else a-b
    return row["scores"]["mixture"]["crps_bp"]-row["scores"][ref]["crps_bp"]


def compare(rows,ref):
    paired = defaultdict(dict)
    for r in rows:
        t = r["issue_ms"]
        if r["asset"] in paired[t]:
            raise ValueError("Duplicate forecast")
        d = delta(r,ref)
        if d is not None:
            paired[t][r["asset"]] = d
    values = [(t,mean(v.values())) for t,v in sorted(paired.items()) if set(v)==set(P["assets"])]
    b = bootstrap(values)
    if not b:
        return None
    offsets = [[d for t,d in values if (t//BAR)%2==j] for j in (0,1)]
    return dict(n=b["origins"],blocks=b["blocks"],difference=b["delta_bp"],
                interval95=b["interval95_bp"],nonoverlap=[mean(x) if x else None for x in offsets],
                assets={a:mean(paired[t][a] for t,_ in values) for a in P["assets"]})


def passes(s,minimum,n):
    return bool(s and s["n"]==n and s["interval95"] and s["difference"]<=-minimum
                and s["interval95"][1]<0 and all(d is not None and d<0 for d in s["nonoverlap"])
                and max(s["assets"].values())<0)


def evaluate(rows):
    assets={a:summarize([r for r in rows if r["asset"]==a]) for a in P["assets"]}
    folds={d:summarize([r for r in rows if r["fold"]==d]) for d in P["fold_starts_utc"]}
    diffs={k:compare(rows,k) for k in (*METHODS,*REFS)}
    n=max(s["n"] for s in assets.values())
    coverage=all(abs(s["mixture"]["covered80"]-.8)-abs(s["direction"]["covered80"]-.8)
                 <=DIST["max_increase_absolute_80pct_coverage_error"] for s in assets.values())
    brier=all(s["mixture"]["brier"]-s["direction"]["brier"]<=DIST["max_brier_increase"]
              for s in assets.values())
    unconditional=diffs["unconditional"]
    rules=dict(mixture=dict(direction=passes(diffs["direction"],DIST["minimum_gain_bp"],n),
                unconditional=bool(unconditional and unconditional["n"]==n and unconditional["difference"]<0),
                coverage=coverage,brier=brier),
                volatility={k:passes(diffs[k],VOL["minimum_gain"],n) for k in REFS})
    return dict(assets=assets,folds=folds,differences=diffs,checks=rules,
                shortlist={k:all(v.values()) for k,v in rules.items()},promotion=False,
                units={"fast":"QLIKE loss","slow":"QLIKE loss","training":"QLIKE loss",
                       "distribution":"CRPS in bp"},protocol=CFG,parent=P)


def main():
    root = ROOT/"v11_runs"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    root.mkdir(parents=True,exist_ok=False)
    def save(name,data):
        (root/name).write_bytes((json.dumps(data,sort_keys=True,indent=2,allow_nan=False)+"\n").encode())
    try:
        data=load()
        rows=[r for asset,bars in data.items() for r in generate(asset,bars)]
        scores=evaluate(rows)
        save("scores.json",scores)
        with (root/"origins.jsonl.gz").open("xb") as f:
            with gzip.GzipFile(filename="",mode="wb",fileobj=f,mtime=0) as z:
                for r in rows:
                    z.write((canonical(r)+"\n").encode())
        save("ledger.json",dict(stage="retrospective",python=sys.version,
             artifacts={p.name:sha(p) for p in root.iterdir()},
             source={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_text().encode()).hexdigest()
                     for p in [*ROOT.glob("*.py"),*ROOT.glob("protocol*.json"),ROOT/"reference/block_bootstrap_v1.py"]}))
        print(root.name,canonical(scores["checks"]),canonical(scores["differences"]))
    except Exception as e:
        save("failure.json",dict(error=str(e)))
        raise


if __name__=="__main__":
    main()
