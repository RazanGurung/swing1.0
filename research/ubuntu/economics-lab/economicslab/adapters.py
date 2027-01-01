"""Read-only access to the producers. Nothing here writes. Fusion's database is opened `mode=ro` through an absolute-path URI (also valid on Windows); a source that cannot be read is reported
as unavailable, never replaced by a guess. Candles come through the replay engine's own pinned canonical reader when it is installed, or through any object with the same `rows` method."""
import json
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path


class SourceUnavailable(Exception):
    pass


def ro(path, timeout=1.0):
    p = Path(path)
    if not p.is_file():
        raise SourceUnavailable(f"{p} is not present")
    db = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, timeout=timeout)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db


def _j(x, default=None):
    try:
        return json.loads(x) if isinstance(x, str) else (x if x is not None else default)
    except ValueError:
        return default


def fusion_state(paths):
    with safe_source(paths.fusion_db) as db:
        meta = {r["key"]: _j(r["value"]) for r in db.execute("SELECT key,value FROM fusion_meta")}
        policies = {r["policy_id"]: _j(r["params"], {}) for r in db.execute("SELECT policy_id,params FROM fusion_policies")}
        portfolios = [dict(r) for r in db.execute("SELECT portfolio_id,kind,policy_id FROM fusion_portfolios")]
        proto = db.execute("SELECT sha256,body FROM fusion_protocols ORDER BY frozen_ms DESC LIMIT 1").fetchone()
    return dict(primary=meta.get("primary_portfolio_id", "fusion-primary"), meta=meta, policies=policies, portfolios=portfolios, protocol_sha=proto["sha256"] if proto else None, protocol=_j(proto["body"], {}) if proto else {})


def stage_extract(stages):
    by = {s["stage"]: s for s in stages}
    d = lambda n: (by.get(n) or {}).get("data") or {}
    ev, na, dis, fus = d("EXPECTED_VALUE"), d("NO_TRADE_ASSESSMENT"), d("DISAGREEMENT_AND_UNCERTAINTY"), d("FORECAST_FUSION")
    return dict(p_adjusted=ev.get("p_adjusted"), sigma_8h=ev.get("sigma_8h"), cost=ev.get("cost"), spread=ev.get("spread"), funding_known=ev.get("funding_known"), ev_unit=ev.get("ev_unit"),
                edge=na.get("edge"), min_edge=na.get("min_edge"), fallbacks=dis.get("fallbacks") or [], family_conflict=dis.get("family_conflict"), originals=fus.get("original") or {},
                economics=ev.get("economics"))


def fusion_decisions(paths, limit=20000):
    """Every Fusion decision (all portfolios), with the stage data the economics needs parsed out. Each row also carries `weighting_fallback` and `regime_fallback` provenance."""
    out = []
    with safe_source(paths.fusion_db) as db:
        inputs, usage = {}, {}
        for r in db.execute("SELECT decision_id,member,p_original,eligible FROM fusion_decision_inputs"):
            inputs.setdefault(r["decision_id"], []).append(dict(r))
        for r in db.execute("SELECT decision_id,engine,status,used,fallback FROM fusion_engine_usage"):
            usage.setdefault(r["decision_id"], []).append(dict(r))
        for r in db.execute("SELECT * FROM fusion_decisions ORDER BY target_ms, portfolio_id LIMIT ?", (limit,)):
            d = dict(r)
            d["stages"] = _j(d["stages"], [])
            d["body"] = _j(d["body"], {})
            d.update(stage_extract(d["stages"]))
            d["inputs"], d["usage"] = inputs.get(d["decision_id"], []), usage.get(d["decision_id"], [])
            out.append(d)
    return out


def fusion_outcomes(paths):
    """Execution-equivalent outcomes already settled by the shared simulator: executed positions and the rejected-opportunity counterfactual (NO_TRADE_ALT). Returned with their evidence class and
    flags so the caller can apply the confirmable-evidence gate; nothing is re-simulated here."""
    res = {}
    with safe_source(paths.fusion_db) as db:
        has_flags = any(c[1] == "flags" for c in db.execute("PRAGMA table_info(fusion_position_results)"))
        for r in db.execute("SELECT c.decision_id,c.kind,c.net_pnl_usd,c.evidence,c.body FROM fusion_counterfactuals c WHERE c.kind IN ('NO_TRADE_ALT','NO_TRADE_ALT_UNRESOLVED','CENTRAL_ACTUAL')"):
            res.setdefault(r["decision_id"], {})[r["kind"]] = dict(pnl=r["net_pnl_usd"], evidence=r["evidence"], body=_j(r["body"], {}))
        q = ("SELECT p.decision_id,p.margin_usd,p.leverage,x.status,x.net_pnl_usd,x.fees_usd,x.slippage_usd,x.evidence" + (",x.flags" if has_flags else ",NULL AS flags") + " FROM fusion_positions p JOIN fusion_position_results x ON x.position_id=p.position_id")
        for r in db.execute(q):
            res.setdefault(r["decision_id"], {})["EXECUTED"] = dict(pnl=r["net_pnl_usd"], evidence=r["evidence"], status=r["status"], flags=_j(r["flags"], []),
                                                                 fees_usd=r["fees_usd"], slippage_usd=r["slippage_usd"], margin_usd=r["margin_usd"], leverage=r["leverage"])
    return res


class ReplayCandles:
    """The replay engine's pinned, read-only canonical candle reader, imported from its installed release when present. `rows(asset, interval, start, end)` yields candle dicts."""

    def __init__(self, paths, replay_release=None):
        rel = Path(replay_release) if replay_release else paths.home / "replay-lab" / "current"
        if not (rel / "replaylab" / "sources.py").is_file():
            raise SourceUnavailable("the replay engine is not installed; no historical candle reader")
        if str(rel) not in sys.path:
            sys.path.append(str(rel))
        from replaylab import sources as S
        self._src = S.CandleSource(paths.history_dir)
        if not self._src.available():
            raise SourceUnavailable("the canonical candle store is not present")
        self._src.pin()

    def rows(self, asset, interval, start_ms=None, end_ms=None):
        return self._src.rows(asset, interval, start_ms, end_ms)


def candle_outcome(candles, asset, target_ms, horizon_bars=2, bar_ms=14_400_000, interval="4h"):
    """Realised return over the forecast horizon from the target bar's open to the last horizon bar's close, from candles (Level-1 evidence). None when any bar is missing: never interpolated."""
    end = target_ms + horizon_bars * bar_ms - 1
    rows = {r["open_ms"]: r for r in candles.rows(asset, interval, target_ms, end)}
    need = [target_ms + i * bar_ms for i in range(horizon_bars)]
    if any(t not in rows for t in need):
        return None
    o, c = rows[need[0]]["o"], rows[need[-1]]["c"]
    hi = max(rows[t]["h"] for t in need)
    lo = min(rows[t]["l"] for t in need)
    return dict(open=o, close=c, ret=c / o - 1.0, mfe_long=hi / o - 1.0, mae_long=lo / o - 1.0, bars=horizon_bars)

@contextmanager
def safe_source(path):
    # Avoid SQLite creating sidecars for a clean closed WAL database.
    if not Path(path).is_file():
        raise SourceUnavailable(f"{path} is not present")

    def signature():
        st=path.stat()
        return st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,any(Path(str(path)+suffix).exists() for suffix in ('-wal','-shm','-journal'))
    before=signature()
    if before[-1]:
        with closing(ro(path)) as db:
            yield db
        return
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        yield db
        if signature()!=before:
            raise SourceUnavailable('Fusion changed during clean-file read')
