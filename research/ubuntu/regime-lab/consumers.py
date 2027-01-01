"""Read-only downstream evidence: how Central's trades and the existing models performed in each regime, and how far each of the four engines has
actually consumed MRI's labels. Nothing here writes outside MRI's own database; sibling databases are opened mode=ro and released at once.

Regimes are joined with the same causal rule the consumers use: the newest label whose period had started and that had become available by the decision
time, and not older than max_label_age_ms. A decision for which no such label exists is reported as unlabelled, never assigned the closest label."""
import json
import math
from pathlib import Path

import stats
from sources import read_only
from contextlib import contextmanager
import sqlite3, tempfile, shutil

@contextmanager
def settled_reader(path):
    # No SHM creation in sibling directories. Fall back only on a stable,
    # checkpointed, bounded private copy when read-only WAL setup fails.
    path = Path(path).resolve()
    try:
        with read_only(path) as probe:
            probe.execute("PRAGMA schema_version").fetchone()
    except sqlite3.OperationalError as exc:
        if "readonly" not in str(exc).lower():
            raise
    else:
        with read_only(path) as con:
            yield con
        return
    def stamp():
        st = path.stat()
        if st.st_size > 16*1024*1024 or any(Path(str(path)+ext).exists() for ext in ("-wal","-journal")):
            return None
        return st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns
    before=stamp()
    if before is None:
        raise sqlite3.OperationalError("source is busy or too large for safe private read")
    root=Path(__file__).resolve().parents[2]/"state"
    with tempfile.TemporaryDirectory(dir=root if root.is_dir() else None) as tmp:
        dst=Path(tmp)/"checkpoint.db"
        shutil.copyfile(path,dst)
        if stamp()!=before:
            raise sqlite3.OperationalError("source changed during private read")
        with sqlite3.connect(dst.as_uri()+"?mode=ro&immutable=1",uri=True) as con:
            try:
                con.execute("pragma query_only=on")
                if con.execute("pragma quick_check").fetchone()!=("ok",):
                    raise sqlite3.DatabaseError("checkpoint integrity failed")
                yield con
            finally:
                pass
        con.close()


B = 14_400_000
BASELINE_BRIER = 0.25


class LabelIndex:
    def __init__(self, rows, max_age_ms):
        self.rows = sorted(rows, key=lambda r: r["classification_start_ms"])
        self.max_age = max_age_ms

    def at(self, at_ms):
        best = None
        for r in self.rows:
            if r["classification_start_ms"] > at_ms:
                break
            if r["classification_available_ms"] <= at_ms:
                best = r
        if best is None or at_ms - best["classification_start_ms"] > self.max_age:
            return None
        return best


def _loads(raw):
    try:
        return json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None


def central_trades(ledger_path, limit=5000):
    """Closed Central trades with their own settled pnl (never recomputed). Missing ledger or table -> []."""
    if not Path(ledger_path).exists():
        return []
    out = []
    with settled_reader(ledger_path) as con:
        have = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        if "orders" not in have:
            return []
        for coin, start, issued, status, entry, exit_, pnl in con.execute("select coin,start,issued,status,entry,exit,pnl from orders where model='Central' and status='closed' and pnl is not null order by start limit ?", (limit,)):
            e = _loads(entry) or {}
            x = _loads(exit_) or {}
            if "at" in e:
                out.append(dict(asset=coin, start_ms=int(start), entry_ms=int(e["at"]), issued_ms=issued, pnl=float(pnl), leverage=e.get("leverage"), margin=e.get("margin"),
                                exit_ms=x.get("at"), exit_reason=str(x.get("reason") or "")))
    return out


