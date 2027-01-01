"""Read-only views: Central's forecasts, decision and outcomes (never written), and the public market statistics Fusion needs at decision time.

Central is an incumbent benchmark. Fusion reads it through read-only connections and may disagree with it; nothing here can alter Central. The forecast reader reproduces
Central's own `observe` contract (same tables, same freshness window) so Fusion and Central see the same frozen predictions at the same decision time."""
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

B = 14_400_000
MEMBERS = {"ml": ("price", "activity", "combined"), "structure": ("structure", "levels", "volume_reference")}
ALL_MEMBERS = MEMBERS["ml"] + MEMBERS["structure"]


def ro(path, timeout=0.3):
    db = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=timeout)
    db.execute("PRAGMA query_only=ON")
    return db


def forecasts(ml, st, asset, slot, now):
    """Central's six frozen member probabilities for (asset, slot), or None. Same acceptance rule as Central: issued after the slot closed and no later than now."""
    out, issued = {}, []
    row = ml.execute("select issued,v,p from forecasts where a=? and i=?", (asset, slot)).fetchone()
    if not row or not (B * (slot + 1) <= row[0] <= now < B * (slot + 2)):
        return None
    raw = json.loads(row[2])
    for k in MEMBERS["ml"]:
        p = raw.get(k)
        if type(p) not in (int, float) or not 0 <= p <= 1:
            return None
        out[k] = float(p)
    issued.append(row[0])
    for k in MEMBERS["structure"]:
        r = st.execute("select issued,v,probabilities from forecasts where id=? and i=?", (k + "_" + asset, slot)).fetchone()
        if not r or not (B * (slot + 1) <= r[0] <= now < B * (slot + 2)):
            return None
        p = json.loads(r[2]).get("detailed")
        if type(p) not in (int, float) or not 0 <= p <= 1:
            return None
        out[k] = float(p)
        issued.append(r[0])
    return dict(p=out, issued_ms=max(issued))


def central_decision(ledger, asset, slot):
    """Central's own recorded decision for the slot (read-only). None if it has not decided."""
    try:
        r = ledger.execute("select at,body from decisions where c=? and i=?", (asset, slot)).fetchone()
    except sqlite3.Error:
        return None
    if not r:
        return None
    d = json.loads(r[1])
    return dict(at_ms=r[0], p=d.get("p"), decision=d.get("decision"), ml=d.get("ml"), structure=d.get("structure"))


def central_outcome(ledger, asset, target_ms):
    """(status, net_pnl_usd, leverage) for Central's order at `target_ms`; pnl is None while unresolved. A recorded abstention resolves to 0 (no exposure)."""
    try:
        r = ledger.execute("select status,pnl,entry from orders where model='Central' and coin=? and start=?", (asset, target_ms)).fetchone()
    except sqlite3.Error:
        return None
    if not r:
        return None
    status, pnl, entry = r
    lev = None
    if entry:
        try:
            lev = json.loads(entry).get("leverage", 1)
        except ValueError:
            pass
    if status == "closed":
        return status, pnl, lev
    if status in ("pending", "open"):
        return status, None, lev
    return status, 0.0, lev


def central_trades(ledger, since_ms=0):
    out = []
    try:
        for coin, start, status, pnl, entry, ex, p in ledger.execute("select coin,start,status,pnl,entry,exit,p from orders where model='Central' and start>=? order by start", (since_ms,)):
            lev = None
            if entry:
                try:
                    lev = json.loads(entry).get("leverage", 1)
                except ValueError:
                    pass
            out.append(dict(asset=coin, target_ms=start, status=status, pnl=pnl, leverage=lev, side=(1 if p is not None and p > 0.5 else -1) if status in ("open", "closed") else None))
    except sqlite3.Error:
        pass
    return out


def central_equity(ledger):
    try:
        r = ledger.execute("select t,equity from ticks order by t desc limit 1").fetchone()
        return json.loads(r[1]) if r else None
    except (sqlite3.Error, ValueError):
        return None


