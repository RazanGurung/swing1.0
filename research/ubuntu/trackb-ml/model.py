"""Offline statistical response model. All returns use basis points."""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from itertools import accumulate
from math import fsum, isfinite
from statistics import median, mean, pstdev

from audit import BAR, DELAY, P, iso, sign, utc

BLOCK = P["block_days"]*86_400_000
METHODS = ("unconditional","direction","direction_volume")
if not (0 < DELAY < BAR and P["bar_hours"]==4 and P["horizon_hours"]==8):
    raise ValueError("V1 requires a positive sub-bar delay and 4h/8h definition")


@dataclass(frozen=True)
class Origin:
    index: int
    issue: int
    direction: int
    ratio: float

    @property
    def start(self):
        return (self.issue//BAR+1)*BAR

    @property
    def end(self):
        return self.start+2*BAR

    @property
    def available(self):
        return self.end+DELAY

    def keys(self):
        return [(), (self.direction,), (self.direction, self.ratio>=P["relative_volume_cut"])]


def features(bars, i):
    n = P["lookback"]
    if i<n:
        return None
    b = bars[i]
    prior = median(x.v for x in bars[i-n:i])
    if prior<=0:
        return None
    return Origin(i,b.t+BAR+DELAY,sign(b.c-b.o),b.v/prior)


def outcome(bars, origin, asof):
    if origin.available>asof:
        raise ValueError("Label is not yet available")
    first = bars[origin.index+2]
    last = bars[origin.index+3]
    if first.t!=origin.start or last.t+BAR!=origin.end:
        raise ValueError("Wrong future boundary")
    return (last.c/first.o-1)*10000


class Empirical:
    def __init__(self, rows):
        self.blocks = len({t//BLOCK for t,y in rows})
        self.x = sorted(y for t,y in rows)
        n = self.n = len(self.x)
        if not n or not all(map(isfinite,self.x)):
            raise ValueError("Invalid distribution")
        self.prefix = list(accumulate(self.x,initial=0.0))
        # Half the expected absolute distance of two independent draws.
        self.half_pair = fsum((2*i-n+1)*y for i,y in enumerate(self.x))/(n*n)
        self.p = (n-bisect_right(self.x,0))/n
        self.avg = mean(self.x)
        self.sd = pstdev(self.x)
        self.last_available = max(t for t,y in rows)
        self.lo,self.mid,self.hi = (self.quantile(p) for p in (.1,.5,.9))

    def quantile(self,p):
        a = (self.n-1)*p
        k = int(a)
        return self.x[k]+(a-k)*(self.x[min(k+1,self.n-1)]-self.x[k])

    def usable(self):
        return self.n>=P["min_observations"] and self.blocks>=P["min_occupied_blocks"]

    def score(self,y):
        k = bisect_right(self.x,y)
        absolute = (2*k-self.n)*y+self.prefix[-1]-2*self.prefix[k]
        return dict(crps_bp=absolute/self.n-self.half_pair,
                    brier=(self.p-int(y>0))**2,covered80=int(self.lo<=y<=self.hi),
                    width80_bp=self.hi-self.lo,median_mae_bp=abs(self.mid-y))

    def summary(self):
        return dict(n=self.n,occupied_blocks=self.blocks,p_positive=self.p,mean_bp=self.avg,
                    sd_bp=self.sd,q10_bp=self.lo,q50_bp=self.mid,q90_bp=self.hi,
                    latest_training_availability=iso(self.last_available))


def fit(bars, origins, cutoff):
    groups = defaultdict(list)
    for o in origins:
        if o is None or o.available>cutoff:
            continue
        y = outcome(bars,o,cutoff)
        for key in o.keys():
            groups[key].append((o.available,y))
    return {key:Empirical(rows) for key,rows in groups.items()}


def forecast(models, origin):
    available = {}
    use = None
    for method,key in zip(METHODS,origin.keys()):
        dist = models.get(key)
        if dist and dist.usable():
            if dist.last_available>origin.issue:
                raise ValueError("Model trained on unavailable returns")
            use = (method,dist)
        if use is None:
            return {}
        available[method] = use
    return available


def replay(asset,bars):
    origins = [features(bars,i) for i in range(len(bars))]
    cuts = list(map(utc,P["fold_starts_utc"]))
    final = bars[-1].t+BAR+DELAY
    for start,stop in zip(cuts,cuts[1:]+[final]):
        models = fit(bars,origins,start)
        for i,b in enumerate(bars):
            issue = b.t+BAR+DELAY
            if not start<=issue<stop:
                continue
            o = origins[i]
            row = dict(asset=asset,timeframe="4h",fold=iso(start)[:10],
                       close_ms=b.t+BAR,issue_ms=issue,issue=iso(issue))
            if o is None:
                yield row | dict(reason="missing_features")
                continue
            row.update(direction=o.direction,relative_volume=o.ratio,
                       target_start_ms=o.start,target_end_ms=o.end,label_available_ms=o.available)
            if o.available>stop:
                yield row | dict(reason="fold_or_dataset_boundary")
                continue
            forecasts = forecast(models,o)
            if not forecasts:
                yield row | dict(reason="insufficient_support")
                continue
            # Freeze all model outputs before reading the realized label.
            row["forecasts"] = {name:dist.summary() | dict(used=used)
                                for name,(used,dist) in forecasts.items()}
            y = outcome(bars,o,stop)
            row.update(y_bp=y,zero_mae_bp=abs(y),
                       scores={name:d.score(y) for name,(_,d) in forecasts.items()})
            yield row