def trades_by_regime(trades, index_by_asset, first_prospective_ms, proto, seed="trades"):
    """Net result of Central's own closed trades grouped by the regime in force when it entered. Returns (rows, outcome_records)."""
    min_n = proto["evaluation"]["min_cell_n"]
    cells, records, unlabelled = {}, [], 0
    for t in trades:
        idx = index_by_asset.get(t["asset"])
        lab = idx.at(t["entry_ms"]) if idx else None
        if lab is None:
            unlabelled += 1
            continue
        reg = lab["confirmed_regime"]
        prov = "PROSPECTIVE" if (first_prospective_ms is not None and t["entry_ms"] >= first_prospective_ms and lab.get("provenance") == "PROSPECTIVE") else "HISTORICAL_RECONSTRUCTION"
        cells.setdefault((t["asset"], reg, prov), []).append(t["pnl"])
        records.append(dict(source="central", asset=t["asset"], start_ms=t["start_ms"], regime=reg, label_available_ms=lab["classification_available_ms"], entry_ms=t["entry_ms"], net=t["pnl"], provenance=prov))
    rows = []
    for (asset, reg, prov), v in sorted(cells.items()):
        n = len(v)
        ci = stats.block_bootstrap_mean(v, 1, proto["evaluation"]["bootstrap_resamples"], proto["evaluation"]["confidence"], f"{seed}:{asset}:{reg}:{prov}") if n >= min_n else None
        rows.append(dict(engine="central", asset=asset, regime=reg, provenance=prov, n=n, mean_net_usd=stats.mean(v) if n >= min_n else None,
                         win_rate=(sum(1 for x in v if x > 0) / n) if n >= min_n else None, ci_low=ci[0] if ci else None, ci_high=ci[1] if ci else None,
                         status="ESTIMATED" if n >= min_n else "INSUFFICIENT_EVIDENCE"))
    return rows, records, unlabelled


def member_observations(weighting_db, limit=20000):
    """Settled observations of the existing models as recorded by the weighting engine: (asset, at_ms, {member: p}, y). Read-only."""
    if not Path(weighting_db).exists():
        return []
    out = []
    with settled_reader(weighting_db) as con:
        have = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        if "observations" not in have:
            return []
        for asset, at_ms, inputs, y in con.execute("select asset,at_ms,inputs,y from observations where y is not null order by at_ms limit ?", (limit,)):
            x = _loads(inputs)
            if isinstance(x, dict):
                ps = {m: v.get("p") for m, v in x.items() if isinstance(v, dict) and isinstance(v.get("p"), (int, float))}
                if ps:
                    out.append((asset, int(at_ms), ps, int(y)))
    return out


def models_by_regime(observations, index_by_asset, proto, seed="models"):
    """Brier skill against a 50/50 forecast for every model in every regime, per asset. Cells below min_cell_n stay unavailable (null), never zero."""
    min_n = proto["evaluation"]["min_cell_n"]
    cells, unlabelled = {}, 0
    for asset, at_ms, ps, y in observations:
        idx = index_by_asset.get(asset)
        lab = idx.at(at_ms) if idx else None
        if lab is None:
            unlabelled += 1
            continue
        for m, p in ps.items():
            cells.setdefault((asset, lab["confirmed_regime"], m), []).append(BASELINE_BRIER - (p - y) ** 2)
    rows = []
    for (asset, reg, m), gains in sorted(cells.items()):
        n = len(gains)
        ci = stats.block_bootstrap_mean(gains, 1, proto["evaluation"]["bootstrap_resamples"], proto["evaluation"]["confidence"], f"{seed}:{asset}:{reg}:{m}") if n >= min_n else None
        rows.append(dict(asset=asset, regime=reg, model=m, n=n, skill_vs_coin=stats.mean(gains) if n >= min_n else None, ci_low=ci[0] if ci else None, ci_high=ci[1] if ci else None,
                         status="ESTIMATED" if n >= min_n else "INSUFFICIENT_EVIDENCE", provenance="HISTORICAL_RECONSTRUCTION"))
    return rows, unlabelled