def market(feed, books, mech, asset, now, proto):
    """Public market evidence at `now` (nothing later): 1 h return volatility, last mark, the venue maximum leverage, latest funding rate, current bid/ask.
    Missing evidence is reported as None with a reason; it is never replaced by a default."""
    d = proto["decision"]
    rows = feed.execute("select t,mark,maximum from marks where c=? and t>? and t<=? order by t", (asset, now - d["vol_lookback_ms"], now)).fetchall()
    out = dict(samples=0, sigma_1h=None, mark=None, maximum=None, mark_ms=None, funding_rate=None, bid=None, ask=None, capacity=None, reason=None)
    if not rows:
        out["reason"] = "no marks observed"
        return out
    hourly = {}
    for t, m, mx in rows:
        hourly[t // 3_600_000] = (t, m)
    pts = [hourly[k][1] for k in sorted(hourly)]
    last_t, last_m, mx = rows[-1]
    out.update(mark=last_m, mark_ms=last_t, maximum=mx)
    if now - last_t > 120_000:
        out["reason"] = f"newest mark is {(now - last_t) // 1000} s old"
    rets = [math.log(b / a) for a, b in zip(pts, pts[1:]) if a > 0 and b > 0]
    out["samples"] = len(rets)
    if len(rets) >= d["min_market_samples"]:
        m = sum(rets) / len(rets)
        out["sigma_1h"] = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
    elif not out["reason"]:
        out["reason"] = f"only {len(rets)} hourly returns observed"
    h = (now - 60_000) // 3_600_000 * 3_600_000
    r = feed.execute("select rate from rates where c=? and h<=? and seen<=? order by h desc limit 1", (asset, h, now)).fetchone()
    out["funding_rate"] = r[0] if r else None
    try:
        q = mech["execution"].quote(books, asset, now)
    except Exception:
        q = None
    if q:
        out.update(bid=q["bid"], ask=q["ask"], capacity=q["capacity"], quote_ms=q["source"])
    elif not out["reason"]:
        out["reason"] = "no valid order-book quote"
    return out


# ---- matched directional outcomes ------------------------------------------------------------------------------------------------------------------------------------------
STALE_AFTER_MS = 3 * 86_400_000


def resolve_directional(ledger, d, now):
    """The realised direction Central scored for the SAME opportunity Fusion decided on, or the exact reason it cannot be used. Read-only.

    Central's scoring semantics (central-lab/central.py): a decision row is keyed (asset, slot) and its `y` is written, together with `scored` (the moment it became known), only when the
    ML and structure evaluators BOTH report the same binary outcome for that slot and the slot is at least four slots old. `y` is therefore the agreed realised direction of the slot the six
    frozen member forecasts were issued for; it says nothing about any trade's profit, and an unscored row means the evaluators disagreed or have not finished, not that the move was flat.

    A match requires: the same asset and slot; Fusion's target candle equal to the one that slot implies; Central's decision made inside the slot's own decision interval; a binary `y`; and
    `scored` no later than `now` (the outcome must have existed at the time the lesson is drawn). Anything else is refused with a reason, never coerced.
    Returns dict(status, y, source, scored_ms, reasons, stale): status RESOLVED | PENDING (retry later) | INCOMPATIBLE (will never match)."""
    asset, slot, target = d["asset"], d["slot"], d["target_ms"]
    if target != (slot + 2) * B:
        return dict(status="INCOMPATIBLE", y=None, reasons=["HORIZON_MISMATCH: the decision's target candle is not the one its slot implies"], stale=False)
    try:
        r = ledger.execute("select at,y,scored from decisions where c=? and i=?", (asset, slot)).fetchone()
    except sqlite3.Error as e:
        return dict(status="PENDING", y=None, reasons=[f"LEDGER_UNAVAILABLE: {type(e).__name__}"], stale=False)
    mature = now // B >= slot + 4
    stale = now - (slot + 4) * B > STALE_AFTER_MS
    if r is None:
        return dict(status="PENDING", y=None, reasons=["NO_CENTRAL_RECORD" if mature else "NOT_MATURE"], stale=stale)
    at, y, scored = r
    if not (isinstance(at, (int, float)) and B * (slot + 1) <= at < B * (slot + 2)):
        return dict(status="INCOMPATIBLE", y=None, reasons=["DECISION_INTERVAL_MISMATCH: Central's decision was not made inside this slot's decision interval"], stale=False)
    if y is None:
        return dict(status="PENDING", y=None, reasons=["NOT_YET_SCORED" if mature else "NOT_MATURE"], stale=stale)
    if y not in (0, 1) or isinstance(y, bool):
        return dict(status="INCOMPATIBLE", y=None, reasons=[f"NON_BINARY_OUTCOME: {y!r}"], stale=False)
    if scored is None:
        return dict(status="PENDING", y=None, reasons=["OUTCOME_AVAILABILITY_UNKNOWN: scored time not recorded"], stale=stale)
    if scored > now:
        return dict(status="PENDING", y=None, reasons=["OUTCOME_NOT_AVAILABLE_AT_THIS_TIME"], stale=False)
    return dict(status="RESOLVED", y=int(y), source="LEDGER", scored_ms=int(scored), reasons=[], stale=False)
