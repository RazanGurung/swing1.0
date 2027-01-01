"""A complete synthetic 'Ubuntu home' for tests: Central's pinned mechanics (copied unmodified), the public feeds Central settles on, Central's ledger and forecasts, and
published snapshots of the five sibling engines. Every number is generated deterministically; nothing here touches a real database."""
import json
import math
import random
import shutil
import sqlite3
import zlib
from pathlib import Path

B = 14_400_000
H = 3_600_000
REPO = Path(__file__).resolve().parents[2]            # research/ubuntu


def central_src():
    """Central's pinned mechanics, byte-identical: the repository copy, or the deployed ~/central-lab on the server."""
    import os
    for c in (os.environ.get("FUSION_CENTRAL_SRC"), REPO / "central-lab", Path.home() / "central-lab"):
        if c and (Path(c) / "margin.py").is_file():
            return Path(c)
    raise FileNotFoundError("Central's margin.py/execution.py/bridge.py were not found for the tests")
T0 = 400 * B                                          # slot 400 starts here (an arbitrary but 4h-aligned instant)


def iso(ms):
    import datetime as dt
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class World:
    def __init__(self, home, seed=7, drift=0.0, start_price=None, vol=0.0006, hist_ms=3 * 24 * H, future_ms=14 * H, shock=None, ramp=None):
        self.home = Path(home)
        self.rnd = random.Random(seed)
        self.t_lo, self.t_hi = T0 - hist_ms, T0 + future_ms
        self.vol, self.drift = vol, drift
        self.shock, self.ramp = shock, ramp          # shock=(t_ms, factor): one instantaneous move; ramp=(t0, t1, total_log_move): smooth directional move
        self.px0 = start_price or {"BTC": 60000.0, "ETH": 3000.0}
        self.path = {}
        self.build()

    # -- price path: one mark per 10 s ------------------------------------------
    def price_path(self):
        for a in ("BTC", "ETH"):
            p, out = self.px0[a], {}
            t = self.t_lo
            while t <= self.t_hi:
                p *= math.exp(self.drift + self.vol * self.rnd.gauss(0, 1) * 0.35)
                if self.shock and t == self.shock[0] // 10_000 * 10_000:
                    p *= self.shock[1]
                if self.ramp and self.ramp[0] <= t < self.ramp[1]:
                    p *= math.exp(self.ramp[2] * 10_000 / (self.ramp[1] - self.ramp[0]))
                out[t] = p
                t += 10_000
            self.path[a] = out

    def px(self, a, t):
        return self.path[a][t // 10_000 * 10_000]

    def build(self):
        h = self.home
        for d in ("central-lab/state", "trackb-ml/state", "trackb-structure/state", "paper-feed/state", "market-archive/state", "knowledge-lab/state/public", "fusion-lab",
                  "jev-lab/research/runtime/regime", "jev-lab/research/runtime/weighting/integration", "jev-lab/research/runtime/risk-intelligence/integration",
                  "jev-lab/research/runtime/execution-intelligence/integration", "jev-lab/research/runtime/rehabilitation"):
            (h / d).mkdir(parents=True, exist_ok=True)
        for f in ("margin.py", "execution.py", "bridge.py"):
            shutil.copyfile(central_src() / f, h / "central-lab" / f)          # byte-identical so the pinned hashes verify
        self.price_path()
        self.feed()
        self.books()
        self.ledger()
        self.ml_structure_dbs()

    def feed(self):
        db = sqlite3.connect(self.home / "paper-feed/state/feed.db")
        db.executescript("create table marks(c,t,mark,oracle,maximum,primary key(c,t)); create table rates(c,h,source,seen,rate,primary key(c,h));")
        mx = {"BTC": 40, "ETH": 25}
        for a in ("BTC", "ETH"):
            db.executemany("insert into marks values(?,?,?,?,?)", [(a, t, p, p, mx[a]) for t, p in self.path[a].items()])
            hh = self.t_lo // H * H
            while hh <= self.t_hi:
                db.execute("insert into rates values(?,?,?,?,?)", (a, hh, hh + 1000, hh + 5000, 0.00001))
                hh += H
        db.commit()
        db.close()

    def books(self):
        db = sqlite3.connect(self.home / "market-archive/state/events.db")
        db.execute("create table books(coin TEXT,bucket INTEGER,t INTEGER,seen INTEGER,bid TEXT,ask TEXT,depth BLOB,primary key(coin,bucket)) without rowid")
        rows = []
        for a in ("BTC", "ETH"):
            t = self.t_lo // 60_000 * 60_000 + 20_000
            while t <= self.t_hi:
                p = self.px(a, t)
                bid, ask = round(p * (1 - 0.00004), 2), round(p * (1 + 0.00004), 2)
                bids = [dict(px=str(round(bid - i * p * 0.00005, 2)), sz=str(round(8e5 / p, 4))) for i in range(10)]
                asks = [dict(px=str(round(ask + i * p * 0.00005, 2)), sz=str(round(8e5 / p, 4))) for i in range(10)]
                co = zlib.compressobj(wbits=-15)
                blob = co.compress(json.dumps([bids, asks]).encode()) + co.flush()
                rows.append((a, t // 5000, t, t + 800, str(bids[0]["px"]), str(asks[0]["px"]), blob))
                t += 60_000
        db.executemany("insert into books values(?,?,?,?,?,?,?)", rows)
        db.commit()
        db.close()

    def ledger(self):
        db = sqlite3.connect(self.home / "central-lab/state/ledger.db")
        db.executescript("""create table orders(model,coin,start,issued,version,p,registered,status,entry,exit,pnl,primary key(model,coin,start));
                            create table decisions(c,i,at,body,y,scored,primary key(c,i));
                            create table ticks(t primary key,equity);""")
        db.commit()
        db.close()

    def ml_structure_dbs(self):
        ml = sqlite3.connect(self.home / "trackb-ml/state/research.sqlite")
        ml.executescript("create table forecasts(a,i,v,issued,p); create table outcomes(a,i,y);")
        ml.commit()
        ml.close()
        st = sqlite3.connect(self.home / "trackb-structure/state/structure.sqlite")
        st.executescript("create table forecasts(id,i,v,issued,probabilities); create table scores(id,i,y);")
        st.commit()
        st.close()

    # -- forecasts for a slot -------------------------------------------------------
    def put_forecasts(self, slot, probs, issued_offset=600_000):
        """probs: {asset: {member: p}}. Frozen predictions issued shortly after the slot closes."""
        issued = B * (slot + 1) + issued_offset
        ml = sqlite3.connect(self.home / "trackb-ml/state/research.sqlite")
        st = sqlite3.connect(self.home / "trackb-structure/state/structure.sqlite")
        for a, pm in probs.items():
            ml.execute("insert into forecasts values(?,?,?,?,?)", (a, slot, 1, issued, json.dumps({k: pm[k] for k in ("price", "activity", "combined")})))
            for k in ("structure", "levels", "volume_reference"):
                st.execute("insert into forecasts values(?,?,?,?,?)", (f"{k}_{a}", slot, 1, issued, json.dumps({"detailed": pm[k]})))
        ml.commit(), st.commit(), ml.close(), st.close()
        return issued

    def central_decides(self, slot, asset, p, decision, at, y=None):
        db = sqlite3.connect(self.home / "central-lab/state/ledger.db")
        db.execute("insert or replace into decisions values(?,?,?,?,?,?)", (asset, slot, at, json.dumps(dict(p=p, decision=decision, ml=p, structure=p, inputs={}, weights={}, samples={})), y, at if y is not None else None))
        db.commit(), db.close()

    def central_order(self, asset, target, p, status, pnl=None, leverage=None, at=None):
        db = sqlite3.connect(self.home / "central-lab/state/ledger.db")
        entry = json.dumps(dict(at=at or target, px=self.px(asset, target), leverage=leverage or 1)) if status in ("open", "closed") else None
        db.execute("insert or replace into orders values('Central',?,?,?,1,?,?,?,?,null,?)", (asset, target, target - B, p, target, status, entry, pnl))
        db.commit(), db.close()

    # -- published snapshots of the five engines -----------------------------------
    def publish(self, engine_dir, name, data, now, age_ms=60_000, mode="SHADOW_ONLY", extra=None, schema=1):
        p = self.home / "jev-lab/research/runtime" / engine_dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        doc = dict(schema_version=schema, snapshot_id="s-" + str(now), generated_at=iso(now - age_ms), expires_at=iso(now - age_ms + 6 * H), mode=mode, production_activation=False, data=data)
        doc.update(extra or {})
        if data is None and "data" in doc:
            del doc["data"]                      # some engines publish list files as top-level `items`
        p.write_text(json.dumps(doc))
        return p

    def regime_labels(self, now, regime="bullish_normal", age_ms=60_000, label_start=None, avail_delay=1_800_000):
        start = label_start if label_start is not None else (now // B) * B
        labels = [dict(start_ms=start - B, available_ms=start - B + avail_delay, regime="sideways_normal"), dict(start_ms=start, available_ms=start + avail_delay, regime=regime)]
        data = dict(taxonomy=dict(version="regime-v1", regimes=["bullish_low", "bullish_normal", "bullish_high", "bearish_low", "bearish_normal", "bearish_high", "sideways_low", "sideways_normal", "sideways_high", "unknown"]),
                    assets={a: dict(labels=labels) for a in ("BTC", "ETH")})
        return self.publish("regime", "labels.json", data, now, age_ms)

    def weighting(self, now, slot, weights=None, p=0.6, fallback=False, evidence="PROSPECTIVE_TESTING", age_ms=60_000):
        w = weights or {"price": 0.15, "activity": 0.1, "combined": 0.25, "structure": 0.25, "levels": 0.1, "volume_reference": 0.15}
        entries = {a: dict(schema_version=1, asset=a, policy_id="shadow_champion@3", mode="SHADOW_ONLY", weights=w, combined_probability=p, evidence_status=evidence, fallback_required=fallback,
                           production_activation=False, decision_identity=f"{a}:{slot}") for a in ("BTC", "ETH")}
        return self.publish("weighting", "integration/central-weighting-shadow.json", dict(champion="shadow_champion@3", entries=entries), now, age_ms)

    def risk(self, now, target, decision="LONG", rec=6, feasible=12, evidence="PROSPECTIVE_TESTING", age_ms=60_000, budget=100.0):
        ds = [dict(schema_version=1, asset=a, mode="SHADOW_ONLY", decision=decision, recommended_leverage=rec, maximum_leverage=20, maximum_feasible_leverage=feasible, recommended_margin_usd=500.0,
                   notional_usd=500.0 * rec, risk_budget_usd=budget, evidence_status=evidence, policy_id="research_default@1", target_open=iso(target), registered_at=iso(now), provenance="PROSPECTIVE", production_activation=False)
              for a in ("BTC", "ETH")]
        return self.publish("risk-intelligence", "integration/central-risk-shadow.json", dict(decisions=ds), now, age_ms)

    def execution(self, now, target, entry="immediate", exit_="central", evidence="PROSPECTIVE_TESTING", age_ms=60_000):
        ds = [dict(schema_version=1, mode="SHADOW_ONLY", asset=a, direction="LONG", entry_action="ENTER_NOW", entry_policy=entry, exit_policy=exit_, risk_policy="research_default@1", leverage=5, margin_usd=500.0,
                   notional_usd=2500.0, maximum_leverage=20, evidence_status=evidence, evidence_ref=f"execution-intelligence/trades/{a}-{target}.json", registered_at=iso(now), expires_at=iso(target + 2 * B), production_activation=False)
              for a in ("BTC", "ETH")]
        return self.publish("execution-intelligence", "integration/central-execution-shadow.json", dict(decisions=ds), now, age_ms)

    def rehab(self, now, classifications=None, age_ms=60_000, outcomes=None):
        cls = classifications or {}
        items = []
        for a in ("BTC", "ETH"):
            for m in ("price", "activity", "combined", "structure", "levels", "volume_reference"):
                items.append(dict(id=f"{m}_{a}", family="ml" if m in ("price", "activity", "combined") else "structure", asset=a, label=m, classification=cls.get(m, "HEALTHY"),
                                  cycle_outcome=(outcomes or {}).get(m)))
        return self.publish("rehabilitation", "models.json", None, now, age_ms, extra=dict(items=items))

    def all_engines(self, now, slot, **kw):
        target = (slot + 2) * B
        self.regime_labels(now, **kw.get("regime", {}))
        self.weighting(now, slot, **kw.get("weighting", {}))
        self.risk(now, target, **kw.get("risk", {}))
        self.execution(now, target, **kw.get("execution", {}))
        self.rehab(now, **kw.get("rehab", {}))

    def knowledge(self, now, slot, asset, opposes, state="active"):
        sig = {f"{asset}:{slot}": [dict(key="k1", test="trend_filter", opposes=opposes, since=slot * B - 1, detected=slot * B, state=state, qualified=True, count=30, passed=True, enabled=slot * B - 5, evidence="x")]}
        (self.home / "knowledge-lab/state/public/policy.json").write_text(json.dumps(dict(version=1, at=now - 1000, validation_at=now - 1000, studies=1, rules=1, signals=sig)))


def strong_probs(up=True, strength=0.70):
    p = strength if up else 1 - strength
    return {a: dict(price=p, activity=p - 0.02 if up else p + 0.02, combined=p, structure=p, levels=p - 0.02 if up else p + 0.02, volume_reference=p) for a in ("BTC", "ETH")}


def weak_probs():
    return {a: dict(price=0.51, activity=0.5, combined=0.505, structure=0.5, levels=0.495, volume_reference=0.51) for a in ("BTC", "ETH")}