def _snapshot(directory, name):
    try:
        doc = json.loads((Path(directory) / name).read_text(encoding="utf-8"))
        return doc.get("data") if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def integration_status(paths, ours_available, our_generated):
    """The six stages for each engine. A stage is true only when the consumer's own published snapshot says so; otherwise null with the reason."""
    out = {}
    def stage(**kw):
        return kw
    # weighting
    w = _snapshot(paths.weighting_dir, "regimes.json")
    r = _snapshot(paths.risk_dir, "status.json")
    x = _snapshot(paths.execution_dir, "status.json")
    h = _snapshot(paths.rehab_dir, "status.json")
    def row(adapter, consumed_status, observations, evaluated, validated, note):
        return dict(adapter_implemented=adapter, snapshot_available=ours_available,
                    snapshot_consumed=None if consumed_status is None else consumed_status == "available",
                    consumer_reported_status=consumed_status, eligible_observations_recorded=observations,
                    policy_evaluated=evaluated, improvement_validated=validated, note=note)
    out["weighting"] = row(True, None if not w else ("available" if str(w.get("status", "")).upper() in ("CONNECTED",) else str(w.get("status", "unknown")).lower()),
                           (w or {}).get("labelled_observations"), None, False if w else None,
                           "reads weighting regimes.json" if w else "the weighting engine has not published a regimes snapshot")
    out["risk"] = row(True, ((r or {}).get("integrations") or {}).get("regime", {}).get("status") if r else None, None, None, False if r else None,
                      "from risk status.json integrations.regime" if r else "the risk engine has not published a status snapshot")
    out["execution"] = row(True, ((x or {}).get("integrations") or {}).get("regime", {}).get("status") if x else None, None, None, False if x else None,
                           "from execution status.json integrations.regime" if x else "the execution engine has not published a status snapshot")
    mri = ((h or {}).get("integrations") or {}).get("market_regime") if h else None
    out["rehabilitation"] = row(None if h is None else mri is not None, (mri or {}).get("status") if mri else None, (mri or {}).get("labelled_observations") if mri else None, None, False if h else None,
                                "rehabilitation market-condition diagnostics extended with an optional regime-v1 reader" if mri else "the installed rehabilitation release does not report regime consumption")
    for k, v in out.items():
        v["validated_note"] = "improvement is only 'validated' by the consumer's own frozen review; MRI never sets it"
        v["evaluated_note"] = "not reported by the consumer yet"
    return out


def risk_context(trades, index_by_asset, proto):
    """Central's own leverage, margin and liquidation experience grouped by the regime in force at entry. This is context for the risk engine, not a recommendation:
    one leverage value per trade, so each trade is ONE observation."""
    cells = {}
    for t in trades:
        idx = index_by_asset.get(t["asset"])
        lab = idx.at(t["entry_ms"]) if idx else None
        if lab is None:
            continue
        cells.setdefault((t["asset"], lab["confirmed_regime"]), []).append(t)
    rows = []
    min_n = proto["evaluation"]["min_cell_n"]
    for (asset, reg), ts in sorted(cells.items()):
        n = len(ts)
        lev = [t["leverage"] for t in ts if isinstance(t.get("leverage"), (int, float))]
        dist = {}
        for v in lev:
            dist[str(int(v))] = dist.get(str(int(v)), 0) + 1
        liq = sum(1 for t in ts if "liquid" in t["exit_reason"].lower())
        rows.append(dict(asset=asset, regime=reg, n=n, leverage_distribution=dist, mean_leverage=stats.mean(lev) if len(lev) >= min_n else None,
                         margin_mean=stats.mean([t["margin"] for t in ts if isinstance(t.get("margin"), (int, float))]) if n >= min_n else None,
                         liquidations=liq, liquidation_rate=(liq / n) if n >= min_n else None, mean_net_usd=stats.mean([t["pnl"] for t in ts]) if n >= min_n else None,
                         status="ESTIMATED" if n >= min_n else "INSUFFICIENT_EVIDENCE"))
    return rows


def execution_context(trades, index_by_asset, proto):
    """Regime at entry, regime at exit and every confirmed change that had become observable before the exit, per closed Central trade.
    A change counts only if its label was available by the exit time, so a regime reaction can never use information from after the position closed."""
    out = []
    for t in trades:
        idx = index_by_asset.get(t["asset"])
        if not idx or not t.get("exit_ms"):
            continue
        a, z = idx.at(t["entry_ms"]), idx.at(t["exit_ms"])
        if a is None or z is None:
            continue
        seen, last = [], a["confirmed_regime"]
        for r in idx.rows:
            if r["classification_available_ms"] > t["exit_ms"]:
                break
            if r["classification_available_ms"] > t["entry_ms"] and r["confirmed_regime"] != last:
                seen.append(dict(at_ms=r["classification_available_ms"], to=r["confirmed_regime"]))
                last = r["confirmed_regime"]
        out.append(dict(asset=t["asset"], start_ms=t["start_ms"], entry_regime=a["confirmed_regime"], exit_regime=z["confirmed_regime"], changes_observed_during_position=seen,
                        holding_hours=(t["exit_ms"] - t["entry_ms"]) / 3_600_000, net_usd=t["pnl"], exit_reason=t["exit_reason"]))
    return out[-400:]
