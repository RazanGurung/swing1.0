"""Read only the local frozen snapshot. Replay the legacy calculation in scratch."""
import csv
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median, mean
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
P = json.loads((ROOT / "protocol.json").read_text())
BAR = 14_400_000
DELAY = P["delay_minutes"] * 60_000


def utc(date):
    return int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp()*1000)


def iso(ms):
    return datetime.fromtimestamp(ms/1000, timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Bar(NamedTuple):
    t: int
    o: float
    h: float
    l: float
    c: float
    v: float
    trades: int


def check(bar, end, prev, snapshot):
    if bar.t % BAR or end != bar.t+BAR-1 or end >= snapshot or bar.t < 0:
        raise ValueError("Unclosed or misaligned candle")
    if prev and prev.t + BAR != bar.t:
        raise ValueError("Gap, duplicate or out-of-order candle")
    if (not all(map(math.isfinite, bar[1:])) or bar.trades < 0 or bar.v < 0 or
            not 0 < bar.l <= min(bar.o, bar.c) <= max(bar.o, bar.c) <= bar.h):
        raise ValueError("Invalid candle")


def load():
    for file, key in [("manifest.json","manifest"), ("candles_4h.csv","data"),
                      ("volume_continuation_v1.json","artifact")]:
        if sha(DATA/file) != P[key+"_sha256"]:
            raise ValueError("Checksum mismatch " + file)
    meta = json.loads((DATA/"manifest.json").read_text())
    if meta["dataset_sha256"] != P["data_sha256"] or meta["historical_availability_verified"]:
        raise ValueError("Unexpected provenance")
    series = {s: [] for s in P["assets"]}
    with (DATA/"candles_4h.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            if row["timeframe"] != "4h" or row["symbol"] not in series:
                raise ValueError("Wrong series")
            bars = series[row["symbol"]]
            b = Bar(int(row["open_time_ms"]), *[float(row[k]) for k in
                    ("open","high","low","close","volume")], int(row["trade_count"]))
            check(b, int(row["close_time_ms"]), bars[-1] if bars else None, meta["snapshot_time_ms"])
            bars.append(b)
    if {s:len(v) for s,v in series.items()} != meta["closed_candles"]:
        raise ValueError("Unexpected series lengths")
    return series


def sign(x):
    return int(x>0)-int(x<0)


def reconcile(series):
    groups = defaultdict(list)
    stats = []
    cutoff = utc("2026-07-01")
    for asset,bars in series.items():
        for steps in (1,2,6,12):
            gaps = []
            changed = flips = 0
            for i in range(20,len(bars)-steps):
                b, future = bars[i], bars[i+steps]
                if b.t < cutoff <= future.t or b.o == b.c:
                    continue
                med = median(x.v for x in bars[i-20:i])
                if med <= 0:
                    continue
                direction = sign(b.c-b.o)
                triggered = abs(b.c/b.o-1)>=.02 and b.v/med>=1.5
                old = direction*(future.c/bars[i+1].o-1)
                close = direction*(future.c/b.c-1)
                gaps.append(abs(old-close)*10000)
                changed += sign(old)!=sign(close)
                flips += old*close < 0
                key = (asset, "development" if b.t<cutoff else "holdout",
                       "up" if direction>0 else "down", steps*4, "event" if triggered else "baseline")
                groups[key].append(old)
            stats.append(dict(asset=asset,hours=4*steps,n=len(gaps),
                              different=sum(d>0 for d in gaps),class_changes=changed,
                              strict_flips=flips,mean_abs_bp=mean(gaps),max_abs_bp=max(gaps)))
    stored = json.loads((DATA/"volume_continuation_v1.json").read_text())
    for r in stored["results"]:
        for group in ("event","baseline"):
            v = groups.pop((r["symbol"],r["period"],r["direction"],r["horizon_hours"],group))
            if len(v)!=r[group]["sample_size"] or abs(mean(v)*100-r[group]["mean_return_pct"])>1e-10:
                raise ValueError("Independent historical reconstruction failed")
    if groups:
        raise ValueError("Extra groups")
    with tempfile.TemporaryDirectory() as scratch:
        for name in ("manifest.json","candles_4h.csv"):
            shutil.copyfile(DATA/name, Path(scratch)/name)
        subprocess.run([sys.executable,"-I","-B",str(ROOT/"reference/volume_continuation_v1.py"),
                        scratch],check=True,capture_output=True,timeout=30)
        replay = json.loads((Path(scratch)/"volume_continuation_v1.json").read_text())
    if replay != stored:
        raise ValueError("Original report did not replay exactly")
    return dict(exact_json_value_replay=True,groups=len(stored["results"]),
                independent_group_counts_and_means=2*len(stored["results"]),
                return_definition_comparison=stats)


if __name__=="__main__":
    print(json.dumps(reconcile(load()),indent=2))
