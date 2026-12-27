"""Read-only evidence readers. Every connection is `mode=ro`; nothing here can write to Central, Fusion, the market feeds or any sibling engine.

Opportunities come from Fusion's primary decisions (the richest record: probability, uncertainty, regime, the frozen entry plan and exit policy) and, where Fusion has no
decision for an asset and slot, from Central's own recorded decision. Market features are computed from observations at or before the decision time only."""
import json
import math
import sqlite3
from contextlib import closing

from configuration import B
from database import read_only


def fusion_decisions(fusion_db, since_ms, limit=400, portfolio="fusion-primary"):
    """Fusion's primary decisions with a target at or after `since_ms`. Returns [] if the Fusion database does not exist yet (the engine is optional upstream)."""
    out = []
    try:
        with read_only(fusion_db) as db:
            for r in db.execute("SELECT * FROM fusion_decisions WHERE portfolio_id=? AND target_ms>=? ORDER BY target_ms,asset LIMIT ?", (portfolio, since_ms, limit)):
                d = dict(r)
                try:
                    body = json.loads(d.get("body") or "{}")
                except ValueError:
                    body = {}
                d["plan"] = body.get("plan") or {}
                out.append(d)
    except (sqlite3.Error, OSError):
        return []
    return out


def fusion_results(fusion_db, decision_ids):
    """Fusion's actual recorded outcomes for given decisions (the 'selected' baseline). Missing results stay missing."""
    out = {}
    if not decision_ids:
        return out
    try:
        with read_only(fusion_db) as db:
            for did in decision_ids:
                r = db.execute("SELECT p.leverage,p.margin_usd,x.status,x.net_pnl_usd,x.evidence FROM fusion_positions p JOIN fusion_position_results x ON x.position_id=p.position_id WHERE p.decision_id=?", (did,)).fetchone()
                if r:
                    out[did] = dict(r)
    except (sqlite3.Error, OSError):
        return {}
    return out


def central_decision(ledger_path, asset, slot):
    try:
        with read_only(ledger_path) as db:
            r = db.execute("select at,body from decisions where c=? and i=?", (asset, slot)).fetchone()
            if not r:
                return None
            d = json.loads(r[1])
            return dict(at_ms=r[0], p=d.get("p"), decision=d.get("decision"))
    except (sqlite3.Error, OSError, ValueError):
        return None


def central_order(ledger_path, asset, target_ms):
    try:
        with read_only(ledger_path) as db:
            r = db.execute("select status,pnl,entry from orders where model='Central' and coin=? and start=?", (asset, target_ms)).fetchone()
            if not r:
                return None
            lev = None
            if r[2]:
                try:
                    lev = json.loads(r[2]).get("leverage", 1)
                except ValueError:
                    pass
            return dict(status=r[0], pnl=r[1] if r[0] == "closed" else None, leverage=lev)
    except (sqlite3.Error, OSError):
        return None


def central_decisions_since(ledger_path, since_slot, limit=200):
    out = []
    try:
        with read_only(ledger_path) as db:
            for c, i, at, body in db.execute("select c,i,at,body from decisions where i>=? order by i limit ?", (since_slot, limit)):
                try:
                    d = json.loads(body)
                except ValueError:
                    continue
                out.append(dict(asset=c, slot=i, at_ms=at, p=d.get("p"), decision=d.get("decision")))
    except (sqlite3.Error, OSError):
        pass
    return out


def market_features(feed, books, mech, asset, asof_ms, proto):
    """Public market evidence at `asof_ms` (nothing later). Missing evidence is None with a reason; it is never replaced by a default."""
    c = proto["context"]
    lookback = c["vol_lookback_ms"]
    rows = feed.execute("select t,mark,maximum from marks where c=? and t>? and t<=? order by t", (asset, asof_ms - lookback, asof_ms)).fetchall()
    out = dict(samples=0, sigma_1h=None, mark=None, maximum=None, mark_ms=None, funding_rate=None, bid=None, ask=None, spread_bps=None, reason=None)
    if not rows:
        out["reason"] = "no marks observed"
        return out
    hourly = {}
    for t, m, mx in rows:
        hourly[t // 3_600_000] = m
    pts = [hourly[k] for k in sorted(hourly)]
    last_t, last_m, mx = rows[-1]
    out.update(mark=last_m, mark_ms=last_t, maximum=mx)
    if asof_ms - last_t > 600_000:
        out["reason"] = f"newest mark is {(asof_ms - last_t) // 1000} s old"
    rets = [math.log(b / a) for a, b in zip(pts, pts[1:]) if a > 0 and b > 0]
    out["samples"] = len(rets)
    if len(rets) >= c["min_market_samples"]:
        m = sum(rets) / len(rets)
        out["sigma_1h"] = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
    elif not out["reason"]:
        out["reason"] = f"only {len(rets)} hourly returns observed"
    h = (asof_ms - 60_000) // 3_600_000 * 3_600_000
    r = feed.execute("select rate from rates where c=? and h<=? and seen<=? order by h desc limit 1", (asset, h, asof_ms)).fetchone()
    out["funding_rate"] = r[0] if r else None
    try:
        q = mech["execution"].quote(books, asset, asof_ms)
    except Exception:
        q = None
    if q:
        out.update(bid=q["bid"], ask=q["ask"])
        if q["bid"] and q["ask"]:
            out["spread_bps"] = round((q["ask"] - q["bid"]) / ((q["ask"] + q["bid"]) / 2) * 1e4, 4)
    elif not out["reason"]:
        out["reason"] = "no valid order-book quote"
    return out


def vol_bucket(sigma, proto):
    if sigma is None:
        return "UNKNOWN"
    c = proto["context"]
    return "LOW" if sigma < c["vol_low"] else ("HIGH" if sigma >= c["vol_high"] else "MID")


def source_health(paths):
    """Existence and freshness of each read-only source, without reading any content beyond one timestamp."""
    out = {}
    for name, p in (("fusion", paths.fusion_db), ("central_ledger", paths.central_ledger), ("feed", paths.feed_db), ("books", paths.books_db)):
        if not p.exists():
            out[name] = dict(status="MISSING", latest_ms=None)
            continue
        try:
            with read_only(p) as db:
                if name == "fusion":
                    r = db.execute("select max(decided_ms) from fusion_decisions").fetchone()
                elif name == "central_ledger":
                    r = db.execute("select max(at) from decisions").fetchone()
                elif name == "feed":
                    r = db.execute("select max(t) from marks").fetchone()
                else:
                    r = db.execute("select max(t) from books").fetchone()
            out[name] = dict(status="OK", latest_ms=r[0])
        except (sqlite3.Error, OSError) as e:
            out[name] = dict(status="UNREADABLE", latest_ms=None, detail=str(e)[:120])
    return out
