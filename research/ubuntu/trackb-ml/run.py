"""Deterministic benchmark with an append-only local run directory."""
import gzip
import hashlib
import json
import platform
import random
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import mean

from audit import P, ROOT, iso, load, reconcile, sha
from model import BAR, BLOCK, METHODS, replay
from reference.block_bootstrap_v1 import percentile

CANDIDATE = METHODS[-1]


def canonical(x):
    return json.dumps(x,sort_keys=True,allow_nan=False,separators=(",",":"))


def bootstrap(pairs):
    """Resample whole aligned UTC blocks, retaining the paired score differences."""
    groups = defaultdict(list)
    for t,d in pairs:
        groups[t//BLOCK].append(d)
    blocks = [(sum(rows),len(rows)) for _,rows in sorted(groups.items())]
    if not blocks:
        return None
    rng = random.Random(P["seed"])
    estimates = []
    if len(blocks)>1:
        for _ in range(P["bootstrap_draws"]):
            total = n = 0
            for _ in blocks:
                delta,count = rng.choice(blocks)
                total += delta
                n += count
            estimates.append(total/n)
    return dict(origins=len(pairs),blocks=len(blocks),delta_bp=mean(d for _,d in pairs),
                interval95_bp=[percentile(estimates,p) for p in (.025,.975)] if estimates else None)


def contrasts(rows,assets):
    by_time = defaultdict(dict)
    for r in rows:
        if r["asset"] in by_time[r["issue_ms"]]:
            raise ValueError("Duplicate scored origin")
        by_time[r["issue_ms"]][r["asset"]] = r["scores"]
    out = {}
    for ref in METHODS[:2]:
        pairs = [(t,mean(m[CANDIDATE]["crps_bp"]-m[ref]["crps_bp"] for m in group.values()))
                 for t,group in sorted(by_time.items()) if set(group)==set(assets)]
        out[ref] = dict(all=bootstrap(pairs),
                        every_other=bootstrap([(t,d) for t,d in pairs if (t//BAR)%2==0]))
    return out


def metrics(rows):
    if not rows:
        return None
    table = {}
    for method in METHODS:
        table[method] = {stat:mean(r["scores"][method][stat] for r in rows)
                         for stat in rows[0]["scores"][method]}
        table[method]["used"] = dict(Counter(r["forecasts"][method]["used"] for r in rows))
    return dict(n=len(rows),methods=table,zero_mae_bp=mean(r["zero_mae_bp"] for r in rows))


def evaluate(rows):
    scored = [r for r in rows if "scores" in r]
    out = dict(protocol=P,assets={},paired=contrasts(scored,P["assets"]))
    for asset in P["assets"]:
        all_rows = [r for r in rows if r["asset"]==asset]
        series = [r for r in scored if r["asset"]==asset]
        out["assets"][asset] = dict(
            origins=len(all_rows),excluded=dict(Counter(r["reason"] for r in all_rows if "reason" in r)),
            aggregate=metrics(series),contrasts=contrasts(series,[asset]),
            folds={fold:metrics([r for r in series if r["fold"]==fold]) for fold in P["fold_starts_utc"]},
            states={f"{direction}_{volume}":metrics([r for r in series if r["direction"]==direction
                    and (r["relative_volume"]>=P["relative_volume_cut"])==(volume=="high")])
                    for direction in (-1,0,1) for volume in ("high","normal")})
    return out


def main():
    started = time.perf_counter()
    run = ROOT/"runs"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run.mkdir(parents=True,exist_ok=False)
    def save(name,value):
        with (run/name).open("x",encoding="utf8",newline="\n") as f:
            json.dump(value,f,indent=2,sort_keys=True,allow_nan=False)
            f.write("\n")
    source = {str(p.relative_to(ROOT).as_posix()):hashlib.sha256(p.read_text().encode()).hexdigest()
              for p in sorted([*ROOT.glob("*.py"),*(ROOT/"reference").glob("*.py"),ROOT/"protocol.json"])}
    save("environment.json",dict(python=sys.version,platform=platform.platform(),source_sha256_lf=source))
    try:
        data = load()
        save("parity.json",reconcile(data))
        rows = [r for a,bars in data.items() for r in replay(a,bars)]
        with (run/"origins.jsonl.gz").open("xb") as f:
            with gzip.GzipFile(filename="",mode="wb",fileobj=f,mtime=0) as z:
                for r in rows:
                    z.write((canonical(r)+"\n").encode())
        report = evaluate(rows)
        save("scores.json",report)
        save("result.json",dict(status="exploratory",runtime_s=time.perf_counter()-started,
             sha256={p.name:sha(p) for p in run.iterdir()}))
        print(run.name)
        print(canonical(report["paired"]))
        for a,stats in report["assets"].items():
            print(a,canonical(stats["aggregate"]))
    except Exception as e:
        if not (run/"result.json").exists():
            save("result.json",dict(status="failed",error=str(e)))
        raise


if __name__=="__main__":
    main()
